import type { ScanResultItem } from "../api/types";

interface Props {
  rows: ScanResultItem[];
  emptyHint?: string;
}

// Generic table for listing scored stocks (e.g. quality picks of a run).
export default function StockTable({ rows, emptyHint }: Props) {
  if (rows.length === 0) {
    return <div className="muted text-center">{emptyHint ?? "暂无数据"}</div>;
  }
  return (
    <table className="data">
      <thead>
        <tr>
          <th style={{ width: 120 }}>代码</th>
          <th>名称</th>
          <th style={{ width: 120 }}>分数</th>
          <th style={{ width: 100 }}>评级</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.stock_code}>
            <td>{r.stock_code}</td>
            <td>{r.stock_name}</td>
            <td>{r.score.toFixed(2)}</td>
            <td>
              <span
                className={`badge ${
                  r.grade === "quality" ? "badge-quality" : "badge-watch"
                }`}
              >
                {r.grade === "quality" ? "优质" : "观望"}
              </span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
