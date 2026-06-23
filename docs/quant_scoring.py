"""量化选股评分脚本（基于趋势/动能/斜率多子模型融合）.

忠实实现 docs/algorithm_images/ 中权利要求书描述的算法：
  S1 趋势因子 -> T
  S2 动能因子 -> K
  S3 斜率     -> S
  S4 动态权重耦合 -> Z
  S5 评级

设计原则
--------
1. 纯 pandas/numpy 实现，不依赖项目其它模块，便于独立评估与移植。
2. 输入统一为日频 OHLCV 的 DataFrame，数据可来自 TickFlow klines 或任意行情源。
3. 与图片不一致/有歧义处，代码中用 ``# ⚠️ IMAGE_AMBIGUITY:`` 显式标注，便于评估方核对。

数据来源（TickFlow，本脚本不强制依赖）
--------------------------------------
  tf.klines.get(symbol, period="1d", count=120, adjust="forward", as_dataframe=True)
返回字段：timestamp / open / high / low / close / volume / amount。

用法
-----
  # 单股
  python docs/quant_scoring.py --symbol 600519.SH
  # 用本地 csv（含 close/volume/amount 列，按日期升序）
  python docs/quant_scoring.py --csv path/to/klines.csv
  # 作为库
  from docs.quant_scoring import score_dataframe, ScoreResult
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

import numpy as np
import pandas as pd

# ---------------------------------------------------------------------------
# 算法超参数（均来自图片，见 docs/algorithm.md 各小节；可调项另注）
# ---------------------------------------------------------------------------

# S1 趋势
W_BIAS_5: float = 0.4      # 图2: w5
W_BIAS_20: float = 0.3     # 图2: w20
W_BIAS_60: float = 0.3     # 图2: w60
SIGMA_WINDOW: int = 20     # 图2: σ20 的窗口
SIGMA_DOF: int = 19        # 图2: σ20 分母为 19（样本标准差）
SIGMA_MAX_LOOKBACK: int = 60  # ⚠️ IMAGE_AMBIGUITY: σmax 的回看窗口图中未明确，默认 60 日

# S2 动能
N_MOMENTUM: int = 10       # 图4: N=10
U1: float = 0.4            # 图4: u1
U2: float = 0.3            # 图4: u2
U3: float = 0.3            # 图4: u3

# S3 斜率
SLOPE_WINDOW: int = 20     # 图5: M=20

# S4 动态权重耦合（⚠️ IMAGE_AMBIGUITY: 精确公式见原图，此处为标准实现）
BASE_W_T: float = 0.4
BASE_W_K: float = 0.4
BASE_W_S: float = 0.2
CONSISTENCY_K: float = 1.0  # 一致度对权重的放大系数

# S5 评级阈值
QUALITY_THRESHOLD: float = 80.0   # 图3/图5: Z>=80 优质
WATCH_THRESHOLD: float = 60.0     # 图3/图5: 60<=Z<80 观望
# Z<60 且 S<0 -> 弱势标的并剔除


# ---------------------------------------------------------------------------
# 结果结构
# ---------------------------------------------------------------------------

@dataclass
class ScoreResult:
    """单只股票的评分结果."""

    symbol: str
    grade: str                      # quality / watch / weak
    Z: float                        # 综合得分 [0,100]
    T: Optional[float] = None       # 趋势因子
    K: Optional[float] = None       # 动能因子
    S: Optional[float] = None       # 斜率（相对化）
    S_raw: Optional[float] = None   # 斜率原始值（仅诊断）
    details: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------

def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _require_min_rows(df: pd.DataFrame, n: int, name: str) -> None:
    if len(df) < n:
        raise ValueError(f"{name} 需要至少 {n} 行日频数据，实际 {len(df)} 行")


# ---------------------------------------------------------------------------
# S1 趋势因子 -> T
# ---------------------------------------------------------------------------

def _trend_strength(ma5: float, ma20: float, ma60: float) -> float:
    """图1 ②: 多头排列 100 / 部分多头 50 / 否则 0."""
    if ma5 > ma20 > ma60:
        return 100.0
    if ma5 > ma20 or ma5 > ma60:
        return 50.0
    return 0.0


def _bias_score(ct: float, ma5: float, ma20: float, ma60: float) -> float:
    """图1 ③④: Tt = w5·BIAS5 + w20·BIAS20 + w60·BIAS60."""
    b5 = (ct - ma5) / ma5 * 100
    b20 = (ct - ma20) / ma20 * 100
    b60 = (ct - ma60) / ma60 * 100
    return W_BIAS_5 * b5 + W_BIAS_20 * b20 + W_BIAS_60 * b60


def _volatility_lambda(close: pd.Series) -> tuple[float, float, float]:
    """图2 ⑤: λ = 1 - σ20/σmax.

    返回 (lambda, sigma20, sigma_max)。
    σ20: 近 20 日收盘价样本标准差（分母 19）。
    σmax: 过去 SIGMA_MAX_LOOKBACK 个交易日内的 σ20 滚动最大值。
    """
    rolling_std = close.rolling(SIGMA_WINDOW).std(ddof=1)  # ddof=1 -> 分母 19
    sigma20 = float(rolling_std.iloc[-1])
    sigma_max = float(rolling_std.tail(SIGMA_MAX_LOOKBACK).max())
    if sigma_max <= 0 or math.isnan(sigma_max):
        lam = 1.0
    else:
        lam = 1.0 - sigma20 / sigma_max
    lam = _clamp(lam, 0.0, 1.0)
    return lam, sigma20, sigma_max


def compute_trend_T(close: pd.Series) -> tuple[float, dict[str, Any]]:
    """图1+图2: T = Round[(Ts + Tt)·λ]."""
    _require_min_rows(close.to_frame(), 60, "S1 趋势因子")
    ct = float(close.iloc[-1])
    ma5 = float(close.tail(5).mean())
    ma20 = float(close.tail(20).mean())
    ma60 = float(close.tail(60).mean())

    ts = _trend_strength(ma5, ma20, ma60)
    tt = _bias_score(ct, ma5, ma20, ma60)
    lam, sigma20, sigma_max = _volatility_lambda(close)

    raw = (ts + tt) * lam
    # 归一化到 [0,100]：Tt 可能为负/超出，按图意 T∈[0,100] 截断后取整
    t = round(_clamp(raw, 0.0, 100.0))
    detail = {
        "MA5": round(ma5, 4), "MA20": round(ma20, 4), "MA60": round(ma60, 4),
        "Ts": ts, "Tt": round(tt, 4), "lambda": round(lam, 4),
        "sigma20": round(sigma20, 4), "sigma_max": round(sigma_max, 4),
        "raw_T": round(raw, 4),
    }
    return float(t), detail


# ---------------------------------------------------------------------------
# S2 动能因子 -> K
# ---------------------------------------------------------------------------

def compute_momentum_K(close: pd.Series, volume: pd.Series, amount: pd.Series) -> tuple[float, dict[str, Any]]:
    """图4: K = Round[u1·K1 + u2·K2 + u3·K3]."""
    _require_min_rows(close.to_frame(), N_MOMENTUM, "S2 动能因子")
    n = N_MOMENTUM
    recent_close = close.tail(n).reset_index(drop=True)
    recent_vol = volume.tail(n).reset_index(drop=True)
    recent_amt = amount.tail(n).reset_index(drop=True)

    # V10 / A10：近 10 日成交量/成交额均值（含当日）
    v10 = float(recent_vol.mean())
    a10 = float(recent_amt.mean())

    # --- K1 量能维度得分 ---
    # K1 = 50·[ (1/N)·Σ(V_{t-i}/V10) + (1/N)·Σ(A_{t-i}/A10) ]
    v_ratio = recent_vol / v10 if v10 else pd.Series([0.0] * n)
    a_ratio = recent_amt / a10 if a10 else pd.Series([0.0] * n)
    k1 = 50.0 * (v_ratio.mean() + a_ratio.mean())

    # --- K2 价能维度得分 ---
    # R：日涨跌幅，百分数口径（如 2.5 表示 +2.5%）。只计入上涨日。
    returns = recent_close.pct_change().fillna(0.0) * 100.0
    k2 = (100.0 / n) * float(returns.clip(lower=0.0).sum())

    # --- K3 第三个维度 ⚠️ IMAGE_AMBIGUITY ---
    # 图4 给出 u3=0.3 但 K3 具体公式 OCR 无法还原。权利要求1 提到"主力资金净流入"，
    # K3 大概率为资金流维度；TickFlow 无资金流数据，这里用"价量同向"作占位代理。
    # 上涨日里成交量是否放大：同向（价涨量增）得高分，背离得低分。
    vol_change = recent_vol.pct_change().fillna(0.0)
    up_days = returns > 0
    same_dir = (up_days & (vol_change > 0)) | (~up_days & (vol_change < 0))
    k3 = 100.0 * float(same_dir.mean())

    raw = U1 * k1 + U2 * k2 + U3 * k3
    k = round(_clamp(raw, 0.0, 100.0))
    detail = {
        "K1": round(k1, 4), "K2": round(k2, 4), "K3_proxy": round(k3, 4),
        "V10": round(v10, 4), "A10": round(a10, 4), "raw_K": round(raw, 4),
        "K3_note": "⚠️ 占位代理(价量同向)，原图 K3 公式未明确，请核对图4",
    }
    return float(k), detail


# ---------------------------------------------------------------------------
# S3 斜率 -> S
# ---------------------------------------------------------------------------

def compute_slope_S(close: pd.Series) -> tuple[float, float, dict[str, Any]]:
    """图5: 最小二乘斜率 S。返回 (S_relative, S_raw, detail).

    S_raw = OLS 斜率(时间序号 x, 前复权收盘价 y)，M=20。
    S_relative = S_raw / 区间均价，相对化以可比（仅用于融合与符号判定）。
    """
    _require_min_rows(close.to_frame(), SLOPE_WINDOW, "S3 斜率")
    y = close.tail(SLOPE_WINDOW).to_numpy(dtype=float)
    x = np.arange(1, SLOPE_WINDOW + 1, dtype=float)
    m = SLOPE_WINDOW
    num = m * float(np.sum(x * y)) - float(np.sum(x)) * float(np.sum(y))
    den = m * float(np.sum(x * x)) - float(np.sum(x)) ** 2
    s_raw = num / den if den != 0 else 0.0
    mean_price = float(y.mean())
    s_rel = s_raw / mean_price if mean_price else 0.0
    return s_rel, s_raw, {"S_raw": round(s_raw, 6), "S_relative": round(s_rel, 6),
                          "trend": "up" if s_raw > 0 else ("down" if s_raw < 0 else "flat")}


# ---------------------------------------------------------------------------
# S4 动态权重耦合 -> Z
# ---------------------------------------------------------------------------

def compute_Z(t: float, k: float, s_rel: float) -> tuple[float, dict[str, Any]]:
    """⚠️ IMAGE_AMBIGUITY: 图中 S4 的精确融合式 OCR 无法稳定还原，此处为标准实现。

    1) 归一化：T'=T/100, K'=K/100, S'=tanh(S_rel·scale) 映射到 (0,1)（0->0.5）。
    2) 动态权重：权重随三者与一致性均值的接近程度自适应放大。
    """
    t_n = _clamp(t / 100.0, 0.0, 1.0)
    k_n = _clamp(k / 100.0, 0.0, 1.0)
    s_n = 0.5 + 0.5 * math.tanh(s_rel * 1000.0)  # scale 使典型斜率落到 (0,1)

    signals = np.array([t_n, k_n, s_n])
    mean_sig = float(signals.mean())
    # 一致度：与均值越接近，置信度越高（1 - 归一化距离）
    consist = 1.0 - np.abs(signals - mean_sig) / (mean_sig + 1e-9)
    consist = np.clip(consist, 0.0, 1.0)

    raw_w = np.array([BASE_W_T, BASE_W_K, BASE_W_S]) * (1.0 + CONSISTENCY_K * consist)
    weights = raw_w / raw_w.sum()
    z_raw = float(weights[0] * t_n + weights[1] * k_n + weights[2] * s_n)
    z = round(_clamp(z_raw * 100.0, 0.0, 100.0))
    detail = {
        "T_norm": round(t_n, 4), "K_norm": round(k_n, 4), "S_norm": round(s_n, 4),
        "w_T": round(float(weights[0]), 4), "w_K": round(float(weights[1]), 4),
        "w_S": round(float(weights[2]), 4), "raw_Z": round(z_raw * 100.0, 4),
        "note": "⚠️ S4 精确公式见原图(图2/图5)，此处为'动态权重耦合'标准实现",
    }
    return float(z), detail


# ---------------------------------------------------------------------------
# S5 评级
# ---------------------------------------------------------------------------

def grade(z: float, s_raw: float) -> str:
    """图3/图5: Z>=80 优质; 60<=Z<80 观望; Z<60 且 S<0 剔除."""
    if z >= QUALITY_THRESHOLD:
        return "quality"
    if z >= WATCH_THRESHOLD:
        return "watch"
    if s_raw < 0:
        return "weak"  # 剔除
    return "watch"


# ---------------------------------------------------------------------------
# 主入口：对单只股票的 DataFrame 打分
# ---------------------------------------------------------------------------

def score_dataframe(df: pd.DataFrame, symbol: str = "") -> ScoreResult:
    """对一只股票的日频行情 DataFrame 计算综合评分。

    df 要求（按交易日升序）至少含列：close, volume, amount。
    """
    notes: list[str] = []
    for col in ("close", "volume", "amount"):
        if col not in df.columns:
            raise ValueError(f"缺少必要列: {col}")

    # 预处理：剔除停牌（成交量为 0/NaN 的当日）—— 权利要求1 的剔除规则
    work = df.dropna(subset=["close", "volume", "amount"]).copy()
    work = work[work["volume"] > 0]
    if len(work) < len(df):
        notes.append(f"已剔除 {len(df) - len(work)} 行停牌/无效数据")

    close = work["close"].astype(float).reset_index(drop=True)
    volume = work["volume"].astype(float).reset_index(drop=True)
    amount = work["amount"].astype(float).reset_index(drop=True)

    t, d_t = compute_trend_T(close)
    k, d_k = compute_momentum_K(close, volume, amount)
    s_rel, s_raw, d_s = compute_slope_S(close)
    z, d_z = compute_Z(t, k, s_rel)
    g = grade(z, s_raw)

    return ScoreResult(
        symbol=symbol, grade=g, Z=z, T=t, K=k, S=round(s_rel, 6), S_raw=round(s_raw, 6),
        details={"S1_trend": d_t, "S2_momentum": d_k, "S3_slope": d_s, "S4_fusion": d_z},
        notes=notes,
    )


# ---------------------------------------------------------------------------
# 数据获取（TickFlow，可选）
# ---------------------------------------------------------------------------

def load_from_tickflow(symbol: str, count: int = 120) -> pd.DataFrame:
    """从 TickFlow 拉取日频前复权 K 线，供 score_dataframe 使用。

    需要 TICKFLOW_API_KEY 环境变量或 backend/.env。
    """
    try:
        import tickflow  # noqa: PLC0415
    except ImportError as e:  # pragma: no cover
        raise SystemExit("未安装 tickflow SDK，请先 pip install tickflow") from e

    api_key = os.environ.get("TICKFLOW_API_KEY")
    tf = tickflow.TickFlow(api_key=api_key) if api_key else tickflow.TickFlow()
    return tf.klines.get(symbol, period="1d", count=count,
                         adjust="forward", as_dataframe=True)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

GRADE_CN = {"quality": "优质标的", "watch": "观望标的", "weak": "弱势标的(剔除)"}


def _print_result(r: ScoreResult) -> None:
    print("=" * 60)
    print(f"股票: {r.symbol or '(unknown)'}")
    print(f"评级: {r.grade}  ({GRADE_CN.get(r.grade, r.grade)})")
    print(f"综合得分 Z = {r.Z}    (T={r.T}, K={r.K}, S_rel={r.S}, S_raw={r.S_raw})")
    print("-" * 60)
    print(json.dumps(r.details, ensure_ascii=False, indent=2))
    if r.notes:
        print("-" * 60)
        for n in r.notes:
            print(f"  · {n}")
    print("=" * 60)


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="量化选股评分（趋势/动能/斜率多子模型）")
    p.add_argument("--symbol", help="股票代码，如 600519.SH（使用 TickFlow 拉数据）")
    p.add_argument("--csv", help="本地日频行情 CSV，需含 close/volume/amount 列")
    p.add_argument("--count", type=int, default=120, help="从 TickFlow 拉取的 K 线根数")
    args = p.parse_args(argv)

    if args.csv:
        df = pd.read_csv(args.csv)
        sym = args.symbol or os.path.basename(args.csv)
    elif args.symbol:
        df = load_from_tickflow(args.symbol, args.count)
        sym = args.symbol
    else:
        p.error("请提供 --symbol 或 --csv")

    result = score_dataframe(df, symbol=sym)
    _print_result(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
