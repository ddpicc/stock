import { useEffect, useMemo, useState } from "react";
import { api, errMsg } from "../api/client";
import type {
  RecommendationEvent,
  RecommendationGroup,
  RecommendationSummary,
  RecommendationWindow,
} from "../api/types";

const WINDOWS = [2, 3, 5, 10, 15, 20, 30, 60];
const ALGORITHMS = [
  { value: "", label: "全部算法" },
  { value: "100002", label: "100002 评分" },
  { value: "100003", label: "100003 拐点/MACD" },
  { value: "100004", label: "100004 策略" },
];
const SIGNALS = [
  { value: "", label: "全部信号" },
  { value: "优质", label: "100002 / 优质" },
  { value: "买入触发", label: "100003 / 买入触发" },
  { value: "红色拐点", label: "100003 / 红色拐点" },
  { value: "双重信号", label: "100003 / 双重信号" },
  { value: "首次建仓", label: "100004 / 首次建仓" },
  { value: "加仓", label: "100004 / 加仓" },
];

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

function daysAgo(days: number): string {
  const value = new Date();
  value.setDate(value.getDate() - days);
  return value.toISOString().slice(0, 10);
}

function pct(value: number | null | undefined): string {
  if (value === null || value === undefined) return "--";
  return `${value >= 0 ? "+" : ""}${(value * 100).toFixed(2)}%`;
}

function num(value: number | null | undefined, digits = 2): string {
  if (value === null || value === undefined) return "--";
  return value.toFixed(digits);
}

function rate(value: number | null | undefined): string {
  if (value === null || value === undefined) return "--";
  return `${(value * 100).toFixed(2)}%`;
}

function windowByNumber(
  event: RecommendationEvent,
  window: number,
): RecommendationWindow | undefined {
  return event.windows.find((item) => item.window === window);
}

function eventStatus(event: RecommendationEvent): {
  label: string;
  className: string;
} {
  if (event.windows.some((item) => item.status === "valid")) {
    return { label: "有效", className: "status-pill status-valid" };
  }
  if (event.windows.some((item) => item.status === "pending")) {
    return { label: "待定", className: "status-pill status-pending" };
  }
  return { label: "无效", className: "status-pill status-invalid" };
}

function returnClass(value: number | null | undefined): string {
  if (value === null || value === undefined) return "";
  return value >= 0 ? "return-positive" : "return-negative";
}

function groupKey(group: RecommendationGroup): string {
  return `${group.algorithm}-${group.signal_type}-${group.window}`;
}

