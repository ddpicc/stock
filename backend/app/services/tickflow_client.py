"""Data-source wrappers around the TickFlow SDK.

TickFlow covers A-shares (SH/SZ/BJ), US/HK equities, ETFs and futures with one
client. Symbols are market-suffixed, e.g. ``600519.SH`` / ``000001.SZ`` /
``920662.BJ``. The SDK is imported lazily so the rest of the app loads without
it (useful for offline tests of the upper layers).
"""
from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)

_tf = None


def _get_client():
    """Build (once) and cache the TickFlow client.

    The key may be provided via the project's ``TICKFLOW_API_KEY`` setting or,
    failing that, whatever the SDK reads from its own env var.
    """
    global _tf
    if _tf is None:
        import tickflow  # heavy import, deferred

        if settings.tickflow_api_key:
            _tf = tickflow.TickFlow(api_key=settings.tickflow_api_key)
        else:
            # Let the SDK pick up its own env var, or fall back to the free tier.
            _tf = tickflow.TickFlow.free()
        logger.info("tickflow client ready")
    return _tf


# ---------------------------------------------------------------------------
# Symbol helpers
# ---------------------------------------------------------------------------


def guess_market(code: str) -> str:
    """Best-effort market tag from the numeric stock code.

    Returns ``沪`` / ``深`` / ``京`` / empty. Mirrors the schema used elsewhere
    in the app (StockOut.market).
    """
    code = (code or "").strip().upper()
    if not code:
        return ""
    # Accept either a bare 6-digit code or a suffixed symbol.
    if "." in code:
        code = code.split(".", 1)[0]
    if code.startswith(("60", "68", "11", "13", "51", "56", "58")):
        return "沪"
    if code.startswith(("00", "30", "12", "15", "20")):
        return "深"
    if code.startswith(("43", "83", "87", "88", "92")):
        return "京"
    return ""


def to_symbol(code: str) -> str:
    """Map a numeric code (or already-suffixed symbol) to ``CODE.MKT`` form."""
    code = code.strip().upper()
    if "." in code:
        return code
    market = guess_market(code)
    suffix = {"沪": "SH", "深": "SZ", "京": "BJ"}.get(market, "")
    if not suffix:
        raise ValueError(f"无法识别股票代码对应的市场: {code}")
    return f"{code}.{suffix}"


def _bare_code(symbol: str) -> str:
    """``600519.SH`` -> ``600519``."""
    return symbol.split(".", 1)[0]


# ---------------------------------------------------------------------------
# Single-stock quote
# ---------------------------------------------------------------------------


def get_stock_quote(code: str) -> dict[str, Any] | None:
    """Return the realtime quote dict for a single stock, or ``None``.

    ``code`` is a 6-digit number (e.g. ``600519``) or a suffixed symbol. The
    returned dict uses the stable schema consumed by the factor layer.
    """
    symbol = to_symbol(code)
    tf = _get_client()
    quotes = tf.quotes.get(symbols=[symbol])
    if not quotes:
        return None
    return _normalize_quote(quotes[0])


def get_stock_instrument(code: str) -> dict[str, Any] | None:
    """Return the instrument metadata (name, shares, etc.) for a stock."""
    symbol = to_symbol(code)
    tf = _get_client()
    try:
        data = tf.instruments.get(symbol)
    except Exception:  # noqa: BLE001
        logger.exception("tickflow instruments.get failed for %s", symbol)
        return None
    if isinstance(data, list):
        data = data[0] if data else None
    return data


def get_daily_klines(
    symbol: str, count: int = 320
) -> list[dict[str, Any]]:
    """Return normalized forward-adjusted daily bars for one stock."""
    tf = _get_client()
    frame = tf.klines.get(
        symbol,
        period="1d",
        count=count,
        adjust="forward",
        as_dataframe=True,
    )
    return _normalize_kline_frame(frame)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


def search_stocks(keyword: str, limit: int = 20) -> list[dict[str, Any]]:
    """Search stocks whose code or name matches the keyword.

    TickFlow has no fuzzy text search, so we resolve the keyword to a symbol
    when it looks like a 6-digit code. A typed code therefore always resolves
    (which is what the single-stock query flow needs); free-text name search is
    left for a later step.
    """
    keyword = keyword.strip()
    if not keyword:
        return []

    bare = keyword.upper()
    if "." in bare:
        bare = bare.split(".", 1)[0]

    if bare.isdigit() and len(bare) == 6:
        try:
            inst = get_stock_instrument(bare)
        except Exception:  # noqa: BLE001
            logger.exception("instrument lookup failed for %s", bare)
            inst = None
        if inst:
            return [
                {
                    "code": inst.get("code") or bare,
                    "name": inst.get("name", ""),
                    "market": guess_market(inst.get("code") or bare),
                }
            ]
        # Still return a code-only row so the upper layer can score it.
        return [{"code": bare, "name": "", "market": guess_market(bare)}]
    return []


# ---------------------------------------------------------------------------
# Normalization
# ---------------------------------------------------------------------------


def _to_float(value: Any) -> float | None:
    """Best-effort coercion to float, returning None on failure."""
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN check without importing pandas here.
        return None
    return f


def _normalize_quote(q: dict[str, Any]) -> dict[str, Any]:
    """Flatten a TickFlow quote into the stable schema used by the factor layer."""
    ext = q.get("ext") or {}
    symbol = str(q.get("symbol", ""))
    return {
        "code": _bare_code(symbol),
        "symbol": symbol,
        "name": str(ext.get("name") or ""),
        "price": _to_float(q.get("last_price")),
        "open": _to_float(q.get("open")),
        "high": _to_float(q.get("high")),
        "low": _to_float(q.get("low")),
        "prev_close": _to_float(q.get("prev_close")),
        "volume": _to_float(q.get("volume")),
        "amount": _to_float(q.get("amount")),
        "change_pct": _to_float(ext.get("change_pct")),
        "change": _to_float(ext.get("change_amount")),
        "amplitude": _to_float(ext.get("amplitude")),
        "turnover": _to_float(ext.get("turnover_rate")),
        "timestamp": q.get("timestamp"),
        "market": guess_market(_bare_code(symbol)),
    }


def _parse_trade_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value)
    return datetime.fromisoformat(text[:10]).date()


def _normalize_kline_frame(frame: Any) -> list[dict[str, Any]]:
    if frame is None or not hasattr(frame, "to_dict"):
        return []
    rows = frame.to_dict(orient="records")
    normalized: list[dict[str, Any]] = []
    for row in rows:
        trade_date = row.get("trade_date")
        if not trade_date:
            timestamp = row.get("timestamp")
            if timestamp is None:
                continue
            trade_date = datetime.fromtimestamp(float(timestamp) / 1000).date()
        normalized.append(
            {
                "trade_date": _parse_trade_date(trade_date),
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
                "amount": float(row.get("amount") or 0),
            }
        )
    normalized.sort(key=lambda item: item["trade_date"])
    return normalized
