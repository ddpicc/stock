import { useEffect, useState } from "react";
import { api, errMsg } from "../api/client";
import type { ScanLatest, ScanRun } from "../api/types";
import ScoreBadge from "../components/ScoreBadge";

const ACTIVE_RUN_STORAGE_KEY = "stock.scan.activeRun";
const POLL_MS = 5000;

export default function MarketScan() {
  const [data, setData] = useState<ScanLatest | null>(null);
  const [loading, setLoading] = useState(true);
  const [tradeDatesLoading, setTradeDatesLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [selectedDate, setSelectedDate] = useState("");
  const [tradeDates, setTradeDates] = useState<string[]>([]);
  const [activeRunId, setActiveRunId] = useState<number | null>(null);
  const [activeRun, setActiveRun] = useState<ScanRun | null>(null);

  function load(tradeDate?: string) {
    setLoading(true);
    setError("");
    return api
      .getLatestScan(20, tradeDate)
      .then((payload) => {
        setData(payload);
        return payload;
      })
      .catch((e) => setError(errMsg(e)))
      .finally(() => setLoading(false));
  }

  function loadTradeDates() {
    setTradeDatesLoading(true);
    return api
      .getScanTradeDates(120)
      .then((payload) => {
        const dates = Array.isArray(payload.trade_dates) ? payload.trade_dates : [];
        setTradeDates(dates);
        setSelectedDate((current) => {
          if (current && dates.includes(current)) return current;
          return dates[0] || current;
        });
      })
      .catch((e) => setError(errMsg(e)))
      .finally(() => setTradeDatesLoading(false));
  }

  useEffect(() => {
    void Promise.all([loadTradeDates(), load()]);
  }, []);

  useEffect(() => {
    const saved = window.localStorage.getItem(ACTIVE_RUN_STORAGE_KEY);
    if (!saved) return;
    const runId = Number(saved);
    if (!Number.isFinite(runId) || runId <= 0) {
      window.localStorage.removeItem(ACTIVE_RUN_STORAGE_KEY);
      return;
    }
    setActiveRunId(runId);
  }, []);

  useEffect(() => {
    if (!activeRunId) return;
    let cancelled = false;

    const poll = () => {
      api
        .getScanRun(activeRunId)
        .then((run) => {
          if (cancelled) return;
          setActiveRun(run);
          setSelectedDate(run.trade_date);
          if (run.status === "running") {
            setRunning(true);
            setMessage(`扫描进行中：${run.trade_date}`);
            window.setTimeout(poll, POLL_MS);
            return;
          }
          setRunning(false);
          window.localStorage.removeItem(ACTIVE_RUN_STORAGE_KEY);
          setActiveRunId(null);
          if (run.status === "done") {
            setMessage(
              `扫描完成：共 ${run.total} 只，成功 ${run.success_count} 只`,
            );
            void load(run.trade_date);
            return;
          }
          setError(run.error || "扫描失败");
        })
        .catch((e) => {
          if (cancelled) return;
          setRunning(false);
          setError(errMsg(e));
        });
    };

    poll();
    return () => {
      cancelled = true;
    };
  }, [activeRunId]);

  function querySelectedDate() {
    if (!selectedDate) return;
    setMessage("");
    void load(selectedDate).then((payload) => {
      if (
        payload?.fallback_applied &&
        payload.resolved_trade_date &&
        payload.resolved_trade_date !== selectedDate
      ) {
        setSelectedDate(payload.resolved_trade_date);
        setMessage(
          `所选日期不是交易日，已自动切换到最近一个已完成扫描日：${payload.resolved_trade_date}`,
        );
      }
    });
  }

  function runSelectedDate() {
    if (!selectedDate) return;
    setRunning(true);
    setError("");
    setMessage("");
    let startedAsync = false;
    api
      .runManualScan(selectedDate)
      .then((result) => {
        setActiveRunId(result.run_id);
        setMessage(`扫描已启动：${result.trade_date}`);
        window.localStorage.setItem(
          ACTIVE_RUN_STORAGE_KEY,
          String(result.run_id),
        );
        startedAsync = result.status === "running";
        if (result.status !== "running") {
          return load(result.trade_date);
        }
      })
      .catch((e) => {
        setError(errMsg(e));
      })
      .finally(() => {
        if (!startedAsync) {
          setRunning(false);
        }
      });
  }

  function cancelActiveRun() {
    if (!activeRunId) return;
    setError("");
    setMessage("");
    api
      .cancelScanRun(activeRunId, "页面手动取消任务")
      .then((run) => {
        setActiveRun(run);
        setRunning(false);
        setMessage(`任务已取消：${run.trade_date}`);
        window.localStorage.removeItem(ACTIVE_RUN_STORAGE_KEY);
        setActiveRunId(null);
      })
      .catch((e) => {
        setError(errMsg(e));
      });
  }

  const run = data?.run ?? null;
  const showingDate = activeRun?.trade_date ?? run?.trade_date ?? selectedDate;
  const visibleRun = activeRun?.status === "running" ? activeRun : run;
  const processedCount = activeRun
    ? activeRun.success_count + activeRun.excluded_count + activeRun.failed_count
    : null;
  const isCollectingData =
    activeRun?.status === "running" &&
    processedCount !== null &&
    processedCount === 0;

  return (
    <main className="container stock-workspace">
      <section className="workspace-head">
        <div>
          <p className="eyebrow">每日市场扫描</p>
          <h1>Top 20 高分股票</h1>
        </div>
      </section>

      <section className="panel scan-toolbar">
        <div className="scan-toolbar-fields">
          <div>
            <label className="field-label" htmlFor="scan-date">
              扫描日期
            </label>
            <select
              id="scan-date"
              className="input"
              value={selectedDate}
              onChange={(e) => setSelectedDate(e.target.value)}
              disabled={running || tradeDatesLoading || tradeDates.length === 0}
            >
              {tradeDates.length === 0 ? (
                <option value="">暂无可选交易日</option>
              ) : (
                tradeDates.map((tradeDate) => (
                  <option key={tradeDate} value={tradeDate}>
                    {tradeDate}
                  </option>
                ))
              )}
            </select>
          </div>
          <button
            className="btn btn-secondary"
            type="button"
            onClick={querySelectedDate}
            disabled={running || tradeDatesLoading || !selectedDate}
          >
            查看该日结果
          </button>
          <button
            className="btn"
            type="button"
            onClick={runSelectedDate}
            disabled={running || tradeDatesLoading || !selectedDate}
          >
            {running ? "扫描中" : "执行该日扫描"}
          </button>
          {activeRun && activeRun.status === "running" && (
            <button
              className="btn btn-secondary"
              type="button"
              onClick={cancelActiveRun}
            >
              取消当前任务
            </button>
          )}
        </div>
        <p className="muted scan-toolbar-note">
          仅支持选择交易日。查看非交易日时会自动回退到最近一个已完成扫描日。
        </p>
        {message && <div className="helper-text">{message}</div>}
        {activeRun && activeRun.status === "running" && (
          <>
            <div className="helper-text">
              任务 #{activeRun.id} 正在执行，离开页面后返回仍会继续查询。
            </div>
            {isCollectingData && (
              <div className="helper-text">
                当前阶段：正在收集全市场行情与资金流数据，完成后才会开始逐只评分。
              </div>
            )}
            <div className="helper-text">
              已处理 {processedCount}/{activeRun.total || "--"}，
              成功 {activeRun.success_count}，
              排除 {activeRun.excluded_count}，
              失败 {activeRun.failed_count}
            </div>
          </>
        )}
      </section>

      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}

      <section className="metric-grid scan-summary-grid">
        <Metric
          label="交易日"
          value={visibleRun?.trade_date ?? showingDate ?? "--"}
        />
        <Metric
          label="扫描总数"
          value={visibleRun ? String(visibleRun.total) : "--"}
        />
        <Metric
          label="成功评分"
          value={visibleRun ? String(visibleRun.success_count) : "--"}
        />
        <Metric
          label="剔除/失败"
          value={
            visibleRun
              ? `${visibleRun.excluded_count}/${visibleRun.failed_count}`
              : "--"
          }
        />
      </section>

      <section className="panel scan-panel">
        <div className="scan-panel-head">
          <div>
            <h2>扫描结果</h2>
            <p className="muted">
              {activeRun && activeRun.status === "running"
                ? `任务运行中 · 交易日 ${activeRun.trade_date} · ${activeRun.algorithm_version}`
                : run
                ? `交易日 ${run.trade_date} · 完成时间 ${fmt(run.finished_at)} · ${run.algorithm_version}`
                : `交易日 ${showingDate} 暂无完成的市场扫描`}
            </p>
          </div>
        </div>

      {loading ? (
          <div className="empty-state">正在加载扫描结果</div>
        ) : !data?.results.length ? (
          <div className="empty-state">
            暂无 Top 20 数据。请确认外部 Cron 已触发扫描。
          </div>
        ) : (
          <div className="table-scroll">
            <table className="scan-table">
              <thead>
                <tr>
                  <th>排名</th>
                  <th>股票</th>
                  <th>市场</th>
                  <th>评分</th>
                  <th>T</th>
                  <th>K</th>
                  <th>S</th>
                </tr>
              </thead>
              <tbody>
                {data.results.map((row, index) => (
                  <tr key={row.code}>
                    <td className="rank-cell">{index + 1}</td>
                    <td>
                      <strong>{row.name || row.code}</strong>
                      <span className="stock-code">{row.code}</span>
                    </td>
                    <td>{row.market}</td>
                    <td>
                      <ScoreBadge score={row.score} grade={row.grade} />
                    </td>
                    <td>{row.trend_score.toFixed(2)}</td>
                    <td>{row.momentum_score.toFixed(2)}</td>
                    <td>{row.slope.toFixed(6)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="panel metric-card">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function fmt(value: string | null): string {
  if (!value) return "未完成";
  return new Date(value).toLocaleString("zh-CN");
}