export default function RecommendationPerformance() {
  const [startDate, setStartDate] = useState(daysAgo(60));
  const [endDate, setEndDate] = useState(today());
  const [algorithm, setAlgorithm] = useState("");
  const [signalType, setSignalType] = useState("");
  const [composite, setComposite] = useState(false);
  const [summary, setSummary] = useState<RecommendationSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function load() {
    setLoading(true);
    setError("");
    try {
      const result = await api.getRecommendationSummary({
        startDate,
        endDate,
        algorithm,
        signalType,
        composite: composite || undefined,
      });
      setSummary(result);
    } catch (err) {
      setError(errMsg(err));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const events = useMemo(() => {
    if (!summary) return [];
    const rank: Record<string, number> = { 有效: 0, 待定: 1, 无效: 2 };
    return [...summary.events]
      .sort((left, right) => {
        const leftRank = rank[eventStatus(left).label] ?? 3;
        const rightRank = rank[eventStatus(right).label] ?? 3;
        if (leftRank !== rightRank) return leftRank - rightRank;
        return right.trade_date.localeCompare(left.trade_date);
      })
      .slice(0, 300);
  }, [summary]);

  const groups = useMemo(() => {
    if (!summary) return [];
    return [...summary.groups].sort((left, right) => {
      const byAlgorithm = left.algorithm.localeCompare(right.algorithm);
      if (byAlgorithm !== 0) return byAlgorithm;
      const bySignal = left.signal_type.localeCompare(right.signal_type);
      if (bySignal !== 0) return bySignal;
      return left.window - right.window;
    });
  }, [summary]);

  return (
    <main className="container stock-workspace">
      <section className="workspace-head">
        <div>
          <p className="eyebrow">推荐绩效</p>
          <h1>算法推荐成绩单</h1>
          <p className="muted">
            按次日开盘价入场，统计 2/3/5/10/15/20/30/60 个交易日后的毛收益。
            重叠推荐使用 Newey-West 修正。
          </p>
        </div>
      </section>

      <section className="panel recommendation-filters">
        <div>
          <label className="field-label" htmlFor="rec-start">
            开始日期
          </label>
          <input
            id="rec-start"
            className="input"
            type="date"
            value={startDate}
            onChange={(event) => setStartDate(event.target.value)}
          />
        </div>
        <div>
          <label className="field-label" htmlFor="rec-end">
            结束日期
          </label>
          <input
            id="rec-end"
            className="input"
            type="date"
            value={endDate}
            onChange={(event) => setEndDate(event.target.value)}
          />
        </div>
        <div>
          <label className="field-label" htmlFor="rec-algorithm">
            算法
          </label>
          <select
            id="rec-algorithm"
            className="input"
            value={algorithm}
            onChange={(event) => setAlgorithm(event.target.value)}
          >
            {ALGORITHMS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="field-label" htmlFor="rec-signal">
            信号
          </label>
          <select
            id="rec-signal"
            className="input"
            value={signalType}
            onChange={(event) => setSignalType(event.target.value)}
          >
            {SIGNALS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </div>
        <label className="recommendation-checkbox">
          <input
            type="checkbox"
            checked={composite}
            onChange={(event) => setComposite(event.target.checked)}
          />
          只看“均线多头+MACD红箭头”组合
        </label>
        <button className="btn" type="button" onClick={() => void load()} disabled={loading}>
          {loading ? "计算中…" : "查询"}
        </button>
      </section>

      {error && <div className="error-banner">{error}</div>}

      <section className="metric-grid recommendation-metrics">
        <div className="panel metric-card">
          <span>推荐事件</span>
          <strong>{summary?.event_count ?? "--"}</strong>
        </div>
        <div className="panel metric-card">
          <span>有效样本</span>
          <strong>{summary?.valid_count ?? "--"}</strong>
        </div>
        <div className="panel metric-card">
          <span>待定 / 无效</span>
          <strong>
            {summary ? `${summary.pending_count} / ${summary.invalid_count}` : "--"}
          </strong>
        </div>
        <div className="panel metric-card">
          <span>α*（iid 口径）</span>
          <strong>{summary ? rate(summary.alpha_iid) : "--"}</strong>
        </div>
        <div className="panel metric-card">
          <span>α*（NW 口径）</span>
          <strong>{summary ? rate(summary.alpha_nw) : "--"}</strong>
        </div>
        <div className="panel metric-card">
          <span>Δα*</span>
          <strong>{summary ? pct(summary.delta_alpha) : "--"}</strong>
        </div>
      </section>

      <section className="panel">
        <div className="panel-heading">
          <div>
            <h2>算法 / 信号 / 窗口对比</h2>
            <p className="muted">
              样本数少于 {summary?.min_sample ?? 20} 的组只展示描述统计，不输出 t/p。
            </p>
          </div>
        </div>
        <div className="table-scroll">
          <table className="scan-table recommendation-table">
            <thead>
              <tr>
                <th>算法</th>
                <th>信号</th>
                <th>窗口</th>
                <th>样本</th>
                <th>平均收益</th>
                <th>胜率</th>
                <th>盈亏比</th>
                <th>L</th>
                <th>t</th>
                <th>p</th>
                <th>显著</th>
              </tr>
            </thead>
            <tbody>
              {groups.map((group) => (
                <tr key={groupKey(group)}>
                  <td>{group.algorithm}</td>
                  <td>{group.signal_type}</td>
                  <td>{group.window} 日</td>
                  <td>{group.n}</td>
                  <td className={returnClass(group.mean_return)}>
                    {pct(group.mean_return)}
                  </td>
                  <td>{group.win_rate === null ? "--" : rate(group.win_rate)}</td>
                  <td>{num(group.profit_loss_ratio)}</td>
                  <td>{group.lag}</td>
                  <td>{num(group.t_stat, 3)}</td>
                  <td>{num(group.p_value, 4)}</td>
                  <td>
                    {group.sample_sufficient ? (
                      group.significant ? (
                        <span className="status-pill status-valid">显著</span>
                      ) : (
                        <span className="status-pill status-pending">不显著</span>
                      )
                    ) : (
                      <span className="muted">样本不足</span>
                    )}
                  </td>
                </tr>
              ))}
              {groups.length === 0 && (
                <tr>
                  <td colSpan={11} className="empty-state">
                    {loading ? "正在计算…" : "暂无可展示的统计分组"}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel">
        <div className="panel-heading">
          <div>
            <h2>推荐明细</h2>
            <p className="muted">
              有效事件优先展示，最多 300 条；入场价显示原始开盘价，收益按复权价计算。
            </p>
          </div>
        </div>
        <div className="table-scroll">
          <table className="scan-table recommendation-table recommendation-detail-table">
            <thead>
              <tr>
                <th>日期</th>
                <th>算法</th>
                <th>信号</th>
                <th>股票</th>
                <th>入场</th>
                <th>状态</th>
                {WINDOWS.map((window) => (
                  <th key={window}>{window} 日</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {events.map((event) => {
                const status = eventStatus(event);
                return (
                  <tr key={event.event_id}>
                    <td>{event.trade_date}</td>
                    <td>{event.algorithm}</td>
                    <td>
                      {event.signal_type}
                      {event.event_kind && (
                        <span className="event-kind">{event.event_kind}</span>
                      )}
                      {event.composite && <span className="event-kind">组合</span>}
                    </td>
                    <td>
                      <strong className="scan-row-title">
                        {event.stock_name || event.stock_code}
                      </strong>
                      <span className="stock-code">{event.stock_code}</span>
                    </td>
                    <td>
                      <div>{event.entry_date}</div>
                      <span className="stock-code">
                        {event.entry_price > 0
                          ? event.entry_price_raw ?? event.entry_price
                          : "--"}
                      </span>
                    </td>
                    <td>
                      <span className={status.className}>{status.label}</span>
                    </td>
                    {WINDOWS.map((window) => {
                      const item = windowByNumber(event, window);
                      return (
                        <td key={window} className={returnClass(item?.return_value)}>
                          {item?.return_value === null || item?.return_value === undefined
                            ? item?.status === "pending"
                              ? "待定"
                              : "--"
                            : pct(item.return_value)}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
              {events.length === 0 && (
                <tr>
                  <td colSpan={5 + WINDOWS.length + 1} className="empty-state">
                    {loading ? "正在计算…" : "该区间暂无推荐事件"}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </main>
  );
}
