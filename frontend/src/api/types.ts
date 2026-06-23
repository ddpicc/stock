// Shared API types, mirroring the backend Pydantic schemas.

export type Grade = "quality" | "watch";

export interface Stock {
  code: string;
  name: string;
  market: string;
}

export interface ScoreResult {
  code: string;
  name: string;
  market: string;
  score: number;
  grade: Grade;
  factors: Record<string, unknown>;
  priced_at?: string | null;
}

export interface ScanResultItem {
  stock_code: string;
  stock_name: string;
  score: number;
  grade: Grade;
  factors: Record<string, unknown>;
}

export interface ScanRun {
  id: number;
  started_at: string;
  finished_at: string | null;
  status: "running" | "done" | "failed";
  total: number;
  quality_count: number;
  error: string | null;
}

export interface ScanRunDetail extends ScanRun {
  results: ScanResultItem[];
}

export interface ScanTriggerResult {
  run_id: number;
  status: string;
  message: string;
}
