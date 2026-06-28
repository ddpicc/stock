import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, errMsg } from "../api/client";
import type {
  PriceBar,
  ScoreHistoryPoint,
  ScoreResult,
  Stock,
} from "../api/types";
import ScoreBadge from "../components/ScoreBadge";

// Single-stock scoring page: type a code/name, get the latest persisted score.
export default function StockQuery() {
  const [keyword, setKeyword] = useState("");
  const [suggestions, setSuggestions] = useState<Stock[]>([]);
  const [result, setResult] = useState<ScoreResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState("");
  const [searchParams] = useSearchParams();

  const cleanKeyword = keyword.trim();
  const directCode = cleanKeyword.match(/^\d{6}$/)?.[0] ?? "";
  const dataSourceText = useMemo(() => {
    if (!result) return "";
    return [
      result.data_sources.market ? `行情 ${result.data_sources.market}` : "",
      result.data_sources.money_flow
        ? `资金 ${result.data_sources.money_flow}`
        : "",
    ]
      .filter(Boolean)
      .join(" · ");
  }, [result]);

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
    api
      .getScore(code)
      .then((r) => setResult(r))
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

  return (
    <main className="container stock-workspace">
      <section className="workspace-head">
        <div>
          <p className="eyebrow">A 股单股评分</p>
          <h1>输入代码或名称，查看最新评分</h1>
        </div>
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
            <Metric label="数据源" value={dataSourceText} compact />
          </div>

          <div className="panel details-panel">
            <details>
              <summary>因子明细</summary>
              <pre>{JSON.stringify(result.factors, null, 2)}</pre>
            </details>
          </div>

          <MarketDataSection result={result} />
        </section>
      )}
    </main>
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
        <CandlestickChart bars={bars} />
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
            <DataPoint label="对齐数据" value={`${summary.bars_count} 日`} />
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
          <ScoreTrendChart history={history} />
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

function CandlestickChart({ bars }: { bars: PriceBar[] }) {
  const width = 760;
  const height = 300;
  const priceHeight = 210;
  const volumeTop = 230;
  const volumeHeight = 52;
  const padX = 18;
  const prices = bars.flatMap((bar) => [bar.high, bar.low]);
  const minPrice = Math.min(...prices);
  const maxPrice = Math.max(...prices);
  const maxVolume = Math.max(...bars.map((bar) => bar.volume), 1);
  const span = Math.max(maxPrice - minPrice, 0.0001);
  const step = (width - padX * 2) / Math.max(bars.length, 1);
  const candleWidth = Math.max(3, Math.min(8, step * 0.55));
  const y = (value: number) => 16 + ((maxPrice - value) / span) * (priceHeight - 28);
  const volumeY = (value: number) =>
    volumeTop + volumeHeight - (value / maxVolume) * volumeHeight;

  return (
    <svg className="kline-chart" viewBox={`0 0 ${width} ${height}`} role="img">
      <title>近 80 日 K 线</title>
      {[0, 1, 2, 3].map((line) => (
        <line
          key={line}
          x1={padX}
          x2={width - padX}
          y1={16 + line * 52}
          y2={16 + line * 52}
          className="chart-grid-line"
        />
      ))}
      {bars.map((bar, index) => {
        const x = padX + index * step + step / 2;
        const up = bar.close >= bar.open;
        const top = y(Math.max(bar.open, bar.close));
        const bottom = y(Math.min(bar.open, bar.close));
        const bodyHeight = Math.max(1, bottom - top);
        return (
          <g key={bar.trade_date}>
            <line
              x1={x}
              x2={x}
              y1={y(bar.high)}
              y2={y(bar.low)}
              className={up ? "candle-up" : "candle-down"}
            />
            <rect
              x={x - candleWidth / 2}
              y={top}
              width={candleWidth}
              height={bodyHeight}
              rx="1"
              className={up ? "candle-up-fill" : "candle-down-fill"}
            />
            <rect
              x={x - candleWidth / 2}
              y={volumeY(bar.volume)}
              width={candleWidth}
              height={volumeTop + volumeHeight - volumeY(bar.volume)}
              className={up ? "volume-up" : "volume-down"}
            />
          </g>
        );
      })}
      <text x={padX} y={296} className="chart-axis-label">
        {bars[0]?.trade_date}
      </text>
      <text x={width - padX} y={296} textAnchor="end" className="chart-axis-label">
        {bars[bars.length - 1]?.trade_date}
      </text>
    </svg>
  );
}

function ScoreTrendChart({ history }: { history: ScoreHistoryPoint[] }) {
  const width = 760;
  const height = 220;
  const padX = 18;
  const padY = 18;
  const minScore = Math.min(...history.map((item) => item.score), 0);
  const maxScore = Math.max(...history.map((item) => item.score), 100);
  const span = Math.max(maxScore - minScore, 1);
  const step = (width - padX * 2) / Math.max(history.length - 1, 1);
  const y = (value: number) =>
    padY + ((maxScore - value) / span) * (height - padY * 2 - 18);
  const path = history
    .map((item, index) => {
      const x = padX + index * step;
      return `${index === 0 ? "M" : "L"}${x.toFixed(2)} ${y(item.score).toFixed(2)}`;
    })
    .join(" ");

  return (
    <svg className="score-trend-chart" viewBox={`0 0 ${width} ${height}`} role="img">
      <title>近 30 日评分曲线</title>
      {[0, 1, 2, 3, 4].map((line) => {
        const score = minScore + (span / 4) * line;
        const py = y(score);
        return (
          <g key={line}>
            <line
              x1={padX}
              x2={width - padX}
              y1={py}
              y2={py}
              className="chart-grid-line"
            />
            <text x={width - padX + 4} y={py + 4} className="chart-axis-label">
              {score.toFixed(0)}
            </text>
          </g>
        );
      })}
      <path d={path} className="score-line" />
      {history.map((item, index) => {
        const x = padX + index * step;
        const cy = y(item.score);
        return (
          <g key={item.trade_date}>
            <circle cx={x} cy={cy} r={3.5} className="score-point" />
            {index === 0 || index === history.length - 1 ? (
              <text
                x={x}
                y={height - 8}
                textAnchor={index === 0 ? "start" : "end"}
                className="chart-axis-label"
              >
                {item.trade_date}
              </text>
            ) : null}
          </g>
        );
      })}
    </svg>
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
