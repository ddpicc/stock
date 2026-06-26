from __future__ import annotations

import pytest

from app.algorithm.engine import AlgorithmNotConfirmedError, ensure_algorithm_ready
from app.config import settings


def test_algorithm_is_disabled_until_clarifications_are_signed(monkeypatch):
    monkeypatch.setattr(settings, "algorithm_confirmed", False)
    monkeypatch.setattr(settings, "algorithm_version", "100002-draft")

    with pytest.raises(AlgorithmNotConfirmedError, match="算法规范尚未确认"):
        ensure_algorithm_ready()


def test_unapproved_version_remains_blocked(monkeypatch):
    monkeypatch.setattr(settings, "algorithm_confirmed", True)
    monkeypatch.setattr(settings, "algorithm_version", "100002-draft")

    with pytest.raises(AlgorithmNotConfirmedError, match="未获确认"):
        ensure_algorithm_ready()
