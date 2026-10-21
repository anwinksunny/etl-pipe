"""Business rules shared by the validate, quarantine and self-healing stages.

Every rule is declared once, so that:

* ``etl.validate`` reports on exactly the checks the pipeline enforces,
* the AI ETL Advisor can explain each failure, and
* the Auto-Heal engine only ever applies an operation from this catalogue
  (part of the sandboxing described in the proposal's risk mitigation).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any


@dataclass(frozen=True)
class Rule:
    """A single data-quality rule."""

    reason: str
    column: str
    description: str
    #: whitelisted repair operation the Auto-Heal engine may apply
    repair: str
    severity: str = "medium"
    #: whether the auto-heal engine is allowed to fix this automatically
    auto_healable: bool = True
    category: str = "validity"
    tags: tuple[str, ...] = field(default_factory=tuple)
    #: disabled rules stay visible in the catalogue but are not enforced
    enabled: bool = True


#: Ordered catalogue. ``reason`` is the value stored in ``Quarantine_Reason``.
RULES: tuple[Rule, ...] = (
    Rule(
        reason="Duplicate Transaction ID",
        column="Transaction_ID",
        description="The same Transaction_ID appears more than once in the source extract.",
        repair="deduplicate_keep_first",
        severity="medium",
        category="uniqueness",
        tags=("duplicate", "primary-key"),
    ),
    Rule(
        reason="Missing Transaction ID",
        column="Transaction_ID",
        description="Transaction_ID is null or blank, so the row cannot be referenced.",
        repair="reject_record",
        severity="high",
        auto_healable=False,
        category="completeness",
        tags=("null", "primary-key"),
    ),
    Rule(
        reason="Missing Amount",
        column="Amount",
        description="The transaction amount is null and cannot be inferred safely.",
        repair="impute_median_amount",
        severity="high",
        category="completeness",
        tags=("null", "amount"),
    ),
    Rule(
        reason="Negative Amount",
        column="Amount",
        description="Amount is negative, which is invalid for a single-sided transaction row.",
        repair="abs_amount",
        severity="medium",
        category="validity",
        tags=("amount", "sign"),
    ),
    Rule(
        reason="Invalid Account Reference",
        column="Account_Number",
        description="The transaction references an account that is absent from the accounts master.",
        repair="drop_or_remap_account",
        severity="high",
        auto_healable=False,
        category="consistency",
        tags=("referential-integrity",),
    ),
    Rule(
        reason="Future Transaction Timestamp",
        column="Timestamp",
        description="Timestamp is later than the processing time, which is impossible for a posted transaction.",
        repair="clamp_timestamp",
        severity="medium",
        category="validity",
        tags=("timestamp", "date-format"),
    ),
    Rule(
        reason="Invalid Timestamp",
        column="Timestamp",
        description="Timestamp could not be parsed with any supported date format.",
        repair="drop_or_reparse_timestamp",
        severity="high",
        auto_healable=False,
        category="validity",
        tags=("timestamp", "date-format"),
    ),
    Rule(
        reason="Missing Location",
        column="Location_City",
        description="Location_City is null; geography is required for fraud velocity features.",
        repair="fill_unknown_location",
        severity="low",
        category="completeness",
        tags=("null", "location"),
    ),
    Rule(
        reason="Invalid Transaction Type",
        column="Transaction_Type",
        description="Transaction_Type is missing or not one of the approved transaction types.",
        repair="standardise_transaction_type",
        severity="medium",
        category="consistency",
        tags=("categorical", "schema"),
    ),
    Rule(
        reason="Invalid Status",
        column="Status",
        description="Status is missing or not one of the approved lifecycle statuses.",
        repair="standardise_status",
        severity="low",
        category="consistency",
        tags=("categorical", "schema"),
    ),
)

RULES_BY_REASON: dict[str, Rule] = {rule.reason: rule for rule in RULES}

#: Fields an operator may override from the dashboard. The reason, column,
#: repair operation and category remain fixed so healing stays sandboxed.
EDITABLE_FIELDS: tuple[str, ...] = (
    "description",
    "severity",
    "auto_healable",
    "enabled",
)
VALID_SEVERITIES: tuple[str, ...] = ("low", "medium", "high")

#: Runtime overrides, loaded from the store when a pipeline or heal job starts.
_OVERRIDES: dict[str, dict[str, Any]] = {}


def _clean_override(values: dict[str, Any] | None) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    if not values:
        return clean
    if values.get("description") is not None:
        clean["description"] = str(values["description"])
    if values.get("severity") in VALID_SEVERITIES:
        clean["severity"] = str(values["severity"])
    if values.get("auto_healable") is not None:
        clean["auto_healable"] = bool(values["auto_healable"])
    if values.get("enabled") is not None:
        clean["enabled"] = bool(values["enabled"])
    return clean


def set_rule_overrides(overrides: dict[str, dict[str, Any]] | None) -> None:
    """Replace the in-memory override map with persisted operator settings."""
    cleaned: dict[str, dict[str, Any]] = {}
    for reason, values in (overrides or {}).items():
        if reason in RULES_BY_REASON:
            rule_values = _clean_override(values)
            if rule_values:
                cleaned[reason] = rule_values
    _OVERRIDES.clear()
    _OVERRIDES.update(cleaned)


def clear_rule_overrides() -> None:
    _OVERRIDES.clear()


def has_override(reason: str) -> bool:
    return reason in _OVERRIDES


def rule_to_dict(rule: Rule) -> dict[str, Any]:
    return {
        "reason": rule.reason,
        "column": rule.column,
        "description": rule.description,
        "repair": rule.repair,
        "severity": rule.severity,
        "auto_healable": rule.auto_healable,
        "category": rule.category,
        "tags": list(rule.tags),
        "enabled": rule.enabled,
        "customized": has_override(rule.reason),
    }

#: Every repair operation the Auto-Heal engine is permitted to execute.
APPROVED_REPAIRS: frozenset[str] = frozenset(rule.repair for rule in RULES)

VALID_TRANSACTION_TYPES = ("Deposit", "Withdrawal", "Payment", "Transfer")
VALID_STATUSES = ("Success", "Failed", "Pending", "Reversed", "Blocked")
VALID_ACCOUNT_TYPES = ("Salary", "Savings", "Current")
UNKNOWN_LOCATION = "Unknown"


def rule_for(reason: str) -> Rule | None:
    """Look up a rule by its quarantine reason, applying operator overrides."""
    rule = RULES_BY_REASON.get(reason)
    if rule is None:
        return None
    override = _OVERRIDES.get(reason)
    return replace(rule, **override) if override else rule


def effective_rules() -> tuple[Rule, ...]:
    """The catalogue with every persisted override applied."""
    return tuple(rule_for(rule.reason) or rule for rule in RULES)
