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

from pydantic import AfterValidator, StringConstraints

TICKER_PATTERN = r"^[A-Za-z0-9^=._-]{1,32}$"
_TICKER_RE = re.compile(TICKER_PATTERN)



def is_valid_ticker(ticker: str) -> bool:
    """True if ``ticker`` has the allowed shape and is not made only of dots.

    ``.`` and ``..`` match the character class, but a browser resolves them in
    a URL before sending it: ``DELETE /portfolios/P/positions/..`` arrives as
    ``DELETE /portfolios/P`` and would delete the whole portfolio. (The pattern
    is also given to pydantic, whose regex engine has no lookahead, so the
    dots rule lives here and in ``_no_dot_only``.)
    """
    return bool(_TICKER_RE.fullmatch(ticker)) and not ticker.strip(".") == ""


def _no_dot_only(ticker: str) -> str:
    if ticker.strip(".") == "":
        raise ValueError("ticker cannot be made only of dots")
    return ticker


# Request schemas use this so a bad ticker is rejected before it is stored.
Ticker = Annotated[
    str, StringConstraints(pattern=TICKER_PATTERN), AfterValidator(_no_dot_only)
]


def stored_ticker(known, ticker: str) -> str:
    """The spelling of ``ticker`` as the security master stores it.

    Exact match first, then case-insensitive (an older CSV import could leave
    ``aapl`` stored in lower case), else the upper-cased request. ``known`` is
    any collection of stored tickers.
    """
    if ticker in known:
        return ticker
    folded = ticker.upper()
    for stored in known:
        if str(stored).upper() == folded:
            return stored
    return folded


def price_path(data_dir: str, ticker: str) -> str | None:
    """Path to ``ticker``'s price file, or None if the ticker is unsafe.

    Callers already treat a missing file as "no history", so an unsafe
    ticker is handled the same way instead of raising.
    """
    if not is_valid_ticker(ticker):
        return None
    prices_dir = os.path.realpath(os.path.join(data_dir, "prices"))
    path = os.path.realpath(os.path.join(prices_dir, f"{ticker}.parquet"))
    # Belt and braces: a symlink inside prices/ must not lead elsewhere.
    if os.path.commonpath([prices_dir, path]) != prices_dir:
        return None
    return os.path.join(data_dir, "prices", f"{ticker}.parquet")
