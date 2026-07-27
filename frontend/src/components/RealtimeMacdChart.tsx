import { useEffect, useRef, useState } from "react";
import { api, errMsg } from "../api/client";
import type { RealtimeMacdPeriod, RealtimeMacdResult } from "../api/types";

// 实时 MACD 轮询间隔。历史分钟序列作为底座，盘中最新分钟柱由 Tushare rt_min
// 持续刷新，所以保持较短轮询让末根分钟柱与 MACD 同步更新。
const POLL_MS = 8000;

const UP_COLOR = "#dc2626";
const DOWN_COLOR = "#16a34a";
const DIF_COLOR = "#f59e0b";
const DEA_COLOR = "#8b5cf6";

const PERIODS: RealtimeMacdPeriod[] = ["15min", "30min"];
const PERIOD_LABEL: Record<RealtimeMacdPeriod, string> = { "15min": "15 分钟", "30min": "30 分钟" };

/** 把 ISO 时间串格式化为 HH:MM，用于分钟级 X 轴标签。 */
function shortTime(iso: string): string {
  const slice = iso.slice(11, 16); // YYYY-MM-DDTHH:MM:... -> HH:MM
  return slice || iso.slice(5, 16); // 兜底
}

/** 实时分钟级 MACD：Canvas 手绘 DIF/DEA/柱状图 + 拐点箭头，前端轮询刷新。 */
export default function RealtimeMacdChart({ code }: { code: string }) {
  const [period, setPeriod] = useState<RealtimeMacdPeriod>("30min");
  const [data, setData] = useState<RealtimeMacdResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    let timeoutId: number | null = null;

    const poll = () => {
      setLoading(true);
      api
        .getRealtimeMacd(code, period)
        .then((result) => {
          if (cancelled) return;
          setData(result);
          setError("");
        })
        .catch((e) => {
          if (cancelled) return;
          setError(errMsg(e));
        })
        .finally(() => {
          if (cancelled) return;
          setLoading(false);
          // 盘外不轮询（分钟柱不再推进），避免无意义请求。
          if (data && !data.is_market_open) return;
          timeoutId = window.setTimeout(poll, POLL_MS);
        });
    };

    setData(null);
    setError("");
    poll();

    return () => {
      cancelled = true;
      if (timeoutId !== null) window.clearTimeout(timeoutId);
    };
    // data.is_market_open 不进依赖：只在 code/period 变化时重启轮询，
    // 盘外停轮询由 finally 内部判断。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code, period]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !data) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    drawMacd(ctx, canvas.width, canvas.height, data);
  }, [data]);

  const points = data?.macd_points ?? [];
  const latest = points.length ? points[points.length - 1] : undefined;
  const macdValue = latest ? 2 * (latest.dif - latest.dea) : undefined;

  return (
    <section className="panel">
      <div className="section-head" style={{ display: "flex", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
        <h3 style={{ margin: 0 }}>实时 MACD（分钟级）</h3>
        <div style={{ display: "inline-flex", gap: 4 }}>
          {PERIODS.map((p) => (
            <button
              key={p}
              type="button"
              onClick={() => setPeriod(p)}
              style={{
                padding: "2px 10px",
                borderRadius: 12,
                border: "1px solid #cbd5e1",
                background: period === p ? "#2563eb" : "#fff",
                color: period === p ? "#fff" : "#475569",
                cursor: "pointer",
                fontSize: 12,
              }}
            >
              {PERIOD_LABEL[p]}
            </button>
          ))}
        </div>
        {data && (
          <span style={{ fontSize: 12, color: data.is_market_open ? DOWN_COLOR : "#94a3b8" }}>
            {data.is_market_open ? "● 交易中" : "○ 已收盘"} · 实时价 {data.realtime_price.toFixed(2)}
          </span>
        )}
        {loading && <span style={{ fontSize: 12, color: "#94a3b8" }}>刷新中…</span>}
      </div>

      {error && <div className="error">{error}</div>}

      {data ? (
        <>
          <div style={{ fontSize: 12, margin: "8px 0", display: "flex", gap: 18 }}>
            <span style={{ color: DIF_COLOR }}>DIF: {fmt(latest?.dif)}</span>
            <span style={{ color: DEA_COLOR }}>DEA: {fmt(latest?.dea)}</span>
            <span style={{ color: macdValue !== undefined && macdValue >= 0 ? UP_COLOR : DOWN_COLOR }}>
              MACD: {fmt(macdValue)}
            </span>
          </div>
          <canvas
            ref={canvasRef}
            width={920}
            height={200}
            style={{ width: "100%", maxWidth: 920, height: 200, display: "block" }}
          />
          {data.turning_points.length > 0 && (
            <div style={{ fontSize: 12, color: "#64748b", marginTop: 4 }}>
              最近拐点 {data.turning_points.length} 个 · 末根未收盘时拐点会随价跳动，仅供参考
            </div>
          )}
          {!data.is_market_open && (
            <div style={{ fontSize: 12, color: "#94a3b8", marginTop: 4 }}>
              已收盘，每 {PERIOD_LABEL[period]} 落定一次；交易时段内末根分钟柱会随实时分钟数据更新。
            </div>
          )}
        </>
      ) : (
        !error && <div style={{ padding: 24, textAlign: "center", color: "#94a3b8" }}>加载中…</div>
      )}
    </section>
  );
}

function fmt(value: number | undefined): string {
  return value === undefined ? "--" : value.toFixed(4);
}

interface PlotPoint {
  time: string;
  dif: number;
  dea: number;
  macd: number;
}

function drawMacd(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  data: RealtimeMacdResult,
) {
  const left = 18;
  const right = 58;
  const top = 22;
  const bottom = 30;
  const plotWidth = Math.max(1, width - left - right);
  const plotHeight = Math.max(1, height - top - bottom);

  const points: PlotPoint[] = data.macd_points.map((point) => ({
    time: point.trade_time,
    dif: point.dif,
    dea: point.dea,
    macd: 2 * (point.dif - point.dea),
  }));
  const turningByTime = new Map(data.turning_points.map((t) => [t.trade_time, t]));

  const values = points.flatMap((p) => [p.dif, p.dea, p.macd, 0]);
  const minRaw = values.length ? Math.min(...values) : -1;
  const maxRaw = values.length ? Math.max(...values) : 1;
  const span = Math.max(maxRaw - minRaw, 0.01);
  const min = minRaw - span * 0.12;
  const max = maxRaw + span * 0.12;
  const xAt = (index: number) => left + (plotWidth * index) / Math.max(points.length - 1, 1);
  const yAt = (value: number) => top + ((max - value) / (max - min)) * plotHeight;

  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);

  // 网格 + 0 轴
  ctx.strokeStyle = "#e2e8f0";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 3; i += 1) {
    const y = top + (plotHeight * i) / 3;
    ctx.beginPath();
    ctx.moveTo(left, y);
    ctx.lineTo(width - right, y);
    ctx.stroke();
  }
  const zeroY = yAt(0);
  ctx.strokeStyle = "#cbd5e1";
  ctx.beginPath();
  ctx.moveTo(left, zeroY);
  ctx.lineTo(width - right, zeroY);
  ctx.stroke();

  // 顶部标签
  ctx.font = "12px system-ui, -apple-system, sans-serif";
  ctx.fillStyle = "#64748b";
  ctx.textAlign = "left";
  ctx.textBaseline = "top";
  ctx.fillText(`MACD 分钟级 · ${data.period}`, left, 4);

  // 柱状图
  const barWidth = Math.max(2, Math.min(8, (plotWidth / Math.max(points.length, 1)) * 0.55));
  for (let i = 0; i < points.length; i += 1) {
    const value = points[i].macd;
    const x = xAt(i);
    const y = yAt(value);
    ctx.fillStyle = value >= 0 ? "rgba(220, 38, 38, 0.55)" : "rgba(22, 163, 74, 0.55)";
    ctx.fillRect(x - barWidth / 2, Math.min(y, zeroY), barWidth, Math.max(1, Math.abs(y - zeroY)));
  }

  // DIF / DEA 折线
  drawLine(ctx, points, xAt, yAt, "dif", DIF_COLOR);
  drawLine(ctx, points, xAt, yAt, "dea", DEA_COLOR);

  // 拐点箭头（末根未收盘的拐点会随价跳动）
  for (let i = 0; i < points.length; i += 1) {
    const turning = turningByTime.get(points[i].time);
    if (!turning) continue;
    const x = xAt(i);
    const y = yAt(points[i].dif) + (turning.direction === "up" ? 16 : -16);
    ctx.fillStyle = turning.direction === "up" ? UP_COLOR : DOWN_COLOR;
    ctx.font = "800 20px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(turning.direction === "up" ? "↑" : "↓", x, y);
  }

  // 右侧刻度
  ctx.fillStyle = "#64748b";
  ctx.font = "11px system-ui, sans-serif";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  ctx.fillText(maxRaw.toFixed(2), width - 8, yAt(maxRaw));
  ctx.fillText("0.00", width - 8, zeroY);
  ctx.fillText(minRaw.toFixed(2), width - 8, yAt(minRaw));

  // X 轴时间标签（HH:MM）
  drawTimeTicks(ctx, points, xAt, height - 14);
}

