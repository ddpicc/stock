import axios from "axios";
import type {
  ScanLatest,
  ScanRun,
  ScanTradeDates,
  ScanTrigger,
  ScoreResult,
  Stock,
} from "./types";

function resolveApiBaseUrl(): string {
  const raw = (import.meta.env.VITE_API_BASE_URL || "").trim();
  if (!raw) return "/api";
  return raw.endsWith("/") ? raw.slice(0, -1) : raw;
}

const http = axios.create({
  baseURL: resolveApiBaseUrl(),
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

  getLatestScan(limit = 20, tradeDate?: string): Promise<ScanLatest> {
    return http
      .get<ScanLatest>("/scan/latest", {
        params: { limit, trade_date: tradeDate || undefined },
      })
      .then((r) => r.data);
  },

  getScanTradeDates(limit = 120): Promise<ScanTradeDates> {
    return http
      .get<ScanTradeDates>("/scan/trade-dates", { params: { limit } })
      .then((r) => r.data);
  },

  runManualScan(tradeDate?: string): Promise<ScanTrigger> {
    return http
      .post<ScanTrigger>("/scan/manual", {
        trade_date: tradeDate || null,
      })
      .then((r) => r.data);
  },

  listScanRuns(limit = 10): Promise<ScanRun[]> {
    return http
      .get<ScanRun[]>("/scan/runs", { params: { limit } })
      .then((r) => r.data);
  },

  getScanRun(runId: number): Promise<ScanRun> {
    return http.get<ScanRun>(`/scan/runs/${runId}`).then((r) => r.data);
  },

  cancelScanRun(runId: number, reason?: string): Promise<ScanRun> {
    return http
      .post<ScanRun>(`/scan/runs/${runId}/cancel`, {
        reason: reason || null,
      })
      .then((r) => r.data);
  },
};

export { errMsg };
