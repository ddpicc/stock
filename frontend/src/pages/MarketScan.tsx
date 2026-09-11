import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api, errMsg } from "../api/client";
import type {
  ScanLatest,
  ScanRestoreSnapshot,
  ScanResult,
  ScanReturnState,
  ScanRun,
  ScanRunStatus,
  StrategyLatest,
  StrategySignal,
} from "../api/types";
import ScoreBadge from "../components/ScoreBadge";

const ACTIVE_RUN_STORAGE_KEY = "stock.scan.activeRun";
const RESTORE_SNAPSHOT_STORAGE_KEY = "stock.scan.returnContext";
const POLL_MS = 5000;

function isActiveScanStatus(status: ScanRunStatus): boolean {
  return status === "queued" || status === "running";
}

function activeRunMessage(run: ScanRun): string {
  return run.status === "queued"
    ? `扫描排队中：${run.trade_date}`
    : `扫描进行中：${run.trade_date}`;
}

function readSavedRunId(): number | null {
  const saved = window.localStorage.getItem(ACTIVE_RUN_STORAGE_KEY);
  if (!saved) return null;
  const runId = Number(saved);
  if (!Number.isFinite(runId) || runId <= 0) {
    window.localStorage.removeItem(ACTIVE_RUN_STORAGE_KEY);
    return null;
  }
  return runId;
}

function readSavedSnapshot(): ScanRestoreSnapshot | null {
  const saved = window.sessionStorage.getItem(RESTORE_SNAPSHOT_STORAGE_KEY);
  if (!saved) return null;
  try {
    return JSON.parse(saved) as ScanRestoreSnapshot;
  } catch {
    window.sessionStorage.removeItem(RESTORE_SNAPSHOT_STORAGE_KEY);
    return null;
  }
}

function sameDate(left: string, right: string): boolean {
  return left.trim() !== "" && left === right;
}

