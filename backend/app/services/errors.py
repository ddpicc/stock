"""Typed service errors surfaced by the scoring API."""


class DataSourceError(RuntimeError):
    """External data source failed or returned unusable data."""


class DataSourceConfigurationError(DataSourceError):
    """A required API credential or permission is missing."""


class DataIncompleteError(RuntimeError):
    """Required aligned market/fund-flow history is unavailable."""
