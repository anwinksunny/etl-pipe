// Same-origin by default: Vite proxies /api and /ws to FastAPI in development.
export const API_BASE_URL = import.meta.env.VITE_API_URL || "";
export const WS_URL =
  import.meta.env.VITE_WS_URL ||
  `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws`;

export const NAV_ITEMS = [
  { path: "/", label: "Dashboard", icon: "dashboard" },
  { path: "/datasets", label: "Datasets", icon: "datasets" },
  { path: "/pipeline", label: "Pipeline", icon: "pipeline" },
  { path: "/quarantine", label: "Quarantine", icon: "quarantine" },
  { path: "/advisor", label: "AI Advisor", icon: "advisor" },
  { path: "/fraud", label: "Fraud Alerts", icon: "fraud" },
  { path: "/transactions", label: "Transactions", icon: "transactions" },
  { path: "/settings", label: "Settings", icon: "settings" },
];

export const STAGE_LABELS = {
  reset: "Reset",
  extract: "Extract",
  clean: "Clean",
  validate: "Validate",
  join: "Join",
  load: "Load",
  "trust-score": "Trust Score",
  measure: "Trust Score", // legacy key used by older CLI runs
  advisor: "AI Advisor",
  heal: "Auto-Heal",
  storage: "Storage",
  fraud: "Fraud Scoring",
};

export const REPAIR_DESCRIPTIONS = {
  deduplicate_keep_first: "Keep the earliest verified row per Transaction_ID.",
  impute_median_amount: "Impute the null amount with the population median.",
  abs_amount: "Correct a sign corruption on the amount.",
  clamp_timestamp: "Clamp a future timestamp to the processing time.",
  fill_unknown_location: "Fill the missing city with the 'Unknown' sentinel.",
  standardise_transaction_type: "Map an unrecognised type onto the approved domain.",
  standardise_status: "Map an unrecognised status onto the approved domain.",
  drop_or_remap_account: "Orphan account reference — needs a human decision.",
  drop_or_reparse_timestamp: "Unparseable timestamp — needs a human decision.",
  reject_record: "Record rejected — needs a human decision.",
};

// Shown only when the backend has not produced a run yet, so the UI is never blank.
export const DEMO_SUMMARY = {
  pipeline: {
    status: "never-run",
    total_records: 0,
    processed_records: 0,
    quarantined_records: 0,
    unified_records: 0,
  },
  trust_score: {
    overall: 0,
    raw_overall: 0,
    clean_overall: 0,
    batch_overall: 0,
    healed_overall: 0,
    batch_completeness: 0,
    batch_validity: 0,
    batch_consistency: 0,
    batch_uniqueness: 0,
    batch_accuracy: 0,
    completeness: 0,
    validity: 0,
    consistency: 0,
    uniqueness: 0,
    accuracy: 0,
    clean_completeness: 0,
    clean_validity: 0,
    clean_consistency: 0,
    clean_uniqueness: 0,
    clean_accuracy: 0,
  },
  quarantine: { total: 0, pending: 0 },
  fraud: { total: 0, open: 0, critical: 0, max_probability: 0 },
  transactions_stored: 0,
  ai_reports: 0,
  quarantine_breakdown: [],
  storage: { sql_backend: "unknown", doc_backend: "unknown" },
};
