import { useCallback, useState } from "react";
import Header from "../components/layout/Header";
import Loader, { RefreshIndicator } from "../components/common/Loader";
import MetricCard from "../components/cards/MetricCard";
import StatusBadge from "../components/common/StatusBadge";
import PreviewTable from "../components/tables/PreviewTable";
import usePolling from "../hooks/usePolling";
import { usePipeline } from "../context/PipelineContext";
import { datasetApi } from "../services/api";
import {
  formatDateTimeShort,
  formatNumber,
} from "../utils/helpers";

const SIMPLE_LABELS = {
  customers: "Customers",
  accounts: "Accounts",
  transactions: "Transactions",
};

const SIMPLE_DESCRIPTIONS = {
  customers: "People and their contact details.",
  accounts: "Bank accounts and who owns them.",
  transactions: "Money moving in and out of accounts.",
};

function Section({ step, title, description, children, first = false }) {
  return (
    <section className={first ? "" : "border-t-2 border-neutral-900 pt-6 dark:border-neutral-100"}>
      <div className="mb-5 flex items-start gap-3">
        <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center border border-neutral-900 bg-neutral-900 font-mono text-sm font-bold text-white shadow-[3px_3px_0_0_#a3a3a3] dark:border-neutral-100 dark:bg-neutral-100 dark:text-neutral-900 dark:shadow-[3px_3px_0_0_#404040]">
          {step}
        </span>
        <div>
          <h2 className="text-xl font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
            {title}
          </h2>
          {description && (
            <p className="mt-1 max-w-3xl text-sm text-neutral-600 dark:text-neutral-300">
              {description}
            </p>
          )}
        </div>
      </div>
      {children}
    </section>
  );
}

function ColumnProfile({ columns = [] }) {
  if (!columns.length) return null;
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">
        <thead>
          <tr>
            <th className="table-head">Column</th>
            <th className="table-head">Data type</th>
          </tr>
        </thead>
        <tbody>
          {columns.map((column) => (
            <tr
              key={column.name}
              className="border-b border-neutral-100 last:border-0 dark:border-neutral-800/60"
            >
              <td className="table-cell whitespace-nowrap font-mono">{column.name}</td>
              <td className="table-cell font-mono text-xs text-neutral-500 dark:text-neutral-400">
                {column.dtype}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DatasetCard({ dataset, expanded, onToggle }) {
  const [showRows, setShowRows] = useState(false);
  const label = SIMPLE_LABELS[dataset.name] || dataset.label;
  const description = SIMPLE_DESCRIPTIONS[dataset.name] || dataset.description;

  return (
    <div className="card cuboid">
      <button
        onClick={onToggle}
        className="flex w-full items-start justify-between gap-4 px-5 py-4 text-left transition-colors hover:bg-neutral-50 dark:hover:bg-neutral-800/40"
      >
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-lg font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
              {label}
            </h3>
            <StatusBadge value={dataset.available === false ? "missing" : "available"} />
          </div>
          <p className="mt-1 text-sm text-neutral-600 dark:text-neutral-300">{description}</p>
          <p className="mt-1 font-mono text-xs text-neutral-500 dark:text-neutral-400">
            {dataset.file}
          </p>
        </div>

        <div className="flex shrink-0 flex-col items-end gap-1 text-right">
          <span className="font-mono text-base font-semibold text-neutral-900 dark:text-neutral-100">
            {formatNumber(dataset.rows)} rows
          </span>
          <span className="font-mono text-xs text-neutral-500 dark:text-neutral-400">
            {dataset.columns} columns · {dataset.size_human}
          </span>
          <span className="text-sm font-semibold text-neutral-600 dark:text-neutral-400">
            {expanded ? "Hide details −" : "Show details +"}
          </span>
        </div>
      </button>

      {expanded && (
        <div className="border-t border-neutral-200 dark:border-neutral-800">
          {dataset.available === false ? (
            <p className="px-5 py-6 text-sm text-red-600 dark:text-red-400">
              {dataset.message}
            </p>
          ) : (
            <>
              <div className="flex flex-wrap gap-x-6 gap-y-1 px-5 py-3 text-sm text-neutral-600 dark:text-neutral-400">
                <span>
                  Key column{" "}
                  <span className="font-mono text-neutral-800 dark:text-neutral-200">
                    {dataset.key}
                  </span>
                </span>
                <span>Last updated {formatDateTimeShort(dataset.modified_at)}</span>
                {dataset.sampled && (
                  <span className="text-amber-600 dark:text-amber-400">
                    Profile based on {formatNumber(dataset.profiled_rows)} rows
                  </span>
                )}
              </div>

              <div className="border-t border-neutral-200 dark:border-neutral-800">
                <p className="px-5 pb-2 pt-4 text-sm font-bold text-neutral-800 dark:text-neutral-200">
                  Column details
                </p>
                <ColumnProfile columns={dataset.column_profile} />
              </div>

              <div className="border-t border-neutral-200 dark:border-neutral-800">
                <button
                  type="button"
                  onClick={() => setShowRows((current) => !current)}
                  className="flex w-full items-center justify-between px-5 py-3 text-left transition-colors hover:bg-neutral-50 dark:hover:bg-neutral-800/40"
                  aria-expanded={showRows}
                >
                  <span className="text-sm font-bold text-neutral-800 dark:text-neutral-200">
                    Sample rows
                  </span>
                  <span className="text-sm font-semibold text-neutral-600 dark:text-neutral-400">
                    {showRows ? "Hide −" : "Show +"}
                  </span>
                </button>
                {showRows && (
                  <PreviewTable
                    columns={dataset.column_names || []}
                    rows={dataset.preview || []}
                    total={dataset.rows}
                    caption={`First ${formatNumber((dataset.preview || []).length)} of ${formatNumber(
                      dataset.rows
                    )} rows from ${dataset.file}`}
                  />
                )}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export default function Datasets() {
  const [expanded, setExpanded] = useState({});
  const { summary } = usePipeline();

  const {
    data: datasets,
    loading,
    refreshing,
    refetch: refetchDatasets,
  } = usePolling(
    useCallback(() => datasetApi.list(), []),
    { interval: 30000, fallback: { items: [], count: 0, total_rows: 0, total_size_human: "—" } }
  );

  const isExpanded = (name) => expanded[name] === true;
  const toggle = (name) => setExpanded((current) => ({ ...current, [name]: !isExpanded(name) }));

  const items = datasets?.items || [];
  const sqlLabel = summary.storage?.sql_backend === "postgres" ? "PostgreSQL" : "SQLite";
  const docLabel = summary.storage?.doc_backend === "mongodb" ? "MongoDB" : "JSON files";

  return (
    <div className="space-y-10 pb-2">
      <Header
        title="Datasets"
        description="The source files that feed the pipeline, what each column contains, and a short preview."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center border border-neutral-300 bg-white px-3 py-1.5 text-sm font-medium text-neutral-700 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-300">
              Warehouse: {sqlLabel} + {docLabel}
            </span>
            {refreshing && <RefreshIndicator label="Updating datasets" />}
            <button className="btn-outline" onClick={() => refetchDatasets()}>
              Refresh
            </button>
          </div>
        }
      />

      <Section
        step="1"
        title="At a glance"
        description="A quick summary of the source files."
        first
      >
        <div className="grid grid-cols-1 gap-6 sm:grid-cols-3">
          <MetricCard
            className="cuboid"
            title="Source files"
            value={formatNumber(datasets?.count || 0)}
            sub="CSV files in data/raw"
            accent="neutral"
            loading={loading}
          />
          <MetricCard
            className="cuboid"
            title="Total rows"
            value={formatNumber(datasets?.total_rows || 0)}
            sub="across all source files"
            accent="success"
            loading={loading}
          />
          <MetricCard
            className="cuboid"
            title="Total size"
            value={datasets?.total_size_human || "—"}
            sub="on disk as CSV"
            accent="neutral"
            loading={loading}
          />
        </div>
      </Section>

      <Section
        step="2"
        title="Source files"
        description={`Open a file to see its column details and sample rows. Pipeline results are saved to ${sqlLabel} and ${docLabel}.`}
      >
        <div className="space-y-4">
          {loading ? (
            <Loader label="Loading source files" />
          ) : (
            items.map((dataset) => (
              <DatasetCard
                key={dataset.name}
                dataset={dataset}
                expanded={isExpanded(dataset.name)}
                onToggle={() => toggle(dataset.name)}
              />
            ))
          )}
          {!loading && !items.length && (
            <p className="card cuboid p-5 text-sm text-neutral-600 dark:text-neutral-400">
              No source files found. Add customers.csv, accounts.csv and transactions.csv to
              <span className="font-mono"> data/raw</span>, then refresh.
            </p>
          )}
        </div>
      </Section>
    </div>
  );
}
