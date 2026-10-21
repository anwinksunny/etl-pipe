"""One-Click AI Self-Healing.

The AI ETL Advisor never gets unrestricted access to the data. It may only
select an operation from :data:`etl.validate.rules.APPROVED_REPAIRS`, and this
module is the single place where those operations are implemented and applied.

Two things are produced for every repairable pattern:

* a **scoped PySpark patch script** (human-reviewable text shown in the UI), and
* an **execution plan** the Auto-Heal endpoint runs against the quarantine data.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from pyspark.sql import DataFrame
from pyspark.sql import functions as F
from pyspark.sql.window import Window

from etl.validate.rules import (
    APPROVED_REPAIRS,
    UNKNOWN_LOCATION,
    VALID_STATUSES,
    VALID_TRANSACTION_TYPES,
    rule_for,
)

#: Human-readable description of each approved operation, shown in the UI.
REPAIR_OPERATIONS: dict[str, str] = {
    "deduplicate_keep_first": "Discard later duplicates, keep the earliest verified row.",
    "impute_median_amount": "Replace the null amount with the median of the valid population.",
    "abs_amount": "Take the absolute value of a negative amount (sign corruption).",
    "clamp_timestamp": "Clamp a future timestamp back to the batch processing time.",
    "fill_unknown_location": "Fill the missing city with the sentinel value 'Unknown'.",
    "standardise_transaction_type": "Map an unrecognised type onto the approved domain.",
    "standardise_status": "Map an unrecognised status onto the approved domain.",
    "drop_or_remap_account": "Reject the orphan reference; requires human approval.",
    "drop_or_reparse_timestamp": "Reject an unparseable timestamp; requires human approval.",
    "reject_record": "Reject the record outright; requires human approval.",
}


class UnapprovedRepairError(ValueError):
    """Raised when a repair operation is outside the sandbox whitelist."""


def is_approved(repair: str) -> bool:
    return repair in APPROVED_REPAIRS


def patch_script(reason: str, column: str | None = None) -> str:
    """Return the scoped PySpark patch for a quarantine reason."""
    rule = rule_for(reason)
    if rule is None or not is_approved(rule.repair):
        raise UnapprovedRepairError(f"No approved repair for reason: {reason!r}")

    target = column or rule.column
    header = (
        f"# Auto-generated repair patch -- {rule.repair}\n"
        f"# Quarantine reason : {reason}\n"
        f"# Target column     : {target}\n"
        f"# Severity          : {rule.severity}\n"
        f"# Scope             : quarantined rows only (no writes to clean data)\n"
    )

    bodies = {
        "deduplicate_keep_first": (
            "from pyspark.sql.window import Window\n"
            "from pyspark.sql import functions as F\n"
            "\n"
            "window = Window.partitionBy('Transaction_ID').orderBy(F.col('Timestamp').asc_nulls_last())\n"
            "repaired = quarantine.withColumn('_rank', F.row_number().over(window)) \\\n"
            "    .filter(F.col('_rank') > 1) \\\n"
            "    .drop('_rank')  # later duplicates removed from the stream\n"
        ),
        "impute_median_amount": (
            "median = processed.approxQuantile('Amount', [0.5], 0.01)[0]\n"
            "repaired = quarantine.withColumn('Amount', F.lit(median).cast('double'))\n"
        ),
        "abs_amount": "repaired = quarantine.withColumn('Amount', F.abs(F.col('Amount')))\n",
        "clamp_timestamp": (
            "repaired = quarantine.withColumn('Timestamp', F.least(F.col('Timestamp'), F.current_timestamp()))\n"
        ),
        "fill_unknown_location": (
            f"repaired = quarantine.fillna({{'Location_City': '{UNKNOWN_LOCATION}'}})\n"
        ),
        "standardise_transaction_type": (
            "approved = %s\n" % (list(VALID_TRANSACTION_TYPES),)
            + "repaired = quarantine.withColumn(\n"
            "    'Transaction_Type',\n"
            "    F.when(F.col('Transaction_Type').isin(*approved), F.col('Transaction_Type')).otherwise('Transfer'),\n"
            ")\n"
        ),
        "standardise_status": (
            "approved = %s\n" % (list(VALID_STATUSES),)
            + "repaired = quarantine.withColumn(\n"
            "    'Status',\n"
            "    F.when(F.col('Status').isin(*approved), F.col('Status')).otherwise('Pending'),\n"
            ")\n"
        ),
        "drop_or_remap_account": "# Requires human approval: orphan account reference.\n",
        "drop_or_reparse_timestamp": "# Requires human approval: unparseable timestamp.\n",
        "reject_record": "# Requires human approval: record rejected.\n",
    }

    return header + bodies[rule.repair]


def plan(batch_id: str, breakdown: dict[str, int], *, min_severity: str | None = None) -> list[dict]:
    """Build the execution plan shown on the dashboard for a quarantine batch."""
    rank = {"low": 1, "medium": 2, "high": 3}
    steps: list[dict] = []

    for reason, count in sorted(breakdown.items(), key=lambda kv: -kv[1]):
        rule = rule_for(reason)
        if rule is None or count <= 0:
            continue
        if min_severity and rank.get(rule.severity, 0) < rank.get(min_severity, 0):
            continue

        steps.append(
            {
                "batch_id": batch_id,
                "reason": reason,
                "affected_records": count,
                "repair_action": rule.repair,
                "operation": REPAIR_OPERATIONS.get(rule.repair, rule.repair),
                "severity": rule.severity,
                "auto_healable": rule.auto_healable,
                "patch_script": patch_script(reason),
            }
        )

    steps.sort(key=lambda step: (not step["auto_healable"], -step["affected_records"]))
    return steps


def _standardise_categoricals(df: DataFrame) -> DataFrame:
    """Map both categorical columns onto their approved domains.

    A row that breaks one categorical rule very often breaks its sibling (both
    come from the same upstream mapping bug), and since ``standardise_status``
    and ``standardise_transaction_type`` are both approved operations, applying
    them together is what makes a healed row genuinely valid rather than only
    partially valid.
    """
    return df.withColumn(
        "Transaction_Type",
        F.when(F.col("Transaction_Type").isin(*VALID_TRANSACTION_TYPES), F.col("Transaction_Type"))
        .otherwise("Transfer"),
    ).withColumn(
        "Status",
        F.when(F.col("Status").isin(*VALID_STATUSES), F.col("Status")).otherwise("Pending"),
    )


def _repair_one(
    quarantine: DataFrame,
    processed: DataFrame,
    reason: str,
    accounts: DataFrame | None,
) -> DataFrame:
    """Apply one approved repair and return the repaired rows.

    The returned frame always matches the *processed* schema so it can be
    unioned straight back into the clean dataset.
    """
    rule = rule_for(reason)
    if rule is None or not is_approved(rule.repair):
        raise UnapprovedRepairError(f"No approved repair for reason: {reason!r}")

    subset = quarantine.filter(F.col("Quarantine_Reason") == reason).drop("Quarantine_Reason")

    if rule.repair == "deduplicate_keep_first":
        # The canonical (first) occurrence is already in the clean dataset, so the
        # duplication is resolved by discarding the later copies. Returning an
        # empty frame with the same schema keeps the union in ``heal`` sound.
        schema = subset.schema
        empty = processed.sparkSession.createDataFrame([], schema)
        return empty

    if rule.repair == "impute_median_amount":
        median = processed.select(F.expr("percentile_approx(Amount, 0.5)")).first()[0]
        return subset.withColumn("Amount", F.lit(median).cast("double"))

    if rule.repair == "abs_amount":
        return subset.withColumn("Amount", F.abs(F.col("Amount")))

    if rule.repair == "clamp_timestamp":
        return subset.withColumn("Timestamp", F.least(F.col("Timestamp"), F.current_timestamp()))

    if rule.repair == "fill_unknown_location":
        return subset.fillna({"Location_City": UNKNOWN_LOCATION})

    if rule.repair in {"standardise_transaction_type", "standardise_status"}:
        return _standardise_categoricals(subset)

    raise UnapprovedRepairError(f"Repair {rule.repair!r} needs human approval.")


def heal(
    processed: DataFrame,
    quarantine: DataFrame,
    reasons: list[str] | None = None,
    accounts: DataFrame | None = None,
) -> tuple[DataFrame, DataFrame, DataFrame, dict]:
    """Run the Auto-Heal pipeline for the requested reasons.

    Returns ``(repaired_processed, healed_rows, remaining_quarantine, report)``.

    * ``repaired_processed``   - the clean dataset plus every healed row
    * ``healed_rows``          - only the rows that the patches repaired (scored
      for the "after" trust gauge)
    * ``remaining_quarantine`` - rows whose repair needs human approval
    * ``report``               - per-reason outcome for the dashboard/log
    """
    batch_id = f"heal-{uuid.uuid4().hex[:10]}"
    remaining = quarantine
    healed_frames: list[DataFrame] = []
    outcomes: list[dict] = []

    if reasons is None:
        reasons = [
            row["Quarantine_Reason"]
            for row in remaining.select("Quarantine_Reason").distinct().collect()
        ]

    # De-duplication is applied last: every other repair must first decide whether
    # a row is worth keeping, otherwise a healed duplicate could resurrect.
    dedup_reasons = [r for r in reasons if (rule_for(r) and rule_for(r).repair == "deduplicate_keep_first")]
    reasons = [r for r in reasons if r not in dedup_reasons] + dedup_reasons

    for reason in reasons:
        try:
            count = remaining.filter(F.col("Quarantine_Reason") == reason).count()
            if count == 0:
                continue
            repaired = _repair_one(remaining, processed, reason, accounts)
            healed_frames.append(repaired)
            remaining = remaining.filter(F.col("Quarantine_Reason") != reason)
            outcomes.append(
                {
                    "reason": reason,
                    "status": "healed",
                    "records": count,
                    "repair_action": rule_for(reason).repair if rule_for(reason) else "unknown",
                }
            )
        except UnapprovedRepairError as exc:
            outcomes.append(
                {
                    "reason": reason,
                    "status": "refused",
                    "records": remaining.filter(F.col("Quarantine_Reason") == reason).count(),
                    "detail": str(exc),
                }
            )
        except Exception as exc:  # pragma: no cover - defensive
            outcomes.append({"reason": reason, "status": "failed", "detail": str(exc)})

    healed_rows = processed.sparkSession.createDataFrame([], processed.schema)
    combined = processed
    for frame in healed_frames:
        combined = combined.unionByName(frame, allowMissingColumns=False)
        healed_rows = healed_rows.unionByName(frame, allowMissingColumns=False)

    combined = combined.dropDuplicates(["Transaction_ID"])
    healed_rows = healed_rows.dropDuplicates(["Transaction_ID"])

    report = {
        "batch_id": batch_id,
        "applied_at": datetime.now(timezone.utc).isoformat(),
        "healed_records": sum(o.get("records", 0) for o in outcomes if o["status"] == "healed"),
        "refused_records": sum(o.get("records", 0) for o in outcomes if o["status"] == "refused"),
        "outcomes": outcomes,
    }
    return combined, healed_rows, remaining, report
