import { useEffect, useState } from "react";
import { api, errMsg } from "../api/client";
import type { ScanRun, ScanRunDetail } from "../api/types";
import StockTable from "../components/StockTable";

// Daily scan page: trigger a scan, browse history and quality picks.
export default function DailyScan() {
  const [runs, setRuns] = useState<ScanRun[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [detail, setDetail] = useState<ScanRunDetail | null>(null);
  const [triggering, setTriggering] = useState(false);
  const [gradeFilter, setGradeFilter] = useState<"quality" | "watch" | "all">(
    "quality"
  );
  const [token, setToken] = useState("");
  const [message, setMessage] = useState("");

  function loadRuns() {
    api.listRuns().then((list) => {
      setRuns(list);
      if (list.length > 0 && selectedId === null) {
        setSelectedId(list[0].id);
      }
    });
  }

  useEffect(loadRuns, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Load detail whenever the selected run or filter changes.
  useEffect(() => {
    if (selectedId === null) return;
    api
      .getRun(selectedId, {
        grade: gradeFilter === "all" ? undefined : gradeFilter,
      })
      .then(setDetail)
      .catch((e) => setMessage(errMsg(e)));
  }, [selectedId, gradeFilter]);

  function trigger() {
    if (!token.trim()) {
      setMessage("请先填写扫描 Token（X-Scan-Token）");
      return;
    }
    setTriggering(true);
    setMessage("扫描已触发，可能需要几分钟，请稍候…");
    api
      .triggerScan(token.trim())
      .then((r) => {
        setMessage(r.message);
        loadRuns();
        setSelectedId(r.run_id);
      })
      .catch((e) => setMessage(errMsg(e)))
      .finally(() => setTriggering(false));
  }

  function fmt(ts: string | null): string {
    if (!ts) return "—";
    return new Date(ts).toLocaleString("zh-CN");
  }

  return (
    <div className="container">
      <h2>每日扫描</h2>

      <div className="card">
        <h3>触发扫描</h3>
        <div className="row-gap">
          <input
            className="input"
            style={{ maxWidth: 360 }}
            placeholder="扫描 Token (X-Scan-Token)"
            value={token}
            onChange={(e) => setToken(e.target.value)}
          />
          <button className="btn" onClick={trigger} disabled={triggering}>
            {triggering ? "扫描中…" : "立即扫描全市场"}
          </button>
        </div>
        {message && (
          <div
            style={{
              marginTop: 12,
              color: message.includes("失败") ? "var(--color-danger)" : "var(--color-success)",
            }}
          >
            {message}
          </div>
        )}
        <div className="muted" style={{ marginTop: 8, fontSize: 12 }}>
          生产环境建议用 cron-job.org 每天 16:00 触发该接口。
        </div>
      </div>

      <div className="card">
        <h3>扫描历史</h3>
        {runs.length === 0 ? (
          <div className="muted">暂无扫描记录</div>
        ) : (
          <table className="data">
            <thead>
              <tr>
                <th>ID</th>
                <th>开始时间</th>
                <th>状态</th>
                <th>总数</th>
                <th>优质</th>
                <th>结束时间</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr
                  key={r.id}
                  onClick={() => setSelectedId(r.id)}
                  style={{
                    cursor: "pointer",
                    background: r.id === selectedId ? "#ecf5ff" : undefined,
                  }}
                >
                  <td>{r.id}</td>
                  <td>{fmt(r.started_at)}</td>
                  <td>{r.status}</td>
                  <td>{r.total}</td>
                  <td>{r.quality_count}</td>
                  <td>{fmt(r.finished_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {detail && (
        <div className="card">
          <div className="row-gap" style={{ justifyContent: "space-between" }}>
            <h3>扫描 #{detail.id} 明细</h3>
            <div className="row-gap">
              {(["quality", "watch", "all"] as const).map((g) => (
                <button
                  key={g}
                  className={
                    gradeFilter === g ? "btn" : "btn btn-secondary"
                  }
                  onClick={() => setGradeFilter(g)}
                >
                  {g === "quality" ? "优质" : g === "watch" ? "观望" : "全部"}
                </button>
              ))}
            </div>
          </div>
          <StockTable
            rows={detail.results}
            emptyHint={
              gradeFilter === "quality"
                ? "本次扫描无优质标的"
                : "暂无符合条件的数据"
            }
          />
        </div>
      )}
    </div>
  );
}
