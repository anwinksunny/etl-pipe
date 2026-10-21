# Design Document — End-to-End ETL Data Engineering Pipeline

Team 8 · Department of CSE · Jyothi Engineering College, Cheruthuruthy
Academic Year 2026-27 · Semester 7

---

## 1. System architecture

### 1.1 Block diagram

```
                    ┌──────────────────────────── Laptop 1 (Spark Master) ───────────────────────────┐
                    │  etl.extract  →  etl.clean  →  validate  →  quarantine  →  join  →  load        │
   data/raw/        │                                                                                │
   customers.csv    │  SparkSession (SPARK_MASTER=spark://100.x.y.z:7077)                            │
   accounts.csv     │        │                                                                       │
   transactions.csv │        └── distributed tasks ──┐                                              │
                    └────────────────────────────────┼───────────────────────────────────────────────┘
                                                     │
        ┌────────────────────────┬───────────────────┴───────────────┬────────────────────────┐
        │ Laptop 2 (Worker)      │ Laptop 3 (Worker)                 │ Laptop 4 (Worker + DB) │
        │ extract / clean /      │ validate / join                   │ PostgreSQL + MongoDB   │
        │ aggregate partitions   │                                   │ + FastAPI + React      │
        └────────────────────────┴───────────────────────────────────┴────────────────────────┘
                       ▲ Tailscale VPN mesh (WireGuard) · OpenSSH key-based trust ▲
```

The same code runs in three configurations without modification:

| Configuration | `SPARK_MASTER` | Use |
|---|---|---|
| Single laptop | `local[*]` (default) | development, CI, fallback demo |
| 4-node cluster | `spark://<master-tailscale-ip>:7077` | the real deliverable |
| Cloud-equivalent (stretch) | EMR endpoint | scaling case study |

`scripts/spark-cluster.sh` starts the standalone master and any number of workers
(3, 4 or more laptops), reports the live worker/core/memory table, and supports
adding a worker on another host with `start worker <n>`. On worker laptops set
`SPARK_MASTER_HOST` to the master's Tailscale IP and `SPARK_WORKER_HOST` to that
laptop's own Tailscale IP. The driver ships the Python packages to executors
(`SPARK_SHIP_CODE=1`), so every laptop only needs Java 17 plus the Python
dependencies. The raw CSVs and parquet outputs must live on a shared mount
(NFS/SSHFS) available at the same absolute path on every laptop, because Spark
tasks read and write on the worker machines.

### 1.2 Component responsibilities

| Component | Module | Responsibility |
|---|---|---|
| Extract | `etl/pipeline.py::extract` | read the three extracts with explicit schemas |
| Clean | `etl/pipeline.py::clean` | normalise, coerce types, multi-format date parsing |
| Validate | `etl/validate/rules.py`, `::annotate` | apply the business-rule catalogue |
| Quarantine | `etl/pipeline.py::split` | separate failing rows, never abort the job |
| Diagnose | `ai_advisor/advisor.py` | root cause, recommendation, patch per pattern |
| Score data | `ai_advisor/trust_score.py` | five-dimension Data Trust Score |
| Self-heal | `ai_advisor/healing.py` | whitelisted repair execution + audit |
| Transform | `etl/pipeline.py::unify` | star join into the analytics frame |
| ML scoring | `ml/` | feature engineering, training, inference, alerts |
| Persist | `storage/` | PostgreSQL + MongoDB (with offline fallbacks) |
| Serve | `api/` | REST + WebSocket |
| Present | `frontend/` | React dashboard |

---

## 2. Data model

### 2.1 Source schema

| Dataset | Columns | Rows |
|---|---|---|
| `customers.csv` | `Customer_ID, Name, City, Phone_Number` | 50,000 |
| `accounts.csv` | `Account_Number, Customer_ID, Account_Type, Date_Opened` | 75,000 |
| `transactions.csv` | `Transaction_ID, Account_Number, Amount, Timestamp, Transaction_Type, Status, Beneficiary_Account, Merchant_Category, Device_ID, Location_City` | 1,000,000 |

