"""Tushare adapter for A-share metadata, bars, and fund-flow history."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
import time
from typing import Any

from app.config import settings
from app.services.errors import DataSourceConfigurationError, DataSourceError


logger = logging.getLogger(__name__)

SOURCE = "tushare_moneyflow"
MARKET_SOURCE = "tushare_daily_adj_factor"
_stock_basic_cache: list[dict[str, Any]] | None = None


def to_ts_code(symbol: str) -> str:
    """Normalize ``600000.SH`` style symbols for Tushare."""
    symbol = symbol.strip().upper()
    if "." not in symbol:
        raise ValueError(f"不支持的A股代码: {symbol}")
    code, suffix = symbol.split(".", 1)
    if suffix not in {"SH", "SZ", "BJ"}:
        raise ValueError(f"不支持的A股代码: {symbol}")
    return f"{code}.{suffix}"


def _parse_trade_date(value: Any) -> date | None:
    if not value:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value).replace("-", "")
    try:
        return datetime.strptime(text[:8], "%Y%m%d").date()
    except ValueError:
        return None


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if result != result:
        return None
    return result


def _main_net_amount(raw: dict[str, Any]) -> float | None:
    """Return Tushare main net amount, preferring the aggregate field."""
    direct = _to_float(raw.get("net_mf_amount"))
    if direct is not None:
        return direct

    large_buy = _to_float(raw.get("buy_lg_amount")) or 0.0
    extra_large_buy = _to_float(raw.get("buy_elg_amount")) or 0.0
    large_sell = _to_float(raw.get("sell_lg_amount")) or 0.0
    extra_large_sell = _to_float(raw.get("sell_elg_amount")) or 0.0
    if any(
        key in raw
        for key in (
            "buy_lg_amount",
            "buy_elg_amount",
            "sell_lg_amount",
            "sell_elg_amount",
        )
    ):
        return large_buy + extra_large_buy - large_sell - extra_large_sell
    return None


def _get_pro():
    if not settings.tushare_token:
        raise DataSourceConfigurationError("未配置 TUSHARE_TOKEN")
    try:
        import tushare as ts
    except ImportError as exc:
        raise DataSourceConfigurationError("未安装 Tushare") from exc
    return ts.pro_api(settings.tushare_token)


def _query_pro(api_name: str, **params):
    """Call a Tushare endpoint with bounded exponential retry.

    Full-market scans issue many independent daily requests.  A transient
    remote disconnect must not discard an otherwise valid scan run.
    """
    attempts = max(1, settings.tushare_retry_attempts)
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            return getattr(_get_pro(), api_name)(**params)
        except Exception as exc:  # Tushare wraps network errors inconsistently.
            last_error = exc
            if attempt + 1 >= attempts:
                break
            delay = settings.tushare_retry_base_seconds * (2**attempt)
            logger.warning(
                "Tushare %s request failed (attempt %s/%s); retrying in %.1fs: %s",
                api_name,
                attempt + 1,
                attempts,
                delay,
                type(exc).__name__,
            )
            time.sleep(delay)
    assert last_error is not None
    raise last_error


def _normalize_daily_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw in records:
        parsed = _parse_trade_date(raw.get("trade_date"))
        ts_code = str(raw.get("ts_code") or "").strip().upper()
        if parsed is None or not ts_code:
            continue
        rows.append(
            {
                "ts_code": ts_code,
                "trade_date": parsed,
                "open": float(raw.get("open") or 0),
                "high": float(raw.get("high") or 0),
                "low": float(raw.get("low") or 0),
                "close": float(raw.get("close") or 0),
                "volume": float(raw.get("vol") or 0),
                "amount": float(raw.get("amount") or 0),
            }
        )
    return rows


def _normalize_adj_factor_rows(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw in records:
        parsed = _parse_trade_date(raw.get("trade_date"))
        ts_code = str(raw.get("ts_code") or "").strip().upper()
        factor = _to_float(raw.get("adj_factor"))
        if parsed is None or not ts_code or factor is None:
            continue
        rows.append({"ts_code": ts_code, "trade_date": parsed, "adj_factor": factor})
    return rows


def get_money_flow_history(
    symbol: str,
    days: int = 180,
    end_date: date | None = None,
) -> list[dict[str, Any]]:
    """Return normalized recent main-fund flow rows for one A-share."""
    ts_code = to_ts_code(symbol)
    end_date = end_date or date.today()
    start_date = end_date - timedelta(days=days)
    try:
        pro = _get_pro()
        frame = pro.moneyflow(
            ts_code=ts_code,
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError("Tushare 资金流拉取超时或失败，请重试") from exc

    if frame is None or not hasattr(frame, "to_dict"):
        raise DataSourceError("Tushare 资金流返回为空或格式异常")
    if "trade_date" not in frame.columns:
        raise DataSourceError("Tushare 资金流缺少 trade_date 字段")

    rows: list[dict[str, Any]] = []
    for raw in frame.to_dict(orient="records"):
        trade_date = _parse_trade_date(raw.get("trade_date"))
        if trade_date is None:
            continue
        net_amount = _main_net_amount(raw)
        if net_amount is None:
            continue
        rows.append(
            {
                "trade_date": trade_date,
                "net_amount": net_amount,
                "net_amount_rate": None,
                "raw": {
                    key: value
                    for key, value in raw.items()
                    if value is None or isinstance(value, (str, int, float, bool))
                },
            }
        )
    rows.sort(key=lambda item: item["trade_date"])
    return rows


def get_stock_basic() -> list[dict[str, Any]]:
    """Return cached listed A-share basics from Tushare."""
    global _stock_basic_cache
    if _stock_basic_cache is not None:
        return _stock_basic_cache
    try:
        pro = _get_pro()
        frame = pro.stock_basic(
            exchange="",
            list_status="L",
            fields="ts_code,symbol,name,area,industry,market,list_date",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError("Tushare 股票基础信息拉取超时或失败，请重试") from exc

    if frame is None or not hasattr(frame, "to_dict"):
        raise DataSourceError("Tushare 股票列表返回为空或格式异常")
    required = {"ts_code", "symbol", "name"}
    if not required.issubset(frame.columns):
        raise DataSourceError("Tushare 股票列表缺少必要字段")

    records: list[dict[str, Any]] = []
    for raw in frame.to_dict(orient="records"):
        ts_code = str(raw.get("ts_code") or "").strip().upper()
        symbol = str(raw.get("symbol") or "").strip()
        name = str(raw.get("name") or "").strip()
        if not (ts_code and symbol and name):
            continue
        records.append(
            {
                "ts_code": ts_code,
                "code": symbol,
                "name": name,
                "area": raw.get("area"),
                "industry": raw.get("industry"),
                "market": raw.get("market"),
                "list_date": raw.get("list_date"),
            }
        )
    _stock_basic_cache = records
    return records


def get_stock_basic_by_code(code: str) -> dict[str, Any] | None:
    normalized = code.strip()
    if not normalized:
        return None
    for item in get_stock_basic():
        if str(item.get("code") or "") == normalized:
            return item
    return None


def search_stocks(keyword: str, limit: int = 20) -> list[dict[str, Any]]:
    """Fuzzy search A-shares by code, Tushare code, or Chinese name."""
    query = keyword.strip()
    if not query:
        return []
    normalized = query.upper()
    bare_code = normalized.split(".", 1)[0]

    def rank(item: dict[str, Any]) -> tuple[int, str]:
        code = str(item["code"])
        ts_code = str(item["ts_code"])
        name = str(item["name"]).upper()
        if code == bare_code or ts_code == normalized:
            return (0, code)
        if code.startswith(bare_code):
            return (1, code)
        if name == normalized:
            return (2, code)
        if name.startswith(normalized):
            return (3, code)
        return (4, code)

    matches = [
        item
        for item in get_stock_basic()
        if bare_code in str(item["code"])
        or normalized in str(item["ts_code"])
        or normalized in str(item["name"]).upper()
    ]
    matches.sort(key=rank)
    return matches[:limit]


def get_trade_dates(start: date, end: date) -> list[date]:
    """Return open trading dates in ascending order."""
    try:
        frame = _query_pro("trade_cal",
            exchange="",
            start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
            is_open="1",
            fields="cal_date,is_open",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError("Tushare 交易日历拉取超时或失败，请重试") from exc
    if frame is None or "cal_date" not in frame.columns:
        raise DataSourceError("Tushare 交易日历缺少 cal_date 字段")
    dates = [
        parsed
        for value in frame["cal_date"].tolist()
        if (parsed := _parse_trade_date(value)) is not None
    ]
    return sorted(set(dates))


def get_daily_by_trade_date(trade_date: date) -> list[dict[str, Any]]:
    """Return normalized full-market daily bars for one trading date."""
    try:
        frame = _query_pro("daily",
            trade_date=trade_date.strftime("%Y%m%d"),
            fields="ts_code,trade_date,open,high,low,close,vol,amount",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError("Tushare 日线拉取超时或失败，请重试") from exc
    required = {"ts_code", "trade_date", "open", "high", "low", "close"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 日线缺少必要字段")
    return _normalize_daily_rows(frame.to_dict(orient="records"))


def get_daily_history(ts_code: str, start_date: date, end_date: date) -> list[dict[str, Any]]:
    """Return normalized daily bars for one stock over a date range."""
    try:
        frame = _query_pro("daily",
            ts_code=to_ts_code(ts_code),
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
            fields="ts_code,trade_date,open,high,low,close,vol,amount",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError("Tushare 单股日线拉取超时或失败，请重试") from exc
    required = {"ts_code", "trade_date", "open", "high", "low", "close"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 单股日线缺少必要字段")
    rows = _normalize_daily_rows(frame.to_dict(orient="records"))
    rows.sort(key=lambda item: item["trade_date"])
    return rows


def get_adj_factor_by_trade_date(trade_date: date) -> list[dict[str, Any]]:
    """Return full-market adjustment factors for one trading date."""
    try:
        frame = _query_pro("adj_factor",
            trade_date=trade_date.strftime("%Y%m%d"),
            fields="ts_code,trade_date,adj_factor",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError("Tushare 复权因子拉取超时或失败，请重试") from exc
    required = {"ts_code", "trade_date", "adj_factor"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 复权因子缺少必要字段")
    return _normalize_adj_factor_rows(frame.to_dict(orient="records"))


def get_adj_factor_history(ts_code: str, start_date: date, end_date: date) -> list[dict[str, Any]]:
    """Return normalized adjustment factors for one stock over a date range."""
    try:
        frame = _query_pro("adj_factor",
            ts_code=to_ts_code(ts_code),
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
            fields="ts_code,trade_date,adj_factor",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError("Tushare 单股复权因子拉取超时或失败，请重试") from exc
    required = {"ts_code", "trade_date", "adj_factor"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 单股复权因子缺少必要字段")
    rows = _normalize_adj_factor_rows(frame.to_dict(orient="records"))
    rows.sort(key=lambda item: item["trade_date"])
    return rows


def get_money_flow_by_trade_date(trade_date: date) -> list[dict[str, Any]]:
    """Return normalized full-market main-fund flow rows for one trading date."""
    try:
        frame = _query_pro("moneyflow",
            trade_date=trade_date.strftime("%Y%m%d"),
            fields=(
                "ts_code,trade_date,net_mf_amount,buy_lg_amount,buy_elg_amount,"
                "sell_lg_amount,sell_elg_amount"
            ),
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError("Tushare 资金流查询超时或失败，请重试") from exc
    required = {"ts_code", "trade_date"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 资金流缺少必要字段")
    rows: list[dict[str, Any]] = []
    for raw in frame.to_dict(orient="records"):
        parsed = _parse_trade_date(raw.get("trade_date"))
        ts_code = str(raw.get("ts_code") or "").strip().upper()
        net_amount = _main_net_amount(raw)
        if parsed is None or not ts_code or net_amount is None:
            continue
        rows.append(
            {
                "ts_code": ts_code,
                "trade_date": parsed,
                "net_amount": net_amount,
                "raw": {
                    key: value
                    for key, value in raw.items()
                    if value is None or isinstance(value, (str, int, float, bool))
                },
            }
        )
    return rows


# ---------------------------------------------------------------------------
# Minute K-lines and realtime quotes (for realtime MACD)
# ---------------------------------------------------------------------------

SUPPORTED_MINUTE_FREQS = ("5min", "15min", "30min", "60min")

# In-process cache for stk_mins, keyed by (ts_code, freq).
# stk_mins is rate-limited to ~1 call/minute on Tushare, so the same (code,
# freq) window is reused within realtime_macd_cache_seconds.
_minute_kline_cache: dict[tuple[str, str], tuple[float, list[dict[str, Any]]]] = {}

_RT_MIN_FREQ_MAP = {
    "1min": "1MIN",
    "5min": "5MIN",
    "15min": "15MIN",
    "30min": "30MIN",
    "60min": "60MIN",
}


def _parse_trade_datetime(value: Any) -> datetime | None:
    """Parse tushare stk_mins trade_time (``YYYY-MM-DD HH:MM:SS``) into datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y%m%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _normalize_minute_rows(
    records: list[dict[str, Any]], *, time_field: str = "trade_time"
) -> list[dict[str, Any]]:
    """Normalize minute-bar rows to a stable schema with a ``trade_time`` datetime."""
    rows: list[dict[str, Any]] = []
    for raw in records:
        trade_time = _parse_trade_datetime(raw.get(time_field))
        ts_code = str(raw.get("ts_code") or "").strip().upper()
        close = _to_float(raw.get("close"))
        if trade_time is None or not ts_code or close is None:
            continue
        rows.append(
            {
                "ts_code": ts_code,
                "trade_time": trade_time,
                "open": float(raw.get("open") or 0),
                "high": float(raw.get("high") or 0),
                "low": float(raw.get("low") or 0),
                "close": float(close),
                "volume": float(raw.get("vol") or raw.get("volume") or 0),
                "amount": float(raw.get("amount") or 0),
            }
        )
    rows.sort(key=lambda item: item["trade_time"])
    return rows


