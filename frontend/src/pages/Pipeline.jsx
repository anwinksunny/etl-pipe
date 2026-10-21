import { useCallback, useState } from "react";
import Header from "../components/layout/Header";
import RunTable from "../components/tables/RunTable";
import StatusBadge from "../components/common/StatusBadge";
import Loader, { RefreshIndicator } from "../components/common/Loader";
import Modal from "../components/common/Modal";
import StageFlow from "../components/pipeline/StageFlow";
import { PanelTitle, Section } from "../components/common/Section";
import { usePipeline } from "../context/PipelineContext";
import usePolling from "../hooks/usePolling";
import useJob from "../hooks/useJob";
import { pipelineApi } from "../services/api";
import { formatNumber, formatPercent } from "../utils/helpers";

const DEFAULT_RESTART = {
  sample_limit: 0,
  run_advisor: true,
};

export default function Pipeline() {
  const { refetch } = usePipeline();
  const [sample, setSample] = useState(0);
  const [advisor, setAdvisor] = useState(true);
  const [error, setError] = useState(null);
  const [restartOpen, setRestartOpen] = useState(false);
  const [restartOptions, setRestartOptions] = useState(DEFAULT_RESTART);
  const [restartError, setRestartError] = useState(null);

  const {
    data: runs,
    loading: runsLoading,
    refreshing: runsRefreshing,
    refetch: refetchRuns,
  } = usePolling(useCallback(() => pipelineApi.runs({ limit: 20 }), []), {
    interval: 20000,
    fallback: { items: [] },
  });

  const {
    data: stageInfo,
    loading: stagesLoading,
    refreshing: stagesRefreshing,
    refetch: refetchStages,
  } = usePolling(
    useCallback(() => pipelineApi.stages(), []),
    { interval: 20000, fallback: { items: [], total_seconds: 0 } }
  );

  const { job, running, track } = useJob({
    onComplete: () => {
      refetchRuns();
      refetchStages();
      refetch();
    },
  });

  const triggerRun = async () => {
    setError(null);
    try {
      const response = await pipelineApi.trigger({
        sample_limit: Number(sample) || 0,
        run_advisor: advisor,
        auto_heal: false,
        persist: true,
      });
      track(response.job_id);
    } catch (err) {
      setError(err.message);
    }
  };

  const openRestart = () => {
    setRestartOpen(true);
    setRestartError(null);
    setRestartOptions({ sample_limit: Number(sample) || 0, run_advisor: advisor });
  };

  const startRestart = async () => {
    setRestartError(null);
    try {
      const response = await pipelineApi.restart({
        ...restartOptions,
        auto_heal: false,
        persist: true,
        reset_store: true,
        clear_documents: true,
      });
      setRestartOpen(false);
      track(response.job_id);
    } catch (err) {
      setRestartError(err.message);
    }
  };

  const updateRestart = (key, value) =>
    setRestartOptions((current) => ({ ...current, [key]: value }));

  const rows = runs?.items || [];
  const stages = stageInfo?.items || [];

  return (
    <div className="space-y-10 pb-2">
      <Header
        title="Pipeline"
        description="Start the ETL run, watch each stage, and see what every previous run produced."
        actions={
          <button className="btn-danger" onClick={openRestart} disabled={running}>
            Reset pipeline
          </button>
        }
      />

      <Section
        step="1"
        title="Run the pipeline"
        description="A run reads the CSV files, cleans and validates them, joins the good rows, then saves the result."
        first
      >
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
          <div className="card cuboid p-5 xl:col-span-1">
            <PanelTitle hint="Leave this at 0 to process the full 1,000,000-row extract.">
              Run settings
            </PanelTitle>

            <div className="space-y-4">
              <div>
                <label className="label" htmlFor="sample">
                  Rows to process
                </label>
                <input
                  id="sample"
                  className="input"
                  type="number"
                  min="0"
                  step="10000"
                  value={sample}
                  onChange={(event) => setSample(event.target.value)}
                />
              </div>

              <label className="flex items-start gap-2 text-sm text-neutral-700 dark:text-neutral-300">
                <input
                  className="mt-0.5"
                  type="checkbox"
                  checked={advisor}
                  onChange={(e) => setAdvisor(e.target.checked)}
                />
                Run the AI Advisor after the pipeline finishes
              </label>

              <div className="space-y-2">
                <button className="btn w-full" onClick={triggerRun} disabled={running}>
                  {running ? "Pipeline running…" : "Start pipeline run"}
                </button>
                <button className="btn-outline w-full" onClick={openRestart} disabled={running}>
                  Restart from the original CSVs
                </button>
              </div>

              <p className="text-sm text-neutral-600 dark:text-neutral-400">
                Restart clears the generated data and runs the pipeline again. The source CSV
                files are never deleted.
              </p>

              {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
            </div>

            {job && (
              <div className="mt-5 border-t border-neutral-200 pt-4 dark:border-neutral-800">
                <div className="flex items-center justify-between gap-3">
                  <p className="text-sm font-semibold text-neutral-800 dark:text-neutral-200">
                    Current run
                  </p>
                  <StatusBadge value={job.status} />
                </div>
                <p className="mt-2 text-sm text-neutral-700 dark:text-neutral-300">
                  {job.detail || "Working…"}
                </p>
                <div className="mt-2 h-2 w-full bg-neutral-200 dark:bg-neutral-800">
                  <div
                    className="h-full bg-emerald-600 transition-[width] duration-300 dark:bg-emerald-500"
                    style={{ width: `${Math.max(0, Math.min(100, Number(job.progress) || 0))}%` }}
                    role="progressbar"
                    aria-label="Current stage progress"
                    aria-valuenow={Math.round(Number(job.progress) || 0)}
                    aria-valuemin={0}
                    aria-valuemax={100}
                  />
                </div>
                {job.error && (
                  <p className="mt-2 text-sm text-red-600 dark:text-red-400">{job.error}</p>
                )}
                {job.result && (
                  <div className="mt-3 grid grid-cols-2 gap-2">
                    <Stat label="Processed" value={formatNumber(job.result.processed_records)} />
                    <Stat
                      label="Held back"
                      value={formatNumber(job.result.quarantined_records)}
                    />
                    <Stat
                      label="Clean data score"
                      value={formatPercent(job.result.trust_score?.Overall)}
                    />
                    <Stat
                      label="Time"
                      value={`${job.result.duration_seconds ?? "—"}s`}
                    />
                  </div>
                )}
              </div>
            )}
          </div>

          <StageFlow
            className="xl:col-span-2"
            stages={stages}
            currentStage={job?.stage}
            progress={job?.progress ?? 0}
            running={running}
            totalSeconds={stageInfo?.total_seconds}
            title={running ? "Pipeline stages — live" : "Pipeline stages — latest run"}
            showDescriptions={false}
            loading={stagesLoading}
            refreshing={stagesRefreshing}
          />
        </div>
      </Section>

      <Section
        step="2"
        title="Run history"
        description="Newest first. “Cluster” means the run used the Spark workers instead of this laptop alone."
      >
        <div className="card cuboid overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-4 dark:border-neutral-800">
            <h3 className="text-lg font-bold tracking-tight text-neutral-900 dark:text-neutral-100">
              Recent runs
            </h3>
            {runsRefreshing && <RefreshIndicator label="Updating runs" />}
          </div>
          {runsLoading ? <Loader label="Loading run history" /> : <RunTable rows={rows} />}
        </div>
      </Section>

      <Modal
        open={restartOpen}
        title="Reset the pipeline"
        onClose={() => (running ? undefined : setRestartOpen(false))}
      >
        <div className="space-y-4">
          <p className="text-sm text-neutral-700 dark:text-neutral-300">
            This clears every generated artifact and runs everything again from the original CSV
            files. The CSV files themselves are never removed. This cannot be undone.
          </p>

          <div>
            <label className="label" htmlFor="restart-sample">
              Rows to process
            </label>
            <input
              id="restart-sample"
              className="input"
              type="number"
              min="0"
              step="10000"
              value={restartOptions.sample_limit}
              onChange={(event) =>
                updateRestart("sample_limit", Number(event.target.value) || 0)
              }
            />
            <p className="mt-1 text-sm text-neutral-500 dark:text-neutral-400">
              0 processes the full dataset.
            </p>
          </div>

          <label className="flex items-start gap-2 text-sm text-neutral-700 dark:text-neutral-300">
            <input
              className="mt-0.5"
              type="checkbox"
              checked={Boolean(restartOptions.run_advisor)}
              onChange={(event) => updateRestart("run_advisor", event.target.checked)}
            />
            Run the AI Advisor after the pipeline finishes
          </label>

          {restartError && (
            <p className="border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950 dark:text-red-300">
              {restartError}
            </p>
          )}

          <div className="flex flex-wrap items-center gap-3 border-t border-neutral-200 pt-4 dark:border-neutral-800">
            <button className="btn-danger" onClick={startRestart} disabled={running}>
              {running ? "Resetting…" : "Reset and run again"}
            </button>
            <button
              className="btn-outline"
              onClick={() => setRestartOpen(false)}
              disabled={running}
            >
              Cancel
            </button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

function Stat({ label, value }) {
  return (
    <div className="border border-neutral-200 p-2 dark:border-neutral-800">
      <p className="text-xs font-semibold uppercase tracking-wide text-neutral-500 dark:text-neutral-400">
        {label}
      </p>
      <p className="mt-1 font-mono text-sm font-semibold text-neutral-900 dark:text-neutral-100">
        {value}
      </p>
    </div>
  );
}
