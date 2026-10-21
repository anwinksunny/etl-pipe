"""AI ETL Advisor tests."""

from __future__ import annotations

import pytest

from ai_advisor import advisor
from ai_advisor.llm_client import LLMClient, AdvisorLLMError, DEFAULT_BASE_URLS, DEFAULT_MODELS


def test_offline_client_is_disabled_by_default():
    client = LLMClient(provider="offline")
    assert client.enabled is False
    assert client.complete_json("anything") is None


def test_nvidia_client_defaults_to_nvidia_endpoint_and_model():
    client = LLMClient(provider="nvidia", api_key="test-key")
    assert client.enabled is True
    assert client.model == DEFAULT_MODELS["nvidia"] == "mistralai/mistral-nemotron"
    assert client.base_url == "https://integrate.api.nvidia.com/v1"
    assert client.base_url == DEFAULT_BASE_URLS["nvidia"]


def test_client_retries_transient_errors_then_succeeds(monkeypatch):
    import httpx

    from ai_advisor import llm_client

    calls = {"n": 0}

    def fake_post(url, json=None, headers=None, timeout=None):
        calls["n"] += 1
        request = httpx.Request("POST", url)
        if calls["n"] == 1:
            return httpx.Response(500, request=request)
        return httpx.Response(
            200,
            request=request,
            json={"choices": [{"message": {"content": '{"summary": "ok", "issues": []}'}}]},
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    client = llm_client.LLMClient(provider="nvidia", api_key="k", max_retries=2, cache_enabled=False)

    parsed = client.complete_json("hello")

    assert parsed == {"summary": "ok", "issues": []}
    assert calls["n"] == 2


def test_client_fails_loudly_after_exhausting_retries(monkeypatch):
    import httpx

    from ai_advisor import llm_client

    calls = {"n": 0}

    def fake_post(url, json=None, headers=None, timeout=None):
        calls["n"] += 1
        return httpx.Response(503, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", fake_post)
    client = llm_client.LLMClient(provider="nvidia", api_key="k", max_retries=2, cache_enabled=False)

    with pytest.raises(AdvisorLLMError):
        client.complete_json("hello")
    assert calls["n"] == 3  # 1 initial + 2 retries


def test_client_sends_max_tokens_and_split_timeout(monkeypatch):
    import httpx

    from ai_advisor import llm_client

    captured = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        captured["body"] = json
        captured["timeout"] = timeout
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": '{"summary": "ok", "issues": []}'}}]},
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    client = llm_client.LLMClient(provider="nvidia", api_key="k", max_tokens=777, cache_enabled=False)

    client.complete_json("hello")

    assert captured["body"]["max_tokens"] == 777
    # read timeout is the configured one; connect/write/pool are much shorter
    assert captured["timeout"].read == client.timeout
    assert captured["timeout"].connect < client.timeout


def test_diagnosis_covers_every_quarantined_pattern():
    breakdown = {
        "Negative Amount": 4,
        "Missing Location": 2,
        "Invalid Account Reference": 1,
    }
    issues = advisor.rule_based_diagnosis(breakdown)

    by_issue = {issue["issue"]: issue for issue in issues}
    assert set(by_issue) == set(breakdown)
    assert by_issue["Negative Amount"]["affected_records"] == 4
    assert by_issue["Negative Amount"]["auto_healable"] is True
    assert by_issue["Invalid Account Reference"]["auto_healable"] is False
    assert by_issue["Negative Amount"]["patch_script"].startswith("# Auto-generated repair patch")


def test_diagnosis_ignores_patterns_with_no_records():
    issues = advisor.rule_based_diagnosis({"Negative Amount": 0})
    assert issues == []


def test_analyze_produces_a_report_without_an_api_key(cleaned, splits):
    _, quarantine = splits
    report = advisor.analyze(
        breakdown={"Negative Amount": 1, "Missing Amount": 1},
        trust_score={"Overall": 61.5},
        quarantine=quarantine,
        persist=False,
    )

    assert report["provider"] == "offline-rule-engine"
    assert report["quarantined_records"] == 2
    assert report["auto_healable_records"] == 2
    assert "61.5" in report["summary"]
    assert len(report["issues"]) == 2
    assert report["heal_plan"]
    assert report["sample_records"]  # the batch sample is attached for the UI


def test_analyze_accepts_llm_enrichment():
    class FakeClient(LLMClient):
        @property
        def enabled(self):  # noqa: D102 - test double
            return True

        def complete_json(self, prompt):  # noqa: D102 - test double
            assert "approved_repair_actions" in prompt
            return {
                "summary": "Clock skew at the upstream core-banking feed.",
                "issues": [
                    {
                        "issue": "Future Transaction Timestamp",
                        "root_cause": "The host clock drifts forward.",
                        "recommendation": "Sync the source NTP server.",
                    }
                ],
            }

    report = advisor.analyze(
        breakdown={"Future Transaction Timestamp": 3},
        client=FakeClient(),
        persist=False,
    )

    assert report["provider"] == "offline"
    assert report["summary"].startswith("Clock skew")
    assert report["issues"][0]["root_cause"] == "The host clock drifts forward."
    # The approved repair action must survive enrichment.
    assert report["issues"][0]["repair_action"] == "clamp_timestamp"


def test_analyze_fails_loudly_when_enabled_llm_returns_nothing():
    class SilentClient(LLMClient):
        @property
        def enabled(self):  # noqa: D102 - test double
            return True

        def complete_json(self, prompt):  # noqa: D102 - test double
            return None

    with pytest.raises(AdvisorLLMError):
        advisor.analyze(
            breakdown={"Negative Amount": 1},
            client=SilentClient(),
            persist=False,
        )


def test_analyze_honours_stored_provider_override():
    from storage import repository

    repository.update_settings({"advisor_provider": "gemini"})
    client = advisor._client_from_settings()

    assert client.provider == "gemini"
    assert client.enabled is False  # no key configured under tests


def test_fallback_summary_mentions_healable_records():
    issues = advisor.rule_based_diagnosis({"Negative Amount": 5, "Invalid Account Reference": 2})
    summary = advisor._fallback_summary(issues, {"Overall": 88.0})

    assert "7 records" in summary
    assert "88.0%" in summary
