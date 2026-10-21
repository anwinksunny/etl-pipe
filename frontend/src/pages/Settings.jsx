import { useCallback, useEffect, useState } from "react";
import Header from "../components/layout/Header";
import Loader, { RefreshIndicator } from "../components/common/Loader";
import StatusBadge from "../components/common/StatusBadge";
import MetricCard from "../components/cards/MetricCard";
import usePolling from "../hooks/usePolling";
import { systemApi, qualityApi } from "../services/api";
import { formatDateTimeShort, formatNumber, formatPercent } from "../utils/helpers";

export default function Settings() {
  const [settings, setSettings] = useState(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState(null);

  const { data: health, loading: healthLoading } = usePolling(
    useCallback(() => systemApi.health(), []),
    { interval: 20000, fallback: { status: "unknown" } }
  );

  const {
    data: logs,
    loading: logsLoading,
    refreshing: logsRefreshing,
  } = usePolling(useCallback(() => systemApi.logs({ limit: 60 }), []), {
    interval: 15000,
    fallback: { items: [] },
  });

  const {
    data: healEvents,
    loading: healLoading,
    refreshing: healRefreshing,
  } = usePolling(
    useCallback(() => qualityApi.healEvents({ limit: 20 }), []),
    { interval: 20000, fallback: { items: [] } }
  );

  useEffect(() => {
    systemApi
      .settings()
      .then(setSettings)
      .catch(() => setSettings(null));
  }, []);

  const save = async () => {
    setSaving(true);
    setMessage(null);
    try {
      const updated = await systemApi.updateSettings({
        auto_heal_enabled: settings.auto_heal_enabled === "true" || settings.auto_heal_enabled === true,
        fraud_threshold: Number(settings.fraud_threshold) || 0.5,
        advisor_provider: settings.advisor_provider,
        notify_on_critical: settings.notify_on_critical === "true" || settings.notify_on_critical === true,
        retention_days: Number(settings.retention_days) || 30,
      });
      setSettings(updated);
      setMessage("Settings saved.");
    } catch (error) {
      setMessage(`Could not save: ${error.message}`);
    } finally {
      setSaving(false);
    }
  };

  const update = (key, value) => setSettings((current) => ({ ...current, [key]: value }));

  return (
    <div className="space-y-6">
      <Header
        title="Settings"
        description="Pipeline defaults, storage backends and the structured execution log."
        actions={
          <button className="btn" onClick={save} disabled={saving || !settings}>
            {saving ? "Saving…" : "Save settings"}
          </button>
        }
      />

      {message && <p className="text-sm text-neutral-600 dark:text-neutral-300">{message}</p>}

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <MetricCard
          title="SQL backend"
          value={health?.sql?.backend || "—"}
          sub={health?.sql?.online ? "PostgreSQL connected" : "SQLite fallback"}
          accent={health?.sql?.online ? "success" : "warning"}
          loading={healthLoading}
        />
        <MetricCard
          title="Document store"
          value={health?.documents?.backend || "—"}
          sub="AI reports and logs"
          accent={health?.documents?.backend === "mongodb" ? "success" : "warning"}
          loading={healthLoading}
        />
        <MetricCard
          title="WebSocket clients"
          value={formatNumber(health?.websocket_clients || 0)}
          sub="live dashboard sessions"
          accent="neutral"
          loading={healthLoading}
        />
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <div className="card p-5">
          <h2 className="section-title">Pipeline preferences</h2>
          {!settings ? (
            <Loader label="Loading pipeline settings" />
          ) : (
            <div className="mt-4 space-y-4">
              <label className="flex items-center justify-between gap-3 text-sm">
                <span className="text-neutral-700 dark:text-neutral-300">Auto-Heal enabled</span>
                <input
                  type="checkbox"
                  checked={String(settings.auto_heal_enabled) === "true"}
                  onChange={(event) =>
                    update("auto_heal_enabled", event.target.checked ? "true" : "false")
                  }
                />
              </label>

              <div>
                <label className="label" htmlFor="fraud-threshold">
                  Fraud decision threshold
                </label>
                <input
                  id="fraud-threshold"
                  className="input"
                  type="number"
                  min="0"
                  max="1"
                  step="0.01"
                  value={settings.fraud_threshold ?? "0.5"}
                  onChange={(event) => update("fraud_threshold", event.target.value)}
                />
              </div>

              <div>
                <label className="label" htmlFor="advisor-provider">
                  AI Advisor provider
                </label>
                <select
                  id="advisor-provider"
                  className="input"
                  value={settings.advisor_provider || "offline"}
                  onChange={(event) => update("advisor_provider", event.target.value)}
                >
                  <option value="offline">offline rule engine</option>
                  <option value="nvidia">NVIDIA NIM</option>
                  <option value="openai">OpenAI-compatible API</option>
                  <option value="gemini">Google Gemini</option>
                </select>
                <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
                  Set LLM_PROVIDER / LLM_API_KEY in the backend environment to use a live model.
                </p>
              </div>

              <label className="flex items-center justify-between gap-3 text-sm">
                <span className="text-neutral-700 dark:text-neutral-300">Notify on critical alerts</span>
                <input
                  type="checkbox"
                  checked={String(settings.notify_on_critical) === "true"}
                  onChange={(event) =>
                    update("notify_on_critical", event.target.checked ? "true" : "false")
                  }
                />
              </label>

              <div>
                <label className="label" htmlFor="retention">
                  Retention (days)
                </label>
                <input
                  id="retention"
                  className="input"
                  type="number"
                  min="1"
                  value={settings.retention_days ?? "30"}
                  onChange={(event) => update("retention_days", event.target.value)}
                />
              </div>
            </div>
          )}
        </div>

        <div className="card">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-4 dark:border-neutral-800">
            <h2 className="section-title">Auto-Heal audit trail</h2>
            {healRefreshing && <RefreshIndicator label="Updating audit trail" />}
          </div>
          <div className="max-h-80 overflow-y-auto">
            {healLoading ? (
              <Loader label="Loading Auto-Heal events" />
            ) : (healEvents?.items || []).length === 0 ? (
              <p className="px-5 py-6 text-sm text-neutral-500 dark:text-neutral-400">
                No Auto-Heal executions recorded yet.
              </p>
            ) : (
              <ul className="divide-y divide-neutral-100 dark:divide-neutral-800/60">
                {healEvents.items.map((event) => (
                  <li key={event.id} className="flex items-center justify-between gap-3 px-5 py-2.5 text-sm">
                    <div>
                      <p className="text-neutral-800 dark:text-neutral-200">{event.reason}</p>
                      <p className="font-mono text-xs text-neutral-500 dark:text-neutral-400">
                        {event.repair_action} · {formatNumber(event.records)} records
                      </p>
                    </div>
                    <div className="text-right">
                      <StatusBadge value={event.status} />
                      <p className="mt-1 text-xs text-neutral-500 dark:text-neutral-400">
                        {formatDateTimeShort(event.applied_at)}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>

      <div className="card">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-neutral-200 px-5 py-4 dark:border-neutral-800">
          <h2 className="section-title">Execution log</h2>
          {logsRefreshing && <RefreshIndicator label="Updating log" />}
        </div>
        <div className="max-h-96 overflow-y-auto">
          {logsLoading ? (
            <Loader label="Loading execution log" />
          ) : (logs?.items || []).length === 0 ? (
            <p className="px-5 py-6 text-sm text-neutral-500 dark:text-neutral-400">
              No log entries yet.
            </p>
          ) : (
            <ul className="divide-y divide-neutral-100 font-mono text-xs dark:divide-neutral-800/60">
              {logs.items.map((entry, index) => (
                <li key={index} className="flex items-start gap-3 px-5 py-2">
                  <span className="w-36 shrink-0 text-neutral-400 dark:text-neutral-500">
                    {formatDateTimeShort(entry.created_at)}
                  </span>
                  <span className="w-16 shrink-0 uppercase text-neutral-500 dark:text-neutral-400">
                    {entry.level}
                  </span>
                  <span className="flex-1 text-neutral-700 dark:text-neutral-300">
                    {entry.message}
                    {entry.meta && Object.keys(entry.meta).length > 0 && (
                      <span className="ml-2 text-neutral-400 dark:text-neutral-500">
                        {JSON.stringify(entry.meta)}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
