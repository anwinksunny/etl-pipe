"""Reshape the raw extracts for a realistic data-quality demo.

The original extract is almost entirely clean, so the raw Data Trust Score sits
near 99.8. This utility rebuilds all three raw CSVs from their clean backups:

* customers/accounts are normalised and de-duplicated,
* transactions are drawn from the clean backup and given a balanced ~8% mix of
  defects across every quarantine rule, and
* duplicate IDs are unique pairs (never one repeated sentinel ID), so the
  quarantine table looks like real duplicate-key corruption.

The output keeps the demo's raw score around 90 while producing useful,
varied quarantine and advisor output.
"""

from __future__ import annotations

import argparse
import csv
import os
import shutil
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

FUTURE_TIMESTAMPS = (
    "2030-01-01 00:00:00",
    "2031-06-15 12:30:00",
    "2032-12-31 23:59:59",
)
INVALID_TIMESTAMPS = (
    "not-a-date",
    "2024-99-99 99:99:99",
    "31/02/2024 10:00:00",
)
INVALID_TYPES = ("Crypto", "Refund", "Chargeback", "Reversal")
INVALID_STATUSES = ("Processing", "Dropped", "Unknown", "Weird")

#: Deterministic buckets out of 1,000. Duplicates get a slightly larger share
#: (1.5%) because they are created as pairs; every other rule gets 0.8%.
DEFECT_BUCKETS = (
    ("Duplicate Transaction ID", 0, 15),
    ("Missing Amount", 15, 23),
    ("Negative Amount", 23, 31),
    ("Invalid Account Reference", 31, 39),
    ("Missing Location", 39, 47),
    ("Future Transaction Timestamp", 47, 55),
    ("Invalid Timestamp", 55, 63),
    ("Invalid Transaction Type", 63, 71),
    ("Invalid Status", 71, 79),
)


def _defect_for(index: int) -> str | None:
    bucket = (index * 2_654_435_761) % 1_000
    for reason, start, end in DEFECT_BUCKETS:
        if start <= bucket < end:
            return reason
    return None