def get_minute_history(
    ts_code: str, freq: str, start_date: date, end_date: date
) -> list[dict[str, Any]]:
    """Return normalized minute K-lines for one stock over a date range.

    ``freq`` must be one of ``SUPPORTED_MINUTE_FREQS`` (lowercase). Results are
    cached per ``(ts_code, freq)`` for ``realtime_macd_cache_seconds``. We first
    try historical minute bars from ``stk_mins``; if that refresh fails and we
    have a cached window, we keep serving the stale cache. On a cold cache, we
    fall back to ``rt_min`` for the current minute bar so realtime MACD can still
    update its tail bar during trading hours.
    """
    if freq not in SUPPORTED_MINUTE_FREQS:
        raise ValueError(f"不支持的分钟周期: {freq}")

    ts_code = to_ts_code(ts_code)
    cache_key = (ts_code, freq)
    cache_seconds = settings.realtime_macd_cache_seconds
    now = datetime.now().timestamp()
    cached = _minute_kline_cache.get(cache_key)
    if cached and now - cached[0] < cache_seconds:
        return cached[1]

    try:
        frame = _get_pro().stk_mins(
            ts_code=ts_code,
            freq=freq,
            start_date=start_date.strftime("%Y%m%d %H:%M:%S"),
            end_date=(datetime.combine(end_date, datetime.max.time())).strftime(
                "%Y%m%d %H:%M:%S"
            ),
            fields="ts_code,trade_time,open,high,low,close,vol,amount",
        )
        required = {"ts_code", "trade_time", "close"}
        if frame is None or not required.issubset(frame.columns):
            raise DataSourceError("Tushare 分钟K线缺少必要字段")
        rows = _normalize_minute_rows(frame.to_dict(orient="records"))
        _minute_kline_cache[cache_key] = (now, rows)
        return rows
    except Exception as exc:  # noqa: BLE001
        if cached:
            logger.warning(
                "stk_mins refresh failed (%s); serving stale minute cache for %s %s",
                exc,
                ts_code,
                freq,
            )
            return cached[1]
        logger.warning(
            "stk_mins cold refresh failed (%s); falling back to rt_min for %s %s",
            exc,
            ts_code,
            freq,
        )
        try:
            row = get_realtime_minute_bar(ts_code, freq)
        except Exception as rt_exc:  # noqa: BLE001
            raise DataSourceError("Tushare 分钟K线拉取超时或失败，请重试") from rt_exc
        rows = [row] if row else []
        _minute_kline_cache[cache_key] = (now, rows)
        return rows


