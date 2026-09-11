// Shared API types, mirroring the backend Pydantic schemas.

export type Grade = "quality" | "watch" | "weak";

export interface Stock {
  code: string;
  name: string;
  market: string;
}

export interface ScoreHistoryPoint {
  trade_date: string;
  score: number;
  grade: Grade;
  trend_score: number;
  momentum_score: number;
  slope: number;
}

export interface ScoreResult {
  code: string;
  name: string;
  market: string;
  score: number;
  grade: Grade;
  factors: Record<string, unknown>;
  trade_date: string;
  algorithm_version: string;
  trend_score: number;
  momentum_score: number;
  slope: number;
  data_sources: Record<string, string>;
  score_history: ScoreHistoryPoint[];
  price_bars: PriceBar[];
  macd_points: MacdPoint[];
  turning_points: TurningPoint[];
  open_position_signals: OpenPositionSignalPoint[];
  open_position_signal: OpenPositionSignalSummary | null;
  data_summary: ScoreDataSummary | null;
  data_complete: boolean;
  exclusion_reason: string | null;
}

export interface PriceBar {
  trade_date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  amount: number;
  net_amount: number;
}

export interface MacdPoint {
  trade_date: string;
  dif: number;
  dea: number;
  v_dif: number;
  a_dif: number;
}

export interface TurningPoint {
  trade_date: string;
  direction: "up" | "down";
  confidence: number;
  v_dif: number;
  a_dif: number;
  dif: number;
  dea: number;
  threshold: number;
}

export interface OpenPositionSignalPoint {
  trade_date: string;
  active: boolean;
  triggered: boolean;
  dif: number;
  dea: number;
  bar: number;
  a_dif: number;
  a_dea: number;
}

export interface OpenPositionSignalSummary {
  trade_date: string;
  active: boolean;
  triggered_today: boolean;
  recent_window_days: number;
  recent_trigger_date: string | null;
}

export interface ScoreDataSummary {
  bars_count: number;
  latest_close: number;
  change_pct: number | null;
  volume: number;
  amount: number;
  net_amount: number;
  net_amount_10d: number;
  high_60d: number;
  low_60d: number;
}

export type RealtimeMacdPeriod = "15min" | "30min";

export interface RealtimeMacdPoint {
  trade_time: string;
  dif: number;
  dea: number;
  v_dif: number;
  a_dif: number;
}

export interface RealtimeTurningPoint {
  trade_time: string;
  direction: "up" | "down";
  confidence: number;
  v_dif: number;
  a_dif: number;
  dif: number;
  dea: number;
  threshold: number;
}

export interface RealtimeMacdResult {
  code: string;
  period: string;
  realtime_price: number;
  realtime_time: string;
  is_market_open: boolean;
  macd_points: RealtimeMacdPoint[];
  turning_points: RealtimeTurningPoint[];
  open_position_signal: OpenPositionSignalSummary | null;
}

export type ScanRunStatus = "queued" | "running" | "done" | "failed";

export interface ScanRun {
  id: number;
  trade_date: string;
  algorithm_version: string;
  status: ScanRunStatus;
  total: number;
  quality_count: number;
  watch_count: number;
  weak_count: number;
  success_count: number;
  excluded_count: number;
  failed_count: number;
  macd_buy_triggered_count: number;
  macd_buy_active_count: number;
  /** 扫描交易日当天为 DIF 上行拐点（红色 ↑）的股票数 */
  macd_turning_up_count: number;
  /** 扫描交易日当天同时满足买入触发与上行拐点的股票数 */
  macd_both_signal_count: number;
  /** 跑完但无有效评分（success_count==0，如数据未对齐），查看时应提示而非展示空结果 */
  zero_effective: boolean;
  started_at: string;
  finished_at: string | null;
  error: string | null;
}

export interface ScanResult {
  code: string;
  name: string;
  market: string;
  score: number;
  grade: Grade;
  trend_score: number;
  momentum_score: number;
  slope: number;
  trade_date: string;
  algorithm_version: string;
  macd_buy_triggered_today: boolean;
  macd_buy_active: boolean;
  /** 扫描交易日当天是否为 DIF 上行拐点（对应 K 线图红色 ↑ 标志） */
  macd_turning_up: boolean;
  macd_buy_recent_trigger_date: string | null;
}

export interface ScanLatest {
  requested_trade_date: string | null;
  resolved_trade_date: string | null;
  fallback_applied: boolean;
  run: ScanRun | null;
  results: ScanResult[];
  macd_buy_results: ScanResult[];
  macd_buy_active_results: ScanResult[];
  macd_turning_up_results: ScanResult[];
  macd_both_signal_results: ScanResult[];
  macd_both_open_results: ScanResult[];
}

export interface ScanRestoreSnapshot {
  selectedDate: string;
  data: ScanLatest | null;
  activeRunId: number | null;
  activeRun: ScanRun | null;
  message: string;
  scrollY: number;
}

export interface ScanReturnState {
  scanContext?: ScanRestoreSnapshot;
}

export interface ScanTrigger {
  run_id: number;
  status: ScanRunStatus;
  trade_date: string;
  algorithm_version: string;
  message: string;
}

export interface ScanTradeDates {
  trade_dates: string[];
}

export type StrategyAction = "open" | "add" | "hold" | "reduce" | "close" | "unavailable";

export interface StrategySignal {
  code: string;
  name: string;
  market: string;
  trade_date: string;
  algorithm_version: string;
  action: StrategyAction;
  position_delta: number;
  position_after: number;
  average_cost_after: number | null;
  entry_level: number | null;
  sell_rule: string | null;
  environment_allowed: boolean;
  details: Record<string, unknown>;
}

export interface StrategyRun {
  id: number;
  trade_date: string;
  algorithm_version: string;
  status: ScanRunStatus;
  total: number;
  success_count: number;
  open_count: number;
  add_count: number;
  reduce_count: number;
  close_count: number;
  hold_count: number;
  unavailable_count: number;
  started_at: string;
  finished_at: string | null;
  error: string | null;
}

export interface StrategyLatest {
  run: StrategyRun | null;
  open_signals: StrategySignal[];
  add_signals: StrategySignal[];
  sell_signals: StrategySignal[];
}

export interface StrategyStock {
  latest: StrategySignal | null;
  history: StrategySignal[];
}
