import axios from "axios";
import type { ScanLatest, ScanRun, ScoreResult, Stock } from "./types";

const http = axios.create({
  baseURL: "/api",
  timeout: 30_000,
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

  getLatestScan(limit = 20): Promise<ScanLatest> {
    return http
      .get<ScanLatest>("/scan/latest", { params: { limit } })
      .then((r) => r.data);
  },

  listScanRuns(limit = 10): Promise<ScanRun[]> {
    return http
      .get<ScanRun[]>("/scan/runs", { params: { limit } })
      .then((r) => r.data);
  },
};

export { errMsg };