def get_realtime_minute_bar(ts_code: str, freq: str) -> dict[str, Any]:
    """Return the latest realtime minute bar from Tushare ``rt_min``.

    The row is normalized to the same schema as ``get_minute_history`` so the
    existing minute-MACD pipeline can reuse it directly.
    """
    if freq not in _RT_MIN_FREQ_MAP:
        raise ValueError(f"不支持的分钟周期: {freq}")
    frame = _get_pro().rt_min(
        ts_code=to_ts_code(ts_code),
        freq=_RT_MIN_FREQ_MAP[freq],
    )
    required = {"ts_code", "time", "close"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 实时分钟K线缺少必要字段")
    rows = _normalize_minute_rows(frame.to_dict(orient="records"), time_field="time")
    if not rows:
        raise DataSourceError("Tushare 实时分钟K线返回为空")
    return rows[-1]


def get_realtime_price(code: str) -> dict[str, Any]:
    """Return the realtime quote for a single A-share via Sina.

    ``code`` is a bare 6-digit code (e.g. ``600000``). Sina needs no token and
    is not rate-limited like stk_mins, so this is safe to call on every poll.
    Returns ``{code, price, trade_time}`` with ``trade_time`` as a datetime.
    """
    bare = code.strip()
    if not bare.isdigit() or len(bare) != 6:
        raise ValueError(f"实时报价要求 6 位裸代码，收到: {code}")
    try:
        from tushare.stock.trading import get_realtime_quotes
    except ImportError as exc:  # noqa: BLE001
        raise DataSourceConfigurationError("未安装 Tushare") from exc
    try:
        frame = get_realtime_quotes(bare)
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError("实时行情拉取超时或失败，请重试") from exc
    if frame is None or frame.empty or "price" not in frame.columns:
        raise DataSourceError("实时行情返回为空或缺少 price 字段")
    record = frame.iloc[0].to_dict()
    price = _to_float(record.get("price"))
    if price is None or price <= 0:
        raise DataSourceError("实时行情返回无效价格")
    date_str = str(record.get("date") or "").strip()
    time_str = str(record.get("time") or "").strip()
    trade_time: datetime | None = None
    if date_str and time_str:
        try:
            trade_time = datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")
        except ValueError:
            trade_time = None
    return {
        "code": bare,
        "price": float(price),
        "trade_time": trade_time,
    }
