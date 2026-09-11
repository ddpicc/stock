import { useEffect, useRef } from "react";
import {
  CandleType,
  dispose,
  init,
  type Chart,
  type DeepPartial,
  type Styles,
} from "klinecharts";
import type {
  MacdPoint,
  OpenPositionSignalPoint,
  PriceBar,
  TurningPoint,
} from "../api/types";

// 把 "YYYY-MM-DD" 这种日线日期转成 UTC 时间戳，避免本地时区把日期往前推一天。
function dateToUtcTimestamp(dateStr: string): number {
  const [y, m, d] = dateStr.split("-").map(Number);
  return Date.UTC(y, (m ?? 1) - 1, d ?? 1);
}

// A 股配色：红涨绿跌（与页面现有配色一致）。
const A_STOCK_STYLES: DeepPartial<Styles> = {
  candle: {
    type: CandleType.CandleUpStroke,
    bar: {
      upColor: "#dc2626",
      downColor: "#16a34a",
      upBorderColor: "#dc2626",
      downBorderColor: "#16a34a",
      upWickColor: "#dc2626",
      downWickColor: "#16a34a",
    },
  },
};

const CANDLE_PANE_ID = "candle_pane";
const UP_COLOR = "#dc2626";
const DOWN_COLOR = "#16a34a";

/**
 * K 线图：主图为蜡烛 + MA5/MA10/MA20，副图为成交量。
 * 用 KLineCharts v9 实现，替换原来的手写 SVG。
 */
export default function KLineChart({
  bars,
  macdPoints = [],
  turningPoints = [],
  openPositionSignals = [],
}: {
  bars: PriceBar[];
  macdPoints?: MacdPoint[];
  turningPoints?: TurningPoint[];
  openPositionSignals?: OpenPositionSignalPoint[];
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<Chart | null>(null);

  // 初始化图表（主图 + 成交量）
  useEffect(() => {
    if (!containerRef.current) return;
    const chart = init(containerRef.current, { styles: A_STOCK_STYLES });
    chartRef.current = chart;
    // 主图叠加均线；isStack=true 表示在蜡烛图同 pane 叠加
    chart?.createIndicator("MA", true, {
      id: CANDLE_PANE_ID,
      // Keep the latest candle/MA labels away from the top tooltip and price ticks.
      gap: { top: 0.3, bottom: 0.1 },
    });
    // 成交量独立副图
    chart?.createIndicator("VOL");

    return () => {
      if (containerRef.current) dispose(containerRef.current);
      chartRef.current = null;
    };
  }, []);

  // 数据更新
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart || !bars.length) return;
    const klineData = bars.map((bar) => ({
      timestamp: dateToUtcTimestamp(bar.trade_date),
      open: bar.open,
      high: bar.high,
      low: bar.low,
      close: bar.close,
      volume: bar.volume,
    }));
    chart.applyNewData(klineData);
  }, [bars]);

  return (
    <div className="kline-stack">
      <div ref={containerRef} className="kline-container" role="img" aria-label="近 80 日 K 线" />
      <BackendMacdChart
        bars={bars}
        macdPoints={macdPoints}
        turningPoints={turningPoints}
        openPositionSignals={openPositionSignals}
      />
    </div>
  );
}

