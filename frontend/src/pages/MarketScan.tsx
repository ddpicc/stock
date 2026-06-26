import { useEffect, useState } from "react";
import { api, errMsg } from "../api/client";
import type { ScanLatest } from "../api/types";
import ScoreBadge from "../components/ScoreBadge";

export default function MarketScan() {
  const [data, setData] = useState<ScanLatest | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  function load() {
    setLoading(true);
    setError("");
    api
      .getLatestScan(20)
      .then(setData)
      .catch((e) => setError(errMsg(e)))
      .finally(() => setLoading(false));
  }

  useEffect(load, []);

  const run = data?.run ?? null;

  return (
    <main className="container stock-workspace">
      <section className="workspace-head">
        <div>
          <p className="eyebrow">每日市场扫描</p>
          <h1>Top 20 高分股票</h1>
        </div>
      </section>

      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}

      <section className="metric-grid scan-summary-grid">
        <Metric label="交易日" value={run?.trade_date ?? "--"} />
        <Metric label="扫描总数" value={run ? String(run.total) : "--"} />
        <Metric label="成功评分" value={run ? String(run.success_count) : "--"} />
        <Metric
          label="剔除/失败"
          value={run ? `${run.excluded_count}/${run.failed_count}` : "--"}
        />
      </section>

      <section className="panel scan-panel">
        <div className="scan-panel-head">
          <div>
            <h2>最新结果</h2>
            <p className="muted">
              {run
                ? `${fmt(run.finished_at)} · ${run.algorithm_version}`
                : "暂无完成的市场扫描"}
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
