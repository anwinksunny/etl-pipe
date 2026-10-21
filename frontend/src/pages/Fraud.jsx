import { useCallback, useMemo, useState } from "react";
import Header from "../components/layout/Header";
import Loader, { RefreshIndicator } from "../components/common/Loader";
import EmptyState from "../components/common/EmptyState";
import Modal from "../components/common/Modal";
import StatusBadge from "../components/common/StatusBadge";
import MetricCard from "../components/cards/MetricCard";
import FraudAlertTable, { parseReasons } from "../components/tables/FraudAlertTable";
import { PanelTitle, Section } from "../components/common/Section";
import { usePipeline } from "../context/PipelineContext";
import useJob from "../hooks/useJob";
import usePolling from "../hooks/usePolling";
import { fraudApi } from "../services/api";
import {
  formatCurrency,
  formatDate,
  formatDateTimeShort,
  formatNumber,
  formatPercent,
} from "../utils/helpers";

const ALERT_FALLBACK = {
  items: [],
  count: 0,
  summary: { total: 0, open: 0, critical: 0, max_probability: 0 },
};

const METRICS_FALLBACK = { available: false };

export default function Fraud() {
  const {
    summary,
    loading: summaryLoading,
    refetch: refetchSummary,
  } = usePipeline();
  const [statusFilter, setStatusFilter] = useState("open");
  const [minProbability, setMinProbability] = useState(0);
  const [selected, setSelected] = useState(null);
  const [scoreOpen, setScoreOpen] = useState(false);
  const [sampleLimit, setSampleLimit] = useState(50000);
  const [maxAlerts, setMaxAlerts] = useState(200);
  const [updating, setUpdating] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [scoreResult, setScoreResult] = useState(null);

  const {
    data: alertsData,
    loading: alertsLoading,
    refreshing: alertsRefreshing,
    error: alertsError,
    refetch: refetchAlerts,
  } = usePolling(
    useCallback(
      () =>
        fraudApi.alerts({
          limit: 500,
          status: statusFilter || undefined,
          min_probability: minProbability,
        }),
      [statusFilter, minProbability]
    ),
    { interval: 20000, fallback: ALERT_FALLBACK, deps: [statusFilter, minProbability] }
  );

  const {
    data: metrics,
    loading: metricsLoading,
    refreshing: metricsRefreshing,
    error: metricsError,
    refetch: refetchMetrics,
  } = usePolling(useCallback(() => fraudApi.metrics(), []), {
    interval: 60000,
    fallback: METRICS_FALLBACK,
  });

  const { job, running, track } = useJob({
    onComplete: (status) => {
      if (status.status === "failed") {
        setActionError(status.error || "Fraud scoring failed.");
        return;
      }
      setScoreResult(status.result || null);
      refetchAlerts();
      refetchMetrics();
      refetchSummary();
    },
  });

  const fraud = summary.fraud || {};
  const alerts = alertsData?.items || [];
  const test = metrics?.test_metrics || {};
  const targets = metrics?.targets || {};
  const importances = metrics?.feature_importances || [];
  const maxImportance = Math.max(...importances.map((row) => Number(row.importance) || 0), 0.0001);
  const topImportances = importances.slice(0, 7);
  const reasonList = useMemo(() => (selected ? parseReasons(selected.reasons) : []), [selected]);
  const busy = alertsRefreshing || metricsRefreshing;
  const error = actionError || alertsError || metricsError;

  const startScoring = async () => {
    setActionError(null);
    setScoreResult(null);
    try {
      const response = await fraudApi.score({
        sample_limit: Math.max(1, Number(sampleLimit) || 50000),
        max_alerts: Math.max(1, Math.min(5000, Number(maxAlerts) || 200)),
      });
      setScoreOpen(false);
      track(response.job_id);
    } catch (err) {
      setScoreOpen(false);
      setActionError(err.message);
    }
  };

  const updateAlert = async (status) => {
    if (!selected) return;
    setUpdating(true);
    setActionError(null);
    try {
      await fraudApi.resolve(selected.id, status);
      setSelected(null);
      refetchAlerts();
      refetchSummary();
    } catch (err) {
      setActionError(err.message);
    } finally {
      setUpdating(false);
    }
  };

  const refresh = () => {
    refetchAlerts();
    refetchMetrics();
  };

  return (
    <div className="space-y-10 pb-2">
      <Header
        title="Fraud detection"
        description="Model-scored transactions and the highest-risk alerts that need a person's review."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {busy && <RefreshIndicator label="Updating fraud data" />}
            <button className="btn-outline" onClick={refresh}>
              Refresh
            </button>
            <button
              className="btn"
              onClick={() => {
                setActionError(null);
                setScoreOpen(true);
              }}
              disabled={running}
            >
              {running ? "Scoring…" : "Score transactions"}
            </button>
          </div>
        }
      />

      {error && (
        <p className="border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
          {error}
        </p>
      )}

      {job && (
        <div className="border border-neutral-300 bg-white px-4 py-3 text-sm dark:border-neutral-700 dark:bg-neutral-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="font-semibold text-neutral-800 dark:text-neutral-200">
              Fraud scoring · {job.status}
            </p>
            {job.status === "completed" && scoreResult && (
              <span className="text-neutral-500 dark:text-neutral-400">
                {formatNumber(scoreResult.scored_records)} scored ·{" "}
                {formatNumber(scoreResult.flagged_records)} flagged
              </span>
            )}
          </div>
          <p className="mt-1 text-neutral-600 dark:text-neutral-300">
            {job.status === "failed" ? job.error : job.detail}
          </p>
          {job.status === "completed" && scoreResult && (
            <p className="mt-1 text-neutral-600 dark:text-neutral-300">
              {formatNumber(scoreResult.alerts_saved)} alerts saved · mean probability{" "}
              {formatPercent((Number(scoreResult.mean_probability) || 0) * 100, 1)}
            </p>
          )}
        </div>
      )}

      <Section
        step="1"
        title="At a glance"
        description="The live alert queue and the model's highest-risk finding."
        first
      >
        <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard
            className="cuboid"
            title="Open alerts"
            value={formatNumber(fraud.open || 0)}
            sub={`${formatNumber(fraud.total || 0)} alerts recorded`}
            accent={(fraud.open || 0) > 0 ? "danger" : "success"}
            loading={summaryLoading}
          />
          <MetricCard
            className="cuboid"
            title="Critical alerts"
            value={formatNumber(fraud.critical || 0)}
            sub="active alerts in the highest band"
            accent={(fraud.critical || 0) > 0 ? "danger" : "success"}
            loading={summaryLoading}
          />
          <MetricCard
            className="cuboid"
            title="Highest fraud risk"
            value={formatPercent((Number(fraud.max_probability) || 0) * 100, 1)}
            sub="probability of the riskiest alert"
            accent="warning"
            loading={summaryLoading}
          />
          <MetricCard
            className="cuboid"
            title="Alerts shown"
            value={formatNumber(alerts.length)}
            sub={statusFilter ? `${statusFilter} alerts in this view` : "all statuses"}
            accent="neutral"
            loading={alertsLoading}
          />
        </div>
      </Section>

      <Section
        step="2"
        title="Model performance"
        description="Held-out test results and the signals the model relies on most."
      >
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
          <div className="card cuboid p-5 xl:col-span-2">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <PanelTitle hint="Measured on a held-out test split, not on the training rows.">
                Test-set results
              </PanelTitle>
              {metricsRefreshing && <RefreshIndicator label="Updating metrics" />}
            </div>

            {metricsLoading ? (
              <Loader label="Loading model metrics" />
            ) : !metrics?.available ? (
              <EmptyState
                title="No trained model available"
                description="Train the classifier with `python -m ml.train_fraud_model`, then refresh this page."
              />
            ) : (
              <>
                <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
                  <Stat
                    label="Recall"
                    value={formatPercent((Number(test.recall) || 0) * 100, 1)}
                    sub={`target ≥ ${formatPercent((Number(targets.recall_target) || 0.85) * 100, 0)}`}
                    tone={targets.recall_met ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400"}
                  />
                  <Stat
                    label="False-positive rate"
                    value={formatPercent((Number(test.false_positive_rate) || 0) * 100, 1)}
                    sub={`target ≤ ${formatPercent((Number(targets.max_false_positive_rate) || 0.1) * 100, 0)}`}
                    tone={targets.false_positive_rate_met ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400"}
                  />
                  <Stat
                    label="ROC-AUC"
                    value={formatPercent((Number(test.roc_auc) || 0) * 100, 1)}
                    sub="ranking quality"
                  />
                  <Stat
                    label="Precision"
                    value={formatPercent((Number(test.precision) || 0) * 100, 1)}
                    sub="alerts that were true fraud"
                  />
                </div>

                <div className="mt-4 flex flex-wrap items-center gap-2">
                  <TargetBadge met={targets.recall_met} label="Recall target" />
                  <TargetBadge met={targets.false_positive_rate_met} label="Low false-positive target" />
                </div>

                <p className="mt-4 text-sm text-neutral-600 dark:text-neutral-300">
                  {String(metrics.model_kind || "model").replaceAll("_", " ")} · decision threshold{" "}
                  {formatPercent((Number(metrics.threshold) || 0) * 100, 0)} · trained{" "}
                  {formatDate(metrics.trained_at)} · {formatNumber(metrics.test_rows)} test rows
                </p>
              </>
            )}
          </div>

          <div className="card cuboid p-5">
            <PanelTitle hint="Longer bars mean the feature had more influence on the model.">
              Top risk signals
            </PanelTitle>
            {metricsLoading ? (
              <Loader label="Loading risk signals" />
            ) : topImportances.length === 0 ? (
              <p className="text-sm text-neutral-600 dark:text-neutral-300">
                No feature importance data is available.
              </p>
            ) : (
              <div className="space-y-3">
                {topImportances.map((row) => {
                  const importance = Number(row.importance) || 0;
                  return (
                    <div key={row.feature}>
                      <div className="flex items-center justify-between gap-3 text-sm">
                        <span className="text-neutral-700 dark:text-neutral-300">
                          {prettyFeature(row.feature)}
                        </span>
                        <span className="font-mono text-xs text-neutral-500 dark:text-neutral-400">
                          {formatPercent(importance * 100, 1)}
                        </span>
                      </div>
                      <div className="mt-1 h-2 bg-neutral-200 dark:bg-neutral-800">
                        <div
                          className="h-full bg-neutral-900 dark:bg-neutral-100"
                          style={{ width: `${(importance / maxImportance) * 100}%` }}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      </Section>

      <Section
        step="3"
        title="Alert queue"
        description="Open an alert to see every reason the model flagged it, then resolve or dismiss it."
      >
        <div className="card cuboid p-4">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label className="label" htmlFor="fraud-status">
                Status
              </label>
              <select
                id="fraud-status"
                className="input"
                value={statusFilter}
                onChange={(event) => setStatusFilter(event.target.value)}
              >
                <option value="open">open</option>
                <option value="reviewing">reviewing</option>
                <option value="resolved">resolved</option>
                <option value="dismissed">dismissed</option>
                <option value="">all statuses</option>
              </select>
            </div>
            <div>
              <label className="label" htmlFor="fraud-risk">
                Minimum risk
              </label>
              <select
                id="fraud-risk"
                className="input"
                value={minProbability}
                onChange={(event) => setMinProbability(Number(event.target.value))}
              >
                <option value={0}>all alerts</option>
                <option value={0.5}>50% and above</option>
                <option value={0.7}>70% and above</option>
                <option value={0.9}>90% and above</option>
              </select>
            </div>
            <div className="flex items-end">
              <p className="text-sm text-neutral-600 dark:text-neutral-300">
                Showing {formatNumber(alerts.length)} alert{alerts.length === 1 ? "" : "s"}
              </p>
            </div>
          </div>
        </div>

        <div className="card cuboid overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-4 dark:border-neutral-800">
            <h3 className="text-lg font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
              Highest-risk transactions
            </h3>
            {alertsRefreshing && <RefreshIndicator label="Updating alerts" />}
          </div>
          {alertsLoading ? (
            <Loader label="Loading fraud alerts" />
          ) : (
            <FraudAlertTable
              rows={alerts}
              onSelect={(alert) => {
                setActionError(null);
                setSelected(alert);
              }}
            />
          )}
        </div>
      </Section>

      <Modal
        open={Boolean(selected)}
        title="Fraud alert"
        onClose={() => setSelected(null)}
        wide
        footer={
          selected && (
            <div className="flex flex-wrap gap-2">
              <button
                className="btn-outline"
                disabled={updating || selected.status === "reviewing"}
                onClick={() => updateAlert("reviewing")}
              >
                Mark reviewing
              </button>
              <button
                className="btn"
                disabled={updating || selected.status === "resolved"}
                onClick={() => updateAlert("resolved")}
              >
                Resolve
              </button>
              <button
                className="btn-outline"
                disabled={updating || selected.status === "dismissed"}
                onClick={() => updateAlert("dismissed")}
              >
                Dismiss
              </button>
            </div>
          )
        }
      >
        {selected && (
          <div className="space-y-4">
            {actionError && (
              <p className="border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
                {actionError}
              </p>
            )}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <Detail label="Risk band" value={<StatusBadge value={selected.risk_band} kind="risk" />} />
              <Detail
                label="Fraud probability"
                value={formatPercent((Number(selected.fraud_probability) || 0) * 100, 1)}
              />
              <Detail label="Status" value={<StatusBadge value={selected.status} />} />
              <Detail label="Transaction" value={selected.transaction_id} />
              <Detail label="Account" value={selected.account_number} />
              <Detail label="Amount" value={formatCurrency(selected.amount)} />
            </div>

            <div className="border border-neutral-200 p-4 dark:border-neutral-800">
              <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                Why the model flagged it
              </p>
              {reasonList.length === 0 ? (
                <p className="mt-2 text-sm text-neutral-600 dark:text-neutral-300">
                  No reason details were recorded for this alert.
                </p>
              ) : (
                <ul className="mt-2 space-y-1.5 text-sm text-neutral-700 dark:text-neutral-300">
                  {reasonList.map((reason) => (
                    <li key={reason} className="flex gap-2">
                      <span className="text-neutral-400">•</span>
                      <span>{reason}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            <p className="text-sm text-neutral-500 dark:text-neutral-400">
              Created {formatDateTimeShort(selected.created_at)}
              {selected.reviewed_at ? ` · reviewed ${formatDateTimeShort(selected.reviewed_at)}` : ""}
            </p>
          </div>
        )}
      </Modal>

      <Modal
        open={scoreOpen}
        title="Run fraud scoring"
        onClose={() => setScoreOpen(false)}
        footer={
          <>
            <button className="btn-outline" onClick={() => setScoreOpen(false)}>
              Cancel
            </button>
            <button className="btn" onClick={startScoring} disabled={running}>
              Start scoring
            </button>
          </>
        }
      >
        <p className="text-sm text-neutral-600 dark:text-neutral-300">
          Score a sample of transactions with the trained model and add the highest-risk
          findings to the alert queue.
        </p>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label className="label" htmlFor="score-sample">
              Transactions to score
            </label>
            <input
              id="score-sample"
              className="input"
              type="number"
              min="1"
              value={sampleLimit}
              onChange={(event) => setSampleLimit(event.target.value)}
            />
          </div>
          <div>
            <label className="label" htmlFor="score-max-alerts">
              Maximum alerts
            </label>
            <input
              id="score-max-alerts"
              className="input"
              type="number"
              min="1"
              max="5000"
              value={maxAlerts}
              onChange={(event) => setMaxAlerts(event.target.value)}
            />
          </div>
        </div>
        <p className="mt-3 text-sm text-neutral-500 dark:text-neutral-400">
          The scoring job runs in the background; this page updates when it finishes.
        </p>
      </Modal>
    </div>
  );
}

function Stat({ label, value, sub, tone = "text-neutral-900 dark:text-neutral-100" }) {
  return (
    <div className="border border-neutral-200 p-3 dark:border-neutral-800">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
        {label}
      </p>
      <p className={`mt-1 font-mono text-lg font-bold ${tone}`}>{value}</p>
      {sub && <p className="text-xs text-neutral-500 dark:text-neutral-400">{sub}</p>}
    </div>
  );
}

function TargetBadge({ met, label }) {
  return (
    <span
      className={`border px-2 py-1 text-xs font-semibold uppercase tracking-wide ${
        met
          ? "border-emerald-600 text-emerald-700 dark:border-emerald-400 dark:text-emerald-300"
          : "border-red-600 text-red-700 dark:border-red-400 dark:text-red-300"
      }`}
    >
      {label} {met ? "met" : "missed"}
    </span>
  );
}

function Detail({ label, value }) {
  return (
    <div className="border border-neutral-200 p-3 dark:border-neutral-800">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
        {label}
      </p>
      <div className="mt-1 font-mono text-sm font-semibold text-neutral-900 dark:text-neutral-100">
        {value}
      </div>
    </div>
  );
}

function prettyFeature(name) {
  return String(name || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}
