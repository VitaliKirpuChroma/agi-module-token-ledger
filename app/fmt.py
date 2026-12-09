"""Short human numbers for answers, the page and the card: dollars, token
counts, durations and project names."""

import re
from typing import Any, Optional


def usd(value: Optional[float], unpriced: str = "unpriced") -> str:
    if value is None:
        return unpriced
    value = float(value)
    if 0 < abs(value) < 0.01:
        return "<$0.01"
    if abs(value) >= 10000:
        return f"${value:,.0f}"
    return f"${value:,.2f}"


def tokens(n: Any) -> str:
    n = float(n or 0)
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= size:
            value = n / size
            text = f"{value:.1f}" if value < 100 else f"{value:.0f}"
            return (text[:-2] if text.endswith(".0") else text) + unit
    return f"{n:.0f}"


def duration(seconds: Any) -> str:
    s = int(float(seconds or 0))
    if s < 60:
        return f"{s}s"
    m = s // 60
    if m < 60:
        return f"{m}m"
    h, m = divmod(m, 60)
    return f"{h}h {m:02d}m" if h < 48 else f"{h // 24}d {h % 24}h"


def project(path: Any) -> str:
    text = str(path or "").rstrip("/\\")
    if not text:
        return "(unknown)"
    parts = [p for p in re.split(r"[\\/]", text) if p]
    return parts[-1] if parts else text


def pct(part: float, whole: float) -> str:
    return "0%" if not whole else f"{100 * part / whole:.0f}%"
