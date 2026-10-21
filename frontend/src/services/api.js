import axios from "axios";
import { API_BASE_URL } from "../utils/constants";

const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000,
  headers: { "Content-Type": "application/json" },
});

api.interceptors.response.use(
  (response) => response.data,
  (error) => {
    const message =
      error?.response?.data?.detail ||
      error?.response?.data?.message ||
      error.message ||
      "Request failed";
    const err = new Error(typeof message === "string" ? message : JSON.stringify(message));
    err.status = error?.response?.status;
    throw err;
  }
);

export const systemApi = {
  health: () => api.get("/health"),
  summary: () => api.get("/api/summary"),
  logs: (params) => api.get("/api/logs", { params }),
  events: (params) => api.get("/api/events", { params }),
  settings: () => api.get("/api/settings"),
  updateSettings: (payload) => api.put("/api/settings", payload),
};

export const pipelineApi = {
  trigger: (payload) => api.post("/api/pipeline/run", payload),
  /** Wipe every derived artefact, then run the pipeline again from the raw CSVs. */
  restart: (payload) => api.post("/api/pipeline/restart", payload),
  /** The ordered ETL stage catalogue plus the latest run's measured timings. */
  stages: () => api.get("/api/pipeline/stages"),
  runs: (params) => api.get("/api/pipeline/runs", { params }),
  runDetail: (runId) => api.get(`/api/pipeline/runs/${runId}`),
  jobs: (params) => api.get("/api/jobs", { params }),
  job: (jobId) => api.get(`/api/jobs/${jobId}`),
};

export const datasetApi = {
  /** Uploaded extracts: row counts, column profiles and a head preview. */
  list: () => api.get("/api/datasets"),
  detail: (name, params) => api.get(`/api/datasets/${name}`, { params }),
  preview: (name, params) => api.get(`/api/datasets/${name}/preview`, { params }),
};

export const qualityApi = {
  trustScore: (params) => api.get("/api/trust-score", { params }),
  trustHistory: (params) => api.get("/api/trust-score/history", { params }),
  rules: () => api.get("/api/rules"),
  updateRule: (reason, payload) =>
    api.patch(`/api/rules/${encodeURIComponent(reason)}`, payload),
  resetRule: (reason) => api.delete(`/api/rules/${encodeURIComponent(reason)}`),
  quarantine: (params) => api.get("/api/quarantine", { params }),
  breakdown: () => api.get("/api/quarantine/breakdown"),
  advisorReports: (params) => api.get("/api/advisor/reports", { params }),
  advisorReport: (reportId) => api.get(`/api/advisor/reports/${reportId}`),
  analyze: () => api.post("/api/advisor/analyze"),
  healPlan: () => api.get("/api/heal/plan"),
  heal: (payload) => api.post("/api/heal", payload),
  healEvents: (params) => api.get("/api/heal/events", { params }),
};

export const fraudApi = {
  alerts: (params) => api.get("/api/fraud/alerts", { params }),
  alert: (alertId) => api.get(`/api/fraud/alerts/${alertId}`),
  resolve: (alertId, status) => api.post(`/api/fraud/alerts/${alertId}/resolve`, { status }),
  metrics: () => api.get("/api/fraud/metrics"),
  score: (payload) => api.post("/api/fraud/score", payload),
};

export const transactionApi = {
  list: (params) => api.get("/api/transactions", { params }),
  exportCsvUrl: (params) => {
    const query = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== "") {
        query.set(key, String(value));
      }
    });
    const suffix = query.toString();
    return `${API_BASE_URL}/api/transactions/export${suffix ? `?${suffix}` : ""}`;
  },
};

export default api;
