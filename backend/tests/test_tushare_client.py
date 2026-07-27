from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
import sys

import pandas as pd

from app.services import tushare_client


def test_tushare_history_is_normalized(monkeypatch):
    frame = pd.DataFrame(
        [
            {
                "trade_date": "20260620",
                "net_mf_amount": "123.5",
            }
        ]
    )
    fake_pro = SimpleNamespace(moneyflow=lambda **kwargs: frame)
    fake = SimpleNamespace(pro_api=lambda token: fake_pro)
    monkeypatch.setitem(sys.modules, "tushare", fake)
    monkeypatch.setattr(tushare_client.settings, "tushare_token", "token")

    rows = tushare_client.get_money_flow_history("600000.SH", end_date=date(2026, 6, 21))

    assert rows[0]["trade_date"] == date(2026, 6, 20)
    assert rows[0]["net_amount"] == 123.5
    assert tushare_client.to_ts_code("920000.BJ") == "920000.BJ"


def test_tushare_history_can_compute_main_net_from_large_orders(monkeypatch):
    frame = pd.DataFrame(
        [
            {
                "trade_date": "20260620",
                "buy_lg_amount": 100,
                "buy_elg_amount": 200,
                "sell_lg_amount": 30,
                "sell_elg_amount": 40,
            }
        ]
    )
    fake_pro = SimpleNamespace(moneyflow=lambda **kwargs: frame)
    fake = SimpleNamespace(pro_api=lambda token: fake_pro)
    monkeypatch.setitem(sys.modules, "tushare", fake)
    monkeypatch.setattr(tushare_client.settings, "tushare_token", "token")

    rows = tushare_client.get_money_flow_history("600000.SH")

    assert rows[0]["net_amount"] == 230


def test_tushare_stock_search_matches_name_and_code(monkeypatch):
    monkeypatch.setattr(
        tushare_client,
        "get_stock_basic",
        lambda: [
            {"ts_code": "000001.SZ", "code": "000001", "name": "平安银行"},
            {"ts_code": "600000.SH", "code": "600000", "name": "浦发银行"},
            {"ts_code": "600519.SH", "code": "600519", "name": "贵州茅台"},
        ],
    )

    name_rows = tushare_client.search_stocks("银行")
    code_rows = tushare_client.search_stocks("600")

    assert [item["code"] for item in name_rows] == ["000001", "600000"]
    assert [item["code"] for item in code_rows] == ["600000", "600519"]


def test_tushare_batch_rows_are_normalized(monkeypatch):
    daily_frame = pd.DataFrame(
        [
            {
                "ts_code": "600000.SH",
                "trade_date": "20260625",
                "open": 10,
                "high": 11,
                "low": 9,
                "close": 10.5,
                "vol": 1000,
                "amount": 10500,
            }
        ]
    )
    adj_frame = pd.DataFrame(
        [{"ts_code": "600000.SH", "trade_date": "20260625", "adj_factor": 2.0}]
    )
    flow_frame = pd.DataFrame(
        [{"ts_code": "600000.SH", "trade_date": "20260625", "net_mf_amount": 123}]
    )
    cal_frame = pd.DataFrame([{"cal_date": "20260625", "is_open": 1}])
    fake_pro = SimpleNamespace(
        daily=lambda **kwargs: daily_frame,
        adj_factor=lambda **kwargs: adj_frame,
        moneyflow=lambda **kwargs: flow_frame,
        trade_cal=lambda **kwargs: cal_frame,
    )
    fake = SimpleNamespace(pro_api=lambda token: fake_pro)
    monkeypatch.setitem(sys.modules, "tushare", fake)
    monkeypatch.setattr(tushare_client.settings, "tushare_token", "token")

    assert tushare_client.get_trade_dates(date(2026, 6, 1), date(2026, 6, 30)) == [
        date(2026, 6, 25)
    ]
    assert tushare_client.get_daily_by_trade_date(date(2026, 6, 25))[0][
        "close"
    ] == 10.5
    assert tushare_client.get_adj_factor_by_trade_date(date(2026, 6, 25))[0][
        "adj_factor"
    ] == 2.0
    assert tushare_client.get_money_flow_by_trade_date(date(2026, 6, 25))[0][
        "net_amount"
    ] == 123


def test_tushare_single_stock_history_helpers_are_normalized(monkeypatch):
    daily_frame = pd.DataFrame(
        [
            {
                "ts_code": "600000.SH",
                "trade_date": "20260624",
                "open": 10,
                "high": 11,
                "low": 9,
                "close": 10.5,
                "vol": 1000,
                "amount": 10500,
            }
        ]
    )
    adj_frame = pd.DataFrame(
        [{"ts_code": "600000.SH", "trade_date": "20260624", "adj_factor": 1.5}]
    )
    fake_pro = SimpleNamespace(
        daily=lambda **kwargs: daily_frame,
        adj_factor=lambda **kwargs: adj_frame,
    )
    fake = SimpleNamespace(pro_api=lambda token: fake_pro)
    monkeypatch.setitem(sys.modules, "tushare", fake)
    monkeypatch.setattr(tushare_client.settings, "tushare_token", "token")

    daily_rows = tushare_client.get_daily_history(
        "600000.SH", date(2026, 6, 1), date(2026, 6, 30)
    )
    adj_rows = tushare_client.get_adj_factor_history(
        "600000.SH", date(2026, 6, 1), date(2026, 6, 30)
    )

    assert daily_rows[0]["trade_date"] == date(2026, 6, 24)
    assert daily_rows[0]["volume"] == 1000
    assert adj_rows[0]["adj_factor"] == 1.5


def test_get_stock_basic_by_code_reads_cached_rows(monkeypatch):
    monkeypatch.setattr(
        tushare_client,
        "get_stock_basic",
        lambda: [
            {"ts_code": "000001.SZ", "code": "000001", "name": "平安银行"},
            {"ts_code": "600000.SH", "code": "600000", "name": "浦发银行"},
        ],
    )

    row = tushare_client.get_stock_basic_by_code("600000")

    assert row is not None
    assert row["name"] == "浦发银行"


def test_get_realtime_minute_bar_normalizes_rt_min_rows(monkeypatch):
    frame = pd.DataFrame(
        [
            {
                "ts_code": "600000.SH",
                "freq": "15MIN",
                "time": "2026-07-27 10:15:00",
                "open": 9.01,
                "close": 9.03,
                "high": 9.04,
                "low": 8.99,
                "vol": 4061200.0,
                "amount": 36620935.0,
            }
        ]
    )
    fake_pro = SimpleNamespace(rt_min=lambda **kwargs: frame)
    fake = SimpleNamespace(pro_api=lambda token: fake_pro)
    monkeypatch.setitem(sys.modules, "tushare", fake)
    monkeypatch.setattr(tushare_client.settings, "tushare_token", "token")

    row = tushare_client.get_realtime_minute_bar("600000.SH", "15min")

    assert row["ts_code"] == "600000.SH"
    assert row["trade_time"] == datetime(2026, 7, 27, 10, 15)
    assert row["close"] == 9.03
    assert row["volume"] == 4061200.0
    assert row["amount"] == 36620935.0
