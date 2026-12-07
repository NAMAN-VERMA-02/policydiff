import re
from typing import NamedTuple

_MULTIPLIER = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "million": 1e6, "b": 1e9, "billion": 1e9}
_TOKEN = re.compile(r"(\d[\d,]*\.?\d*|\.\d+)\s*(%|thousand|million|billion|mm|k|m|b)?(?![a-z])", re.I)
_BLANK = {"", "none", "n/a", "na", "nil", "-", "--", "—", "not shown", "not applicable"}


class Amount(NamedTuple):
    value: float
    percent: bool = False


def is_blank(text):
    return (text or "").strip().lower().rstrip(".") in _BLANK


def parse_amounts(text):
    """'$1,000,000' -> [1000000]; '1M' -> [1000000]; '$1M / $2M' -> two amounts; '2%' -> a percent."""
    amounts = []
    for number, suffix in _TOKEN.findall(text or ""):
        value = float(number.replace(",", "").rstrip("."))
        suffix = suffix.lower()
        if suffix == "%":
            amounts.append(Amount(value, True))
        else:
            amounts.append(Amount(value * _MULTIPLIER.get(suffix, 1), False))
    return amounts


def format_amounts(amounts):
    parts = []
    for a in amounts:
        if a.percent:
            parts.append(f"{a.value:g}%")
        else:
            parts.append(f"${a.value:,.0f}" if a.value == int(a.value) else f"${a.value:,.2f}")
    return " / ".join(parts)
