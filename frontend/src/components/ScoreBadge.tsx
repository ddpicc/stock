import type { Grade } from "../api/types";

interface Props {
  score: number;
  grade: Grade;
}

// Renders the numeric score and a colored quality/watch label.
export default function ScoreBadge({ score, grade }: Props) {
  const cls = grade === "quality" ? "badge-quality" : "badge-watch";
  const label = grade === "quality" ? "优质标的" : "观望标的";
  return (
    <span className="row-gap">
      <strong style={{ fontSize: 16 }}>{score.toFixed(2)}</strong>
      <span className={`badge ${cls}`}>{label}</span>
    </span>
  );
}
