"""Small shared helpers for coercing untrusted (save / settings) values."""

from __future__ import annotations

import math
from typing import Any


def finite_float(value: Any, fallback: float) -> float:
    """Return ``float(value)`` if it is a finite number, else *fallback*."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        return fallback
    return result if math.isfinite(result) else fallback
