import axios from "axios";
import type {
  ScanRun,
  ScanRunDetail,
  ScanTriggerResult,
  ScoreResult,
  Stock,
} from "./types";

const http = axios.create({
  baseURL: "/api",
  timeout: 120_000, // daily scan can take a while
});

// Extract a friendly Chinese error message from an axios error.
function errMsg(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const detail = err.response?.data?.detail;
    if (typeof detail === "string") return detail;
    if (detail) return JSON.stringify(detail);
    if (err.message) return err.message;
  } else if (err instanceof Error) {
    return err.message;
  }
  return "未知错误";
}

export const api = {
  searchStocks(q: string): Promise<Stock[]> {
    return http
      .get<Stock[]>("/stocks/search", { params: { q } })
      .then((r) => r.data);
  },

  getScore(code: string): Promise<ScoreResult> {
    return http
      .get<ScoreResult>(`/stocks/${encodeURIComponent(code)}/score`)
      .then((r) => r.data);
  },

  triggerScan(token: string): Promise<ScanTriggerResult> {
    return http
      .post<ScanTriggerResult>(
        "/scan/daily",
        {},
        { headers: { "X-Scan-Token": token } }
      )
      .then((r) => r.data);
  },

  listRuns(): Promise<ScanRun[]> {
    return http.get<ScanRun[]>("/scan/runs").then((r) => r.data);
  },

  getRun(
    runId: number,
    opts?: { grade?: "quality" | "watch"; limit?: number }
  ): Promise<ScanRunDetail> {
    return http
      .get<ScanRunDetail>(`/scan/runs/${runId}`, { params: opts })
      .then((r) => r.data);
  },
};

export { errMsg };
