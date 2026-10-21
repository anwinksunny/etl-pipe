# End-to-End ETL Data Engineering Pipeline

An end-to-end banking data pipeline that combines **distributed PySpark processing**,
a **generative-AI data-quality advisor**, **one-click self-healing**, and
**supervised ML fraud scoring**, exposed through a **FastAPI backend** and a
**React dashboard**.

> **Status: ~80% of the proposal delivered.** The ETL core, AI ETL Advisor, Data Trust
> Score, One-Click Auto-Heal, fraud model, polyglot storage layer, FastAPI backend,
> React dashboard, test suite, CI and a real standalone Spark cluster are implemented
> and verified end-to-end. What remains is listed under [Remaining work](#remaining-work-20).

---

## 1. What it does

```
        ┌──────────── PySpark (1 Master + 3 Workers over Tailscale) ─────────────┐
CSV  →  │  Extract → Clean → Validate → Quarantine → AI Diagnose → Auto-Heal →  │  →  PostgreSQL
extracts│                                   ↓                         ↑          │      (ACID ledger)
        │                           Quarantine store            AI ETL Advisor    │  →  MongoDB
        │                           (bad records)              (LLM / rules)      │      (AI reports, logs)
        └───────────────────────────────────────┬────────────────────────────────┘
                                                │
                          FastAPI (REST + WebSocket)  →  React dashboard
                          Trust Score · quarantine · AI reports · Auto-Heal · fraud alerts
```

0. **Inspect** – the dashboard's *Datasets* page profiles each uploaded extract (row counts, column types, null rates, value ranges, a raw preview) before anything runs, so the seeded problems are visible up front.
1. **Extract** – reads simulated Customers, Accounts and Transactions extracts (1,000,000 rows).
2. **Clean** – deterministic schemas, whitespace/casing normalisation, multi-format date parsing, type coercion.
3. **Validate** – the enabled business rules (positive amounts, non-future timestamps, valid account references, approved categorical domains, uniqueness, completeness). The **Quarantine** page lists every rule and lets an operator edit its description, severity, Auto-Heal permission, or disable it for the next run.
4. **Quarantine** – failing rows are isolated with a reason instead of failing the job.
5. **AI diagnose** – the AI ETL Advisor explains each pattern, recommends a fix and emits a scoped PySpark patch.
6. **Self-heal** – an operator clicks **Auto-Heal**; only whitelisted repairs execute, and the Data Trust Score gauge updates live.
7. **Transform & join** – transactions ⋈ accounts ⋈ customers into one analytics-ready frame.
8. **Score** – Random Forest scores every transaction for fraud probability and raises explainable alerts.
9. **Load** – PostgreSQL for structured ledgers, MongoDB for AI reports/logs (SQLite + JSON fallbacks offline).
10. **Serve** – FastAPI endpoints + a WebSocket feed powering the React dashboard.
11. **Repeat** – one click wipes every derived artefact and store row and re-runs the pipeline from the raw extracts (`POST /api/pipeline/restart`).

---

## 2. Repository layout

```
etl/                     PySpark pipeline
  config.py              env-driven configuration, raw-dataset registry, artifact reset
  datasets.py            pandas profiler for the uploaded extracts (Datasets page)
  spark_session.py       SparkSession factory (local[*] or spark://<master>:7077)
  schemas.py             explicit extract schemas + accepted date formats
  pipeline.py            stage functions + run_pipeline() orchestrator + atomic parquet writes
  extract/ clean→transform/ validate/ load/   thin stage CLIs (kept from the first milestone)
  validate/rules.py      the single business-rule catalogue (shared by every stage)

ai_advisor/              AI ETL Advisor
  trust_score.py         5-dimension Data Trust Score
  llm_client.py          OpenAI-compatible / Gemini client with disk cache + offline fallback
  advisor.py             quarantine diagnosis -> explanation, recommendation, patch
  healing.py             sandboxed Auto-Heal engine (approved repair whitelist)

ml/                      Fraud detection
  features.py            velocity, amount deviation, geo jump, time-of-day, device features
  train_fraud_model.py   training, threshold tuning, evaluation, model bundle
  predict.py             scoring, risk banding, explanations

storage/                 Polyglot persistence
  sql_store.py           PostgreSQL / SQLite (schema + dialect translation)
  doc_store.py           MongoDB / JSON document store
  repository.py          the only data-access surface used by the API

api/                     FastAPI backend
  main.py                app factory, CORS, routers, /ws
  services.py            job orchestration (pipeline run, Auto-Heal, scoring)
  manager.py             WebSocket fan-out
  routers/               core · datasets · pipeline · quality · fraud

frontend/                React dashboard (Vite + Tailwind + Recharts)
  src/pages/             Dashboard · Datasets · Pipeline · Quarantine · Advisor · Fraud · Transactions · Settings
  src/components/        layout · pipeline · cards · charts · tables · common

tests/                   pytest suite (76 tests)
.github/workflows/ci.yml Python syntax checks + tests + frontend build
docs/DESIGN.md           design document: topology, schemas, algorithms, metrics
data/raw/                customers.csv · accounts.csv · transactions.csv
```

> **Heads-up on the extracts:** `data/raw/*.csv` is gitignored (they are ~105 MB), so a
> fresh clone has no data until the extracts are placed there. The pipeline, the
> *Datasets* page and these tests all degrade gracefully in that case rather than
> crashing — the Datasets page marks each missing file explicitly.

---

## 3. Quickstart

### 3.1 Python environment

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                                   # optional: tweak cluster/API settings
```

Java 17+ is required by PySpark.

### 3.2 Run the ETL pipeline

```bash
python -m etl.pipeline                       # full 1M-row run
python -m etl.pipeline --sample 50000        # fast dev run
python -m etl.pipeline --advise --persist    # + AI diagnosis, persisted to the store
```

Sample output:

```
===== PIPELINE RESULT =====
processed         : 994450
quarantined       : 5550
===== QUARANTINE BREAKDOWN =====
Negative Amount                 : 1498
Duplicate Transaction ID        : 992
Missing Amount                  : 1000
Invalid Account Reference       : 1000
Missing Location                : 1000
Future Transaction Timestamp    : 1000
===== DATA TRUST SCORE (before -> after) =====
Overall        : 99.8% -> 100.0%
```

Individual stages remain runnable on their own:

```bash
python -m etl.extract.extract_data
python -m etl.transform.clean_data
python -m etl.transform.join_data
python -m etl.validate.validate_data
python -m etl.load.process_data
python -m etl.datasets            # profile the uploaded extracts
python -m ai_advisor.trust_score
python -m ai_advisor.advisor
```

### 3.3 Train and run the fraud model

```bash
python -m ml.train_fraud_model --sample 400000    # train + evaluate + save
python -m ml.predict --sample 50000 --store       # score + raise alerts
python -m ml.predict --top 10                     # inspect the riskiest transactions
```

Measured on a held-out test split (79,923 rows, 2.98% prevalence):

| Metric | Target | Achieved |
|---|---|---|
| Recall | ≥ 85% | **85.5%** |
| False-positive rate | ≤ 10% | **5.1%** |
| ROC AUC | — | **0.9755** |

See [Labels](#52-fraud-labels) for how labels are produced on unlabelled simulated data.

### 3.4 Run the backend + dashboard

```bash
python -m api.main --reload --port 8000          # API + WebSocket: http://localhost:8000/docs

cd frontend && npm install && npm run dev         # dashboard: http://localhost:5173
```

The Vite dev server proxies `/api`, `/health` and `/ws` to `http://localhost:8000`.

> **Start the backend with `python -m api.main --reload`, not bare `uvicorn ... --reload`.**
> Every run writes parquet output under `data/`, and uvicorn's default reloader watches the
> whole working directory — so a run (or a *restart*) would restart the server and kill the
> job in flight, because the ETL executes on a thread inside the API process. The module
> entrypoint scopes the watcher to the source packages, so code still hot-reloads while
> pipeline runs and restarts survive. Equivalently:
>
> ```bash
> uvicorn api.main:app --reload --port 8000 \
>   --reload-dir api --reload-dir etl --reload-dir ai_advisor \
>   --reload-dir ml --reload-dir storage
> ```

### 3.5 Tests and checks

```bash
pytest                     # 76 tests
python -m compileall -q etl ai_advisor ml storage api tests
cd frontend && npm run build
```

---

## 4. Configuration

Every setting is an environment variable; see [`.env.example`](.env.example) for the full list.

| Variable | Default | Purpose |
|---|---|---|
| `SPARK_MASTER` | `local[*]` | `spark://<host>:7077` connects to the standalone cluster; `spark://auto:7077` resolves the current IP |
| `SPARK_DRIVER_HOST` | — | Interface the workers use to reach the driver; `auto` resolves the current IP |
| `SPARK_EXECUTOR_MEMORY` / `SPARK_EXECUTOR_CORES` | `1024m` / `2` | Per-executor resources in cluster mode |
| `SPARK_EXECUTOR_PYTHON` | per-worker venv | Force one interpreter path on every worker laptop |
| `SPARK_SHIP_CODE` | `1` | Zip/ship `etl`, `ai_advisor`, `ml`, `storage` to executors |
| `ETL_SAMPLE_LIMIT` | `0` | Limit rows read (0 = full extract) |
| `STORAGE_OFFLINE` | `1` | `0` uses real PostgreSQL/MongoDB instead of SQLite/JSON |
| `POSTGRES_DSN` / `MONGO_URI` | localhost | Database endpoints |
| `LLM_PROVIDER` | `nvidia` | `nvidia` \| `openai` \| `gemini` \| `offline` |
| `LLM_API_KEY` / `LLM_MODEL` | — | Advisor credentials and model (blank model uses the provider default) |
| `FRAUD_MODEL` | `random_forest` | `random_forest` \| `xgboost` |
| `CORS_ORIGINS` | localhost:5173 | Dashboard origins |

**Offline by default.** With no API key and no database servers the whole system still
runs: the advisor uses its deterministic rule engine, PostgreSQL falls back to SQLite,
and MongoDB falls back to a JSON document store. This is what CI and the test suite use.

### 4.1 Standalone Spark cluster

`scripts/spark-cluster.sh` starts a real Apache Spark standalone cluster: one master
plus N independent worker JVMs, each running its own executors and registering with
the master. The same script supports one development host or 3, 4 or more laptops.

Single host:

```bash
scripts/spark-cluster.sh start      # master + 3 workers on this host
scripts/spark-cluster.sh status     # live workers, cores and memory
scripts/spark-cluster.sh stop
```

Multi-laptop (3, 4 or more machines over Tailscale):

```bash
# Laptop 1 — master only
SPARK_MASTER_HOST=<laptop-1-tailscale-ip> \
  scripts/spark-cluster.sh start master

# Laptop 2 — worker 2
SPARK_MASTER_HOST=<laptop-1-tailscale-ip> \
SPARK_WORKER_HOST=<laptop-2-tailscale-ip> \
  scripts/spark-cluster.sh start worker 2

# Laptop 3 — worker 3 (repeat on laptop 4, 5, ... with a unique index)
SPARK_MASTER_HOST=<laptop-1-tailscale-ip> \
SPARK_WORKER_HOST=<laptop-3-tailscale-ip> \
  scripts/spark-cluster.sh start worker 3

# Any laptop — verify every worker registered
SPARK_MASTER_HOST=<laptop-1-tailscale-ip> scripts/spark-cluster.sh status
```

Then run the pipeline **on the laptop that will act as the driver** (normally laptop 1)
with these `.env` values:

```ini
SPARK_MASTER=spark://<laptop-1-tailscale-ip>:7077
SPARK_DRIVER_HOST=<driver-laptop-tailscale-ip>
# Optional: force the same absolute interpreter path on every worker. Leave
# unset to let each worker use the venv it was started with.
# SPARK_EXECUTOR_PYTHON=/absolute/path/on/every/worker/.venv/bin/python
```

Requirements for the mesh:

- **Same dependencies everywhere:** Java 17 plus `pip install -r requirements.txt`
  in a venv on each laptop. `SPARK_SHIP_CODE=1` (the default) zips the project's
  Python packages and ships them to executors, so the checkout does *not* have to
  be at the same absolute path.
- **Shared data path:** Spark executors read the CSVs and write the parquet outputs
  on their own machines, not on the driver. Put `data/` on a shared mount (NFS or
  SSHFS) available at the same absolute path on every laptop, or make
  `DATA_RAW_DIR` / `DATA_PROCESSED_DIR` / `DATA_QUARANTINE_DIR` / `DATA_WAREHOUSE_DIR`
  point at that shared location. Local-only paths will make remote executors fail
  to read the input or scatter the output across laptops.
- **Databases:** PostgreSQL and MongoDB can live on any one laptop; point
  `POSTGRES_DSN` and `MONGO_URI` at its Tailscale IP and set `STORAGE_OFFLINE=0`.
- **Driver reachability:** the firewall must allow port `7077` (master),
  `8080+` (Spark UIs) and the driver's block-manager port range between laptops.
  Tailscale handles routing; keep the Tailscale IPs fixed in `.env` rather than
  `auto` for a multi-machine cluster.

---

## 5. How the AI parts work

### 5.1 AI ETL Advisor

Only **quarantined batches** are sent to the model (sampled, never the full extract), which
keeps token usage inside the proposal's cost envelope. The response is cached on disk and
strictly parsed: the model may rewrite an explanation and recommendation, but a repair
action is only accepted if it is already in the approved whitelist of the batch.
With no API key configured, a deterministic rule engine produces the same report shape
(`provider: offline-rule-engine`), so the dashboard and demo never depend on network access.

### 5.2 One-Click Self-Healing

`ai_advisor/healing.py` is the only place repairs are implemented. For each pattern it
produces a human-reviewable PySpark patch script, and an execution plan that the
Auto-Heal endpoint runs against quarantined rows only:

| Quarantine reason | Approved repair |
|---|---|
| Duplicate Transaction ID | `deduplicate_keep_first` |
| Missing Amount | `impute_median_amount` |
| Negative Amount | `abs_amount` |
| Future Transaction Timestamp | `clamp_timestamp` |
| Missing Location | `fill_unknown_location` |
| Invalid Transaction Type / Status | `standardise_transaction_type` / `standardise_status` |
| Invalid Account Reference | *refused — needs human approval* |

The dashboard shows the **batch** trust score moving (e.g. 60.0% → 100.0%) together with the
coverage percentage, and refused patterns stay visible as outstanding work.

### 5.3 Fraud labels

The bundled extracts are **unlabelled**. `ml/features.py:generate_labels` therefore
simulates fraud from a documented latent risk process (night-time activity, amount deviation,
velocity, geo jump, shared devices) and samples labels from a logistic link, solving for the
requested prevalence. The process is noisy on purpose so the reported recall / FP metrics are
meaningful. To use a genuinely labelled dataset, call `build_features()` yourself and pass
`labelled=` into `train()`.

---

## 6. API reference

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Service + storage + WebSocket health |
| GET | `/api/summary` | Dashboard KPIs (pipeline, trust score, quarantine, fraud) |
| GET | `/api/datasets` | Uploaded extracts: row counts, column profiles, head previews |
| GET | `/api/datasets/{name}` | One dataset's full column profile and preview |
| GET | `/api/datasets/{name}/preview` | Paginate the head of a raw extract |
| POST | `/api/pipeline/run` | Queue a full ETL run (optionally with advisor / Auto-Heal) |
| POST | `/api/pipeline/restart` | **Reset** every derived artefact and store row, then re-run (409 if a job is active) |
| GET | `/api/pipeline/stages` | Ordered stage catalogue + the latest run's measured stage timings |
| GET | `/api/pipeline/runs` | Run history |
| GET | `/api/jobs`, `/api/jobs/{id}` | Background job status |
| GET | `/api/trust-score` | Latest Data Trust Score |
| GET | `/api/trust-score/history` | Trust score time series |
| GET | `/api/quarantine`, `/api/quarantine/breakdown` | Quarantined records and patterns |
| GET | `/api/rules` | Quarantine rule catalogue with operator overrides |
| PATCH | `/api/rules/{reason}` | Edit a rule (description, severity, auto-heal, enabled) |
| DELETE | `/api/rules/{reason}` | Reset one rule to its shipped default |
| GET | `/api/advisor/reports`, `/api/advisor/reports/{id}` | AI ETL Advisor reports |
| POST | `/api/advisor/analyze` | Re-diagnose the current quarantine batch |
| GET | `/api/heal/plan` | Preview the patch plan (no changes) |
| POST | `/api/heal` | **Apply** whitelisted repairs live (`confirm: true`) |
| GET | `/api/heal/events` | Auto-Heal audit trail |
| GET | `/api/fraud/alerts`, `/api/fraud/alerts/{id}` | Fraud alerts |
| POST | `/api/fraud/alerts/{id}/resolve` | Update alert status |
| GET | `/api/fraud/metrics` | Latest model evaluation report |
| POST | `/api/fraud/score` | Queue a scoring pass |
| GET | `/api/transactions` | Stored transactions (search/filter/paginate) |
| GET/PUT | `/api/settings` | Pipeline preferences |
| WS | `/ws` | Live pipeline, heal, trust-score and fraud events |

Long operations return a job id immediately; the dashboard polls `/api/jobs/{id}` and
also receives the same progress over the WebSocket.

---

## 7. Success metrics

| Metric | Target | Status |
|---|---|---|
| Data Trust Score (raw source and cleaned dataset) | > 90% | ✅ raw 97.6%, cleaned 91.6% after the realistic 8% quality-drop batch; source-only baseline is 99.8% / 99.4% |
| Live Auto-Heal recovery | ~45% → ≥ 98% | ✅ self-healing verified; batch gauge climbs to 100% (starting value depends on the seeded batch) |
| Fraud recall | ≥ 85% | ✅ 85.5% |
| Fraud false-positive rate | ≤ 10% | ✅ 5.1% |
| ETL batch throughput | ≥ 100k records < 5 min | ✅ 1M-row extract on the 3-worker cluster in 149 s |
| AI Advisor response | < 15 s per batch | ⚠️ 31.5 s cold call to the current 30B model; cached repeats are instant |
| Dashboard load / refresh | < 2 s | ✅ static bundle, 10 s KPI polling, socket push |
| CI pass rate on main | 100% | ✅ `.github/workflows/ci.yml` |

---

## 8. Remaining work (20%)

Tracked against the proposal's work plan:

- **Weeks 3–4 — multi-laptop mesh.** The standalone cluster is provisioned and benchmarked
  (`scripts/spark-cluster.sh`: 1 master + 3 workers). The launcher now supports a separate
  master host and any number of worker hosts, and ships the project code to executors. The
  remaining step is running it on the physical laptops over Tailscale with a shared `data/`
  mount, which requires access to those machines.
- **Real database servers.** Done — PostgreSQL and MongoDB are provisioned and used with
  `STORAGE_OFFLINE=0`.
- **Stretch goals:** Kafka streaming variant, S3/EMR deployment path, wider the patch library.
- **Final report, demo script and presentation** (weeks 15–16).

---

## 9. Team

| Member | Responsibility |
|---|---|
| Abel Varghese Chacko (JEC23CS003) | Fraud model, trust scoring, QA |
| Abijith K S (JEC23CS011) | FastAPI backend, React dashboard, AI ETL Advisor integration |
| Anila Benny (JEC23CS044) | Spark cluster setup and the PySpark ETL stages |
| Anwin K Sunny (JEC23CS058) | PostgreSQL/MongoDB schema and the CI/CD pipeline |

Department of Computer Science & Engineering, Jyothi Engineering College, Cheruthuruthy.