Domains: `Transaction_Type ∈ {Deposit, Withdrawal, Payment, Transfer}`,
`Status ∈ {Success, Failed, Pending, Reversed, Blocked}`,
`Account_Type ∈ {Salary, Savings, Current}`,
`Location_City ∈ {Alappuzha, Kannur, Kochi, Kollam, Kottayam, Kozhikode, Malappuram, Palakkad, Thiruvananthapuram, Thrissur}`.

### 2.2 Deliberately seeded corruption

| Defect | Added rows | Detected by |
|---|---|---|
| Missing amount | 8,000 | `Missing Amount` |
| Missing location | 8,000 | `Missing Location` |
| Negative amount | 8,000 | `Negative Amount` |
| Orphan account reference | 8,000 | `Invalid Account Reference` |
| Duplicate `Transaction_ID` | ~15,000 | `Duplicate Transaction ID` |
| Future timestamp | 8,000 | `Future Transaction Timestamp` |
| Unparseable timestamp | 8,000 | `Invalid Timestamp` |
| Invalid transaction type | 8,000 | `Invalid Transaction Type` |
| Invalid status | 8,000 | `Invalid Status` |
| Quality-drop batch (~8% of extract) | ~79,000 | one rule per corrupted row, spread evenly |

`scripts/seed_quality_drop.py` rebuilds customers/accounts from clean backups (normalising
IDs and de-duplicating them) and rewrites transactions with a deterministic ~8% defect mix.
Duplicate keys are unique pairs rather than one repeated sentinel ID, so the quarantine
breakdown stays balanced and useful for the advisor. The resulting raw Trust Score is ~97.6,
with ~83.6k rows quarantined and a cleaned score of ~91.6.

### 2.3 Canonical output schema

`transactions` (relational, ACID ledger) — every transaction column above plus
`Customer_ID, Customer_Name, Account_Type, fraud_probability, fraud_flag, risk_band, ingested_at`,
keyed on `Transaction_ID`.

`quarantine_records` — `run_id, Transaction_ID, Account_Number, Amount, Quarantine_Reason,
severity, repaired, repaired_at, payload (JSON)`. The JSON payload preserves the rejected row
in full so nothing is lost.

`trust_scores` — one row per measurement: `stage ∈ {raw, processed, quarantine, healed}` and the
five dimensions plus `overall`.

`fraud_alerts`, `heal_events`, `pipeline_runs`, `settings` complete the relational side.

Document collections — `ai_reports` (full advisor output per batch), `pipeline_logs`
(structured execution log), `heal_audit` (every self-healing execution).

---

## 3. Business rules

| # | Rule | Column | Category | Auto-healable |
|---|---|---|---|---|
| 1 | Duplicate Transaction ID | `Transaction_ID` | uniqueness | ✅ keep first |
| 2 | Missing Transaction ID | `Transaction_ID` | completeness | ❌ |
| 3 | Missing Amount | `Amount` | completeness | ✅ median imputation |
| 4 | Negative Amount | `Amount` | validity | ✅ absolute value |
| 5 | Invalid Account Reference | `Account_Number` | consistency | ❌ |
| 6 | Future Transaction Timestamp | `Timestamp` | validity | ✅ clamp |
| 7 | Invalid Timestamp | `Timestamp` | validity | ❌ |
| 8 | Missing Location | `Location_City` | completeness | ✅ sentinel |
| 9 | Invalid Transaction Type | `Transaction_Type` | consistency | ✅ domain mapping |
| 10 | Invalid Status | `Status` | consistency | ✅ domain mapping |

**One reason per row.** A row can break several rules; the highest-priority rule wins so the
quarantine payload stays a single, explainable reason. Duplicate detection keeps the earliest
occurrence (ordered by timestamp, then ingestion order) so `deduplicate_keep_first` always has
a canonical survivor.

---

## 4. Algorithms

### 4.1 Data Trust Score