function drawLine(
  ctx: CanvasRenderingContext2D,
  points: PlotPoint[],
  xAt: (index: number) => number,
  yAt: (value: number) => number,
  key: "dif" | "dea",
  color: string,
) {
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.2;
  let started = false;
  for (let i = 0; i < points.length; i += 1) {
    const value = points[i][key];
    if (value === undefined) {
      started = false;
      continue;
    }
    const x = xAt(i);
    const y = yAt(value);
    if (!started) {
      ctx.moveTo(x, y);
      started = true;
    } else {
      ctx.lineTo(x, y);
    }
  }
  ctx.stroke();
}

function drawTimeTicks(
  ctx: CanvasRenderingContext2D,
  points: { time: string }[],
  xAt: (index: number) => number,
  y: number,
) {
  if (!points.length) return;
  const indexes = Array.from(
    new Set([
      0,
      Math.floor(points.length * 0.25),
      Math.floor(points.length * 0.5),
      Math.floor(points.length * 0.75),
      points.length - 1,
    ]),
  );
  ctx.fillStyle = "#64748b";
  ctx.font = "11px system-ui, sans-serif";
  ctx.textBaseline = "middle";
  for (const index of indexes) {
    const x = xAt(index);
    ctx.textAlign = index === 0 ? "left" : index === points.length - 1 ? "right" : "center";
    ctx.fillText(shortTime(points[index].time), x, y);
  }
}