function BackendMacdChart({
  bars,
  macdPoints,
  turningPoints,
  openPositionSignals,
}: {
  bars: PriceBar[];
  macdPoints: MacdPoint[];
  turningPoints: TurningPoint[];
  openPositionSignals: OpenPositionSignalPoint[];
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const hoverIndexRef = useRef<number | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const parent = canvas?.parentElement;
    if (!canvas || !parent || !bars.length) return;
    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      const width = parent.clientWidth;
      const height = 168;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      drawBackendMacdCanvas(
        ctx,
        width,
        height,
        bars,
        macdPoints,
        turningPoints,
        openPositionSignals,
        hoverIndexRef.current,
      );
    };
    const handleMove = (event: MouseEvent) => {
      const rect = canvas.getBoundingClientRect();
      const left = 18;
      const right = 58;
      const plotWidth = Math.max(1, rect.width - left - right);
      const relativeX = event.clientX - rect.left - left;
      const rawIndex = Math.round(
        (relativeX / plotWidth) * Math.max(bars.length - 1, 1),
      );
      hoverIndexRef.current = Math.max(0, Math.min(bars.length - 1, rawIndex));
      draw();
    };
    const handleLeave = () => {
      hoverIndexRef.current = null;
      draw();
    };
    draw();
    canvas.addEventListener("mousemove", handleMove);
    canvas.addEventListener("mouseleave", handleLeave);
    window.addEventListener("resize", draw);
    return () => {
      canvas.removeEventListener("mousemove", handleMove);
      canvas.removeEventListener("mouseleave", handleLeave);
      window.removeEventListener("resize", draw);
    };
  }, [bars, macdPoints, turningPoints, openPositionSignals]);

  return (
    <div className="backend-macd-chart">
      <canvas ref={canvasRef} aria-label="100003 MACD 指标" />
    </div>
  );
}

function drawBackendMacdCanvas(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  bars: PriceBar[],
  macdPoints: MacdPoint[],
  turningPoints: TurningPoint[],
  openPositionSignals: OpenPositionSignalPoint[],
  hoverIndex: number | null,
) {
  const left = 18;
  const right = 58;
  const top = 22;
  const bottom = 36;
  const plotWidth = Math.max(1, width - left - right);
  const plotHeight = Math.max(1, height - top - bottom);
  const macdByDate = new Map(macdPoints.map((point) => [point.trade_date, point]));
  const signalByDate = new Map(
    openPositionSignals.map((point) => [point.trade_date, point]),
  );
  const points = bars.map((bar) => {
    const macd = macdByDate.get(bar.trade_date);
    const signal = signalByDate.get(bar.trade_date);
    return {
      date: bar.trade_date,
      dif: macd?.dif,
      dea: macd?.dea,
      macd: macd ? 2 * (macd.dif - macd.dea) : undefined,
      signalActive: signal?.active ?? false,
      signalTriggered: signal?.triggered ?? false,
    };
  });
  const values = points.flatMap((point) =>
    [point.dif, point.dea, point.macd, 0].filter(
      (value): value is number => value !== undefined && Number.isFinite(value),
    ),
  );
  const minRaw = values.length ? Math.min(...values) : -1;
  const maxRaw = values.length ? Math.max(...values) : 1;
  const span = Math.max(maxRaw - minRaw, 0.01);
  const min = minRaw - span * 0.12;
  const max = maxRaw + span * 0.12;
  const xAt = (index: number) =>
    left + (plotWidth * index) / Math.max(points.length - 1, 1);
  const yAt = (value: number) => top + ((max - value) / (max - min)) * plotHeight;

  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);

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

  ctx.font = "12px system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.fillStyle = "#64748b";
  ctx.textAlign = "left";
  ctx.textBaseline = "top";
  const latest = [...points].reverse().find((point) => point.dif !== undefined);
  ctx.fillText("MACD(100003)", left, 4);
  if (latest?.dif !== undefined && latest.dea !== undefined && latest.macd !== undefined) {
    ctx.fillStyle = "#f59e0b";
    ctx.fillText(`DIF: ${latest.dif.toFixed(4)}`, left + 96, 4);
    ctx.fillStyle = "#8b5cf6";
    ctx.fillText(`DEA: ${latest.dea.toFixed(4)}`, left + 190, 4);
    ctx.fillStyle = latest.macd >= 0 ? UP_COLOR : DOWN_COLOR;
    ctx.fillText(`MACD: ${latest.macd.toFixed(4)}`, left + 286, 4);
  }

  const barWidth = Math.max(2, Math.min(8, plotWidth / Math.max(points.length, 1) * 0.55));
  for (let index = 0; index < points.length; index += 1) {
    const value = points[index].macd;
    if (value === undefined) continue;
    const x = xAt(index);
    const y = yAt(value);
    ctx.fillStyle = value >= 0 ? "rgba(220, 38, 38, 0.55)" : "rgba(22, 163, 74, 0.55)";
    ctx.fillRect(x - barWidth / 2, Math.min(y, zeroY), barWidth, Math.max(1, Math.abs(y - zeroY)));
  }

  drawCanvasLine(ctx, points, xAt, yAt, "dif", "#f59e0b");
  drawCanvasLine(ctx, points, xAt, yAt, "dea", "#8b5cf6");

  const indexByDate = new Map(points.map((point, index) => [point.date, index]));
  for (const turning of turningPoints) {
    const index = indexByDate.get(turning.trade_date);
    if (index === undefined) continue;
    const x = xAt(index);
    const y = yAt(turning.dif) + (turning.direction === "up" ? 16 : -16);
    ctx.fillStyle = turning.direction === "up" ? UP_COLOR : DOWN_COLOR;
    ctx.font = "800 22px system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(turning.direction === "up" ? "↑" : "↓", x, y);
  }

  points.forEach((point, index) => {
    if (!point.signalTriggered || point.dif === undefined) return;
    const x = xAt(index);
    const y = yAt(point.dif) - 20;
    ctx.fillStyle = "#2563eb";
    ctx.beginPath();
    ctx.arc(x, y, 10, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#ffffff";
    ctx.font = "800 12px system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText("B", x, y);
  });

  ctx.fillStyle = "#64748b";
  ctx.font = "12px system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  ctx.fillText(maxRaw.toFixed(2), width - 8, yAt(maxRaw));
  ctx.fillText("0.00", width - 8, zeroY);
  ctx.fillText(minRaw.toFixed(2), width - 8, yAt(minRaw));

  drawDateTicks(ctx, points, xAt, height - 16);
  if (hoverIndex !== null) {
    drawMacdHover(ctx, points, hoverIndex, xAt, yAt, left, width - right, top, height - bottom);
  }
}