Five dimensions, each expressed as a percentage of rows passing, with `Overall` as their mean:

| Dimension | Definition |
|---|---|
| Completeness | required columns populated and non-blank |
| Validity | amount > 0, timestamp ≤ processing time, approved type and status |
| Consistency | `Account_Number` resolves against the accounts master |
| Uniqueness | distinct `Transaction_ID` count / row count |
| Accuracy | non-null amount **and** a valid account reference |

Four measurements are reported: **raw** (the source extracts before cleaning or type
coercion; this is the dashboard headline), **processed** (after quarantine), **batch** (the
quarantined rows themselves, which is the gauge Auto-Heal moves) and **healed** (the repaired
batch).

### 4.2 AI ETL Advisor

```
quarantine DataFrame
        │
        ├── group by Quarantine_Reason → breakdown (counts)
        ├── collect a bounded sample (ADVISOR_SAMPLE_SIZE, default 20)
        │
        ├── rule engine  ── root cause, recommendation, repair action, patch script
        │
        └── LLM (optional, only if LLM_API_KEY is set)
                 prompt carries: breakdown, sample, the approved repair actions
                 response: { summary, issues[ {issue, root_cause, recommendation, repair_action} ] }
                 cached on disk (sha256 of provider+model+prompt)
                 a returned repair_action is accepted only if already in the batch whitelist
```

Fail-open design: any network, quota or parsing failure logs a warning and falls back to the
rule engine, so a demo can never be blocked by the model provider.

### 4.3 One-Click Self-Healing

```
GET  /api/heal/plan   → preview: per-pattern record counts, repair operations, patch scripts
POST /api/heal        → heal(processed, quarantine, reasons=approved_only)
                          for each approved reason:
                              subset = quarantine[reason]
                              subset = apply_repair(subset)          # whitelist-enforced
                              healed += subset ; quarantine -= subset
                          deduplication is applied last
                        → combined = processed ∪ healed (deduplicated on Transaction_ID)
                        → recompute processed score and batch before/after scores
                        → write parquet atomically, mark rows repaired, append audit event
```

Safety properties, per the proposal's risk table:

* only operations in `APPROVED_REPAIRS` can execute — anything else raises `UnapprovedRepairError`;
* repairs touch quarantined rows only, never the accepted dataset;
* a patch preview and per-pattern record counts are always shown before execution;
* every execution is written to `heal_events` and the `heal_audit` collection (rollback reference);
* patterns needing judgement (`Invalid Account Reference`, unparseable timestamps) are refused and
  remain in quarantine.

**Atomic writes.** Parquet outputs are written to a sibling staging directory and swapped in
(`etl/pipeline.py::write_parquet`). An in-place `overwrite` of a path the same lazy DataFrame
reads from deletes the source before the writing tasks finish reading it — a real failure
observed during development.

### 4.4 Fraud detection

Feature engineering (20 features):

| Group | Features |
|---|---|
| Amount | `log_amount`, `amount_zscore`, `amount_ratio_to_account_mean`, `amount_to_running_mean` |
| Velocity | `time_since_prev_txn_minutes`, `txns_last_hour`, `txns_last_24h`, `account_txn_count` |
| Geography | `geo_jump_km`, `geo_jump_speed_kmph`, `is_new_city` (haversine over city coordinates) |
| Temporal | `hour_of_day`, `day_of_week`, `is_weekend`, `is_night` |
| Context | `is_failed`, `is_reversed`, `device_shared`, `is_high_risk_merchant`, `txn_type_code` |

Rolling-window counts use `np.searchsorted` per account, giving exact window semantics without
a per-row Python scan.

Training: stratified train/test split → `RandomForestClassifier(class_weight="balanced_subsample")`
(or XGBoost with `scale_pos_weight` when installed) → threshold search that prioritises the
recall target, then the false-positive rate, then precision.

Decision threshold selection order (fraud operations prefer a review over a miss):

1. thresholds meeting **both** targets → highest precision;
2. otherwise thresholds meeting the recall target → lowest false-positive rate;
3. otherwise the best F1.

