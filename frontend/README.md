# ETL Control Room — Dashboard Website

The **website** half of the End-to-End ETL Data Engineering Pipeline project.

It is a single-page React application ("ETL Control Room") that turns the Python
backend into something an operator can actually use: it triggers ETL runs, shows
where data quality broke, explains *why* with the AI ETL Advisor, repairs the bad
records with one click, and surfaces machine-learning fraud alerts — all updating
live over a WebSocket.

> **TL;DR for the impatient**
> ```bash
> # terminal 1 — backend
> .venv/bin/python -m api.main --reload --port 8000
> # terminal 2 — website
> cd frontend && npm install && npm run dev
> # open http://localhost:5173
> ```
> The backend is optional for the first paint (the UI degrades gracefully), but
> nothing is meaningful without it.

---

## Table of contents

1. [What the website is](#1-what-the-website-is)
2. [Tech stack](#2-tech-stack)
3. [Getting started](#3-getting-started)
4. [High-level architecture](#4-high-level-architecture)
5. [Routing and navigation map](#5-routing-and-navigation-map)
6. [Page-by-page reference](#6-page-by-page-reference)
7. [Component library](#7-component-library)
8. [State management and data fetching](#8-state-management-and-data-fetching)
9. [Real-time layer (WebSocket)](#9-real-time-layer-websocket)
10. [End-to-end flows](#10-end-to-end-flows)
11. [API integration map](#11-api-integration-map)
12. [Design system](#12-design-system)
13. [Offline / demo mode](#13-offline--demo-mode)
14. [Build and deployment](#14-build-and-deployment)
15. [Troubleshooting](#15-troubleshooting)
16. [File tree](#16-file-tree)

---

## 1. What the website is

An **8-page, real-time operations console** for a banking data pipeline. It answers
five questions an operator has:

| Question | Where the website answers it |
|---|---|
| *What exactly did we upload?* | **Datasets** — row counts, column profiles, raw previews and seeded-problem detection |
| *How is it processed?* | **Datasets** + **Pipeline** — the ordered stage diagram, live during a run |
| *Did the pipeline run, and is the data good?* | **Dashboard** — Data Trust Score gauge, 5 dimensions, KPI cards, trust trend |
| *What exactly failed and why?* | **Quarantine** (raw rejected rows) + **AI Advisor** (root cause, recommendation, patch) |
| *Can you fix it?* | **Dashboard → One-Click AI Self-Healing** — preview the plan, apply it, watch the gauge move |
| *Is any of this fraud?* | **Fraud Alerts** — model metrics, feature importances, triage table |
| *Can we start over?* | **Datasets** → **Restart pipeline**, or **Pipeline** → **Restart from scratch** |

Two supporting pages exist for depth: **Pipeline** (run history + stage timings)
and **Transactions** (the clean, stored rows with their fraud scores). **Settings**
exposes backend preferences, storage health and the execution log.

The design language is a deliberately **minimal, monochrome "control room"** look:
borderless-by-default cards, `1px` hairline borders, square corners, monospace for
all numbers and identifiers, and a near-black dark theme that is the default.

---

## 2. Tech stack

| Layer | Choice | Why |
|---|---|---|
| UI library | **React 18** (function components + hooks) | The reference site used it; no class components anywhere |
| Routing | **react-router-dom 6** | `BrowserRouter` + nested `Outlet` layout route |
| HTTP | **axios** | One instance, one response interceptor that unwraps `.data` and normalises errors |
| Charts | **Recharts 2** | Composable SVG charts for the trend / breakdown / dimension visuals |
| Styling | **Tailwind CSS 3** (`darkMode: "class"`) | All styling is utility classes; repeated patterns are extracted into `@layer components` |
| Build | **Vite 5** | Dev server with an API proxy, fast production bundle (`~925` modules) |
| Icons | **Inline SVG** | Zero icon dependency; each sidebar icon is a small stroke path |

There is **no** Redux, MobX, React Query, SWR or Zustand. State is deliberately
hand-rolled with Context + two custom hooks — small enough to read end-to-end.

---

## 3. Getting started

### Prerequisites

- **Node.js 18+** and npm
- The Python backend running (see the root [`README.md`](../README.md)) — recommended, not required for first paint

### Install and run

```bash
cd frontend
npm install

npm run dev        # http://localhost:5173
```

### All npm scripts

| Script | Command | Purpose |
|---|---|---|
| `npm run dev` | `vite` | Dev server on port **5173**, HMR, API proxy |
| `npm run build` | `vite build` | Production bundle into `dist/` |
| `npm run preview` | `vite preview` | Serve the built bundle locally to sanity-check it |

### How the frontend reaches the backend

By default the browser stays on **one origin** and Vite proxies the API calls.
From [`vite.config.js`](vite.config.js):

| Path prefix | Proxied to |
|---|---|
| `/api` | `http://localhost:8000` |
| `/health` | `http://localhost:8000` |
| `/ws` | `ws://localhost:8000` (WebSocket upgrade enabled) |

So the app calls `/api/summary`, and Vite forwards it. In production you either
serve `dist/` behind the same host as FastAPI, or set the two environment
variables below.

### Environment variables

Create `frontend/.env` (optional):

```bash
VITE_API_URL=https://api.example.com     # default: "" (same origin → Vite proxy)
VITE_WS_URL=wss://api.example.com/ws     # default: ws(s)://<current host>/ws
```

They are read once, in [`src/utils/constants.js`](src/utils/constants.js):

```js
export const API_BASE_URL = import.meta.env.VITE_API_URL || "";
export const WS_URL =
  import.meta.env.VITE_WS_URL ||
  `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws`;
```

A wrong `VITE_API_URL` is the single most common cause of "everything shows
zeros" — check the browser Network tab first.

### Use the safe reload command

Start the backend with the module entrypoint, **not** bare `uvicorn ... --reload`:

```bash
.venv/bin/python -m api.main --reload --port 8000
```

Bare `uvicorn --reload` watches the whole working directory, and every pipeline run
writes parquet output under `data/`. The reloader would therefore restart the server
mid-run and kill the job — it executes on a thread inside the API process, so the job
dies with the worker and the page shows a failed request. `python -m api.main` scopes the
watcher to `api/ etl/ ai_advisor/ ml/ storage/`, so code still hot-reloads while runs and
restarts survive. If you prefer plain uvicorn, restrict the watch list yourself:

```bash
uvicorn api.main:app --reload --port 8000 \
  --reload-dir api --reload-dir etl --reload-dir ai_advisor \
  --reload-dir ml --reload-dir storage
```

`python -m api.main` also accepts `--host` and `--port` (defaults from `API_HOST` /
`API_PORT`).

### Startup order (recommended)

1. Start **FastAPI** (`:8000`).
2. Start **Vite** (`:5173`).
3. Open the dashboard and, if the store is empty, go to **Pipeline → Trigger
   pipeline run**.

The backend needs no database server: with `STORAGE_OFFLINE=1` (default) it uses
SQLite + a local JSON document store, so the website is fully functional offline.

---

## 4. High-level architecture

```
┌──────────────────────────── Browser (this package) ────────────────────────────┐
│                                                                                │
│  main.jsx                                                                      │
│    └── ThemeProvider ── App                                                      │
│          └── BrowserRouter                                                     │
│                └── PipelineProvider   ← live KPI summary + socket status        │
│                      └── AppLayout  (Navbar · Sidebar · <Outlet/> · Footer)     │
│                            ├── Dashboard  /                                     │
│                            ├── Pipeline   /pipeline                             │
│                            ├── Quarantine /quarantine                           │
│                            ├── Advisor    /advisor                              │
│                            ├── Fraud      /fraud                                │
│                            ├── Transactions /transactions                       │
│                            └── Settings   /settings                             │
│                                                                                │
│  services/api.js       axios wrappers   ── REST ──┐                             │
│  services/websocket.js one shared socket ── /ws ──┤                             │
└───────────────────────────────────────────────────┼────────────────────────────┘
                                                    │
                                    ┌───────────────▼───────────────┐
                                    │      FastAPI (api/)           │
                                    │  core · pipeline · quality ·  │
                                    │  fraud routers + /ws manager  │
                                    └───────────────┬───────────────┘
                                                    │
                     ┌──────────────────────────────┴───────────────────────────┐
                     │  ETL + AI Advisor + Auto-Heal + ML scorer + storage       │
                     └──────────────────────────────────────────────────────────┘
```

### Data-flow summary

1. **Cold load** — `PipelineProvider` fires `GET /api/summary`. Each page fires its
   own initial fetch through `usePolling`.
2. **Live updates** — the socket pushes an event; `PipelineProvider` refetches the
   summary, and pages refetch their own data on their own timers.
3. **Mutations** (run pipeline, heal, score) — the page POSTs, receives a
   `job_id` immediately, and `useJob` polls `GET /api/jobs/{id}` every **1.5 s**
   until the job completes; then the page refetches everything it displayed.

This split is the core design idea: **long Spark work never blocks the UI.** Every
expensive action is a queued job with a pollable id, mirrored by socket events.

---

## 5. Routing and navigation map

Routes are declared once in [`src/routes.jsx`](src/routes.jsx) and reused twice —
to build the `<Route>` tree in `App.jsx` and to render the sidebar in
`Sidebar.jsx`. Adding a page means adding one entry there plus a sidebar icon.

| Route | Page component | Sidebar label | Badge | Polling |
|---|---|---|---|---|
| `/` | `pages/Dashboard.jsx` | Dashboard | — | 10 s (summary) / 15 s (charts) |
| `/datasets` | `pages/Datasets.jsx` | Datasets | — | 20 s (stages) / 30 s (datasets) |
| `/pipeline` | `pages/Pipeline.jsx` | Pipeline | — | 20 s |
| `/quarantine` | `pages/Quarantine.jsx` | Quarantine | pending count | 15 s / 20 s |
| `/advisor` | `pages/Advisor.jsx` | AI Advisor | — | 20 s |
| `/fraud` | `pages/Fraud.jsx` | Fraud Alerts | open alerts | 20 s / 30 s |
| `/transactions` | `pages/Transactions.jsx` | Transactions | — | 30 s |
| `/settings` | `pages/Settings.jsx` | Settings | — | 15 s–20 s |

Unknown paths (`*`) redirect to `/` via `<Navigate to="/" replace />`.

### Layout shell

```
┌─────────────────────────────────────────────────────────────┐
│ Navbar   E  ETL CONTROL ROOM   [● live] sql/db · docs/db  ⌐ │  sticky, h-14
├───────────┬─────────────────────────────────────────────────┤
│ Sidebar   │  <Header title description actions/>            │
│ Dashboard │  ─────────────────────────────────────────────  │
│ Pipeline  │  page content (cards, charts, tables)           │
│ Quarantine│                                                 │
│ AI Advisor│                                                 │
│ Fraud   ⑫ │                                                 │
│ Transactions                                                │
│ Settings  │                                                 │
├───────────┴─────────────────────────────────────────────────┤
│ Footer                                                      │
└─────────────────────────────────────────────────────────────┘
```

- **Navbar** — brand mark, live/offline socket dot, storage backends, theme toggle.
- **Sidebar** — `NavLink`s with a hand-drawn SVG icon per page; a bordered
  monospace counter badge shows pending quarantine records and open fraud alerts.
  Hidden below the `lg` breakpoint (single-column mobile layout).
- **Header** — the page's `<h1>`-style title, a one-line description and an optional
  right-hand `actions` slot (buttons, filters, "refresh").
- **Footer** — project attribution.

---

## 6. Page-by-page reference

Listed in the order they appear in the sidebar.

### 6.1 Datasets — `/datasets`

*The "what did we upload, and how is it processed" page.* One screen that connects
the source CSVs to the pipeline that consumes them, plus the restart control.

**Layout (top → bottom)**

1. **Header** — with `Refresh` and the danger-styled `⟲ Restart pipeline` action.
2. **Four KPI cards** — Uploaded Datasets, Total Rows, Total Size on disk, and the
   Latest Run (status plus total measured seconds).
3. **Processing pipeline (`StageFlow`)** — the ordered stage chain with the seconds
   each stage took in the latest run and its share of the total. During a live run
   the active stage inverts to a solid fill with a pulsing dot, and a
   `Step 0 · Reset` banner appears while outputs are being cleared.
4. **Restart job panel** — appears once a restart is queued: job id, status badge,
   the current stage, and on completion a breakdown of exactly what was removed
   (parquet outputs, store tables with row counts, document collections) followed
   by the fresh run id and its processed/quarantined counts.
5. **Uploaded extracts** — one expandable card per dataset (see below).

**Each dataset card** shows, in its collapsed header:

| Element | Meaning |
|---|---|
| Label + file name | e.g. *Transactions* · `transactions.csv` |
| Availability badge | `available`, or `missing` when the CSV is absent |
| Description + role | What the table is and how the pipeline uses it (fact vs dimension) |
| Rows / columns / size | e.g. `1,000,000 rows` · `10 cols · 100.2 MB` |

Expanding a card reveals:

- **Metadata strip** — key column, file modified time, relative path, and a warning
  when the profile was *sampled* rather than computed over every row.
- **"Detected in the raw extract" panel** — the columns with empty values or
  negative numbers, with counts. This is how the seeded corruption becomes visible
  *before* the pipeline ever runs, and it names what Validate will quarantine.
- **Column profile table** — Column · Role · Type · Nulls (with %) · Distinct ·
  Range/min · Example. The **Role** badge is inferred by the backend:
  `numeric` (sky), `datetime` (violet), `identifier` (neutral solid) or
  `categorical` (neutral outline). A numeric column with negatives gets an extra
  `N negative` pill in red.
- **Data preview table** — the first 10 rows read straight from the CSV, with the
  row number in the gutter. Empty fields render as an amber italic `null` rather
  than a blank cell, so missing data cannot hide.

**The restart control.** `⟲ Restart pipeline` opens a `Modal` that states plainly
that generated outputs and store tables will be deleted while the uploaded CSVs are
never touched, then offers:

| Option | Default | Effect |
|---|---|---|
| Transaction row limit | `0` (full) | Passed through as `sample_limit` |
| Run the AI ETL Advisor after loading | on | `run_advisor` |
| Apply approved Auto-Heal patches immediately | off | `auto_heal` |
| Persist results to the storage layer | on | `persist` |
| Clear quarantine, transactions, alerts and run history | on | `reset_store` |
| Also clear AI reports, logs and the heal audit trail | on | `clear_documents` |

Confirming POSTs to `/api/pipeline/restart`, which returns a `job_id` immediately.
The page then tracks it with `useJob`, so the stage diagram animates through
`Reset → Extract → … → Storage` while the work happens.

### 6.2 Dashboard — `/`

*The headline page: data-quality posture at a glance, plus the Auto-Heal trigger.*

**Layout (top → bottom)**

1. **Header** — shows `live · ws connected` (or `backend unreachable`) and the time
   since the last socket message.
2. **Four KPI cards** — Records Processed, Quarantined, Unified Dataset, Open Fraud
   Alerts. Each is a `MetricCard` with a big number, a sub-line (`of N extracted`)
   and a colour accent (`success` / `warning` / `danger` / `neutral`).
3. **Trust panel (2/3 width)** — a left column with the `TrustGauge` (semi-circular
   SVG), whose **faint arc is the raw intake score** so the improvement is visible;
   a right column of five `Meter` bars for the dimensions:
   **Completeness, Validity, Consistency, Uniqueness, Accuracy**.
4. **Pipeline status card (1/3)** — latest run id, status, Spark master, duration,
   AI report count, stored transactions, and `sql / doc` backends.
5. **One-Click AI Self-Healing (`HealPanel`)** — the demo centrepiece (see below).
6. **Quarantine by error pattern** — `QuarantineChart` (Recharts bar) fed by
   `GET /api/quarantine/breakdown`.
7. **Trust score over time** — `TrustTrendChart` fed by
   `GET /api/trust-score/history?limit=60`, with a "previous recorded score" note.
8. **Quality dimensions vs raw intake** — `DimensionChart` radar/bar view.
9. **Live activity** — the last six trust-score events, newest first, each with a
   `timeAgo` timestamp.

**Data sources:** `usePipeline().summary` (10 s + socket-triggered), `qualityApi.trustHistory`,
`qualityApi.breakdown`, `qualityApi.healPlan`.

**The Auto-Heal interaction**

```
[⚡ Auto-Heal Pipeline]  ──click──►  POST /api/heal {confirm:true}
        │                                        │
        │                            {job_id} ◄──┘
        ▼
  useJob tracks GET /api/jobs/{id} every 1.5s
        │
   status=completed → onComplete(result)
        │
        ├─ setHealReport(result)   → outcomes list, coverage %, healed/refused counts
        └─ refreshAll()            → refetch summary + history + breakdown + plan
```

The button is **disabled when no pattern is auto-healable or a job is running**.
The batch score strip shows `before → after` (e.g. `71.7% → 100.0%`) and, after a
run, the panel lists each outcome with a `StatusBadge` plus the **coverage
percentage** and how many records were repaired vs. left for review. Refused
patterns (e.g. *Invalid Account Reference*) stay visible as outstanding work.

### 6.3 Pipeline — `/pipeline`

*Trigger runs, restart from scratch, and audit every historical run.*

- **Run configuration card** — a row-limit input (`0 = full 1M-row extract`), a
  checkbox to **run the AI ETL Advisor after loading**, a checkbox to **apply
  approved Auto-Heal patches immediately**, and two actions:
  - `▶ Trigger pipeline run` — a normal run;
  - `⟲ Restart from scratch (reset + run)` — deletes generated outputs and clears the
    store first, behind a `window.confirm` that spells out what will be removed.
- **Live job panel** — job id, `StatusBadge`, the human-readable detail string, and
  on completion a mini table: Processed, Quarantined, Trust Score, Duration, the
  number of artefacts removed (restarts only), and (when Auto-Heal ran inline) the
  batch `before → after`.
- **Processing stages (`StageFlow`, 2/3 width)** — titled *Processing — live* while a
  job runs and *Processing stages (latest run)* otherwise. Each stage shows its
  measured seconds and share of the total, sourced from
  `GET /api/pipeline/stages` rather than from the run payload, so a restart clears
  the readings and the live run fills them back in.
- **Quarantine breakdown** — chips with per-reason counts for the latest run.
- **Run history table** — `RunTable` over the last 20 runs.

**Request body sent to `POST /api/pipeline/run`:**

```json
{ "sample_limit": 0, "run_advisor": true, "auto_heal": false, "persist": true }
```

The page deliberately keeps its **own** local `job` state (via `useJob`) rather
than the shared context, because the progress detail is page-specific.

### 6.4 Quarantine — `/quarantine`

*Nothing is dropped silently — this is where rejected rows live.*

- **Three KPI cards** — total quarantined, pending review, distinct error patterns.
- **Breakdown by pattern** — one clickable tile per rule showing
  `N total · M pending`. Clicking a tile **toggles a filter** on the table below
  (the active tile inverts to a solid fill).
- **Records card** — an "include repaired" checkbox and the `QuarantineTable`.
- **Detail modal** — click any row to open a `Modal` containing the quarantine
  reason, amount (formatted as `₹`), account number, a plain-English description of
  the mapped repair action (from `REPAIR_DESCRIPTIONS`), and the **pretty-printed
  raw payload** in a dark `code-block`.

Filters are driven into the fetch as
`GET /api/quarantine?limit=100&reason=…&include_repaired=…`.

### 6.5 AI Advisor — `/advisor`

*The "explain it to me" page: root cause → recommendation → scoped patch.*

**Two-column master/detail layout:**

- **Left rail (1/4)** — a scrollable list of up to 25 reports. Each row shows the
  batch id, the **provider badge** (`offline-rule-engine`, `openai`, `gemini`),
  generation time and quarantined-record count. The first report auto-selects on load.
- **Right pane (3/4)** — the selected report:
  - **Summary** — the model's narrative of what went wrong in the batch.
  - **Four stat tiles** — Quarantined, Auto-healable, Patterns, Trust Score.
  - **`IssueCard` per pattern** — severity, affected count, the explanation, the
    recommended fix, and an expandable **generated PySpark patch script**.
  - **Sampled records** — the first five rows that were actually sent to the model,
    so anyone can audit exactly what the LLM saw (and confirm it was a *sample*).

The header's **"Re-analyse quarantine"** button queues `POST /api/advisor/analyze`
and, on completion, selects the freshly created report.

### 6.6 Fraud Alerts — `/fraud`

*Model evaluation plus an analyst triage queue.*

- **Four KPI cards** — Alerts Raised, Open, Critical Band (probability ≥ 0.90),
  Peak Probability.
- **Model evaluation card** — pull straight from `GET /api/fraud/metrics`:
  `Meter`s for **Recall (target ≥ 85%)**, **False positive rate (target ≤ 10%)**,
  Precision, ROC AUC and F1, plus threshold, training rows, true positives and
  false positives. If the model was never trained, the card says so and tells you
  the exact command to run.
- **Top feature importances** — the eight strongest features as horizontal bars
  (velocity, amount deviation, geo jump, time-of-day, shared device, …).
- **Alerts table** — `AlertTable` with **status filter** (all/open/reviewing/
  resolved/dismissed) and a **minimum-probability** filter. Each row offers
  resolve actions, which call `POST /api/fraud/alerts/{id}/resolve`.
- **Header action** — **"Score transactions"** queues
  `POST /api/fraud/score {sample_limit: 50000, max_alerts: 200}`.

Resolving an alert refetches both the table and the shared summary, so the sidebar
badge and the dashboard KPI decrement together.

### 6.7 Transactions — `/transactions`

*The clean, rule-compliant rows that made it into the relational store.*

- **Filter card** — free-text `SearchBar` (submitted, not live, so it doesn't spam
  the API) for transaction id / account / customer name, a **Type** select
  (Deposit, Withdrawal, Payment, Transfer), a **Status** select (Success, Failed,
  Pending, Reversed, Blocked), a **"flagged as fraud only"** checkbox and a Refresh
  button.
- **Table + pagination** — 50 rows per page, with `Previous` / `Next` and
  `Page X of Y`. Changing any filter resets the offset to 0.

Query shape: `GET /api/transactions?limit=50&offset=…&search=…&transaction_type=…&status=…&fraud_only=…`.

### 6.8 Settings — `/settings`

*Preferences, backend health and the audit trail.*

- **Three health cards** — SQL backend (`PostgreSQL connected` vs `SQLite
  fallback`), document store, and the number of live WebSocket clients.
- **Pipeline preferences form** — Auto-Heal enabled, fraud decision threshold,
  AI Advisor provider (`offline` / `openai` / `gemini`), notify-on-critical, and
  retention days. Saved with `PUT /api/settings`; a "Settings saved." /
  error message is shown inline.
- **Auto-Heal audit trail** — the last 20 heal executions: reason, repair action,
  record count, status badge and timestamp. This is the accountability view for
  "what did the machine change?".
- **Execution log** — the last 60 structured backend log entries (timestamp, level,
  message, collapsed JSON metadata), rendered in monospace.

Note the provider dropdown controls the live model for the **next advisor run**:
the stored `advisor_provider` overrides `LLM_PROVIDER`, while credentials always
come from `LLM_API_KEY` in the backend environment (see `/.env`).

---

## 7. Component library

All components are presentational and take props — no component fetches data
(except the pages). Organised by role under `src/components/`:

### `layout/`

| Component | Responsibility |
|---|---|
| `Navbar` | Brand, socket indicator, storage backends, theme toggle |
| `Sidebar` | `NAV_ITEMS` links with SVG icons and count badges |
| `Header` | Page title + description + `actions` slot |
| `Footer` | Attribution strip |

### `common/`

| Component | Responsibility |
|---|---|
| `Loader` | Centred spinner/skeleton for first-load states |
| `StatusBadge` | Normalises any status/provider string into a tone (green for success/online/open-ish, grey otherwise) |
| `Modal` | Escape/backdrop-dismissable dialog with a `wide` variant |
| `SearchBar` | Controlled input + form submit (explicit submit, not per-keystroke) |
| `EmptyState` | Title + description for "no data yet" panels |
| `Meter` | Horizontal 0–100 bar with label and optional `tone` override |

### `pipeline/`

| Component | Responsibility |
|---|---|
| `StageFlow` | The ordered ETL stage chain. Takes `stages` from `GET /api/pipeline/stages` for the overview, and `currentStage` + `running` from a live job to highlight the active stage. Shows each stage's seconds and share, a pulsing dot on the active node, dashed borders on stages that did not run, an optional `className` so a page can span grid columns, and a `Step 0 · Reset` banner for the restart pre-step that is outside the catalogue |

### `cards/`

| Component | Responsibility |
|---|---|
| `MetricCard` | KPI tile: title, big value, sub-line, accent |
| `TrustGauge` | Semi-circular SVG gauge; optional `compareTo` draws a faint 30%-opacity arc behind the main one for before/after comparison |
| `IssueCard` | One AI-diagnosed error pattern: severity, counts, explanation, patch script |
| `HealPanel` | The Auto-Heal plan preview, the trigger button and the last-run outcome report |

### `charts/` (Recharts)

| Component | Data |
|---|---|
| `TrustTrendChart` | Trust score over time from `/api/trust-score/history` |
| `QuarantineChart` | Records per error pattern from `/api/quarantine/breakdown` |
| `DimensionChart` | The five quality dimensions, optionally against raw intake |

### `tables/`

| Component | Used by |
|---|---|
| `QuarantineTable` | Quarantine page (row → detail modal) |
| `AlertTable` | Fraud page (inline resolve actions) |
| `TransactionTable` | Transactions page |
| `RunTable` | Pipeline page (run history) |
| `PreviewTable` | Datasets page — generic preview for rows whose shape is only known at runtime (raw CSV head rows) |

Tables share the `.table-head` / `.table-cell` component classes so they stay
visually identical without a shared table component.

### `TrustGauge` rendering detail

It is a hand-built SVG, not a chart library: a 180×110 `viewBox` with a 70 px
radius arc, `πr` circumference, and `stroke-dasharray` to fill. The value animates
via a `600ms` CSS transition on `stroke-dasharray`, and the colour follows the
score band (≥90 emerald, ≥75 amber, else red) from `helpers.trustTone`.

---

## 8. State management and data fetching

Three mechanisms, each with a single clear job.

### 8.1 Contexts

| Context | File | Holds |
|---|---|---|
| `ThemeProvider` | `context/ThemeContext.jsx` | `"dark"` \| `"light"`, persisted to `localStorage` under `etl-dashboard-theme`; toggles the `dark` class on `<html>` (the default is **dark**) |
| `PipelineProvider` | `context/PipelineContext.jsx` | The global KPI `summary`, `wsStatus`, `lastMessage`, `isDemo`, `error`, and `refetch()` |

`PipelineProvider` is the app's spine:

- fetches `/api/summary` on mount and every **10 s**;
- **re-fetches whenever a socket event arrives** for `trust_score`, `pipeline`,
  `heal` or `job_completed` — this is what makes gauges and badges move without a
  page refresh;
- exposes `refetch()` so pages can force a refresh after they mutate data;
- fills in `DEMO_SUMMARY` and sets `isDemo: true` if the backend is unreachable.

### 8.2 `usePolling(fetcher, { interval, fallback, deps })`

The standard read hook, used by every page.

```js
const { data, loading, error, isDemo, refetch } = usePolling(
  useCallback(() => qualityApi.breakdown(), []),
  { interval: 15000, fallback: { items: [] } }
);
```

- Fetches immediately, then on `interval`.
- Keeps the **latest `fetcher` in a ref**, so you don't have to memoise it
  perfectly or restart the timer on every render.
- `deps` restarts the timer when filters change (used by Quarantine, Fraud,
  Transactions).
- On error with a `fallback`, sets `isDemo` so the UI can say "backend unreachable"
  instead of rendering blank.
- Guards against setting state after unmount with a `mounted` ref.
- Pass `interval: 0` to fetch once.

### 8.3 `useJob({ onComplete })`

The standard **mutation** hook, used by Dashboard (heal), Pipeline (run), Advisor
(re-analyse) and Fraud (scoring).

```js
const { job, running, track, stop } = useJob({ onComplete: () => refetchAll() });
const { job_id } = await qualityApi.heal({ confirm: true });
track(job_id);        // polls GET /api/jobs/{id} every 1.5 s
```

`job` is `{ job_id, status, detail, result?, error? }`; polling stops on
`completed` or `failed`, then `onComplete(status)` fires so the page can refetch
and render results.

### 8.4 Why polling *and* WebSocket?

They cover different failure modes:

- **Polling** always works, even if the socket cannot connect (proxy misconfigured,
  corporate network). It is the correctness floor.
- **WebSocket** makes it feel instant — trust-score jumps and job events appear
  immediately rather than up to 10 s later.

The socket is an optimisation, never a dependency.

### 8.5 Formatters (`utils/helpers.js`)

Every number, date and colour in the UI goes through one of these, so formatting
is consistent app-wide: `formatNumber`, `formatCompact`, `formatCurrency` (`₹`),
`formatPercent`, `formatDuration`, `formatDate`, `formatDateTimeShort`, `timeAgo`,
`prettyJson`, `cx`, plus the tone helpers `trustTone`, `trustBar`, `riskBandStyle`,
`severityStyle`.

---

## 9. Real-time layer (WebSocket)

### The shared-socket pattern

[`services/websocket.js`](src/services/websocket.js) opens **exactly one** socket
for the whole tab, regardless of how many components subscribe:

- `connectWebSocket()` is idempotent — calling it while OPEN or CONNECTING returns
  the existing socket.
- `subscribeToWebSocket(listener)` adds a listener and returns an unsubscribe
  function.
- Incoming frames are JSON-parsed; malformed frames are ignored rather than thrown.
- On `close` it schedules a **reconnect after 3 s** (`shouldReconnect` guard stops
  the loop after an intentional `disconnectWebSocket()`).

`hooks/useWebSocket.js` subscribes on mount, exposes `{ status, lastMessage }`, and
disconnects on unmount. `PipelineProvider` consumes it once at the top of the tree.

### Event envelope

Every server frame is:

```json
{ "type": "trust_score", "sent_at": "2026-09-22T09:14:02Z", "...": "event payload" }
```

### Event catalog

| `type` | Emitted when | Payload highlights | Frontend reaction |
|---|---|---|---|
| `connection` | socket opens (client-side) | `status: "connected"` | Navbar dot turns green |
| `progress` | a pipeline/job step advances | `job_id`, `detail` | Job text updates |
| `job_completed` | any queued job finishes | `job_id`, `name`, `result` | `PipelineProvider.refetch()`; page `onComplete` |
| `job_failed` | a queued job throws | `job_id`, `error` | Page shows the error |
| `pipeline` | a full ETL run succeeds | `run_id`, `status`, counts | Summary refetch (gauges move) |
| `trust_score` | after a run **and** after Auto-Heal | `overall`, `previous_overall` | Summary refetch → gauge animates |
| `heal` | Auto-Heal finishes | full heal report | Summary refetch; HealPanel outcome list |
| `advisor` | a new AI report is stored | `report_id`, `summary` | Advisor page refresh |
| `fraud` | a scoring pass raises alerts | alert summary | Summary refetch → badge/KPIs |
| `restart` | a restart has cleared state and re-run the pipeline | `artifacts_removed`, `cleared` | Summary refetch → gauges reset to the new run |

Server-side, `api/manager.py` replays the **last 10 events** to any newly connected
client, so a browser opened mid-run still renders a populated activity timeline.

---

## 10. End-to-end flows

### Flow A — First run on an empty system

```
User opens http://localhost:5173
  └─ ThemeProvider (dark) → PipelineProvider → GET /api/summary
       └─ backend has never run → DEMO_SUMMARY, header says "backend unreachable" or zeros
User clicks Pipeline → sets "1,000,000 (0 = full)" → ticks "Run AI ETL Advisor"
  └─ POST /api/pipeline/run {sample_limit:0, run_advisor:true, auto_heal:false, persist:true}
       └─ 202 {job_id:"a1b2…"}  →  useJob starts polling /api/jobs/a1b2… every 1.5s
            ├─ "progress: extracting"      → stage text on screen
            ├─ "progress: validating 10 rules"
            ├─ socket event "trust_score"  → PipelineProvider refetches summary
            ├─ socket event "advisor"      → a report is now available
            └─ status = completed          → onComplete → refetch runs + summary
  └─ Dashboard now shows: Records Processed, Quarantined, gauge, 5 dimensions
  └─ Quarantine page now lists the rejected rows by pattern
  └─ Advisor page now has a report explaining every pattern
```

### Flow B — The Auto-Heal demo (the project's headline narrative)

```
1. Dashboard → HealPanel lists the plan:
      Duplicate Transaction ID   · deduplicate_keep_first        · 992 records   · auto-healable
      Missing Amount             · impute_median_amount          · 1000 records  · auto-healable
      Negative Amount            · abs_amount                    · 1498 records  · auto-healable
      Future Transaction Timestamp · clamp_timestamp             · 1000 records  · auto-healable
      Invalid Account Reference  · drop_or_remap_account         · 1000 records  · needs review
2. Batch trust score shown as  71.7%  →  100.0%
3. Click [⚡ Auto-Heal Pipeline]
4. POST /api/heal {confirm:true} → job_id → useJob polls
5. Socket "heal" + "trust_score" fire; gauge animates to the new value
6. HealPanel renders the outcome report:
      coverage 81.8%  ·  healed 4,490 records  ·  refused 1,000 left for review
7. Settings → Auto-Heal audit trail shows every repair action applied
```

Crucially, **refused patterns stay visible**. The UI never claims 100 % coverage
when a human decision is still required.

### Flow C — Fraud triage

```
User clicks Fraud → [Score transactions]
  └─ POST /api/fraud/score {sample_limit:50000, max_alerts:200} → job
       └─ socket "fraud" → summary refetch → sidebar badge + dashboard KPI update
  └─ Alerts table fills; user filters status=open, min_probability=0.8
  └─ User clicks resolve → POST /api/fraud/alerts/{id}/resolve {status:"reviewing"}
       └─ table + summary refetch (badge count drops)
  └─ Model evaluation card shows recall 85.5% · FPR 5.1% · AUC 0.9755
```

### Flow D — Investigating a bad record

```
Quarantine → click tile "Negative Amount" (filter applied)
  → click a row → Modal opens
      Reason: Negative Amount
      Amount: ₹-4,231.10 · Account: ACC-100482
      "Correct a sign corruption on the amount."
      Raw payload: { "Transaction_ID": "TXN-…", "Amount": "-4231.10", … }
```

### Flow E — Inspecting what was uploaded

```
Datasets page loads
  └─ GET /api/datasets
       ├─ Customers   50,000 rows · 4 cols  · 2.0 MB   (profile computed over all rows)
       ├─ Accounts    75,000 rows · 4 cols  · 2.8 MB
       └─ Transactions 1,000,000 rows · 10 cols · 100.2 MB
            Amount         numeric   · 180 empty (0.09%) · 306 negative in sample
            Location_City  categorical · 190 empty (0.1%)
  └─ "Detected in the raw extract" names Amount + Location_City
  └─ GET /api/pipeline/stages → Trust Score 51.6s (55%), Load 32.6s (35%), …
```

The point of the page is that the numbers on screen are *measured*, not asserted:
row counts come from streaming the file, and the problem columns are the ones the
backend actually found. On a fresh clone where `data/raw/*.csv` is gitignored out,
each card switches to a `missing` badge and explains itself instead of breaking.

### Flow F — Restarting the pipeline

```
Datasets → [⟲ Restart pipeline] → modal
  ├─ row limit: 0 (full)      ├─ run advisor: on
  ├─ auto-heal: off           ├─ persist: on
  ├─ reset store: on          └─ clear documents: on
  → [⟲ Reset and run again]
       └─ POST /api/pipeline/restart
            └─ 200 {job_id}      (or 409 if a job is already running/queued)
                 └─ useJob polls every 1.5s; socket streams each stage
                      Step 0  reset    Deleting generated parquet outputs
                      Step 0  reset    Clearing the relational and document stores
                      1 extract → 2 clean → 3 validate → 4 join →
                      5 trust-score → 6 load → 7 advisor → 8 storage
                 └─ completed → panel lists:
                      removed: data/processed/transactions,
                               data/processed/unified_transactions,
                               data/quarantine/transactions
                      cleared: transactions=5000, quarantine_records=116,
                               trust_scores=2, pipeline_runs=1, ai_reports=1, …
                      fresh run run-4d36920c2645 · 994,001 processed · 5,999 quarantined
```

The **409 guard** is worth noting: `/api/pipeline/restart` refuses while any job is
queued or running, so a restart can never race a run that is mid-write against the
parquet directories it is about to delete. The raw extracts are never in scope —
the reset only ever touches `config.artifact_paths()` plus the derived store tables.

---

## 11. API integration map

All HTTP lives in [`src/services/api.js`](src/services/api.js) — five grouped
clients plus a shared axios instance whose **response interceptor returns
`response.data` directly** and rethrows a normalised `Error` with a `.status`.

| Client | Methods | Called from |
|---|---|---|
| `systemApi` | `health`, `summary`, `logs`, `events`, `settings`, `updateSettings` | `PipelineProvider`, Settings |
| `pipelineApi` | `trigger`, **`restart`**, **`stages`**, `runs`, `runDetail`, `jobs`, `job` | Pipeline (`useJob`), Datasets |
| `datasetApi` | `list`, `detail`, `preview` | Datasets |
| `qualityApi` | `trustScore`, `trustHistory`, `quarantine`, `breakdown`, `advisorReports`, `advisorReport`, `analyze`, `healPlan`, `heal`, `healEvents` | Dashboard, Quarantine, Advisor, Settings |
| `fraudApi` | `alerts`, `alert`, `resolve`, `metrics`, `score` | Fraud |
| `transactionApi` | `list` | Transactions |

Full endpoint documentation (request/response shapes, status codes) is in the
root [`README.md`](../README.md#6-api-reference) and the live Swagger UI at
**http://localhost:8000/docs**.

---

## 12. Design system

### Theme

- **Dark by default.** `ThemeContext` writes `etl-dashboard-theme` to
  `localStorage` and toggles `.dark` on `<html>`; Tailwind is configured with
  `darkMode: "class"`.
- **Monochrome palette.** Neutrals everywhere (`neutral-100…950`). Colour is
  reserved for **meaning only**: emerald = good/success, amber = warning, red =
  danger/critical, sky = ML. Nothing is decorative.
- **Typography.** `Inter` for prose, monospace for every number, id, timestamp and
  raw payload — so digits align column-to-column.
- **Geometry.** Square corners, `1px` hairline borders, generous padding, no
  shadows, no gradients, no rounded pills.

### Reusable component classes (`src/index.css`, `@layer components`)

| Class | Look / use |
|---|---|
| `.card` | The panel container used by every section |
| `.btn` | Solid primary button (inverted monochrome) |
| `.btn-outline` | Secondary / ghost button |
| `.btn-danger` | Red destructive action (Auto-Heal) |
| `.input` | Text, number and select control |
| `.label` | Uppercase micro-label above a field |
| `.table-head` / `.table-cell` | Table styling, so no shared table component is needed |
| `.section-title` | The uppercase heading used inside cards |
| `.code-block` | Dark monospace block for payloads and patch scripts |

### Responsive behaviour

Mobile-first with Tailwind breakpoints: KPI grids go `1 → 2 → 4` columns, the
two-column analysis views stack below `xl`, the sidebar hides below `lg` (mobile
users navigate by URL; the layout stays usable), and charts/tables scroll
horizontally rather than squashing.

---

## 13. Offline / demo mode

The website is designed to **never show a blank or broken page**:

- `PipelineProvider` falls back to `DEMO_SUMMARY` and flips `isDemo` on, which
  renders **"backend unreachable"** in the Dashboard header instead of silent zeros.
- `usePolling` accepts a `fallback` per call site (e.g. `{ items: [] }`), so charts
  and tables render their empty states with an explanation.
- `EmptyState` gives each empty panel a sentence telling you what to do next
  ("Run the pipeline to generate one").
- The `Fraud` page detects `metrics.available === false` and prints the exact
  training command rather than an empty metrics card.

Because the backend itself ships an offline AI provider and SQLite/JSON storage
fallbacks, the whole demo runs with **no API key, no PostgreSQL and no MongoDB** —
ideal for a classroom or offline presentation.

---

## 14. Build and deployment

### Production build

```bash
cd frontend
npm run build        # → frontend/dist/
npm run preview      # serve dist/ locally to verify
```

The build emits static HTML/CSS/JS and has no runtime dependency on Vite or the
proxy — but it **does** need the API reachable at the same origin unless you set
`VITE_API_URL` / `VITE_WS_URL` at build time.

### Recommended production topology

Serve `dist/` from FastAPI (or Nginx) **on the same origin** as the API:

```
https://etl.example.com/            → frontend/dist (static)
https://etl.example.com/api/*        → FastAPI
https://etl.example.com/ws           → FastAPI WebSocket
```

Same-origin serving means you can leave `VITE_API_URL` and `VITE_WS_URL` unset —
the defaults (`""` and `wss://<host>/ws`) are already correct, and the `https`
protocol automatically selects `wss`.

### CI

`.github/workflows/ci.yml` runs the Python syntax checks and the pytest suite, then
`npm ci && npm run build` in this directory, so a broken frontend build fails the
pipeline before merge.

---

## 15. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Dashboard says **"backend unreachable"** | API not running, or wrong port | Start `python -m api.main --port 8000`; check `curl localhost:8000/health` |
| Navbar shows **"offline"** but data loads | WebSocket blocked (proxy/firewall). Polling is still working | Verify the `/ws` proxy entry; check the browser Network → WS tab |
| Everything is zeros | Backend up but the store is empty | Pipeline → **Trigger pipeline run** |
| Charts empty but KPI cards filled | History endpoints have no rows yet | They populate after at least one run |
| **500** (no message) on a polled endpoint while restarting | Historically a read/delete race in the JSON document store — a restart unlinks `ai_reports.jsonl` / `pipeline_logs.jsonl` while `/api/summary` and `/api/logs` were reading them | Fixed; unhandled errors now also return a JSON `detail` naming the failure |
| A run or restart dies partway and the page shows a failed request | You started uvicorn with bare `--reload`, so parquet writes under `data/` restarted the server and killed the in-process job | Use `python -m api.main --reload` |
| Auto-Heal button greyed out | No auto-healable patterns left, or a job is running | Run the pipeline again to produce a quarantine batch |
| **404** on API calls in dev | Vite proxy target port ≠ backend port | Align `vite.config.js` proxy targets with the uvicorn `--port` |
| Fraud page shows "not trained" | No model bundle on disk | `python -m ml.train_fraud_model --sample 400000` |
| Advisor reports show `offline-rule-engine` | No LLM key configured, or provider set to `offline` (this is the intended fallback) | Set `LLM_API_KEY` (and, if you want a provider other than the stored default, `advisor_provider`) in the backend `.env` |

---

## 16. File tree

```
frontend/
├── index.html                 # Vite entry document
├── package.json               # deps + scripts
├── vite.config.js             # dev server + /api, /health, /ws proxy
├── tailwind.config.js         # dark mode, Inter/mono font stacks
├── postcss.config.js
├── README.md                  # ← this file
└── src/
    ├── main.jsx               # ReactDOM root → ThemeProvider → App
    ├── App.jsx                # BrowserRouter, layout route, redirect
    ├── routes.jsx             # the route table (drives Router *and* Sidebar)
    ├── index.css              # Tailwind layers + .card/.btn/.input/… classes
    ├── context/
    │   ├── ThemeContext.jsx   # dark/light + localStorage
    │   └── PipelineContext.jsx# global KPI summary + socket status + refetch
    ├── hooks/
    │   ├── usePolling.js      # interval reads with fallback/isDemo
    │   ├── useJob.js          # poll background jobs to completion
    │   └── useWebSocket.js    # subscribe to the shared socket
    ├── services/
    │   ├── api.js             # axios instance + 5 grouped API clients
    │   └── websocket.js       # single shared socket, auto-reconnect
    ├── utils/
    │   ├── constants.js       # API/WS URLs, NAV_ITEMS, labels, DEMO_SUMMARY
    │   └── helpers.js         # formatters + tone/colour helpers
    ├── components/
    │   ├── layout/            # Navbar · Sidebar · Header · Footer
    │   ├── pipeline/          # StageFlow — the ordered ETL stage diagram
    │   ├── common/            # Loader · StatusBadge · Modal · SearchBar · EmptyState · Meter
    │   ├── cards/             # MetricCard · TrustGauge · IssueCard · HealPanel
    │   ├── charts/            # TrustTrendChart · QuarantineChart · DimensionChart
    │   └── tables/            # QuarantineTable · AlertTable · TransactionTable · RunTable · PreviewTable
    └── pages/
        ├── Dashboard.jsx      # KPIs, trust gauge, Auto-Heal, charts, activity
        ├── Datasets.jsx       # uploads, column profiles, previews, stage flow, restart
        ├── Pipeline.jsx       # trigger/restart runs, live stage flow, run history
        ├── Quarantine.jsx     # pattern breakdown, record table, detail modal
        ├── Advisor.jsx        # report list + diagnosis detail
        ├── Fraud.jsx          # model metrics, feature importances, alert triage
        ├── Transactions.jsx   # searchable, paginated stored rows
        └── Settings.jsx       # preferences, storage health, audit trail, logs
```

---

## Where to go next

| I want to… | Read |
|---|---|
| Understand the whole system (ETL, AI, ML, storage) | [`../README.md`](../README.md) |
| Understand the algorithms, schemas and topology | [`../docs/DESIGN.md`](../docs/DESIGN.md) |
| Explore the API interactively | http://localhost:8000/docs |
| See the design this dashboard was adapted from | [`../reference site/frontend`](../reference%20site/frontend) |

Department of Computer Science & Engineering, **Jyothi Engineering College**,
Cheruthuruthy.
