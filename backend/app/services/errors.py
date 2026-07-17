"""Typed service errors surfaced by the scoring API."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models import ScanRun


class DataSourceError(RuntimeError):
    """外部数据源失败或返回了不可用数据。"""


class DataSourceConfigurationError(DataSourceError):
    """缺少必要的 API 凭证或权限。"""


class DataIncompleteError(RuntimeError):
    """缺少必要的行情或资金流对齐数据。"""


class ScanAlreadyRunningError(RuntimeError):
    """目标交易日的扫描正在排队或运行中，拒绝重复触发。

    由 start_scan 在检测到 existing.status in {"queued","running"} 时抛出，
    API 层据此返回 409 Conflict，提示用户稍后查看结果。
    """

    def __init__(self, run: "ScanRun") -> None:
        self.run = run
        super().__init__(
            f"交易日 {run.trade_date} 的扫描正在进行中（run #{run.id}），"
            "请等待其完成后再查看或重新执行"
        )

