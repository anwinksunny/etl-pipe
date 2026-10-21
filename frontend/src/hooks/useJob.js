import { useCallback, useEffect, useRef, useState } from "react";
import { pipelineApi } from "../services/api";
import { connectWebSocket, subscribeToWebSocket } from "../services/websocket";

/**
 * Poll a background job until it completes or fails.
 *
 * The API returns a job id immediately for long operations (pipeline run,
 * Auto-Heal, scoring), so the UI stays responsive while Spark works.
 */
export default function useJob({ onComplete } = {}) {
  const [job, setJob] = useState(null);
  const [running, setRunning] = useState(false);
  const timer = useRef(null);
  const activeJobRef = useRef(null);
  const completeRef = useRef(onComplete);
  completeRef.current = onComplete;

  const stop = useCallback(() => {
    if (timer.current) {
      clearInterval(timer.current);
      timer.current = null;
    }
    activeJobRef.current = null;
    setRunning(false);
  }, []);

  // The socket carries each stage checkpoint as soon as the backend emits it;
  // polling below is the completion/fallback channel.
  useEffect(() => {
    const unsubscribe = subscribeToWebSocket((event, payload) => {
      if (event !== "message" || payload?.type !== "progress") return;
      if (!activeJobRef.current || payload.job_id !== activeJobRef.current) return;
      const { type: _type, sent_at: _sentAt, ...update } = payload;
      setJob((current) =>
        current && current.job_id === payload.job_id
          ? { ...current, ...update, status: "running" }
          : current
      );
    });
    connectWebSocket();
    return unsubscribe;
  }, []);

  const track = useCallback(
    (jobId) => {
      stop();
      activeJobRef.current = jobId;
      setRunning(true);
      setJob({ job_id: jobId, status: "queued", detail: "queued", progress: 0 });

      // A reloader blip or a brief backend restart takes a second or two, and the
      // in-flight job survives that (the ETL runs on a thread in the worker).
      // Give transient gaps a short window of backoff retries before declaring
      // failure, so one dropped poll no longer fabricates a "Network Error".
      const MAX_TRANSIENT_ATTEMPTS = 6;
      let attempt = 0;

      const isTransient = (error) =>
        !error.status // network-level failure: no HTTP response at all
        || error.status >= 500; // proxy/reload blips or a SQLite write-lock race

      const poll = async () => {
        try {
          const status = await pipelineApi.job(jobId);
          attempt = 0;
          setJob(status);
          if (status.status === "completed" || status.status === "failed") {
            stop();
            if (completeRef.current) completeRef.current(status);
            return;
          }
          timer.current = setTimeout(poll, 1500);
        } catch (error) {
          if (isTransient(error) && attempt < MAX_TRANSIENT_ATTEMPTS) {
            attempt += 1;
            setJob({ job_id: jobId, status: "running", detail: "Waiting for the backend…" });
            timer.current = setTimeout(poll, 600 * attempt);
            return;
          }
          if (error.status === 404) {
            // The backend came back but its job registry is in-memory, so the
            // worker was restarted mid-run: the job thread died with it.
            setJob({
              job_id: jobId,
              status: "failed",
              error:
                "The backend was restarted while this job was running and the job was lost. " +
                "Start the API with `python -m api.main --reload` (not bare `uvicorn --reload`) " +
                "so pipeline runs survive, then re-run.",
            });
          } else {
            setJob({ job_id: jobId, status: "failed", error: error.message });
          }
          stop();
        }
      };

      timer.current = setTimeout(poll, 0);
    },
    [stop]
  );

  useEffect(() => stop, [stop]);

  return { job, running, track, stop };
}
