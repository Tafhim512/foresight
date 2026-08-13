"""Number and quantity parsing for the natural-language interpreter."""

from __future__ import annotations

import re

_MULTIPLIERS = {
    "k": 1_000.0,
    "thousand": 1_000.0,
    "lakh": 100_000.0,
    "lac": 100_000.0,
    "m": 1_000_000.0,
    "mn": 1_000_000.0,
    "million": 1_000_000.0,
    "crore": 10_000_000.0,
}

_NUMBER_WORDS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40,
    "fifty": 50, "hundred": 100,
}

# 20,000 | 20k | 20 thousand | 1.5 lakh | 300000
_QUANTITY_RE = re.compile(
    r"(?P<num>\d[\d,]*\.?\d*)\s*(?P<mult>k|thousand|lakh|lac|mn|m(?![a-z])|million|crore)?",
    re.IGNORECASE,
)

_PERCENT_RE = re.compile(r"(?P<num>\d+\.?\d*)\s*(?:%|percent|per cent)", re.IGNORECASE)


def parse_percent(text: str) -> float | None:
    """Return a percentage as a fraction, e.g. '20%' -> 0.20."""
    m = _PERCENT_RE.search(text)
    if not m:
        return None
    try:
        return float(m.group("num")) / 100.0
    except ValueError:
        return None


def _scale(raw: str, mult: str | None) -> float:
    value = float(raw.replace(",", ""))
    if mult:
        value *= _MULTIPLIERS.get(mult.lower(), 1.0)
    return value


def find_quantities(text: str) -> list[float]:
    """Every numeric quantity in the text, in order of appearance."""
    out: list[float] = []
    for m in _QUANTITY_RE.finditer(text):
        raw = m.group("num")
        if not raw or raw in {".", ","}:
            continue
        try:
            out.append(_scale(raw, m.group("mult")))
        except ValueError:
            continue
    return out


def find_quantity_near(text: str, keywords: tuple[str, ...], window: int = 42) -> float | None:
    """Find a number appearing near any of `keywords`.

    Used so that "20,000 unit capacity at 300,000 per month" assigns each
    number to the right field instead of guessing by position.
    """
    lowered = text.lower()
    best: tuple[int, float] | None = None
    for kw in keywords:
        for km in re.finditer(re.escape(kw), lowered):
            start = max(0, km.start() - window)
            end = min(len(text), km.end() + window)
            segment = text[start:end]
            for qm in _QUANTITY_RE.finditer(segment):
                raw = qm.group("num")
                if not raw or raw in {".", ","}:
                    continue
                try:
                    value = _scale(raw, qm.group("mult"))
                except ValueError:
                    continue
                abs_pos = start + qm.start()
                distance = abs(abs_pos - km.start())
                if best is None or distance < best[0]:
                    best = (distance, value)
    return best[1] if best else None


def find_count(text: str, keywords: tuple[str, ...]) -> int | None:
    """Find an integer count near a keyword, including spelled-out numbers."""
    value = find_quantity_near(text, keywords, window=28)
    if value is not None and 0 < value < 10_000:
        return int(round(value))

    lowered = text.lower()
    for word, num in _NUMBER_WORDS.items():
        for kw in keywords:
            if re.search(rf"\b{word}\s+\w*\s*{re.escape(kw)}", lowered):
                return num
    return None
