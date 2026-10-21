import { useCallback, useEffect, useRef, useState } from "react";
import Header from "../components/layout/Header";
import Loader, { RefreshIndicator } from "../components/common/Loader";
import EmptyState from "../components/common/EmptyState";
import StatusBadge from "../components/common/StatusBadge";
import IssueCard from "../components/cards/IssueCard";
import HealPanel from "../components/cards/HealPanel";
import { PanelTitle, Section } from "../components/common/Section";
import { usePipeline } from "../context/PipelineContext";
import usePolling from "../hooks/usePolling";
import useJob from "../hooks/useJob";
import { qualityApi } from "../services/api";
import { formatDateTimeShort, formatNumber, formatPercent } from "../utils/helpers";

export default function Advisor() {
  const { summary, refetch: refetchSummary } = usePipeline();
  const fixReasonRef = useRef(null);
  const [selectedId, setSelectedId] = useState(null);
  const [report, setReport] = useState(null);
  const [reportLoading, setReportLoading] = useState(true);
  const [healReport, setHealReport] = useState(null);
  const [lastFixReason, setLastFixReason] = useState(null);
  const [fixingReason, setFixingReason] = useState(null);
  const [fixedReasons, setFixedReasons] = useState(() => new Set());
  const [error, setError] = useState(null);

  const {
    data: reports,
    loading: reportsLoading,
    refreshing: reportsRefreshing,
    refetch,
  } = usePolling(
    useCallback(() => qualityApi.advisorReports({ limit: 25 }), []),
    { interval: 20000, fallback: { items: [] } }
  );

  const {
    data: plan,
    loading: planLoading,
    isDemo: planIsDemo,
    refetch: refetchPlan,
  } = usePolling(useCallback(() => qualityApi.healPlan(), []), {
    interval: 20000,
    fallback: { plan: [], auto_healable_records: 0 },
  });

  const items = reports?.items || [];
  const trust = summary.trust_score || {};
  const planByReason = new Map((plan?.plan || []).map((step) => [step.reason, step]));
  const planReady = !planLoading && !planIsDemo;

  useEffect(() => {
    if (!selectedId && items.length) setSelectedId(items[0].report_id);
  }, [items, selectedId]);

  useEffect(() => {
    if (!selectedId) {
      setReportLoading(false);
      return;
    }
    let cancelled = false;
    setReport(null);
    setReportLoading(true);
    setError(null);
    qualityApi
      .advisorReport(selectedId)
      .then((data) => {
        if (!cancelled) setReport(data);
      })
      .catch((err) => {
        if (!cancelled) setError(err.message);
      })
      .finally(() => {
        if (!cancelled) setReportLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId]);

  const { job, running: analyzing, track: trackAnalyze } = useJob({
    onComplete: (status) => {
      if (status.status === "failed") {
        setError(status.error);
        return;
      }
      refetch();
      refetchPlan();
      if (status.result?.report_id) setSelectedId(status.result.report_id);
    },
  });

  const { job: healJob, running: healing, track: trackHeal } = useJob({
    onComplete: (status) => {
      const reason = fixReasonRef.current;
      fixReasonRef.current = null;
      setFixingReason(null);
      if (status.status === "failed") {
        setError(status.error || "The fix could not be applied.");
        return;
      }
      const result = status.result || null;
      setHealReport(result);
      setLastFixReason(reason);
      if (
        reason &&
        (result?.outcomes || []).some(
          (outcome) => outcome.reason === reason && outcome.status === "healed"
        )
      ) {
        setFixedReasons((current) => new Set(current).add(reason));
      }
      refetchPlan();
      refetch();
      refetchSummary();
    },
  });

  const analyze = async () => {
    setError(null);
    try {
      const response = await qualityApi.analyze();
      trackAnalyze(response.job_id);
    } catch (err) {
      setError(err.message);
    }
  };

  const fixIssue = async (reason) => {
    setError(null);
    setFixingReason(reason);
    fixReasonRef.current = reason;
    try {
      const response = await qualityApi.heal({ confirm: true, reasons: [reason] });
      trackHeal(response.job_id);
    } catch (err) {
      fixReasonRef.current = null;
      setFixingReason(null);
      setError(err.message);
    }
  };

  const healAll = async () => {
    setError(null);
    setFixingReason(null);
    setLastFixReason(null);
    fixReasonRef.current = null;
    try {
      const response = await qualityApi.heal({ confirm: true });
      trackHeal(response.job_id);
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="space-y-10 pb-2">
      <Header
        title="AI Advisor"
        description="A plain-English explanation of why rows were held back, plus the safe fix for each problem."
        actions={
          <button className="btn" onClick={analyze} disabled={analyzing}>
            {analyzing ? "Analysing…" : "Analyse again"}
          </button>
        }
      />

      {error && (
        <p className="border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
          {error}
        </p>
      )}
      {analyzing && !error && (
        <p className="text-sm text-neutral-600 dark:text-neutral-400">
          Reading the held-back rows and preparing the advice…
        </p>
      )}

      <Section
        step="1"
        title="Advisor report"
        description="The advisor reads a sample of the held-back rows and groups them by problem."
        first
      >
        {reportsLoading || reportLoading ? (
          <div className="card cuboid p-6">
            <Loader label={reportsLoading ? "Loading advisor reports" : "Loading report"} />
          </div>
        ) : !report ? (
          <div className="card cuboid p-6">
            <EmptyState
              title="No advisor report yet"
              description="Run the pipeline with the advisor enabled, or click “Analyse again”."
            />
          </div>
        ) : (
          <div className="card cuboid p-5">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <PanelTitle hint="This summary covers the held-back rows only.">
                What the advisor found
              </PanelTitle>

              <div className="flex flex-wrap items-end gap-3">
                {items.length > 0 && (
                  <label className="text-sm">
                    <span className="label">Report</span>
                    <select
                      className="input min-w-[15rem]"
                      value={selectedId || ""}
                      onChange={(event) => setSelectedId(event.target.value)}
                    >
                      {items.map((item) => (
                        <option key={item.report_id} value={item.report_id}>
                          {formatDateTimeShort(item.generated_at)} ·{" "}
                          {formatNumber(item.quarantined_records)} rows
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                {reportsRefreshing && <RefreshIndicator label="Updating reports" />}
                <StatusBadge value={report.provider} />
              </div>
            </div>

            <p className="max-w-4xl text-base leading-relaxed text-neutral-800 dark:text-neutral-200">
              {report.summary}
            </p>

            <p className="mt-2 text-sm text-neutral-500 dark:text-neutral-400">
              Generated {formatDateTimeShort(report.generated_at)}
            </p>

            <div className="mt-5 grid grid-cols-2 gap-3 lg:grid-cols-4">
              <Stat label="Rows examined" value={formatNumber(report.quarantined_records)} />
              <Stat
                label="Can be fixed automatically"
                value={formatNumber(report.auto_healable_records)}
              />
              <Stat label="Problem types" value={formatNumber(report.issues?.length || 0)} />
              <Stat
                label="Clean data trust score"
                value={formatPercent(report.trust_score?.Overall)}
              />
            </div>
          </div>
        )}
      </Section>

      {report && (
        <Section
          step="2"
          title="Problems and fixes"
          description="Fix each problem one at a time. Only approved fixes are applied, and “needs review” rows stay in quarantine."
        >
          {healing && fixingReason && (
            <p className="mb-4 border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-800 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
              Applying the fix for “{fixingReason}”… {healJob?.detail || "working"}
            </p>
          )}
          {healReport && !healing && lastFixReason && (
            <p className="mb-4 border border-emerald-300 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-200">
              Last repair fixed {formatNumber(healReport.healed_records)} row(s)
              {Number(healReport.refused_records) > 0
                ? `; ${formatNumber(healReport.refused_records)} still need a person to review`
                : ""}
              . The backlog below is up to date.
            </p>
          )}
          {(report.issues || []).length === 0 ? (
            <div className="card cuboid p-6">
              <EmptyState
                title="No problems found"
                description="Every rule passed in this batch."
              />
            </div>
          ) : (
            <div className="space-y-4">
              {(report.issues || []).map((issue) => {
                const step = planByReason.get(issue.issue);
                const currentAffected = planReady
                  ? step?.affected_records ?? 0
                  : undefined;
                return (
                  <IssueCard
                    key={issue.issue}
                    issue={issue}
                    currentAffected={currentAffected}
                    fixed={fixedReasons.has(issue.issue)}
                    fixing={fixingReason === issue.issue}
                    disabled={healing}
                    onFix={fixIssue}
                  />
                );
              })}
            </div>
          )}
        </Section>
      )}

      <Section
        step="3"
        title="Repair the whole batch"
        description="Prefer to clear everything the advisor marked safe in one pass? Review the plan and apply it."
      >
        <HealPanel
          plan={plan}
          planLoading={planLoading}
          batchBefore={trust.batch_overall}
          batchAfter={trust.healed_overall}
          running={healing}
          job={healJob}
          lastReport={healReport}
          onHeal={healAll}
        />
      </Section>
    </div>
  );
}

function Stat({ label, value }) {
  return (
    <div className="border border-neutral-200 p-3 dark:border-neutral-800">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
        {label}
      </p>
      <p className="mt-1 font-mono text-lg font-bold text-neutral-900 dark:text-neutral-100">
        {value}
      </p>
    </div>
  );
}
