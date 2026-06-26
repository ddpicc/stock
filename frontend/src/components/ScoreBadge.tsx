import type { Grade } from "../api/types";

interface Props {
  score: number;
  grade: Grade;
}

// Renders the numeric score and a colored quality/watch label.
export default function ScoreBadge({ score, grade }: Props) {
  const cls =
    grade === "quality"
      ? "badge-quality"
      : grade === "weak"
        ? "badge-weak"
        : "badge-watch";
  const label =
    grade === "quality"
      ? "优质标的"
      : grade === "weak"
        ? "弱势标的"
        : "观望标的";
  return (
    <span className="score-badge">
      <strong>{score.toFixed(2)}</strong>
      <span className={`badge ${cls}`}>{label}</span>
    </span>
  );
}