function drawDateTicks(
  ctx: CanvasRenderingContext2D,
  points: { date: string }[],
  xAt: (index: number) => number,
  y: number,
) {
  if (!points.length) return;
  const indexes = Array.from(
    new Set([0, Math.floor(points.length * 0.25), Math.floor(points.length * 0.5), Math.floor(points.length * 0.75), points.length - 1]),
  );
  ctx.fillStyle = "#64748b";
  ctx.font = "12px system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textBaseline = "middle";
  for (const index of indexes) {
    const x = xAt(index);
    ctx.textAlign = index === 0 ? "left" : index === points.length - 1 ? "right" : "center";
    ctx.fillText(shortDate(points[index].date), x, y);
  }
}

function drawMacdHover(
  ctx: CanvasRenderingContext2D,
  points: { date: string; dif?: number; dea?: number; macd?: number }[],
  index: number,
  xAt: (index: number) => number,
  yAt: (value: number) => number,
  left: number,
  right: number,
  top: number,
  bottom: number,
) {
  const point = points[index];
  const x = xAt(index);
  ctx.save();
  ctx.strokeStyle = "#94a3b8";
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(x, top);
  ctx.lineTo(x, bottom);
  ctx.stroke();
  ctx.setLineDash([]);

  if (point.dif !== undefined) {
    ctx.fillStyle = "#f59e0b";
    ctx.beginPath();
    ctx.arc(x, yAt(point.dif), 3, 0, Math.PI * 2);
    ctx.fill();
  }
  if (point.dea !== undefined) {
    ctx.fillStyle = "#8b5cf6";
    ctx.beginPath();
    ctx.arc(x, yAt(point.dea), 3, 0, Math.PI * 2);
    ctx.fill();
  }

  const lines = [
    point.date,
    `DIF ${fmtMacd(point.dif)}`,
    `DEA ${fmtMacd(point.dea)}`,
    `MACD ${fmtMacd(point.macd)}`,
  ];
  const boxWidth = 132;
  const boxHeight = 72;
  const boxX = Math.min(Math.max(x + 10, left), right - boxWidth);
  const boxY = top + 6;
  ctx.fillStyle = "rgba(255, 255, 255, 0.94)";
  ctx.strokeStyle = "#cbd5e1";
  ctx.lineWidth = 1;
  roundRect(ctx, boxX, boxY, boxWidth, boxHeight, 6);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#334155";
  ctx.font = "12px system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textAlign = "left";
  ctx.textBaseline = "top";
  lines.forEach((line, lineIndex) => {
    ctx.fillText(line, boxX + 8, boxY + 7 + lineIndex * 15);
  });
  ctx.restore();
}

