import { useEffect, useState } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, errMsg } from "../api/client";
import type {
  OpenPositionSignalSummary,
  ScoreResult,
  ScanReturnState,
  Stock,
  StrategySignal,
} from "../api/types";
import KLineChart, { ScoreTrendKLine } from "../components/KLineChart";
// 实时 MACD 图表暂时隐藏，恢复请取消下行注释
// import RealtimeMacdChart from "../components/RealtimeMacdChart";
import ScoreBadge from "../components/ScoreBadge";

// Single-stock scoring page: type a code/name, get the latest persisted score.
export default function StockQuery() {
  const [keyword, setKeyword] = useState("");
  const [suggestions, setSuggestions] = useState<Stock[]>([]);
  const [result, setResult] = useState<ScoreResult | null>(null);
  const [strategySignal, setStrategySignal] = useState<StrategySignal | null>(null);
  const [loading, setLoading] = useState(false);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState("");
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();

  const fromScan = searchParams.get("from") === "scan";
  const scanDate = searchParams.get("scanDate") ?? "";
  const scanContext = (location.state as ScanReturnState | null)?.scanContext ?? null;

  const cleanKeyword = keyword.trim();
  const directCode = cleanKeyword.match(/^\d{6}$/)?.[0] ?? "";
  useEffect(() => {
    const q = keyword.trim();
    if (!q) {
      setSuggestions([]);
      setSearching(false);
      return;
    }
    const timer = window.setTimeout(() => {
      setSearching(true);
      api
        .searchStocks(q)
        .then(setSuggestions)
        .catch(() => setSuggestions([]))
        .finally(() => setSearching(false));
    }, 220);
    return () => window.clearTimeout(timer);
  }, [keyword]);

  useEffect(() => {
    const code = searchParams.get("code");
    if (code && /^\d{6}$/.test(code)) {
      setKeyword(code);
      void score(code);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  function onKeywordChange(value: string) {
    setKeyword(value);
    setResult(null);
    setStrategySignal(null);
    setError("");
  }

  function pick(stock: Stock) {
    setKeyword(`${stock.name} ${stock.code}`);
    setSuggestions([]);
    void score(stock.code);
  }

  function score(code: string) {
    setLoading(true);
    setError("");
    setResult(null);
    setSuggestions([]);
    Promise.all([
      api.getScore(code),
      api.getStockStrategy(code).catch(() => null),
    ])
      .then(([scoreResult, strategyResult]) => {
        setResult(scoreResult);
        setStrategySignal(strategyResult?.latest ?? null);
      })
      .catch((e) => setError(errMsg(e)))
      .finally(() => setLoading(false));
  }

  function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (directCode) {
      void score(directCode);
      return;
    }
    const first = suggestions[0];
    if (first) {
      void score(first.code);
    } else {
      setError("请输入有效的股票代码（6 位数字）或从下拉选择");
    }
  }

  function goBackToScan() {
    if (!scanDate) return;
    navigate(`/scan?date=${encodeURIComponent(scanDate)}`, {
      state: scanContext ? { scanContext } : undefined,
    });
  }

  return (
    <main className="container stock-workspace">
      <section className="workspace-head">
        <div>
          <p className="eyebrow">A 股单股评分</p>
          <h1>输入代码或名称，查看最新评分</h1>
        </div>
        {fromScan && scanDate && (
          <button className="btn btn-secondary workspace-back-btn" type="button" onClick={goBackToScan}>
            返回市场扫描结果
          </button>
        )}
      </section>

      <section className="query-grid">
        <div className="panel query-panel">
          <form onSubmit={onSubmit}>
            <label className="field-label" htmlFor="stock-search">
              股票
            </label>
            <div className="search-box">
              <input
                id="stock-search"
                className="input"
                placeholder="如 600519、平安银行、茅台"
                value={keyword}
                onChange={(e) => onKeywordChange(e.target.value)}
                autoComplete="off"
              />
              <button className="btn" type="submit" disabled={loading}>
                {loading ? "读取中" : "查询"}
              </button>
            </div>
            {suggestions.length > 0 && (
              <ul className="suggestions">
                {suggestions.map((s) => (
                  <li
                    key={s.code}
                    onClick={() => pick(s)}
                    onMouseDown={(e) => e.preventDefault()}
                  >
                    <span>
                      <strong>{s.name || s.code}</strong>
                      <span className="muted">{s.market}</span>
                    </span>
                    <code>{s.code}</code>
                  </li>
                ))}
              </ul>
            )}
            {searching && <div className="helper-text">搜索中</div>}
          </form>
          {error && (
            <div className="alert" role="alert">
              {error}
            </div>
          )}
        </div>

        <aside className="panel status-panel">
          <span className="status-label">当前状态</span>
          <strong>{loading ? "正在加载" : result ? "已生成评分" : "等待查询"}</strong>
          <p className="muted">
            {result
              ? `${result.trade_date} · ${result.algorithm_version}`
              : directCode
                ? `将查询 ${directCode}`
                : "支持股票名称和 6 位代码"}
          </p>
        </aside>
      </section>

      {result && (
        <section className="result-layout">
          <div className="panel score-panel">
            <div className="stock-title">
              <div>
                <h2>{result.name || result.code}</h2>
                <p className="muted">
                  {result.market} · {result.code}
                </p>
              </div>
              <ScoreBadge score={result.score} grade={result.grade} />
            </div>
            <p className="result-summary">
              {result.grade === "quality"
                ? "该股票满足优质标的条件。"
                : result.grade === "weak"
                  ? "该股票被判定为弱势标的。"
                  : "该股票暂不满足优质条件，建议观望。"}
            </p>
            {!result.data_complete && (
              <div className="helper-text history-note">
                历史评分仍在补齐中，当前展示的是已生成的最近分数序列。
              </div>
            )}
            {result.exclusion_reason && (
              <div className="alert" role="alert">
                {result.exclusion_reason}
              </div>
            )}
          </div>

          <div className="metric-grid">
            <Metric label="趋势 T" value={result.trend_score.toFixed(2)} />
            <Metric label="动量 K" value={result.momentum_score.toFixed(2)} />
            <Metric label="斜率 S" value={result.slope.toFixed(6)} />
          </div>

          <OpenPositionSignalSection signal={result.open_position_signal} />
          <StrategySignalSection signal={strategySignal} />
          <MarketDataSection result={result} />
          {/* 实时 MACD 图表暂时隐藏，恢复请取消下面这行的注释
          <RealtimeMacdChart code={result.code} /> */}
        </section>
      )}
    </main>
  );
}

function StrategySignalSection({ signal }: { signal: StrategySignal | null }) {
  if (!signal) return null;
  const labels: Record<StrategySignal["action"], string> = {
    open: "首次/重新建仓",
    add: "策略加仓",
    hold: "策略持有",
    reduce: "策略减仓",
    close: "策略清仓",
    unavailable: "数据不足",
  };
  const isNewEntry = signal.action === "open";
  return (
    <section className="signal-panel panel">
      <div className="section-head signal-head">
        <div>
          <h3>100004 多头趋势策略</h3>
          <p className="muted">独立于 100002-v1 评分的日线策略模拟状态</p>
        </div>
        <span className={`price-change ${isNewEntry ? "signal-active-pill" : "signal-inactive-pill"}`}>
          {labels[signal.action]}
        </span>
      </div>
      <div className="signal-grid">
        <Metric compact label="策略仓位" value={`${(signal.position_after * 100).toFixed(0)}%`} />
        <Metric compact label="本次仓位变化" value={`${signal.position_delta >= 0 ? "+" : ""}${(signal.position_delta * 100).toFixed(0)}%`} />
        <Metric compact label="触发等级 / 卖出规则" value={signal.entry_level ? `L${signal.entry_level}` : signal.sell_rule ?? "--"} />
      </div>
      <p className="helper-text history-note">
        {isNewEntry
          ? "这是空仓用户可参考的首次/重新建仓信号；仍需自行判断风险。"
          : "该动作依赖策略历史模拟仓位与成本，不等同于空仓用户现在的买入建议，也不是您的真实持仓。"}
      </p>
    </section>
  );
}

function OpenPositionSignalSection({
  signal,
}: {
  signal: OpenPositionSignalSummary | null;
}) {
  if (!signal) return null;
  return (
    <section className="signal-panel panel">
      <div className="section-head signal-head">
        <div>
          <h3>开仓信号</h3>
          <p className="muted">独立于评分算法的右侧确认信号</p>
        </div>
        <span
          className={`price-change ${signal.active ? "signal-active-pill" : "signal-inactive-pill"}`}
        >
          {signal.active ? "当前激活" : "当前未激活"}
        </span>
      </div>
      <div className="signal-grid">
        <Metric
          compact
          label="今日是否首次触发"
          value={signal.triggered_today ? "是" : "否"}
        />
        <Metric
          compact
          label={`最近 ${signal.recent_window_days} 个交易日首次触发`}
          value={signal.recent_trigger_date ?? "无"}
        />
        <Metric compact label="信号状态日" value={signal.trade_date} />
      </div>
    </section>
  );
}

function MarketDataSection({ result }: { result: ScoreResult }) {
  const bars = result.price_bars ?? [];
  const summary = result.data_summary;
  const history = result.score_history ?? [];
  const latestHistory = history[history.length - 1] ?? null;
  if (!bars.length || !summary) return null;
  const recentRows = bars.slice(-10).reverse();
  const changeClass =
    summary.change_pct === null
      ? ""
      : summary.change_pct >= 0
        ? "value-up"
        : "value-down";
  return (
    <section className="market-data-grid">
      <div className="panel chart-panel">
        <div className="section-head">
          <div>
            <h3>近 80 日 K 线</h3>
            <p className="muted">Tushare 对齐后的前复权日 K 与成交量</p>
          </div>
          <span className={`price-change ${changeClass}`}>
            {summary.change_pct === null
              ? "--"
              : `${summary.change_pct >= 0 ? "+" : ""}${summary.change_pct.toFixed(2)}%`}
          </span>
        </div>
        <KLineChart
          bars={bars}
          macdPoints={result.macd_points}
          turningPoints={result.turning_points}
          openPositionSignals={result.open_position_signals}
        />
      </div>

      <div className="data-side">
        <div className="panel key-data-panel">
          <h3>关键数据</h3>
          <div className="key-data-list">
            <DataPoint label="最新收盘" value={fmtNumber(summary.latest_close)} />
            <DataPoint label="60日高点" value={fmtNumber(summary.high_60d)} />
            <DataPoint label="60日低点" value={fmtNumber(summary.low_60d)} />
            <DataPoint label="成交量" value={fmtCompact(summary.volume)} />
            <DataPoint label="成交额" value={fmtCompact(summary.amount)} />
            <DataPoint label="主力净流入" value={fmtCompact(summary.net_amount)} />
            <DataPoint
              label="10日主力净流入"
              value={fmtCompact(summary.net_amount_10d)}
            />
          </div>
        </div>
      </div>

      {history.length > 0 && (
        <div className="panel score-history-panel">
          <div className="section-head">
            <div>
              <h3>近 30 日评分曲线</h3>
              <p className="muted">每日预计算分数序列，可与 K 线按日期对照</p>
            </div>
            <span className="price-change score-pill">
              最新 {latestHistory ? latestHistory.score.toFixed(0) : "--"} 分
            </span>
          </div>
          <ScoreTrendKLine history={history} />
        </div>
      )}

      <div className="panel recent-data-panel">
        <div className="section-head">
          <div>
            <h3>最近 10 日数据</h3>
            <p className="muted">行情与资金流对齐后的明细</p>
          </div>
        </div>
        <div className="table-scroll">
          <table className="scan-table compact-table">
            <thead>
              <tr>
                <th>日期</th>
                <th>开盘</th>
                <th>最高</th>
                <th>最低</th>
                <th>收盘</th>
                <th>成交量</th>
                <th>主力净流入</th>
              </tr>
            </thead>
            <tbody>
              {recentRows.map((row) => (
                <tr key={row.trade_date}>
                  <td>{row.trade_date}</td>
                  <td>{fmtNumber(row.open)}</td>
                  <td>{fmtNumber(row.high)}</td>
                  <td>{fmtNumber(row.low)}</td>
                  <td>{fmtNumber(row.close)}</td>
                  <td>{fmtCompact(row.volume)}</td>
                  <td className={row.net_amount >= 0 ? "value-up" : "value-down"}>
                    {fmtCompact(row.net_amount)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

function DataPoint({ label, value }: { label: string; value: string }) {
  return (
    <div className="data-point">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function fmtNumber(value: number): string {
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}

function fmtCompact(value: number): string {
  const abs = Math.abs(value);
  if (abs >= 100_000_000) return `${(value / 100_000_000).toFixed(2)}亿`;
  if (abs >= 10_000) return `${(value / 10_000).toFixed(2)}万`;
  return value.toLocaleString("zh-CN", { maximumFractionDigits: 2 });
}

function Metric({
  label,
  value,
  compact = false,
}: {
  label: string;
  value: string;
  compact?: boolean;
}) {
  return (
    <div className={`panel metric-card ${compact ? "metric-card-compact" : ""}`}>
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}
