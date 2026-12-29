"""Shared strict numeric and boolean parsing helpers (reject bool/NaN/Inf silently)."""
from __future__ import annotations

import math
import re
from typing import Any

_INT_RE = re.compile(r"-?\d+")


def parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return math.isfinite(value) and value == 1
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    return False


def parse_int(value: Any, lo: int, hi: int, default: int | None = None) -> int:
    if isinstance(value, bool) or value is None:
        if default is not None:
            return default
        raise ValueError("Expected integer value")
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            if default is not None:
                return default
            raise ValueError("Expected integer value")
        num = int(value)
    elif isinstance(value, int):
        num = value
    elif isinstance(value, str) and _INT_RE.fullmatch(value.strip()):
        num = int(value.strip())
    else:
        if default is not None:
            return default
        raise ValueError("Expected integer value")
    return max(lo, min(hi, num))


def finite_float(value: Any, name: str = "value") -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")
    num = float(value)
    if not math.isfinite(num):
        raise ValueError(f"{name} must be a finite number")
    return num


def finite_clamp(value: Any, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, finite_float(value)))
    except (TypeError, ValueError):
        return default
