"""Data parsing and normalization for ClaimCheck."""

import re
from decimal import Decimal
from datetime import datetime, date


def parse_amount(value: str | None) -> Decimal | None:
    """Convert a monetary string into a Decimal."""

    if value is None:
        return None

    # An amount may end in USD instead of starting with a dollar sign
    text = value.strip().removesuffix("USD").strip()

    pattern = r"\$?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?"

    if not re.fullmatch(pattern, text):
        return None

    return Decimal(text.replace("$", "").replace(",", ""))

def parse_date(value: str | None) -> date | None:
    """Convert different date formats into a standard date."""

    if not value:
        return None

    text = value.strip()

    formats = [
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%B %d, %Y",
        "%b %d, %Y",
        "%d %b %Y"
    ]

    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    return None

def normalize_text(value: str | None) -> str | None:
    """Standardize text for consistent comparisons."""

    if not value:
        return None

    text = " ".join(value.lower().split())

    return text or None

def parse_limit(value: str | None) -> Decimal | None:
    """Extract a monetary limit from an annual plan limit."""

    if not value:
        return None

    text = normalize_text(value)

    if not text:
        return None

    pattern = r"(?:up to )?(\$[\d,]+(?:\.\d{1,2})?) per calendar year"

    match = re.fullmatch(pattern, text)

    if match:
        return parse_amount(match.group(1))

    return None

def parse_session_limit(value: str | None) -> int | None:
    """Extract the annual session limit from a plan."""

    text = normalize_text(value)

    if not text:
        return None

    pattern = r"up to (\d+) sessions? per calendar year"

    match = re.fullmatch(pattern, text)

    if match:
        return int(match.group(1))

    return None