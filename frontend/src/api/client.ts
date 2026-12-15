import axios from "axios";
import type {
  MacdPoint,
  OpenPositionSignalPoint,
  PriceBar,
  RealtimeMacdPeriod,
  RealtimeMacdPoint,
  RealtimeMacdResult,
  RealtimeTurningPoint,
  ScanLatest,
  ScanResult,
  ScanRun,
  ScanTradeDates,
  ScanTrigger,
  ScoreResult,
  ScoreHistoryPoint,
  RecommendationGroup,
  RecommendationSummary,
  Stock,
  StrategyLatest,
  StrategyStock,
  TurningPoint,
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

function asArray<T>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

function normalizeScoreResult(payload: ScoreResult): ScoreResult {
  return {
    ...payload,
    score_history: asArray<ScoreHistoryPoint>(payload.score_history),
    price_bars: asArray<PriceBar>(payload.price_bars),
    macd_points: asArray<MacdPoint>(payload.macd_points),
    turning_points: asArray<TurningPoint>(payload.turning_points),
    open_position_signals: asArray<OpenPositionSignalPoint>(payload.open_position_signals),
  };
}

function normalizeRealtimeMacd(payload: RealtimeMacdResult): RealtimeMacdResult {
  return {
    ...payload,
    macd_points: asArray<RealtimeMacdPoint>(payload.macd_points),
    turning_points: asArray<RealtimeTurningPoint>(payload.turning_points),
  };
}

function normalizeRecommendationSummary(
  payload: RecommendationSummary,
): RecommendationSummary {
  return {
    ...payload,
    groups: asArray<RecommendationGroup>(payload.groups),
    events: asArray(payload.events),
  };
}

function normalizeScanLatest(payload: ScanLatest): ScanLatest {
  return {
    ...payload,
    results: asArray<ScanResult>(payload.results),
    macd_buy_results: asArray<ScanResult>(payload.macd_buy_results),
    macd_buy_active_results: asArray<ScanResult>(payload.macd_buy_active_results),
    macd_turning_up_results: asArray<ScanResult>(payload.macd_turning_up_results),
    macd_both_signal_results: asArray<ScanResult>(payload.macd_both_signal_results),
    macd_both_open_results: asArray<ScanResult>(payload.macd_both_open_results),
  };
}

export const api = {
  searchStocks(q: string): Promise<Stock[]> {
    return http
      .get<Stock[]>("/stocks/search", { params: { q } })
      .then((r) => asArray<Stock>(r.data));
  },

  getScore(code: string): Promise<ScoreResult> {
    return http
      .get<ScoreResult>(`/stocks/${encodeURIComponent(code)}/score`)
      .then((r) => normalizeScoreResult(r.data));
  },

  getRealtimeMacd(code: string, period: RealtimeMacdPeriod): Promise<RealtimeMacdResult> {
    return http
      .get<RealtimeMacdResult>(`/stocks/${encodeURIComponent(code)}/realtime-macd`, {
        params: { period },
      })
      .then((r) => normalizeRealtimeMacd(r.data));
  },

  getLatestScan(limit = 20, tradeDate?: string): Promise<ScanLatest> {
    return http
      .get<ScanLatest>("/scan/latest", {
        params: { limit, trade_date: tradeDate || undefined },
      })
      .then((r) => normalizeScanLatest(r.data));
  },

  getScanTradeDates(limit = 120): Promise<ScanTradeDates> {
    return http
      .get<ScanTradeDates>("/scan/trade-dates", { params: { limit } })
      .then((r) => ({
        ...r.data,
        trade_dates: asArray<string>(r.data.trade_dates),
      }));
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
      .then((r) => asArray<ScanRun>(r.data));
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

  getLatestStrategy(tradeDate?: string): Promise<StrategyLatest> {
    return http.get<StrategyLatest>("/strategy/100004/latest", {
      params: { trade_date: tradeDate || undefined },
    }).then((r) => ({
      ...r.data,
      open_signals: asArray(r.data.open_signals),
      add_signals: asArray(r.data.add_signals),
      sell_signals: asArray(r.data.sell_signals),
    }));
  },

  getStockStrategy(code: string): Promise<StrategyStock> {
    return http.get<StrategyStock>(`/strategy/100004/stocks/${encodeURIComponent(code)}`).then((r) => ({
      ...r.data,
      history: asArray(r.data.history),
    }));
  },

  getRecommendationSummary(params: {
    startDate?: string;
    endDate?: string;
    algorithm?: string;
    signalType?: string;
    composite?: boolean;
    minSample?: number;
  } = {}): Promise<RecommendationSummary> {
    return http
      .get<RecommendationSummary>("/recommendations/summary", {
        params: {
          start_date: params.startDate || undefined,
          end_date: params.endDate || undefined,
          algorithm: params.algorithm || undefined,
          signal_type: params.signalType || undefined,
          composite: params.composite,
          min_sample: params.minSample,
        },
      })
      .then((r) => normalizeRecommendationSummary(r.data));
  },
};

export { errMsg };
