"""Thin, dependency-light LLM client used by the AI ETL Advisor.

Only quarantined batches are ever sent to the model (as required by the
proposal's cost-control mitigation), every response is cached on disk, and a
hard timeout is enforced. Three live providers are supported:

* ``nvidia``  - NVIDIA NIM, OpenAI-compatible (``integrate.api.nvidia.com``);
* ``openai``  - any OpenAI-compatible ``/chat/completions`` endpoint;
* ``gemini``  - Google Gemini ``generateContent``.

When the provider is ``offline`` (or no API key is configured) the client
reports ``enabled == False`` and the advisor falls back to its deterministic
rule engine, so the whole system stays demoable without credentials. When a
live provider *is* enabled but cannot answer, :data:`AdvisorLLMError` is
raised rather than silently degrading.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path

from etl import config

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "You are the AI ETL Advisor for a banking data-engineering pipeline. "
    "You receive a batch of records that a PySpark job quarantined. "
    "Diagnose the root cause, propose a safe, minimal repair, and score the "
    "data-quality issue. Never suggest destructive operations, never invent "
    "columns, and never recommend dropping more data than necessary. "
    "Reply with JSON only."
)

#: Providers that reach a real model when an API key is present.
LIVE_PROVIDERS = ("openai", "gemini", "nvidia")

#: Per-provider defaults used when ``LLM_MODEL`` is unset.
DEFAULT_MODELS: dict[str, str] = {
    "openai": "gpt-4o-mini",
    "gemini": "gemini-2.0-flash",
    "nvidia": "mistralai/mistral-nemotron",
}

#: Per-provider defaults used when ``LLM_BASE_URL`` is unset.
DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "nvidia": "https://integrate.api.nvidia.com/v1",
}


class AdvisorLLMError(RuntimeError):
    """Raised when an enabled LLM provider fails or returns a malformed reply."""


class LLMClient:
    """Uniform interface over OpenAI-compatible and Google Gemini endpoints."""

    def __init__(
        self,
        provider: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        cache_enabled: bool | None = None,
        max_tokens: int | None = None,
        max_retries: int | None = None,
    ) -> None:
        self.provider = (provider or config.LLM_PROVIDER).lower()
        self.api_key = api_key if api_key is not None else config.LLM_API_KEY
        self.model = model or config.LLM_MODEL or DEFAULT_MODELS.get(
            self.provider, DEFAULT_MODELS["openai"]
        )
        default_base = DEFAULT_BASE_URLS.get(self.provider, DEFAULT_BASE_URLS["openai"])
        self.base_url = (base_url or config.LLM_BASE_URL or default_base).rstrip("/")
        self.timeout = timeout or config.LLM_TIMEOUT_SECONDS
        self.max_tokens = max_tokens if max_tokens is not None else config.LLM_MAX_TOKENS
        self.max_retries = max_retries if max_retries is not None else config.LLM_MAX_RETRIES
        self.cache_enabled = (
            config.ADVISOR_CACHE_ENABLED if cache_enabled is None else cache_enabled
        )

    # -- capability --------------------------------------------------------
    @property
    def enabled(self) -> bool:
        """True when a real model can be reached."""
        return self.provider in LIVE_PROVIDERS and bool(self.api_key)

    # -- cache -------------------------------------------------------------
    def _cache_path(self, key: str) -> Path:
        config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return config.CACHE_DIR / f"advisor-{key}.json"

    @staticmethod
    def _key(payload: str) -> str:
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]

    def _read_cache(self, key: str) -> dict | None:
        if not self.cache_enabled:
            return None
        path = self._cache_path(key)
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:  # pragma: no cover - corrupt cache entry
                return None
        return None

    def _write_cache(self, key: str, value: dict) -> None:
        if not self.cache_enabled:
            return
        try:
            self._cache_path(key).write_text(json.dumps(value, indent=2), encoding="utf-8")
        except Exception:  # pragma: no cover - disk issues are non-fatal
            logger.debug("Unable to write advisor cache entry %s", key)

    # -- transport ---------------------------------------------------------
    def _timeout(self) -> "httpx.Timeout":
        """Connect/write/pool stay short; only the read can grow."""
        import httpx

        return httpx.Timeout(connect=10.0, read=self.timeout, write=30.0, pool=10.0)

    def _completion_payload(self, user_prompt: str) -> dict:
        if self.provider == "gemini":
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{self.model}:generateContent?key={self.api_key}"
            )
            return {
                "url": url,
                "headers": None,
                "body": {
                    "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                    "contents": [{"parts": [{"text": user_prompt}]}],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "maxOutputTokens": self.max_tokens,
                    },
                },
            }
        return {
            "url": f"{self.base_url}/chat/completions",
            "headers": {"Authorization": f"Bearer {self.api_key}"},
            "body": {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0.1,
                "max_tokens": self.max_tokens,
            },
        }

    def complete_json(self, user_prompt: str) -> dict | None:
        """Ask the model for a JSON object.

        Returns ``None`` only when the client is disabled. When the provider is
        enabled but the call fails, raises :data:`AdvisorLLMError` so the
        pipeline surfaces the outage instead of silently degrading to rules.
        Transient status codes (5xx/529) and read-timeouts are retried with an
        exponential backoff up to ``self.max_retries`` times.
        """
        if not self.enabled:
            return None

        key = self._key(f"{self.provider}:{self.model}:{user_prompt}")
        cached = self._read_cache(key)
        if cached is not None:
            cached["_cached"] = True
            return cached

        import httpx

        payload = self._completion_payload(user_prompt)
        retry_statuses = {429, 500, 502, 503, 504, 529}
        last_error: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                response = httpx.post(
                    payload["url"],
                    json=payload["body"],
                    headers=payload["headers"],
                    timeout=self._timeout(),
                )
                if response.status_code in retry_statuses and attempt < self.max_retries:
                    raise httpx.HTTPStatusError(
                        f"{self.provider} returned {response.status_code}",
                        request=response.request,
                        response=response,
                    )
                response.raise_for_status()
                reply = response.json()
                if self.provider == "gemini":
                    text = reply["candidates"][0]["content"]["parts"][0]["text"]
                else:
                    text = reply["choices"][0]["message"]["content"]

                parsed = json.loads(text)
                if not isinstance(parsed, dict):
                    raise AdvisorLLMError(
                        f"{self.provider} returned a non-JSON-object reply for the advisor prompt."
                    )
                self._write_cache(key, parsed)
                return parsed
            except AdvisorLLMError:
                raise
            except (httpx.HTTPStatusError, httpx.TimeoutException, httpx.TransportError) as exc:
                retriable = isinstance(exc, (httpx.TimeoutException, httpx.TransportError)) or (
                    isinstance(exc, httpx.HTTPStatusError)
                    and exc.response.status_code in retry_statuses
                )
                last_error = exc
                if retriable and attempt < self.max_retries:
                    delay = 2**attempt
                    logger.warning(
                        "AI ETL Advisor %s call attempt %d/%d failed (%s); retrying in %ss",
                        self.provider,
                        attempt + 1,
                        self.max_retries + 1,
                        exc,
                        delay,
                    )
                    time.sleep(delay)
                    continue
                break

        raise AdvisorLLMError(
            f"AI ETL Advisor {self.provider} call failed for the quarantine batch: {last_error}"
        ) from last_error


def get_client(**kwargs) -> LLMClient:
    """Factory kept separate so tests can inject a fake client."""
    return LLMClient(**kwargs)
