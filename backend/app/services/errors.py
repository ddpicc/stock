"""Typed service errors surfaced by the scoring API."""


class DataSourceError(RuntimeError):
    """外部数据源失败或返回了不可用数据。"""


class DataSourceConfigurationError(DataSourceError):
    """缺少必要的 API 凭证或权限。"""


class DataIncompleteError(RuntimeError):
    """缺少必要的行情或资金流对齐数据。"""
