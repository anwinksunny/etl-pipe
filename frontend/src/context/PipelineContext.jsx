import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import useWebSocket from "../hooks/useWebSocket";
import { systemApi } from "../services/api";
import { DEMO_SUMMARY } from "../utils/constants";

const PipelineContext = createContext(null);

/**
 * Shared state for the dashboard shell: the KPI summary, the live socket status
 * and a `refetch` that pages call after they mutate data (run pipeline, heal,
 * score). Refetching here keeps the sidebar badges and gauges in step.
 */
export function PipelineProvider({ children }) {
  const { status, lastMessage } = useWebSocket();
  const [summary, setSummary] = useState(DEMO_SUMMARY);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [isDemo, setIsDemo] = useState(false);
  const [error, setError] = useState(null);

  const refetch = useCallback(async (options = {}) => {
    const background = options && options.background === true;
    if (background) setRefreshing(true);
    try {
      const data = await systemApi.summary();
      setSummary({ ...DEMO_SUMMARY, ...data });
      setIsDemo(false);
      setError(null);
    } catch (err) {
      setIsDemo(true);
      setError(err.message);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    refetch();
    const timer = setInterval(() => refetch({ background: true }), 10000);
    return () => clearInterval(timer);
  }, [refetch]);

  // Any pipeline/heal/fraud event on the socket means the KPIs moved.
  useEffect(() => {
    if (!lastMessage) return;
    if (["trust_score", "pipeline", "heal", "job_completed"].includes(lastMessage.type)) {
      refetch({ background: true });
    }
  }, [lastMessage, refetch]);

  const value = useMemo(
    () => ({
      summary,
      loading,
      refreshing,
      refetch,
      isDemo,
      error,
      wsStatus: status,
      lastMessage,
    }),
    [summary, loading, refreshing, refetch, isDemo, error, status, lastMessage]
  );

  return <PipelineContext.Provider value={value}>{children}</PipelineContext.Provider>;
}

export function usePipeline() {
  const context = useContext(PipelineContext);
  if (!context) throw new Error("usePipeline must be used within PipelineProvider");
  return context;
}