function roundRect(
  ctx: CanvasRenderingContext2D,
  x: number,
  y: number,
  width: number,
  height: number,
  radius: number,
) {
  ctx.beginPath();
  ctx.moveTo(x + radius, y);
  ctx.lineTo(x + width - radius, y);
  ctx.quadraticCurveTo(x + width, y, x + width, y + radius);
  ctx.lineTo(x + width, y + height - radius);
  ctx.quadraticCurveTo(x + width, y + height, x + width - radius, y + height);
  ctx.lineTo(x + radius, y + height);
  ctx.quadraticCurveTo(x, y + height, x, y + height - radius);
  ctx.lineTo(x, y + radius);
  ctx.quadraticCurveTo(x, y, x + radius, y);
  ctx.closePath();
}

function shortDate(date: string): string {
  return date.slice(5);
}

function fmtMacd(value: number | undefined): string {
  return value === undefined ? "--" : value.toFixed(4);
}

function drawCanvasLine(
  ctx: CanvasRenderingContext2D,
  points: { dif?: number; dea?: number }[],
  xAt: (index: number) => number,
  yAt: (value: number) => number,
  key: "dif" | "dea",
  color: string,
) {
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1.2;
  let started = false;
  for (let index = 0; index < points.length; index += 1) {
    const value = points[index][key];
    if (value === undefined) {
      started = false;
      continue;
    }
    const x = xAt(index);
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

/**
 * 评分趋势折线图：单条曲线，展示近 30 日评分。
 * 复用 KLineCharts 的折线指标实现，统一图表技术栈。
 */
export function ScoreTrendKLine({
  history,
}: {
  history: { trade_date: string; score: number }[];
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const hoverIndexRef = useRef<number | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const parent = canvas?.parentElement;
    if (!canvas || !parent) return;
    const points = history.slice(-30);

    const draw = () => {
      const dpr = window.devicePixelRatio || 1;
      const width = parent.clientWidth;
      const height = 220;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      drawScoreTrendCanvas(ctx, width, height, points, hoverIndexRef.current);
    };

    const handleMove = (event: MouseEvent) => {
      if (!points.length) return;
      const rect = canvas.getBoundingClientRect();
      const left = 18;
      const right = 58;
      const plotWidth = Math.max(1, rect.width - left - right);
      const relativeX = event.clientX - rect.left - left;
      const rawIndex = Math.round(
        (relativeX / plotWidth) * Math.max(points.length - 1, 1),
      );
      hoverIndexRef.current = Math.max(0, Math.min(points.length - 1, rawIndex));
      draw();
    };

    const handleLeave = () => {
      hoverIndexRef.current = null;
      draw();
    };

    draw();
    canvas.addEventListener("mousemove", handleMove);
    canvas.addEventListener("mouseleave", handleLeave);
    window.addEventListener("resize", draw);
    return () => {
      canvas.removeEventListener("mousemove", handleMove);
      canvas.removeEventListener("mouseleave", handleLeave);
      window.removeEventListener("resize", draw);
    };
  }, [history]);

  return (
    <div className="score-trend-chart" role="img" aria-label="近 30 日评分曲线">
      <canvas ref={canvasRef} />
    </div>
  );
}

function drawScoreTrendCanvas(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  history: { trade_date: string; score: number }[],
  hoverIndex: number | null,
) {
  const left = 18;
  const right = 58;
  const top = 18;
  const bottom = 30;
  const plotWidth = Math.max(1, width - left - right);
  const plotHeight = Math.max(1, height - top - bottom);
  const min = 0;
  const max = 100;
  const xAt = (index: number) =>
    left + (plotWidth * index) / Math.max(history.length - 1, 1);
  const yAt = (value: number) => top + ((max - value) / Math.max(max - min, 1)) * plotHeight;

  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);

  ctx.strokeStyle = "#e2e8f0";
  ctx.lineWidth = 1;
  const guideValues = [100, 75, 50, 25, 0];
  for (const guideValue of guideValues) {
    const y = yAt(guideValue);
    ctx.beginPath();
    ctx.moveTo(left, y);
    ctx.lineTo(width - right, y);
    ctx.stroke();
  }

  drawScoreThreshold(ctx, left, width - right, yAt(80), "80", "#f59e0b");
  drawScoreThreshold(ctx, left, width - right, yAt(60), "60", "#ef4444");

  if (history.length) {
    ctx.beginPath();
    history.forEach((item, index) => {
      const x = xAt(index);
      const y = yAt(item.score);
      if (index === 0) {
        ctx.moveTo(x, y);
      } else {
        ctx.lineTo(x, y);
      }
    });
    ctx.lineWidth = 2.5;
    ctx.strokeStyle = "#2563eb";
    ctx.stroke();

    const latest = history[history.length - 1];
    const latestX = xAt(history.length - 1);
    const latestY = yAt(latest.score);
    ctx.fillStyle = "#2563eb";
    ctx.beginPath();
    ctx.arc(latestX, latestY, 4, 0, Math.PI * 2);
    ctx.fill();
  }

  ctx.fillStyle = "#64748b";
  ctx.font = "12px system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  ctx.fillText("100", width - 8, yAt(100));
  ctx.fillText("0", width - 8, yAt(0));

  drawDateTicks(
    ctx,
    history.map((item) => ({ date: item.trade_date })),
    xAt,
    height - 14,
  );

  if (hoverIndex !== null && history[hoverIndex]) {
    drawScoreHover(
      ctx,
      history,
      hoverIndex,
      xAt,
      yAt,
      left,
      width - right,
      top,
      height - bottom,
    );
  }
}

