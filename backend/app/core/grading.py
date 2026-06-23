"""Map a numeric score to a discrete grade."""
from __future__ import annotations

from app.config import settings
QUALITY = "quality"
WATCH = "watch"
GRADES = (QUALITY, WATCH)


def grade_for(score: float) -> str:
    """Return ``quality`` if the score meets the threshold, else ``watch``.

    The threshold is configurable via QUALITY_THRESHOLD (default 80).
    """
    if score >= settings.quality_threshold:
        return QUALITY
    return WATCH
