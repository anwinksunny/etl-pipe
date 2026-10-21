import { useCallback } from "react";
import Header from "../components/layout/Header";
import Loader, { RefreshIndicator } from "../components/common/Loader";
import Meter from "../components/common/Meter";
import MetricCard from "../components/cards/MetricCard";
import TrustGauge from "../components/cards/TrustGauge";
import QuarantineChart from "../components/charts/QuarantineChart";
import TrustTrendChart from "../components/charts/TrustTrendChart";
import { usePipeline } from "../context/PipelineContext";
import usePolling from "../hooks/usePolling";
import { qualityApi } from "../services/api";
import { Section, PanelTitle } from "../components/common/Section";
import {
  formatNumber,
  formatPercent,
  timeAgo,
} from "../utils/helpers";

const DIMENSION_KEYS = {
  Completeness: "completeness",
  Validity: "validity",
  Consistency: "consistency",
  Uniqueness: "uniqueness",
  Accuracy: "accuracy",
};

export default function Dashboard() {
  const {
    summary,
    loading: summaryLoading,
    refreshing: summaryRefreshing,
    wsStatus,
    lastMessage,
    isDemo,
  } = usePipeline();

  const {
    data: history,
    loading: historyLoading,
    refreshing: historyRefreshing,
  } = usePolling(
    useCallback(() => qualityApi.trustHistory({ limit: 60 }), []),
    { interval: 15000, fallback: { items: [] } }
  );

  const {
    data: breakdown,
    loading: breakdownLoading,
    refreshing: breakdownRefreshing,
  } = usePolling(
    useCallback(() => qualityApi.breakdown(), []),
    { interval: 15000, fallback: { items: [] } }
  );

  const trust = summary.trust_score || {};
  const pipeline = summary.pipeline || {};
  const fraud = summary.fraud || {};

  const dimensionScores = Object.fromEntries(
    Object.entries(DIMENSION_KEYS).map(([label, key]) => [label, trust[key] || 0])
  );

  const batchDimensionKeys = {
    Completeness: "batch_completeness",
    Validity: "batch_validity",
    Consistency: "batch_consistency",
    Uniqueness: "batch_uniqueness",
    Accuracy: "batch_accuracy",
  };
  const batchDimensionScores = Object.fromEntries(
    Object.entries(batchDimensionKeys).map(([label, key]) => [label, trust[key] || 0])
  );

  const events = (history?.items || []).filter((row) => row.stage === "raw");

  const sqlLabel = summary.storage?.sql_backend === "postgres" ? "PostgreSQL" : "SQLite";
  const docLabel = summary.storage?.doc_backend === "mongodb" ? "MongoDB" : "JSON files";

  const connectionLabel = isDemo
    ? "Backend offline · showing saved values"
    : wsStatus === "connected"
      ? "Live · updates on"
      : "Live · updates paused";

  return (
    <div className="space-y-10 pb-2">
      <Header
        title="Dashboard"
        description="A live, plain-English view of the banking data pipeline: what was processed, how clean it is, and what still needs a person."
        actions={
          <div className="flex flex-wrap items-center gap-3">
            {summaryRefreshing && <RefreshIndicator label="Updating dashboard" />}
            <span className="inline-flex flex-wrap items-center gap-2 border border-neutral-300 bg-white px-3 py-1.5 text-sm font-medium text-neutral-700 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-300">
              <span
                className={`h-2 w-2 rounded-full ${
                  isDemo ? "bg-amber-500" : wsStatus === "connected" ? "bg-emerald-500" : "bg-neutral-400"
                }`}
              />
              {connectionLabel}
              {lastMessage ? ` · updated ${timeAgo(lastMessage.sent_at)}` : ""}
            </span>
          </div>
        }
      />

      <Section
        step="1"
        title="At a glance"
        description="The four numbers to check first."
        first
      >
        <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard
            className="cuboid"
            title="Rows processed"
            value={formatNumber(pipeline.processed_records)}
            sub={`out of ${formatNumber(pipeline.total_records)} rows read from the source`}
            accent="success"
            loading={summaryLoading}
          />
          <MetricCard
            className="cuboid"
            title="Rows held back"
            value={formatNumber(pipeline.quarantined_records)}
            sub={`${formatNumber(summary.quarantine?.pending || 0)} still need review`}
            accent={pipeline.quarantined_records > 0 ? "warning" : "neutral"}
            loading={summaryLoading}
          />
          <MetricCard
            className="cuboid"
            title="Clean joined rows"
            value={formatNumber(pipeline.unified_records)}
            sub="ready for reports and analysis"
            accent="neutral"
            loading={summaryLoading}
          />
          <MetricCard
            className="cuboid"
            title="Fraud alerts"
            value={formatNumber(fraud.open)}
            sub={`highest risk score ${formatPercent((fraud.max_probability || 0) * 100, 1)}`}
            accent={fraud.open > 0 ? "danger" : "success"}
            loading={summaryLoading}
          />
        </div>
      </Section>

      <Section
        step="2"
        title="Data quality"
        description="The raw dataset score, the five checks behind it, and what cleaning and repair achieved."
      >
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
          <div className="card cuboid p-5 xl:col-span-2">
            <PanelTitle hint="Scored on the source extracts before any cleaning or type coercion.">
              Raw source trust score
            </PanelTitle>
            <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
              <div className="flex flex-col items-center justify-center">
                <TrustGauge
                  score={trust.overall}
                  compareTo={trust.clean_overall}
                  label="Raw source trust score"
                  sub="Target 90% or higher before cleaning"
                />
                <div className="mt-4 grid w-full grid-cols-2 gap-3">
                  <div className="border border-neutral-200 p-3 dark:border-neutral-800">
                    <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                      Clean data score
                    </p>
                    <p className="mt-1 font-mono text-lg font-bold text-neutral-900 dark:text-neutral-100">
                      {formatPercent(trust.clean_overall)}
                    </p>
                    <p className="text-xs text-neutral-500 dark:text-neutral-400">after cleaning</p>
                  </div>
                  <div className="border border-neutral-200 p-3 dark:border-neutral-800">
                    <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                      After repair
                    </p>
                    <p className="mt-1 font-mono text-lg font-bold text-neutral-900 dark:text-neutral-100">
                      {trust.healed_overall ? formatPercent(trust.healed_overall) : "—"}
                    </p>
                    <p className="text-xs text-neutral-500 dark:text-neutral-400">
                      {trust.healed_overall ? "held-back rows only" : "no repair recorded"}
                    </p>
                  </div>
                </div>
              </div>
              <div>
                <p className="mb-3 text-sm font-semibold text-neutral-700 dark:text-neutral-300">
                  Checks on raw data
                </p>
                <div className="space-y-3">
                  {Object.keys(DIMENSION_KEYS).map((label) => (
                    <Meter key={label} label={label} value={dimensionScores[label]} />
                  ))}
                </div>
              </div>
            </div>
          </div>

          <div className="card cuboid p-5">
            <PanelTitle hint="A short summary of the most recent run.">
              Pipeline status
            </PanelTitle>
            <dl className="space-y-3 text-sm">
              <div className="flex justify-between gap-3">
                <dt className="text-neutral-600 dark:text-neutral-400">Status</dt>
                <dd className="font-medium text-neutral-800 dark:text-neutral-200">{pipeline.status}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-neutral-600 dark:text-neutral-400">Run time</dt>
                <dd className="font-mono text-xs text-neutral-800 dark:text-neutral-200">
                  {pipeline.duration_seconds ?? "—"}s
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-neutral-600 dark:text-neutral-400">Transactions saved</dt>
                <dd className="font-mono text-xs text-neutral-800 dark:text-neutral-200">
                  {formatNumber(summary.transactions_stored)}
                </dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-neutral-600 dark:text-neutral-400">SQL database</dt>
                <dd className="font-mono text-xs text-neutral-800 dark:text-neutral-200">{sqlLabel}</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-neutral-600 dark:text-neutral-400">Document store</dt>
                <dd className="font-mono text-xs text-neutral-800 dark:text-neutral-200">{docLabel}</dd>
              </div>
            </dl>
          </div>
        </div>
      </Section>

      <Section
        step="3"
        title="Rejected rows"
        description="Rows the pipeline set aside, why they failed, and how clean they are."
      >
        <div className="space-y-6">
          <div className="card cuboid p-5">
            <PanelTitle hint="The same five checks, applied only to rows that were held back.">
              Quality of rejected rows
            </PanelTitle>
            <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
              <div className="flex flex-col items-center justify-center">
                <TrustGauge
                  score={trust.batch_overall}
                  compareTo={trust.overall}
                  label="Rejected rows trust score"
                  sub={`${formatNumber(summary.quarantine?.pending || 0)} rows still need review · target 90% or higher`}
                />
                <p className="mt-3 text-center text-sm text-neutral-600 dark:text-neutral-400">
                  The faint arc is the overall score after these rows were removed
                  {trust.batch_recorded_at ? ` · measured ${timeAgo(trust.batch_recorded_at)}` : ""}
                </p>
              </div>
              <div>
                <p className="mb-3 text-sm font-semibold text-neutral-700 dark:text-neutral-300">
                  Checks on rejected rows
                </p>
                <div className="space-y-3">
                  {Object.keys(batchDimensionKeys).map((label) => (
                    <Meter key={label} label={label} value={batchDimensionScores[label]} />
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>
      </Section>

      <Section
        step="4"
        title="Trends"
        description="How data quality is changing over time."
      >
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
          <div className="card cuboid p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <PanelTitle hint="Each bar is an error type. Red is still waiting; green is fixed.">
                Why rows were held back
              </PanelTitle>
              {breakdownRefreshing && <RefreshIndicator label="Updating chart" />}
            </div>
            {breakdownLoading ? (
              <Loader label="Loading error breakdown" />
            ) : (
              <QuarantineChart data={breakdown?.items || []} />
            )}
          </div>
          <div className="card cuboid p-5">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <PanelTitle hint="The line shows how the raw source score changes after each run.">
                Raw source score over time
              </PanelTitle>
              {historyRefreshing && <RefreshIndicator label="Updating chart" />}
            </div>
            {historyLoading ? (
              <Loader label="Loading trust history" />
            ) : (
              <TrustTrendChart data={events} />
            )}
          </div>
        </div>
      </Section>
    </div>
  );
}