export default function MarketScan() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const [data, setData] = useState<ScanLatest | null>(null);
  const [strategyData, setStrategyData] = useState<StrategyLatest | null>(null);
  const [loading, setLoading] = useState(true);
  const [tradeDatesLoading, setTradeDatesLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [selectedDate, setSelectedDate] = useState(searchParams.get("date") ?? "");
  const [tradeDates, setTradeDates] = useState<string[]>([]);
  const [activeRunId, setActiveRunId] = useState<number | null>(null);
  const [activeRun, setActiveRun] = useState<ScanRun | null>(null);
  const restoredScrollYRef = useRef<number | null>(null);
  // 用于 selectedDate ↔ URL ?date= 的单向收敛同步，避免双向回写造成无限循环
  const hasSyncedDateRef = useRef(false);
  const lastSyncedDateRef = useRef<string | null>(null);
  const restoreState = (location.state as ScanReturnState | null)?.scanContext ?? null;

  function rememberActiveRun(runId: number) {
    window.localStorage.setItem(ACTIVE_RUN_STORAGE_KEY, String(runId));
  }

  function clearRememberedRun() {
    window.localStorage.removeItem(ACTIVE_RUN_STORAGE_KEY);
  }

  function trackActiveRun(run: ScanRun) {
    rememberActiveRun(run.id);
    setActiveRunId(run.id);
    setActiveRun(run);
    setSelectedDate(run.trade_date);
    setRunning(true);
    setError("");
    setMessage(activeRunMessage(run));
  }

  function clearActiveRunTracking() {
    clearRememberedRun();
    setActiveRunId(null);
    setRunning(false);
  }

  function rememberSnapshot(snapshot: ScanRestoreSnapshot) {
    window.sessionStorage.setItem(
      RESTORE_SNAPSHOT_STORAGE_KEY,
      JSON.stringify(snapshot),
    );
  }

  function snapshotForDate(
    scanDate: string,
    nextData: ScanLatest | null = data,
  ): ScanRestoreSnapshot {
    return {
      selectedDate: scanDate,
      data: nextData,
      activeRunId,
      activeRun,
      message,
      scrollY: window.scrollY,
    };
  }

  function hydrateSnapshot(snapshot: ScanRestoreSnapshot) {
    setData(snapshot.data);
    setSelectedDate(snapshot.selectedDate);
    setActiveRun(snapshot.activeRun);
    setActiveRunId(snapshot.activeRunId);
    setRunning(snapshot.activeRun ? isActiveScanStatus(snapshot.activeRun.status) : false);
    setMessage(snapshot.message);
    setError("");
    setLoading(false);
    restoredScrollYRef.current = snapshot.scrollY;
  }

  function load(tradeDate?: string, options: { silent?: boolean } = {}) {
    if (!options.silent) {
      setLoading(true);
    }
    setError("");
    return api
      .getLatestScan(20, tradeDate)
      .then((payload) => {
        const payloadDate = payload.resolved_trade_date ?? payload.run?.trade_date;
        setData(payload);
        if (payloadDate && (!tradeDate || payload.fallback_applied)) {
          setSelectedDate(payloadDate);
        }
        rememberSnapshot(snapshotForDate(payloadDate ?? tradeDate ?? selectedDate, payload));
        void api
          .getLatestStrategy(payloadDate ?? tradeDate)
          .then(setStrategyData)
          .catch(() => setStrategyData(null));
        return payload;
      })
      .catch((e) => setError(errMsg(e)))
      .finally(() => {
        if (!options.silent) {
          setLoading(false);
        }
      });
  }

  function updateDateSearchParam(tradeDate: string, replace = false) {
    const next = new URLSearchParams(searchParams);
    if (tradeDate) {
      next.set("date", tradeDate);
    } else {
      next.delete("date");
    }
    setSearchParams(next, { replace });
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
          // 交给统一的同步 effect 把新日期写回 URL，避免重复/竞争写入
          return dates[0] || current;
        });
      })
      .catch((e) => setError(errMsg(e)))
      .finally(() => setTradeDatesLoading(false));
  }

  async function restoreActiveRun() {
    const savedRunId = readSavedRunId();
    if (savedRunId) {
      try {
        const run = await api.getScanRun(savedRunId);
        setActiveRun(run);
        setSelectedDate(run.trade_date);
        if (isActiveScanStatus(run.status)) {
          trackActiveRun(run);
          return;
        }
        clearRememberedRun();
      } catch {
        clearRememberedRun();
      }
    }

    try {
      const runs = await api.listScanRuns(20);
      const run = runs.find((item) => isActiveScanStatus(item.status));
      if (!run) return;
      trackActiveRun(run);
    } catch {
      // Ignore recovery errors here; regular page loads still work.
    }
  }

  useEffect(() => {
    const queryDate = searchParams.get("date") ?? "";
    const savedSnapshot = readSavedSnapshot();
    const snapshot =
      restoreState && (!queryDate || sameDate(restoreState.selectedDate, queryDate))
        ? restoreState
        : savedSnapshot && (!queryDate || sameDate(savedSnapshot.selectedDate, queryDate))
          ? savedSnapshot
          : null;

    if (snapshot) {
      hydrateSnapshot(snapshot);
    }

    const initialDate = snapshot?.selectedDate || queryDate || undefined;
    void Promise.all([
      loadTradeDates(),
      load(initialDate, { silent: Boolean(snapshot) }),
      restoreActiveRun(),
    ]);
  }, []);

  useEffect(() => {
    if (restoredScrollYRef.current === null) return;
    const scrollY = restoredScrollYRef.current;
    restoredScrollYRef.current = null;
    window.setTimeout(() => window.scrollTo({ top: scrollY, behavior: "auto" }), 0);
  }, [data]);

  // selectedDate 与 URL ?date= 的单向收敛同步：
  // - 首次渲染以 state 为准（初始化来源），写回 URL
  // - 后续谁变了跟谁：URL 变 → 更新 state；state 变 → 更新 URL
  // 用 lastSyncedDateRef 锁住"最后一次已对齐的值"，避免两个方向互相追逐
  useEffect(() => {
    const queryDate = searchParams.get("date") ?? "";

    if (!hasSyncedDateRef.current) {
      // 首次：selectedDate 由 useState(searchParams) 或 snapshot 初始化，以它为准
      hasSyncedDateRef.current = true;
      lastSyncedDateRef.current = selectedDate || null;
      if (queryDate !== selectedDate) {
        updateDateSearchParam(selectedDate, true);
      }
      return;
    }

    const lastSynced = lastSyncedDateRef.current ?? "";
    const urlChanged = queryDate !== lastSynced;
    const stateChanged = selectedDate !== lastSynced;

    if (urlChanged && !stateChanged) {
      // 来源是浏览器前进/后退或外部导航：URL → state
      lastSyncedDateRef.current = queryDate || null;
      setSelectedDate(queryDate);
    } else if (stateChanged && !urlChanged) {
      // 来源是用户切换下拉框：state → URL
      lastSyncedDateRef.current = selectedDate || null;
      if (selectedDate) updateDateSearchParam(selectedDate, true);
    } else if (stateChanged && urlChanged) {
      // 两边都变了：以 state 优先（用户操作意图），避免追逐
      lastSyncedDateRef.current = selectedDate || null;
      if (queryDate !== selectedDate && selectedDate) {
        updateDateSearchParam(selectedDate, true);
      }
    }
  }, [searchParams, selectedDate]);

  useEffect(() => {
    if (!activeRunId) return;
    let cancelled = false;
    let timeoutId: number | null = null;

    const poll = () => {
      api
        .getScanRun(activeRunId)
        .then((run) => {
          if (cancelled) return;
          setActiveRun(run);
          setSelectedDate(run.trade_date);
          if (isActiveScanStatus(run.status)) {
            rememberActiveRun(run.id);
            setRunning(true);
            setError("");
            setMessage(activeRunMessage(run));
            timeoutId = window.setTimeout(poll, POLL_MS);
            return;
          }
          clearActiveRunTracking();
          if (run.status === "done") {
            setMessage(`扫描完成：共 ${run.total} 只，成功 ${run.success_count} 只`);
            void load(run.trade_date);
            return;
          }
          setMessage("");
          setError(run.error || "扫描失败");
        })
        .catch((e) => {
          if (cancelled) return;
          setRunning(true);
          setError(`获取任务状态失败，正在自动重试：${errMsg(e)}`);
          timeoutId = window.setTimeout(poll, POLL_MS);
        });
    };

    poll();
    return () => {
      cancelled = true;
      if (timeoutId !== null) {
        window.clearTimeout(timeoutId);
      }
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
    api
      .runManualScan(selectedDate)
      .then((result) => {
        if (isActiveScanStatus(result.status)) {
          trackActiveRun({
            id: result.run_id,
            trade_date: result.trade_date,
            algorithm_version: result.algorithm_version,
            status: result.status,
            total: activeRun?.id === result.run_id ? activeRun.total : 0,
            quality_count: activeRun?.id === result.run_id ? activeRun.quality_count : 0,
            watch_count: activeRun?.id === result.run_id ? activeRun.watch_count : 0,
            weak_count: activeRun?.id === result.run_id ? activeRun.weak_count : 0,
            success_count: activeRun?.id === result.run_id ? activeRun.success_count : 0,
            excluded_count: activeRun?.id === result.run_id ? activeRun.excluded_count : 0,
            failed_count: activeRun?.id === result.run_id ? activeRun.failed_count : 0,
            macd_buy_triggered_count: activeRun?.id === result.run_id ? activeRun.macd_buy_triggered_count : 0,
            macd_buy_active_count: activeRun?.id === result.run_id ? activeRun.macd_buy_active_count : 0,
            macd_turning_up_count: activeRun?.id === result.run_id ? activeRun.macd_turning_up_count : 0,
            macd_both_signal_count: activeRun?.id === result.run_id ? activeRun.macd_both_signal_count : 0,
            zero_effective: activeRun?.id === result.run_id ? activeRun.zero_effective : false,
            started_at:
              activeRun?.id === result.run_id
                ? activeRun.started_at
                : new Date().toISOString(),
            finished_at: null,
            error: null,
          });
          return;
        }
        clearActiveRunTracking();
        if (result.status === "done") {
          setMessage(result.message);
          void load(result.trade_date);
          return;
        }
        setError(result.message || "扫描失败");
      })
      .catch((e) => {
        setRunning(false);
        setError(errMsg(e));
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
        clearActiveRunTracking();
        setMessage(`任务已取消：${run.trade_date}`);
      })
      .catch((e) => {
        setError(errMsg(e));
      });
  }

  function openStock(row: { code: string; trade_date: string }) {
    const scanDate = row.trade_date || selectedDate;
    if (!scanDate) return;
    const scanContext = snapshotForDate(scanDate);
    rememberSnapshot(scanContext);
    navigate(
      `/?code=${encodeURIComponent(row.code)}&from=scan&scanDate=${encodeURIComponent(scanDate)}`,
      { state: { scanContext } },
    );
  }

  function onStockRowKeyDown(
    event: React.KeyboardEvent<HTMLTableRowElement>,
    row: ScanResult,
  ) {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    openStock(row);
  }

  // 复用：渲染一个含排名/股票/评分的扫描结果表格（供各 MACD 指标列表共用）。
  function renderResultTable(rows: ScanResult[], keyPrefix: string) {
    return (
      <div className="table-scroll-hint">
        <span className="table-scroll-tip">← 横向滑动查看更多 →</span>
        <div className="table-scroll">
          <table className="scan-table">
          <thead>{TABLE_HEADERS}</thead>
          <tbody>
            {rows.map((row, index) => (
              <tr
                key={`${keyPrefix}-${row.code}`}
                className="scan-row-link"
                role="link"
                tabIndex={0}
                onClick={() => openStock(row)}
                onKeyDown={(event) => onStockRowKeyDown(event, row)}
              >
                <td className="rank-cell">{index + 1}</td>
                <td>
                  <strong className="scan-row-title">{row.name || row.code}</strong>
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
      </div>
    );
  }

  function renderStrategyTable(rows: StrategySignal[], keyPrefix: string) {
    return (
      <div className="table-scroll">
        <table className="scan-table">
          <thead><tr><th>股票</th><th>动作</th><th>策略仓位</th><th>变化</th><th>规则</th></tr></thead>
          <tbody>{rows.map((row) => (
            <tr key={`${keyPrefix}-${row.code}`} className="scan-row-link" onClick={() => openStock(row)}>
              <td><strong className="scan-row-title">{row.name || row.code}</strong><span className="stock-code">{row.code}</span></td>
              <td>{row.action === "open" ? "首次/重新建仓" : row.action === "add" ? "策略加仓" : row.action === "close" ? "策略清仓" : "策略减仓"}</td>
              <td>{(row.position_after * 100).toFixed(0)}%</td>
              <td>{`${row.position_delta >= 0 ? "+" : ""}${(row.position_delta * 100).toFixed(0)}%`}</td>
              <td>{row.entry_level ? `L${row.entry_level}` : row.sell_rule ?? "--"}</td>
            </tr>
          ))}</tbody>
        </table>
      </div>
    );
  }

  const run = data?.run ?? null;
  const isActiveRun = activeRun ? isActiveScanStatus(activeRun.status) : false;
  const showingDate = activeRun?.trade_date ?? run?.trade_date ?? selectedDate;
  const visibleRun = isActiveRun ? activeRun : run;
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
          {activeRun && isActiveScanStatus(activeRun.status) && (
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
        {activeRun && isActiveScanStatus(activeRun.status) && (
          <>
            <div className="helper-text">
              任务 #{activeRun.id} {activeRun.status === "queued" ? "已排队" : "正在执行"}
              ，离开页面后返回仍会继续查询。
            </div>
            {activeRun.status === "queued" ? (
              <div className="helper-text">当前阶段：任务已入队，等待后台开始执行。</div>
            ) : (
              <>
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
          </>
        )}
      </section>

      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}

      {run?.zero_effective && !isActiveRun && (
        <div className="alert alert-warning" role="status">
          该日扫描已结束，但当日行情或资金流尚未完全对齐，未能产生有效评分（成功 0 只）。
          建议稍后点击「执行该日扫描」重新运行。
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
        <Metric
          label="MACD红色↑拐点"
          value={visibleRun ? String(visibleRun.macd_turning_up_count) : "--"}
        />
        <Metric
          label="均线多头首次建仓"
          value={strategyData?.run ? String(strategyData.run.open_count) : "--"}
        />
        <Metric
          label="MACD买入触发"
          value={visibleRun ? String(visibleRun.macd_buy_triggered_count) : "--"}
        />
        <Metric
          label="买入+拐点双重"
          value={visibleRun ? String(visibleRun.macd_both_signal_count) : "--"}
        />
      </section>

      <CollapsibleScanSection
        title="均线多头+MACD红箭头买入"
        subtitle="同时满足买入信号+红色↑拐点，以及均线多头首次/重新建仓的股票"
        count={data?.macd_both_open_results.length}
        loading={loading}
        emptyHint="该交易日暂无均线多头+MACD红箭头买入股票"
        highlight
        defaultOpen
      >
        {renderResultTable(data?.macd_both_open_results ?? [], "macd-both-open")}
      </CollapsibleScanSection>

      <CollapsibleScanSection
        title="买入信号 + 红色↑拐点（双重）"
        subtitle="扫描交易日当天同时满足 MACD 买入触发与上行拐点的股票，信号强度最高"
        count={visibleRun?.macd_both_signal_count}
        loading={loading}
        emptyHint="该交易日无双重信号股票"
        highlight
        defaultOpen
      >
        {renderResultTable(data?.macd_both_signal_results ?? [], "macd-both")}
      </CollapsibleScanSection>

      <CollapsibleScanSection
        title="最近一日 MACD 买入触发"
        subtitle="使用日线 MACD 开仓信号，统计扫描交易日首次触发的股票"
        count={visibleRun?.macd_buy_triggered_count}
        loading={loading}
        emptyHint="该交易日无新增 MACD 买入触发股票"
      >
        {renderResultTable(data?.macd_buy_results ?? [], "macd-buy")}
      </CollapsibleScanSection>

      <CollapsibleScanSection
        title="MACD 红色↑拐点"
        subtitle="使用日线 MACD 拐点检测，展示扫描交易日当天为 DIF 上行拐点的股票（对应 K 线图红色 ↑）"
        count={visibleRun?.macd_turning_up_count}
        loading={loading}
        emptyHint="该交易日无 MACD 上行拐点股票"
      >
        {renderResultTable(data?.macd_turning_up_results ?? [], "macd-turning")}
      </CollapsibleScanSection>

      <CollapsibleScanSection
        title="均线多头 首次/重新建仓"
        subtitle="仅此类信号可作为空仓用户的新的入场参考；其他策略动作依赖模拟历史仓位。"
        count={strategyData?.open_signals.length}
        loading={loading}
        emptyHint="该日暂无均线多头首次/重新建仓信号"
        highlight
        defaultOpen
      >
        {renderStrategyTable(strategyData?.open_signals ?? [], "strategy-open")}
      </CollapsibleScanSection>

      <CollapsibleScanSection
        title="均线多头 策略卖出"
        subtitle="减仓或清仓仅适用于按该策略已建立模拟仓位的状态，不是空仓用户的买入建议。"
        count={strategyData?.sell_signals.length}
        loading={loading}
        emptyHint="该日暂无均线多头策略卖出信号"
      >
        {renderStrategyTable(strategyData?.sell_signals ?? [], "strategy-sell")}
      </CollapsibleScanSection>

      <CollapsibleScanSection
        title="趋势动能量化模型"
        subtitle={
          activeRun && isActiveScanStatus(activeRun.status)
            ? `${activeRun.status === "queued" ? "任务排队中" : "任务运行中"} · 交易日 ${activeRun.trade_date} · ${activeRun.algorithm_version}`
            : run
              ? `交易日 ${run.trade_date} · 完成时间 ${fmt(run.finished_at)} · ${run.algorithm_version}`
              : `交易日 ${showingDate} 暂无完成的市场扫描`
        }
        count={data?.results.length}
        loading={loading}
        emptyHint="暂无 Top 20 数据。请确认外部 Cron 已触发扫描。"
      >
        {renderResultTable(data?.results ?? [], "score")}
      </CollapsibleScanSection>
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

const TABLE_HEADERS = (
  <tr>
    <th>排名</th>
    <th>股票</th>
    <th>市场</th>
    <th>评分</th>
    <th>T</th>
    <th>K</th>
    <th>S</th>
  </tr>
);

interface CollapsibleScanSectionProps {
  title: string;
  subtitle: string;
  count?: number;
  loading: boolean;
  emptyHint: string;
  /** 标记为「重要」(如双重信号)，标题左侧显示醒目徽标 */
  highlight?: boolean;
  /** 默认是否展开，默认折叠 */
  defaultOpen?: boolean;
  children: ReactNode;
}

/**
 * 可折叠的扫描结果区块：标题栏可点击展开/收起，右侧显示计数徽标与展开箭头。
 * 默认折叠，让页面在汇总卡片之外保持简洁。
 */
function CollapsibleScanSection({
  title,
  subtitle,
  count,
  loading,
  emptyHint,
  highlight = false,
  defaultOpen = false,
  children,
}: CollapsibleScanSectionProps) {
  const [open, setOpen] = useState(defaultOpen);
  const hasCount = typeof count === "number" ? count > 0 : !loading;
  return (
    <section className="panel scan-panel">
      <button
        type="button"
        className="scan-panel-head scan-panel-head--collapsible"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        <div className="scan-panel-head-text">
          <h2>
            {title}
            {highlight && <span className="scan-highlight-badge">★</span>}
          </h2>
          <p className="muted">{subtitle}</p>
        </div>
        <div className="scan-panel-head-right">
          {typeof count === "number" && (
            <span className="scan-count-badge">{count}</span>
          )}
          <span className={`scan-toggle ${open ? "is-open" : ""}`} aria-hidden>
            ▼
          </span>
        </div>
      </button>
      {open &&
        (loading ? (
          <div className="empty-state">{emptyHint}</div>
        ) : hasCount ? (
          children
        ) : (
          <div className="empty-state">{emptyHint}</div>
        ))}
    </section>
  );
}