---

## 5. Storage design

```
                    ┌─────────────────────────┐
   repository.py ──▶│  SqlStore               │  PostgreSQL  ──▶  SQLite  (offline)
   (single data     │  pipeline_runs,         │
    access surface) │  trust_scores,          │
                    │  transactions,          │
                    │  quarantine_records,    │
                    │  fraud_alerts,          │
                    │  heal_events, settings  │
                    └─────────────────────────┘
                    ┌─────────────────────────┐
                  ─▶│  DocStore               │  MongoDB  ──▶  JSONL files  (offline)
                    │  ai_reports,            │
                    │  pipeline_logs,         │
                    │  heal_audit             │
                    └─────────────────────────┘
```

`SqlStore` speaks one `?`-placeholder dialect and translates it for PostgreSQL, so every caller
is backend-agnostic. PostgreSQL is preferred (`psycopg`/`psycopg2`); on any connection failure it
transparently falls back to SQLite. This is what lets CI, the test suite and an offline demo run
with no servers, while the same code path uses real PostgreSQL and MongoDB when
`STORAGE_OFFLINE=0`.

---

## 6. Backend design

Long operations (ETL run, Auto-Heal, scoring) execute on a two-thread pool and return a job id
immediately; `JobResponse` status is queryable at `/api/jobs/{id}` and progress is pushed over
`/ws`. The dashboard therefore never blocks on Spark, and the Trust Score gauge updates as soon
as the job finishes.

Event types pushed to the dashboard: `progress`, `trust_score`, `pipeline`, `heal`, `advisor`,
`fraud`, `job_completed`, `job_failed`.

---

## 7. Verification

| Check | Command | Result |
|---|---|---|
| Unit / integration tests | `pytest` | 78 passed |
| Syntax check (CI) | `python -m compileall -q etl ai_advisor ml storage api tests` | clean |
| App import | `python -c "import api.main"` | OK |
| End-to-end ETL | `python -m etl.pipeline` | success, raw 97.6% / cleaned 91.6% |
| Auto-Heal | `POST /api/heal` | batch gauge moves to 100%, refused patterns reported |
| Model training | `python -m ml.train_fraud_model --sample 400000` | recall 85.5%, FPR 5.1%, AUC 0.9755 |
| Frontend build | `npm run build` | 928 modules, built successfully |

Tests cover: type coercion, all ten business rules, quarantine splitting/breakdown, the star
join, atomic parquet rewrite, trust-score bounds/means/before-after behaviour, the empty-frame
edge case, patch generation for every approved repair, whitelist refusal, repair correctness per
pattern, advisor diagnosis and LLM-enrichment merging, the offline fallback, every storage
round-trip, and all API endpoints.

---

## 8. Known limitations

1. **Standalone cluster verified, physical laptop mesh pending.** `scripts/spark-cluster.sh`
   provisions one master and N worker JVMs (3, 4 or more), ships the Python code to
   executors, and the full 1M-row pipeline runs on it (`spark://<host>:7077`). The
   launcher supports separate master/worker hosts; the current verification runs all
   JVMs on the development host, so deploying to the physical laptops and mounting the
   shared `data/` path over Tailscale/NFS remains the operations step.
2. **Fraud labels are synthetic.** The extracts are unlabelled; metrics measure recovery of a
   documented simulated process, not real fraud. Swap in a labelled dataset via
   `ml.train_fraud_model.train(transactions, labelled=...)`.
3. **Storage falls back silently.** A deployment that expects PostgreSQL/MongoDB should assert
   `storages_health()["sql"]["online"]` rather than trust the fallback.
4. **The mirrored transactions are capped** at 5,000 rows per run (`api.services.STORE_LIMIT`) to
   keep API responses fast; the full dataset lives in the parquet outputs.
5. **Single-process API.** The job registry is in-memory, so multiple API workers would each
   track their own jobs; a shared queue (Redis/Celery) is the natural next step.
