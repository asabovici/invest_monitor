"""Validation for security identifiers: CUSIP, ISIN and EDGAR ids (series id / CIK)."""

from __future__ import annotations

import math
import re

_CUSIP_RE = re.compile(r"^[0-9A-Z*@#]{9}$")
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_SERIES_RE = re.compile(r"^S\d{9}$")
_CIK_RE = re.compile(r"^\d{1,10}$")
_PLACEHOLDERS = {"", "N/A", "NAN", "NONE", "<NA>", "000000000"}


def _char_value(ch: str) -> int:
    if ch.isdigit():
        return int(ch)
    if ch.isalpha():
        return ord(ch) - ord("A") + 10
    return {"*": 36, "@": 37, "#": 38}[ch]


def _cusip_check_digit(body8: str) -> str:
    total = 0
    for i, ch in enumerate(body8):
        v = _char_value(ch)
        if i % 2 == 1:
            v *= 2
        total += v // 10 + v % 10
    return str((10 - total % 10) % 10)


def isin_check_digit(body11: str) -> str:
    """Luhn check digit for an 11-character ISIN body."""
    digits = "".join(str(_char_value(c)) for c in body11.upper())
    total = 0
    # the check digit sits to the right of the body, so the rightmost body digit is doubled
    for i, d in enumerate(reversed(digits)):
        n = int(d)
        if i % 2 == 0:
            n *= 2
        total += n // 10 + n % 10
    return str((10 - total % 10) % 10)


def normalise_cusip(value: str) -> str:
    cusip = str(value).strip().upper()
    if not _CUSIP_RE.match(cusip):
        raise ValueError("CUSIP must be 9 characters: letters, digits, * @ #")
    if _cusip_check_digit(cusip[:8]) != cusip[8]:
        raise ValueError(f"CUSIP {cusip} has a wrong check digit")
    return cusip


def normalise_isin(value: str) -> str:
    isin = str(value).strip().upper()
    if not _ISIN_RE.match(isin):
        raise ValueError("ISIN must be 12 characters: 2 letters, 9 letters or digits, 1 check digit")
    if isin_check_digit(isin[:11]) != isin[11]:
        raise ValueError(f"ISIN {isin} has a wrong check digit")
    return isin


def normalise_edgar_id(value: str) -> str:
    edgar_id = str(value).strip().upper()
    if _SERIES_RE.match(edgar_id):
        return edgar_id
    if _CIK_RE.match(edgar_id):
        return edgar_id.zfill(10)
    raise ValueError(
        f"{edgar_id} is not an EDGAR series id (S followed by 9 digits) or CIK (up to 10 digits)"
    )


def isin_country(isin: str) -> str:
    return isin[:2].upper()


def clean_identifier(value: object) -> str | None:
    """Strip a raw identifier cell; placeholders and NaN become None."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    text = str(value).strip()
    return None if text.upper() in _PLACEHOLDERS else text
