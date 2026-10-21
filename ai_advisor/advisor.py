"""AI ETL Advisor.

Receives quarantined bad-record batches and returns, for every error pattern:

* a human-readable **root-cause explanation**,
* a **cleaning recommendation** an operator can act on,
* the **repair action** (from the approved sandbox whitelist), and
* a scoped **PySpark patch script** for the One-Click Auto-Heal control.

A generative-AI provider (OpenAI-compatible or Gemini) is used when an API key
is configured; otherwise a deterministic rule engine produces the same shape of
report, so the pipeline and the dashboard work fully offline.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Callable

from pyspark.sql import DataFrame

from etl.validate.rules import effective_rules, rule_for

from .healing import plan, patch_script
from .llm_client import LLMClient, AdvisorLLMError, LIVE_PROVIDERS, get_client

logger = logging.getLogger(__name__)

#: Deterministic fallbacks, keyed by quarantine reason.
ROOT_CAUSES: dict[str, str] = {
    "Duplicate Transaction ID": "The extract contains the same Transaction_ID more than once, usually from a re-run of the upstream ingestion job.",
    "Missing Transaction ID": "The upstream feed emitted a row without a primary key, so the record cannot be referenced downstream.",
    "Missing Amount": "The amount field arrived empty, typically because the core-banking export omitted the value for failed captures.",
    "Negative Amount": "A sign corruption in the source system flipped the debit/credit direction while the value magnitude is valid.",
    "Invalid Account Reference": "The transaction points at an Account_Number that is absent from the accounts master (orphan or stale reference).",
    "Future Transaction Timestamp": "The timestamp is ahead of processing time, which indicates a clock skew or a swapped date format at the source.",
    "Invalid Timestamp": "The timestamp value does not match any supported date format and could not be parsed.",
    "Missing Location": "The geography column was not populated by the channel that captured the transaction.",
    "Invalid Transaction Type": "Transaction_Type falls outside the approved domain {Deposit, Withdrawal, Payment, Transfer}.",
    "Invalid Status": "Status falls outside the approved lifecycle domain.",
}

RECOMMENDATIONS: dict[str, str] = {
    "Duplicate Transaction ID": "Keep the earliest verified record per Transaction_ID and discard later copies during the cleaning stage.",
    "Missing Transaction ID": "Reject the row and raise a source-system ticket; a surrogate key would break reconciliation.",
    "Missing Amount": "Impute with the median of the valid population only when the source cannot be re-queried; otherwise keep quarantined.",
    "Negative Amount": "Apply absolute value when the magnitude reconciles with the account ledger; flag the source mapping for review.",
    "Invalid Account Reference": "Do not auto-create accounts. Route to the accounts owner so the reference can be corrected at the source.",
    "Future Transaction Timestamp": "Clamp to the batch processing time so reporting windows stay monotonic, and fix the source clock.",
    "Invalid Timestamp": "Reparse against the alternate format list; if it still fails, quarantine pending a source correction.",
    "Missing Location": "Fill with the 'Unknown' sentinel so geographic velocity features remain computable.",
    "Invalid Transaction Type": "Map unrecognised values onto the approved domain and alert the schema owner.",
    "Invalid Status": "Map unrecognised values onto 'Pending' and alert the schema owner.",
}


def _severity_for(reason: str) -> str:
    rule = rule_for(reason)
    return rule.severity if rule else "medium"


def _auto_healable(reason: str) -> bool:
    rule = rule_for(reason)
    return bool(rule and rule.auto_healable)


def _repair_for(reason: str) -> str:
    rule = rule_for(reason)
    return rule.repair if rule else "manual_review"


ProgressCallback = Callable[[float, str], None]


def _report(progress: ProgressCallback | None, percent: float, detail: str) -> None:
    if progress is not None:
        progress(percent, detail)


def breakdown_from_reasons(rows: list[dict]) -> dict[str, int]:
    return {row["reason"]: int(row["count"]) for row in rows}


def collect_sample(quarantine: DataFrame | None, limit: int = 20) -> list[dict]:
    """Collect a small, JSON-serialisable sample of quarantined records.

    Sampling (rather than shipping the whole batch) is what keeps the LLM call
    inside the cost envelope described in the proposal.
    """
    if quarantine is None:
        return []

    try:
        columns = [
            "Transaction_ID",
            "Account_Number",
            "Amount",
            "Timestamp",
            "Transaction_Type",
            "Status",
            "Location_City",
            "Quarantine_Reason",
        ]
        present = [column for column in columns if column in quarantine.columns]
        rows = quarantine.select(*present).limit(limit).collect()
        sample: list[dict] = []
        for row in rows:
            record = {column: row[column] for column in present}
            for key, value in list(record.items()):
                if value is not None and not isinstance(value, (str, int, float, bool)):
                    record[key] = str(value)
            sample.append(record)
        return sample
    except Exception as exc:  # pragma: no cover - sampling must never break a run
        logger.warning("Unable to sample quarantine records: %s", exc)
        return []


def rule_based_diagnosis(breakdown: dict[str, int]) -> list[dict]:
    """Deterministic per-issue diagnosis covering every rule in the catalogue."""
    issues: list[dict] = []
    for rule in effective_rules():
        if not rule.enabled:
            continue
        affected = int(breakdown.get(rule.reason, 0))
        if affected <= 0:
            continue
        issues.append(
            {
                "issue": rule.reason,
                "affected_records": affected,
                "root_cause": ROOT_CAUSES.get(rule.reason, rule.description),
                "recommendation": RECOMMENDATIONS.get(rule.reason, "Review the record manually."),
                "repair_action": rule.repair,
                "severity": rule.severity,
                "category": rule.category,
                "auto_healable": rule.auto_healable,
                "patch_script": patch_script(rule.reason),
            }
        )
    issues.sort(key=lambda issue: (not issue["auto_healable"], -issue["affected_records"]))
    return issues


def _llm_prompt(issues: list[dict], sample: list[dict]) -> str:
    payload = {
        "quarantine_breakdown": {i["issue"]: i["affected_records"] for i in issues},
        "sample_records": sample,
        "approved_repair_actions": sorted({i["repair_action"] for i in issues}),
    }
    return (
        "A PySpark banking ETL job quarantined the records below.\n"
        f"{json.dumps(payload, indent=2)}\n\n"
        "Return JSON with this exact shape:\n"
        '{"summary": "one paragraph", "issues": [{"issue": "...", '
        '"root_cause": "...", "recommendation": "...", "repair_action": "..."}]}\n'
        "Only use repair_action values from approved_repair_actions."
    )


def _apply_llm(issues: list[dict], sample: list[dict], client: LLMClient) -> dict | None:
    """Merge LLM narrative into the deterministic diagnosis.

    ``client`` is enabled here, so a ``None`` response means the provider
    refused to answer: that surfaces as :data:`AdvisorLLMError` instead of a
    silent rule-engine fallback.
    """
    response = client.complete_json(_llm_prompt(issues, sample))
    if not response:
        raise AdvisorLLMError(
            f"AI ETL Advisor provider {client.provider!r} returned no diagnosis for the quarantine batch."
        )

    enrichment = {item.get("issue"): item for item in response.get("issues", []) if item.get("issue")}
    for issue in issues:
        extra = enrichment.get(issue["issue"])
        if not extra:
            continue
        if extra.get("root_cause"):
            issue["root_cause"] = extra["root_cause"]
        if extra.get("recommendation"):
            issue["recommendation"] = extra["recommendation"]
        # The model may re-select a repair, but only from the approved whitelist.
        candidate = extra.get("repair_action")
        if candidate and candidate in {i["repair_action"] for i in issues}:
            issue["repair_action"] = candidate

    return {
        "summary": response.get("summary", ""),
        "model": client.model,
        "provider": client.provider,
    }


def _fallback_summary(issues: list[dict], trust_score: dict | None) -> str:
    if not issues:
        return "No quarantined records were found in this batch. Every business rule passed."

    total = sum(issue["affected_records"] for issue in issues)
    healable = sum(issue["affected_records"] for issue in issues if issue["auto_healable"])
    scored = ""
    if trust_score and trust_score.get("Overall") is not None:
        scored = f" The current Data Trust Score is {trust_score['Overall']}%."

    return (
        f"{total} records were quarantined across {len(issues)} distinct error patterns. "
        f"{healable} of them match an approved Auto-Heal operation and can be repaired "
        f"without human intervention.{scored}"
    )


def _client_from_settings() -> LLMClient:
    """Build the advisor client honouring the Settings-page provider override.

    The dashboard stores ``advisor_provider`` for the operator; when it names a
    live provider it wins over the ``LLM_PROVIDER`` environment default. Any
    read failure just falls through to the environment configuration.
    """
    try:
        from storage import repository

        stored = (repository.get_settings().get("advisor_provider") or "").strip().lower()
    except Exception:  # pragma: no cover - settings are best-effort here
        stored = ""
    if stored in LIVE_PROVIDERS:
        return get_client(provider=stored)
    return get_client()


def analyze(
    *,
    breakdown: dict[str, int],
    trust_score: dict | None = None,
    sample: list[dict] | None = None,
    quarantine: DataFrame | None = None,
    client: LLMClient | None = None,
    persist: bool = True,
    progress: ProgressCallback | None = None,
) -> dict:
    """Produce the full advisor report for one quarantine batch."""
    client = client or _client_from_settings()
    _report(progress, 8, "Sampling held-back rows for the AI Advisor")
    sample = sample if sample is not None else collect_sample(quarantine)

    _report(progress, 30, "Diagnosing every error pattern")
    issues = rule_based_diagnosis(breakdown)
    narrative = None
    if client.enabled and issues:
        _report(progress, 55, f"Asking the {client.provider} ETL Advisor")
        narrative = _apply_llm(issues, sample, client)

    _report(progress, 82, "Building the approved repair plan")
    batch_id = f"batch-{uuid.uuid4().hex[:10]}"
    heal_plan = plan(batch_id, breakdown)

    report = {
        "report_id": f"ai-report-{uuid.uuid4().hex[:10]}",
        "batch_id": batch_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "provider": narrative["provider"] if narrative else "offline-rule-engine",
        "model": narrative["model"] if narrative else "deterministic-v1",
        "summary": (narrative or {}).get("summary") or _fallback_summary(issues, trust_score),
        "trust_score": trust_score or {},
        "issues": issues,
        "heal_plan": heal_plan,
        "quarantined_records": sum(breakdown.values()),
        "auto_healable_records": sum(
            issue["affected_records"] for issue in issues if issue["auto_healable"]
        ),
        "sample_records": sample,
    }

    if persist:
        _report(progress, 94, "Saving the AI Advisor report")
        try:
            from storage.repository import save_ai_report

            save_ai_report(report)
        except Exception as exc:  # pragma: no cover - persistence must not break a run
            logger.warning("Unable to persist AI report: %s", exc)

    _report(progress, 100, "AI Advisor report ready")
    return report


def advise_on_quarantine(quarantine: DataFrame, stats=None, persist: bool = True) -> dict:
    """Entry point used by the pipeline: diagnose a quarantine DataFrame."""
    breakdown = None
    if stats is not None and getattr(stats, "quarantine_breakdown", None):
        breakdown = stats.quarantine_breakdown
    if not breakdown:
        rows = quarantine.groupBy("Quarantine_Reason").count().collect()
        breakdown = {row["Quarantine_Reason"]: row["count"] for row in rows}

    trust = getattr(stats, "trust_score", {}) if stats is not None else {}

    report = analyze(
        breakdown=breakdown,
        trust_score=trust,
        quarantine=quarantine,
        persist=persist,
    )

    print("\n===== AI ETL ADVISOR =====")
    print(f"provider        : {report['provider']}")
    print(f"summary         : {report['summary']}")
    for issue in report["issues"]:
        print(f"\n-- {issue['issue']} ({issue['affected_records']} records, {issue['severity']})")
        print(f"   root cause     : {issue['root_cause']}")
        print(f"   recommendation : {issue['recommendation']}")
        print(f"   repair action  : {issue['repair_action']}")
    return report


def main() -> None:
    from etl import config
    from etl.spark_session import get_spark, stop_spark

    spark = get_spark("BankingETL-AIAdvisor")
    quarantine = spark.read.parquet(str(config.QUARANTINE_PARQUET))
    advise_on_quarantine(quarantine)
    stop_spark()


if __name__ == "__main__":
    main()