function drawScoreThreshold(
  ctx: CanvasRenderingContext2D,
  left: number,
  right: number,
  y: number,
  label: string,
  color: string,
) {
  ctx.save();
  ctx.strokeStyle = color;
  ctx.lineWidth = 1;
  ctx.setLineDash([6, 6]);
  ctx.beginPath();
  ctx.moveTo(left, y);
  ctx.lineTo(right, y);
  ctx.stroke();
  ctx.setLineDash([]);
  ctx.fillStyle = color;
  ctx.font = "12px system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textAlign = "right";
  ctx.textBaseline = "bottom";
  ctx.fillText(label, right - 6, y - 4);
  ctx.restore();
}

function drawScoreHover(
  ctx: CanvasRenderingContext2D,
  history: { trade_date: string; score: number }[],
  index: number,
  xAt: (index: number) => number,
  yAt: (value: number) => number,
  left: number,
  right: number,
  top: number,
  bottom: number,
) {
  const point = history[index];
  const x = xAt(index);
  const y = yAt(point.score);
  ctx.save();
  ctx.strokeStyle = "#94a3b8";
  ctx.setLineDash([4, 4]);
  ctx.beginPath();
  ctx.moveTo(x, top);
  ctx.lineTo(x, bottom);
  ctx.stroke();
  ctx.setLineDash([]);

  ctx.fillStyle = "#2563eb";
  ctx.beginPath();
  ctx.arc(x, y, 5, 0, Math.PI * 2);
  ctx.fill();
  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 2;
  ctx.stroke();

  const lines = [point.trade_date, `评分 ${point.score.toFixed(0)} 分`];
  const boxWidth = 116;
  const boxHeight = 42;
  const boxX = Math.min(Math.max(x + 10, left), right - boxWidth);
  const boxY = Math.max(top + 6, y - boxHeight - 10);
  ctx.fillStyle = "rgba(255, 255, 255, 0.96)";
  ctx.strokeStyle = "#cbd5e1";
  ctx.lineWidth = 1;
  roundRect(ctx, boxX, boxY, boxWidth, boxHeight, 6);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#334155";
  ctx.font = "12px system-ui, -apple-system, BlinkMacSystemFont, sans-serif";
  ctx.textAlign = "left";
  ctx.textBaseline = "top";
  lines.forEach((line, lineIndex) => {
    ctx.fillText(line, boxX + 8, boxY + 7 + lineIndex * 15);
  });
  ctx.restore();
}
