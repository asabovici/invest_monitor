"""Ticker validation and the one place a ticker becomes a price-file path.

A ticker is used as a file name under ``<data_dir>/prices``. Anything that
could carry a path separator or ``..`` must never reach ``os.path.join``,
so the allowed shape is narrow: letters, digits and the few punctuation
marks real symbols use (``BRK-B``, ``^GSPC``, ``EURUSD=X``, ``BF.B``,
``TSY_475_20431115``).
"""

from __future__ import annotations

import os
import re
from typing import Annotated

from pydantic import StringConstraints

TICKER_PATTERN = r"^[A-Za-z0-9^=._-]{1,32}$"
_TICKER_RE = re.compile(TICKER_PATTERN)

# Request schemas use this so a bad ticker is rejected before it is stored.
Ticker = Annotated[str, StringConstraints(pattern=TICKER_PATTERN)]


def price_path(data_dir: str, ticker: str) -> str | None:
    """Path to ``ticker``'s price file, or None if the ticker is unsafe.

    Callers already treat a missing file as "no history", so an unsafe
    ticker is handled the same way instead of raising.
    """
    if not _TICKER_RE.fullmatch(ticker):
        return None
    prices_dir = os.path.realpath(os.path.join(data_dir, "prices"))
    path = os.path.realpath(os.path.join(prices_dir, f"{ticker}.parquet"))
    # Belt and braces: a symlink inside prices/ must not lead elsewhere.
    if os.path.commonpath([prices_dir, path]) != prices_dir:
        return None
    return os.path.join(data_dir, "prices", f"{ticker}.parquet")
