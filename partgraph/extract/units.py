"""Turn length text like '0.118 in' or '3MM' into millimetres.

Stored values are rounded to 0.01 mm. Inch values printed to 3 decimals carry
a small conversion error (0.118 in = 2.997 mm), so later comparisons use a
tolerance rather than exact equality.
"""

import re

MM_PER_INCH = 25.4

# A number, optional spaces, then a unit. Accepts '3mm', '3 mm', '0.118 in', '0.118"'.
_LENGTH = re.compile(r'^\s*(\d+(?:\.\d+)?)\s*(mm|millimet(?:er|re)s?|in|inch|inches|")\s*$',
                     re.IGNORECASE)


class UnitError(ValueError):
    """The text is not a length we can read with confidence."""


def parse_length_mm(text: str) -> float:
    """'0.118 in' -> 3.0, '60 mm' -> 60.0. Raises UnitError instead of guessing."""
    match = _LENGTH.match(text)
    if not match:
        raise UnitError(f"cannot read length {text!r} (expected a number with mm or in)")
    value, unit = float(match.group(1)), match.group(2).lower()
    if value <= 0:
        raise UnitError(f"length must be positive, got {text!r}")
    if unit.startswith("mm") or unit.startswith("millimet"):
        return round(value, 2)
    return round(value * MM_PER_INCH, 2)
