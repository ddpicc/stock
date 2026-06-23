import { useState } from "react";
import { api, errMsg } from "../api/client";
import type { ScoreResult, Stock } from "../api/types";
import ScoreBadge from "../components/ScoreBadge";

// Single-stock scoring page: type a code/name, get the live score.
export default function StockQuery() {
  const [keyword, setKeyword] = useState("");
  const [suggestions, setSuggestions] = useState<Stock[]>([]);
  const [result, setResult] = useState<ScoreResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  // Debounce-free lightweight search on each input change.
  function onKeywordChange(value: string) {
    setKeyword(value);
    setResult(null);
    setError("");
    if (value.trim().length === 0) {
      setSuggestions([]);
      return;
    }
    api
      .searchStocks(value.trim())
      .then(setSuggestions)
      .catch(() => setSuggestions([]));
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
    api
      .getScore(code)
      .then((r) => setResult(r))
      .catch((e) => setError(errMsg(e)))
      .finally(() => setLoading(false));
  }

  function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    // Allow pasting a raw code directly.
    const directCode = keyword.trim().match(/^\d{6}$/);
    if (directCode) {
      void score(directCode[0]);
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
    <div className="container">
      <h2>单股查询</h2>
      <div className="card">
        <form onSubmit={onSubmit}>
          <div style={{ position: "relative" }}>
            <input
              className="input"
              placeholder="输入股票代码，如 600519 / 000001 / 920662"
              value={keyword}
              onChange={(e) => onKeywordChange(e.target.value)}
            />
            {suggestions.length > 0 && (
              <ul
                style={{
                  position: "absolute",
                  zIndex: 10,
                  background: "#fff",
                  border: "1px solid var(--color-border)",
                  borderRadius: 4,
                  listStyle: "none",
                  margin: "4px 0 0",
                  padding: 0,
                  width: "100%",
                  maxHeight: 240,
                  overflow: "auto",
                }}
              >
                {suggestions.map((s) => (
                  <li
                    key={s.code}
                    onClick={() => pick(s)}
                    style={{ padding: "8px 12px", cursor: "pointer" }}
                    onMouseDown={(e) => e.preventDefault()}
                  >
                    {s.name} <span className="muted">{s.code}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
          <div style={{ marginTop: 12 }}>
            <button className="btn" type="submit" disabled={loading}>
              {loading ? "评分中…" : "查询评分"}
            </button>
          </div>
        </form>
        {error && (
          <div style={{ color: "var(--color-danger)", marginTop: 12 }}>
            {error}
          </div>
        )}
      </div>

      {result && (
        <div className="card">
          <h3>
            {result.name}{" "}
            <span className="muted">
              {result.market} {result.code}
            </span>
          </h3>
          <div style={{ margin: "16px 0" }}>
            <ScoreBadge score={result.score} grade={result.grade} />
          </div>
          <div className="muted">
            {result.grade === "quality"
              ? "该股票满足优质标的条件（分数 ≥ 80）。"
              : "该股票暂不满足优质条件，建议观望。"}
          </div>
          <details style={{ marginTop: 16 }}>
            <summary className="muted">因子明细（占位）</summary>
            <pre
              style={{
                background: "#fafafa",
                padding: 12,
                borderRadius: 4,
                overflow: "auto",
              }}
            >
              {JSON.stringify(result.factors, null, 2)}
            </pre>
          </details>
        </div>
      )}
    </div>
  );
}
