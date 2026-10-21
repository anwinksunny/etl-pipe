import { useCallback, useEffect, useRef, useState } from "react";
import Header from "../components/layout/Header";
import Loader, { RefreshIndicator } from "../components/common/Loader";
import Modal from "../components/common/Modal";
import QuarantineTable from "../components/tables/QuarantineTable";
import MetricCard from "../components/cards/MetricCard";
import StatusBadge from "../components/common/StatusBadge";
import { PanelTitle, Section } from "../components/common/Section";
import { usePipeline } from "../context/PipelineContext";
import usePolling from "../hooks/usePolling";
import useJob from "../hooks/useJob";
import { qualityApi } from "../services/api";
import { REPAIR_DESCRIPTIONS } from "../utils/constants";
import { formatCurrency, formatNumber, prettyJson } from "../utils/helpers";

export default function Quarantine() {
  const { refetch } = usePipeline();
  const [reason, setReason] = useState("");
  const [includeRepaired, setIncludeRepaired] = useState(false);
  const [selected, setSelected] = useState(null);
  const [offset, setOffset] = useState(0);
  const [selectedIds, setSelectedIds] = useState(() => new Set());
  const [healOpen, setHealOpen] = useState(false);
  const [healReport, setHealReport] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [editingRule, setEditingRule] = useState(null);
  const [ruleDraft, setRuleDraft] = useState(null);
  const [ruleSaving, setRuleSaving] = useState(false);
  const [ruleError, setRuleError] = useState(null);
  const [ruleNotice, setRuleNotice] = useState(null);
  const selectAllRef = useRef(null);
  const limit = 50;

  const {
    data: breakdown,
    loading: breakdownLoading,
    refreshing: breakdownRefreshing,
    refetch: refetchBreakdown,
  } = usePolling(
    useCallback(() => qualityApi.breakdown(), []),
    { interval: 15000, fallback: { items: [], total: 0, pending: 0 } }
  );

  const {
    data: records,
    loading: recordsLoading,
    refreshing: recordsRefreshing,
    refetch: refetchRecords,
  } = usePolling(
    useCallback(
      () =>
        qualityApi.quarantine({
          limit,
          offset,
          reason: reason || undefined,
          include_repaired: includeRepaired,
        }),
      [reason, includeRepaired, offset]
    ),
    {
      interval: 20000,
      fallback: { items: [], total: 0 },
      deps: [reason, includeRepaired, offset],
    }
  );

  const {
    data: rulesData,
    loading: rulesLoading,
    refreshing: rulesRefreshing,
    refetch: refetchRules,
  } = usePolling(
    useCallback(() => qualityApi.rules(), []),
    { interval: 60000, fallback: { items: [] } }
  );

  const { job: healJob, running: healing, track } = useJob({
    onComplete: (status) => {
      if (status.status === "failed") {
        setActionError(status.error || "Auto-Heal failed.");
        return;
      }
      setHealReport(status.result || null);
      setSelectedIds(new Set());
      refetchRecords();
      refetchBreakdown();
      refetch();
    },
  });

  const items = breakdown?.items || [];
  const rules = rulesData?.items || [];
  const enforcedRules = rules.filter((rule) => rule.enabled).length;
  const rows = records?.items || [];
  const total = records?.total ?? 0;
  const recordsShown = rows.length;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.max(Math.ceil(total / limit), 1);
  const pageIds = rows.map((row) => row.Transaction_ID).filter(Boolean);
  const allPageSelected = pageIds.length > 0 && pageIds.every((id) => selectedIds.has(id));
  const somePageSelected = pageIds.some((id) => selectedIds.has(id)) && !allPageSelected;

  useEffect(() => {
    setOffset(0);
    setSelectedIds(new Set());
  }, [reason, includeRepaired]);

  useEffect(() => {
    if (selectAllRef.current) selectAllRef.current.indeterminate = somePageSelected;
  }, [somePageSelected]);

  useEffect(() => {
    if (total > 0 && offset >= total) {
      setOffset(Math.max(0, Math.floor((total - 1) / limit) * limit));
    }
  }, [total, offset, limit]);

  const toggleRow = (transactionId) => {
    if (!transactionId) return;
    setSelectedIds((current) => {
      const next = new Set(current);
      if (next.has(transactionId)) next.delete(transactionId);
      else next.add(transactionId);
      return next;
    });
  };

  const toggleAll = () => {
    setSelectedIds((current) => {
      const next = new Set(current);
      if (pageIds.every((id) => next.has(id))) {
        pageIds.forEach((id) => next.delete(id));
      } else {
        pageIds.forEach((id) => next.add(id));
      }
      return next;
    });
  };

  const healSelected = async () => {
    setActionError(null);
    try {
      const response = await qualityApi.heal({
        transaction_ids: [...selectedIds],
        confirm: true,
      });
      setHealOpen(false);
      track(response.job_id);
    } catch (err) {
      setActionError(err.message);
    }
  };

  const handleReason = (value) => {
    setReason(value);
    setOffset(0);
    setSelectedIds(new Set());
  };

  const openRuleEditor = (rule) => {
    setRuleError(null);
    setRuleNotice(null);
    setEditingRule(rule);
    setRuleDraft({
      description: rule.description,
      severity: rule.severity,
      auto_healable: rule.auto_healable,
      enabled: rule.enabled,
    });
  };

  const closeRuleEditor = () => {
    if (ruleSaving) return;
    setEditingRule(null);
    setRuleDraft(null);
    setRuleError(null);
  };

  const updateRuleDraft = (key, value) => {
    setRuleDraft((current) => (current ? { ...current, [key]: value } : current));
  };

  const saveRule = async () => {
    if (!editingRule || !ruleDraft) return;
    if (!ruleDraft.description.trim()) {
      setRuleError("Description cannot be blank.");
      return;
    }
    setRuleSaving(true);
    setRuleError(null);
    try {
      await qualityApi.updateRule(editingRule.reason, {
        ...ruleDraft,
        description: ruleDraft.description.trim(),
      });
      setRuleNotice(
        `Saved “${editingRule.reason}”. The change applies to the next pipeline run.`
      );
      setEditingRule(null);
      setRuleDraft(null);
      await refetchRules();
    } catch (err) {
      setRuleError(err.message);
    } finally {
      setRuleSaving(false);
    }
  };

  const resetRule = async () => {
    if (!editingRule) return;
    setRuleSaving(true);
    setRuleError(null);
    try {
      await qualityApi.resetRule(editingRule.reason);
      setRuleNotice(`Restored the default for “${editingRule.reason}”.`);
      setEditingRule(null);
      setRuleDraft(null);
      await refetchRules();
    } catch (err) {
      setRuleError(err.message);
    } finally {
      setRuleSaving(false);
    }
  };

  return (
    <div className="space-y-10 pb-2">
      <Header
        title="Quarantine"
        description="Rows that failed a data rule are held here instead of being silently dropped."
        actions={
          <button
            className="btn-outline"
            onClick={() => {
              refetchRecords();
              refetch();
            }}
          >
            Refresh
          </button>
        }
      />

      {actionError && (
        <p className="border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
          {actionError}
        </p>
      )}
      {healing && (
        <p className="border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
          Healing {formatNumber(selectedIds.size)} selected record(s)… {healJob?.detail || "working"}
        </p>
      )}
      {healReport && !healing && (
        <p className="border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">
          Last selected repair fixed {formatNumber(healReport.healed_records)} row(s)
          {Number(healReport.refused_records) > 0
            ? `; ${formatNumber(healReport.refused_records)} still need a person to review`
            : ""}
          .
        </p>
      )}

      <Section step="1" title="At a glance" description="How much data was held back and how much still needs a person." first>
        <div className="grid grid-cols-1 gap-6 sm:grid-cols-3">
          <MetricCard
            className="cuboid"
            title="Held-back rows"
            value={formatNumber(breakdown?.total || 0)}
            sub="records currently in quarantine"
            accent="warning"
            loading={breakdownLoading}
          />
          <MetricCard
            className="cuboid"
            title="Still need review"
            value={formatNumber(breakdown?.pending || 0)}
            sub="not fixed automatically"
            accent="danger"
            loading={breakdownLoading}
          />
          <MetricCard
            className="cuboid"
            title="Error types"
            value={formatNumber(items.length)}
            sub="different rules were triggered"
            accent="neutral"
            loading={breakdownLoading}
          />
        </div>
      </Section>

      <Section
        step="2"
        title="Why rows were held back"
        description="Each tile is one error pattern. Click it to show only those rows."
      >
        <div className="card cuboid p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <PanelTitle hint={`${items.length} error pattern${items.length === 1 ? "" : "s"} found in the current batch.`}>
              Error patterns
            </PanelTitle>
            {breakdownRefreshing && <RefreshIndicator label="Updating patterns" />}
          </div>

          {breakdownLoading ? (
            <Loader label="Loading error patterns" />
          ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {items.map((row) => {
              const active = reason === row.reason;
              const pending = Number(row.total) - Number(row.repaired || 0);
              return (
                <button
                  key={row.reason}
                  type="button"
                  aria-pressed={active}
                  onClick={() => handleReason(active ? "" : row.reason)}
                  className={`border-2 px-4 py-3 text-left transition-colors ${
                    active
                      ? "border-neutral-900 bg-neutral-900 text-white dark:border-neutral-100 dark:bg-neutral-100 dark:text-neutral-900"
                      : "border-neutral-300 bg-white hover:border-neutral-900 dark:border-neutral-700 dark:bg-neutral-900 dark:hover:border-neutral-100"
                  }`}
                >
                  <span className="block text-sm font-semibold">{row.reason}</span>
                  <span className={`mt-1 block text-sm ${active ? "opacity-80" : "text-neutral-600 dark:text-neutral-400"}`}>
                    {formatNumber(row.total)} held · {formatNumber(pending)} still need review
                  </span>
                </button>
              );
            })}
            {items.length === 0 && (
              <p className="text-sm text-neutral-600 dark:text-neutral-400">
                No rows are currently held back.
              </p>
            )}
          </div>
          )}

          {reason && (
            <button className="btn-outline mt-4" onClick={() => handleReason("")}>
              Show all error types
            </button>
          )}
        </div>
      </Section>

      <Section
        step="3"
        title="Quarantine rules"
        description="The business rules evaluated by the pipeline. Edit a rule to change how it is described, prioritised, healed, or whether it is enforced at all."
      >
        <div className="card cuboid p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <PanelTitle
              hint={`${rules.length} rules in the catalogue · ${enforcedRules} currently enforced.`}
            >
              Rule catalogue
            </PanelTitle>
            {rulesRefreshing && <RefreshIndicator label="Updating rules" />}
          </div>

          {ruleNotice && (
            <p className="mb-4 border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">
              {ruleNotice}
            </p>
          )}

          {rulesLoading ? (
            <Loader label="Loading quarantine rules" />
          ) : (
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
              {rules.map((rule) => (
                <div
                  key={rule.reason}
                  className={`border-2 p-4 ${
                    rule.enabled
                      ? "border-neutral-300 bg-white dark:border-neutral-700 dark:bg-neutral-900"
                      : "border-dashed border-neutral-300 bg-neutral-50 opacity-75 dark:border-neutral-700 dark:bg-neutral-950"
                  }`}
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h3 className="text-sm font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
                        {rule.reason}
                      </h3>
                      <p className="mt-1 text-xs uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                        {rule.column} · {rule.category}
                      </p>
                    </div>
                    <StatusBadge value={rule.severity} kind="severity" />
                  </div>

                  <p className="mt-2 text-sm text-neutral-700 dark:text-neutral-300">
                    {rule.description}
                  </p>

                  <div className="mt-3 flex flex-wrap gap-2 text-xs font-semibold uppercase tracking-wide">
                    <span
                      className={`border px-2 py-0.5 ${
                        rule.enabled
                          ? "border-emerald-600 bg-emerald-50 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200"
                          : "border-neutral-400 bg-neutral-100 text-neutral-600 dark:bg-neutral-900 dark:text-neutral-300"
                      }`}
                    >
                      {rule.enabled ? "Enforced" : "Disabled"}
                    </span>
                    <span className="border border-neutral-300 px-2 py-0.5 text-neutral-600 dark:border-neutral-700 dark:text-neutral-300">
                      {rule.auto_healable ? "Auto-heal allowed" : "Manual review"}
                    </span>
                    {rule.customized && (
                      <span className="border border-amber-500 bg-amber-50 px-2 py-0.5 text-amber-800 dark:bg-amber-950 dark:text-amber-200">
                        Customised
                      </span>
                    )}
                  </div>

                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-neutral-200 pt-3 dark:border-neutral-800">
                    <code className="text-xs text-neutral-500 dark:text-neutral-400">
                      {rule.repair}
                    </code>
                    <button
                      className="btn-outline px-2 py-1 text-xs"
                      onClick={() => openRuleEditor(rule)}
                    >
                      Edit rule
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </Section>

      <Section
        step="4"
        title="Held-back records"
        description="Open a row to see why it failed and what would fix it."
      >
        <div className="card cuboid overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-4 dark:border-neutral-800">
            <div>
              <h3 className="text-lg font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
                {reason ? `Showing “${reason}”` : "All held-back rows"}
              </h3>
              <p className="mt-1 flex flex-wrap items-center gap-2 text-sm text-neutral-600 dark:text-neutral-300">
                {formatNumber(recordsShown)} of {formatNumber(total)} row
                {total === 1 ? "" : "s"} shown
                {recordsRefreshing && <RefreshIndicator label="Updating rows" />}
              </p>
            </div>
            <label className="flex items-center gap-2 text-sm text-neutral-700 dark:text-neutral-300">
              <input
                type="checkbox"
                checked={includeRepaired}
                onChange={(event) => setIncludeRepaired(event.target.checked)}
              />
              Also show repaired rows
            </label>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-3 dark:border-neutral-800">
            <label className="flex items-center gap-2 text-sm font-medium text-neutral-700 dark:text-neutral-300">
              <input
                ref={selectAllRef}
                type="checkbox"
                checked={allPageSelected}
                onChange={toggleAll}
                disabled={recordsLoading || rows.length === 0 || healing}
              />
              Select all on this page
              {selectedIds.size > 0 && (
                <span className="font-normal text-neutral-500 dark:text-neutral-400">
                  · {formatNumber(selectedIds.size)} selected
                </span>
              )}
            </label>
            <div className="flex flex-wrap items-center gap-2">
              {selectedIds.size > 0 && (
                <button
                  className="btn-outline px-2 py-1 text-xs"
                  onClick={() => setSelectedIds(new Set())}
                  disabled={healing}
                >
                  Clear selection
                </button>
              )}
              <button
                className="btn"
                onClick={() => {
                  setActionError(null);
                  setHealOpen(true);
                }}
                disabled={selectedIds.size === 0 || healing}
              >
                {healing ? "Healing selected…" : "Auto-Heal Selected"}
              </button>
            </div>
          </div>

          {recordsLoading ? (
            <Loader label="Loading held-back rows" />
          ) : (
            <QuarantineTable
              rows={rows}
              onSelect={setSelected}
              selectedIds={selectedIds}
              onToggle={toggleRow}
              disabled={healing}
            />
          )}

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-neutral-200 px-5 py-3 text-xs text-neutral-500 dark:border-neutral-800 dark:text-neutral-400">
            <span>
              Page {page} of {pages}
            </span>
            <div className="flex gap-2">
              <button
                className="btn-outline px-2 py-1 text-xs"
                disabled={offset === 0 || healing}
                onClick={() => setOffset(Math.max(offset - limit, 0))}
              >
                Previous
              </button>
              <button
                className="btn-outline px-2 py-1 text-xs"
                disabled={offset + limit >= total || healing}
                onClick={() => setOffset(offset + limit)}
              >
                Next
              </button>
            </div>
          </div>
        </div>
      </Section>

      <Modal
        open={Boolean(editingRule)}
        title={editingRule ? `Edit rule: ${editingRule.reason}` : "Edit quarantine rule"}
        onClose={closeRuleEditor}
      >
        {editingRule && ruleDraft && (
          <div className="space-y-4">
            {ruleError && (
              <p className="border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
                {ruleError}
              </p>
            )}

            <div>
              <label className="label" htmlFor="rule-description">
                Description
              </label>
              <textarea
                id="rule-description"
                className="input"
                rows="3"
                value={ruleDraft.description}
                onChange={(event) => updateRuleDraft("description", event.target.value)}
              />
            </div>

            <div>
              <label className="label" htmlFor="rule-severity">
                Severity
              </label>
              <select
                id="rule-severity"
                className="input"
                value={ruleDraft.severity}
                onChange={(event) => updateRuleDraft("severity", event.target.value)}
              >
                <option value="low">low</option>
                <option value="medium">medium</option>
                <option value="high">high</option>
              </select>
            </div>

            <div className="space-y-2 border border-neutral-200 p-3 dark:border-neutral-800">
              <label className="flex items-center justify-between gap-3 text-sm">
                <span className="text-neutral-700 dark:text-neutral-300">
                  Enforce this rule during validation
                </span>
                <input
                  type="checkbox"
                  checked={Boolean(ruleDraft.enabled)}
                  onChange={(event) => updateRuleDraft("enabled", event.target.checked)}
                />
              </label>
              <label className="flex items-center justify-between gap-3 text-sm">
                <span className="text-neutral-700 dark:text-neutral-300">
                  Allow Auto-Heal to fix this pattern
                </span>
                <input
                  type="checkbox"
                  checked={Boolean(ruleDraft.auto_healable)}
                  onChange={(event) =>
                    updateRuleDraft("auto_healable", event.target.checked)
                  }
                />
              </label>
            </div>

            <p className="text-xs text-neutral-500 dark:text-neutral-400">
              Changes affect the next validation run. Existing quarantined rows keep the
              reason they were recorded with. Disabling a rule stops it from holding back
              new rows.
            </p>

            <div className="flex flex-wrap items-center gap-3 border-t border-neutral-200 pt-4 dark:border-neutral-800">
              <button className="btn" onClick={saveRule} disabled={ruleSaving}>
                {ruleSaving ? "Saving…" : "Save rule"}
              </button>
              {editingRule.customized && (
                <button className="btn-outline" onClick={resetRule} disabled={ruleSaving}>
                  Reset to default
                </button>
              )}
              <button className="btn-outline" onClick={closeRuleEditor} disabled={ruleSaving}>
                Cancel
              </button>
            </div>
          </div>
        )}
      </Modal>

      <Modal
        open={healOpen}
        title="Auto-Heal selected records"
        onClose={() => (healing ? undefined : setHealOpen(false))}
      >
        <div className="space-y-4">
          <p className="text-sm text-neutral-700 dark:text-neutral-300">
            Heal {formatNumber(selectedIds.size)} selected record(s)? Only approved repairs
            are applied; records that need a person stay in quarantine.
          </p>
          {actionError && (
            <p className="border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
              {actionError}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3 border-t border-neutral-200 pt-4 dark:border-neutral-800">
            <button className="btn-danger" onClick={healSelected} disabled={healing}>
              {healing ? "Healing…" : "Auto-Heal Selected"}
            </button>
            <button
              className="btn-outline"
              onClick={() => setHealOpen(false)}
              disabled={healing}
            >
              Cancel
            </button>
          </div>
        </div>
      </Modal>

      <Modal
        open={Boolean(selected)}
        title="Held-back record"
        onClose={() => setSelected(null)}
        wide
      >
        {selected && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Detail label="Transaction" value={selected.Transaction_ID || "—"} />
              <Detail label="Account" value={selected.Account_Number || "—"} />
              <Detail label="Amount" value={formatCurrency(selected.Amount)} />
              <Detail
                label="Status"
                value={selected.repaired ? "Fixed" : "Needs review"}
              />
            </div>

            <div className="border border-neutral-200 p-4 dark:border-neutral-800">
              <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
                Why it was held back
              </p>
              <p className="mt-1 text-sm font-semibold text-neutral-900 dark:text-neutral-100">
                {selected.Quarantine_Reason}
              </p>
              {REPAIR_DESCRIPTIONS[selected.repair_action] && (
                <p className="mt-2 text-sm text-neutral-600 dark:text-neutral-400">
                  {REPAIR_DESCRIPTIONS[selected.repair_action]}
                </p>
              )}
            </div>

            <details className="border border-neutral-200 p-4 dark:border-neutral-800">
              <summary className="cursor-pointer text-sm font-semibold text-neutral-800 dark:text-neutral-200">
                Show the raw record
              </summary>
              <pre className="code-block mt-3">{prettyJson(safeParse(selected.payload))}</pre>
            </details>
          </div>
        )}
      </Modal>
    </div>
  );
}

function Detail({ label, value }) {
  return (
    <div className="border border-neutral-200 p-3 dark:border-neutral-800">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
        {label}
      </p>
      <p className="mt-1 font-mono text-sm font-semibold text-neutral-900 dark:text-neutral-100">
        {value}
      </p>
    </div>
  );
}

function safeParse(value) {
  if (!value) return {};
  try {
    return JSON.parse(value);
  } catch {
    return { raw: String(value) };
  }
}
