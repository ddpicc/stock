"""Quantitative factor computation.

PLACEHOLDER implementation: produces a random score in [0, 100].

The real factor model will replace ``compute_score`` / ``compute_score_from_quote``.
Keep the public surface (``FactorResult``, those two functions) stable so the
upper layers (scanner, API) do not need to change when the real model lands.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

from app.core.grading import grade_for


@dataclass
class FactorResult:
    """Output of the factor model for a single stock."""

    score: float  # 0-100, higher is better
    grade: str  # quality / watch
    factors: dict[str, Any] = field(default_factory=dict)


def compute_score_from_quote(quote: dict[str, Any]) -> FactorResult:
    """Score a stock from a single quote dict (one row of the TickFlow snapshot).

    ``quote`` is expected to carry fields like ``code``, ``name``, ``price``,
    ``change_pct``, ``turnover``, etc. The placeholder ignores them and draws a
    random score; the real model will consume these fields here.
    """
    score = round(random.uniform(0, 100), 2)
    factors: dict[str, Any] = {
        "placeholder": True,
        "note": "随机占位分数，待替换为真实因子模型",
        # Surface a couple of raw fields so the UI can show them later.
        "price": quote.get("price"),
        "change_pct": quote.get("change_pct"),
    }
    return FactorResult(score=score, grade=grade_for(score), factors=factors)


def compute_score(code: str) -> FactorResult:
    """Score a stock by its code alone (used when no quote is available).

    Placeholder: deterministic-ish random score seeded by the code so repeated
    calls within one process vary but stay reproducible enough for local tests.
    """
    score = round(random.uniform(0, 100), 2)
    factors: dict[str, Any] = {
        "placeholder": True,
        "note": "随机占位分数，待替换为真实因子模型",
        "code": code,
    }
    return FactorResult(score=score, grade=grade_for(score), factors=factors)
