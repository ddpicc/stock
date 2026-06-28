"""Tushare adapter for A-share metadata, bars, and fund-flow history."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from app.config import settings
from app.services.errors import DataSourceConfigurationError, DataSourceError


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
        raise DataSourceError(f"Tushare 资金流查询失败: {exc}") from exc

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
        raise DataSourceError(f"Tushare 股票列表查询失败: {exc}") from exc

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
        frame = _get_pro().trade_cal(
            exchange="",
            start_date=start.strftime("%Y%m%d"),
            end_date=end.strftime("%Y%m%d"),
            is_open="1",
            fields="cal_date,is_open",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError(f"Tushare 交易日历查询失败: {exc}") from exc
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
        frame = _get_pro().daily(
            trade_date=trade_date.strftime("%Y%m%d"),
            fields="ts_code,trade_date,open,high,low,close,vol,amount",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError(f"Tushare 日线查询失败: {exc}") from exc
    required = {"ts_code", "trade_date", "open", "high", "low", "close"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 日线缺少必要字段")
    return _normalize_daily_rows(frame.to_dict(orient="records"))


def get_daily_history(ts_code: str, start_date: date, end_date: date) -> list[dict[str, Any]]:
    """Return normalized daily bars for one stock over a date range."""
    try:
        frame = _get_pro().daily(
            ts_code=to_ts_code(ts_code),
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
            fields="ts_code,trade_date,open,high,low,close,vol,amount",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError(f"Tushare 单股日线查询失败: {exc}") from exc
    required = {"ts_code", "trade_date", "open", "high", "low", "close"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 单股日线缺少必要字段")
    rows = _normalize_daily_rows(frame.to_dict(orient="records"))
    rows.sort(key=lambda item: item["trade_date"])
    return rows


def get_adj_factor_by_trade_date(trade_date: date) -> list[dict[str, Any]]:
    """Return full-market adjustment factors for one trading date."""
    try:
        frame = _get_pro().adj_factor(
            trade_date=trade_date.strftime("%Y%m%d"),
            fields="ts_code,trade_date,adj_factor",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError(f"Tushare 复权因子查询失败: {exc}") from exc
    required = {"ts_code", "trade_date", "adj_factor"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 复权因子缺少必要字段")
    return _normalize_adj_factor_rows(frame.to_dict(orient="records"))


def get_adj_factor_history(ts_code: str, start_date: date, end_date: date) -> list[dict[str, Any]]:
    """Return normalized adjustment factors for one stock over a date range."""
    try:
        frame = _get_pro().adj_factor(
            ts_code=to_ts_code(ts_code),
            start_date=start_date.strftime("%Y%m%d"),
            end_date=end_date.strftime("%Y%m%d"),
            fields="ts_code,trade_date,adj_factor",
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError(f"Tushare 单股复权因子查询失败: {exc}") from exc
    required = {"ts_code", "trade_date", "adj_factor"}
    if frame is None or not required.issubset(frame.columns):
        raise DataSourceError("Tushare 单股复权因子缺少必要字段")
    rows = _normalize_adj_factor_rows(frame.to_dict(orient="records"))
    rows.sort(key=lambda item: item["trade_date"])
    return rows


def get_money_flow_by_trade_date(trade_date: date) -> list[dict[str, Any]]:
    """Return normalized full-market main-fund flow rows for one trading date."""
    try:
        frame = _get_pro().moneyflow(
            trade_date=trade_date.strftime("%Y%m%d"),
            fields=(
                "ts_code,trade_date,net_mf_amount,buy_lg_amount,buy_elg_amount,"
                "sell_lg_amount,sell_elg_amount"
            ),
        )
    except Exception as exc:  # noqa: BLE001
        raise DataSourceError(f"Tushare 资金流查询失败: {exc}") from exc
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