def _write_rows(target: Path, fields: list[str], rows) -> int:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        newline="",
        encoding="utf-8",
        dir=target.parent,
        prefix=f".{target.stem}.",
        suffix=".tmp",
        delete=False,
    ) as temporary:
        temp_path = Path(temporary.name)
        writer = csv.DictWriter(temporary, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        count = 0
        for row in rows:
            writer.writerow(row)
            count += 1
    os.replace(temp_path, target)
    return count


def _source_with_backup(target: Path, backup: Path) -> Path:
    """Use the pristine backup whenever one exists, creating it on first run."""
    if backup.exists():
        return backup
    if not target.exists():
        raise SystemExit(f"Missing source extract: {target}")
    shutil.copy2(target, backup)
    print(f"Backup written to {backup}")
    return target


def _normalise_customers(source: Path, target: Path) -> tuple[int, set[str]]:
    seen: set[str] = set()
    valid_ids: set[str] = set()
    rows: list[dict[str, str]] = []

    with source.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{source} has no header row")
        fields = reader.fieldnames
        for row in reader:
            customer_id = (row.get("Customer_ID") or "").strip().upper()
            if not customer_id or customer_id in seen:
                continue
            seen.add(customer_id)
            valid_ids.add(customer_id)
            row["Customer_ID"] = customer_id
            row["Name"] = " ".join((row.get("Name") or "").split())
            row["City"] = (row.get("City") or "").strip().title()
            row["Phone_Number"] = "".join(
                char for char in (row.get("Phone_Number") or "") if char.isdigit()
            )
            rows.append(row)

    _write_rows(target, list(fields), rows)
    return len(rows), valid_ids


def _normalise_accounts(
    source: Path,
    target: Path,
    valid_customer_ids: set[str],
) -> int:
    seen: set[str] = set()
    rows: list[dict[str, str]] = []
    fallback_ids = sorted(valid_customer_ids)

    with source.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{source} has no header row")
        fields = reader.fieldnames
        for index, row in enumerate(reader):
            account_number = (row.get("Account_Number") or "").strip().upper()
            if not account_number or account_number in seen:
                continue
            seen.add(account_number)
            customer_id = (row.get("Customer_ID") or "").strip().upper()
            if fallback_ids and customer_id not in valid_customer_ids:
                customer_id = fallback_ids[index % len(fallback_ids)]
            row["Account_Number"] = account_number
            row["Customer_ID"] = customer_id
            row["Account_Type"] = (row.get("Account_Type") or "").strip().title()
            row["Date_Opened"] = (row.get("Date_Opened") or "").strip()
            rows.append(row)

    _write_rows(target, list(fields), rows)
    return len(rows)


def _later_timestamp(value: str) -> str:
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return value
    return (parsed + timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")


def _corrupt_transactions(
    source: Path,
    target: Path,
    *,
    valid_accounts: set[str],
) -> tuple[int, dict[str, int], int]:
    counts = {
        "Duplicate Transaction ID": 0,
        "Missing Amount": 0,
        "Negative Amount": 0,
        "Invalid Account Reference": 0,
        "Missing Location": 0,
        "Future Transaction Timestamp": 0,
        "Invalid Timestamp": 0,
        "Invalid Transaction Type": 0,
        "Invalid Status": 0,
    }
    fallback_accounts = sorted(valid_accounts)
    previous: dict[str, str] | None = None
    rows = 0

    with source.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{source} has no header row")
        fields = reader.fieldnames

        def generate():
            nonlocal previous, rows
            for index, row in enumerate(reader):
                rows += 1
                row["Transaction_ID"] = (row.get("Transaction_ID") or "").strip().upper()
                row["Account_Number"] = (row.get("Account_Number") or "").strip().upper()
                row["Transaction_Type"] = (row.get("Transaction_Type") or "").strip().title()
                row["Status"] = (row.get("Status") or "").strip().title()
                row["Location_City"] = (row.get("Location_City") or "").strip().title()

                # Repair any pre-existing orphan references so the only invalid
                # accounts are the ones deliberately injected below.
                if fallback_accounts and row["Account_Number"] not in valid_accounts:
                    row["Account_Number"] = fallback_accounts[index % len(fallback_accounts)]

                defect = _defect_for(index)
                if defect == "Duplicate Transaction ID" and previous:
                    # A unique duplicate pair: reuse the previous row's ID and
                    # make this occurrence later so dedup keeps the original.
                    row["Transaction_ID"] = previous["Transaction_ID"]
                    row["Timestamp"] = _later_timestamp(previous["Timestamp"])
                    counts[defect] += 1
                elif defect == "Missing Amount":
                    row["Amount"] = ""
                    counts[defect] += 1
                elif defect == "Negative Amount":
                    try:
                        amount = abs(float(row["Amount"]))
                    except (TypeError, ValueError):
                        amount = 100.0
                    row["Amount"] = f"-{amount:.2f}"
                    counts[defect] += 1
                elif defect == "Invalid Account Reference":
                    row["Account_Number"] = f"A9{index:08d}"
                    counts[defect] += 1
                elif defect == "Missing Location":
                    row["Location_City"] = ""
                    counts[defect] += 1
                elif defect == "Future Transaction Timestamp":
                    row["Timestamp"] = FUTURE_TIMESTAMPS[index % len(FUTURE_TIMESTAMPS)]
                    counts[defect] += 1
                elif defect == "Invalid Timestamp":
                    row["Timestamp"] = INVALID_TIMESTAMPS[index % len(INVALID_TIMESTAMPS)]
                    counts[defect] += 1
                elif defect == "Invalid Transaction Type":
                    row["Transaction_Type"] = INVALID_TYPES[index % len(INVALID_TYPES)]
                    counts[defect] += 1
                elif defect == "Invalid Status":
                    row["Status"] = INVALID_STATUSES[index % len(INVALID_STATUSES)]
                    counts[defect] += 1

                previous = dict(row)
                yield row

        _write_rows(target, list(fields), generate())

    return rows, counts, sum(counts.values())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transactions", type=Path, default=Path("data/raw/transactions.csv"))
    parser.add_argument(
        "--transactions-backup",
        type=Path,
        default=Path("data/raw/transactions.pre_quality_drop.csv"),
    )
    parser.add_argument("--accounts", type=Path, default=Path("data/raw/accounts.csv"))
    parser.add_argument(
        "--accounts-backup",
        type=Path,
        default=Path("data/raw/accounts.pre_reshape.csv"),
    )
    parser.add_argument("--customers", type=Path, default=Path("data/raw/customers.csv"))
    parser.add_argument(
        "--customers-backup",
        type=Path,
        default=Path("data/raw/customers.pre_reshape.csv"),
    )
    args = parser.parse_args()

    customers_source = _source_with_backup(args.customers, args.customers_backup)
    accounts_source = _source_with_backup(args.accounts, args.accounts_backup)
    transactions_source = _source_with_backup(
        args.transactions, args.transactions_backup
    )

    customer_count, valid_customer_ids = _normalise_customers(
        customers_source, args.customers
    )
    account_count = _normalise_accounts(
        accounts_source, args.accounts, valid_customer_ids
    )

    valid_accounts = {
        (row.get("Account_Number") or "").strip().upper()
        for row in csv.DictReader(args.accounts.open(newline="", encoding="utf-8"))
    }
    valid_accounts.discard("")

    rows, counts, corrupted = _corrupt_transactions(
        transactions_source,
        args.transactions,
        valid_accounts=valid_accounts,
    )

    print(f"Customers rewritten : {customer_count:,}")
    print(f"Accounts rewritten  : {account_count:,}")
    print(f"Transactions rewritten: {rows:,}; corrupted {corrupted:,} ({corrupted / max(rows, 1):.2%})")
    for reason, count in counts.items():
        print(f"  {reason:32}: {count:,}")


if __name__ == "__main__":
    main()
