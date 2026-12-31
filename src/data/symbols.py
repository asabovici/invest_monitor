"""Pure mapping rules from OpenFIGI listings to yfinance symbols. No I/O."""

from __future__ import annotations

import re

_US_CODES = ("US", "UN", "UW", "UQ", "UA", "UR", "UP")

# exchCode -> (yfinance suffix, ISO currency)
EXCHANGES: dict[str, tuple[str, str]] = {
    **{c: ("", "USD") for c in _US_CODES},
    "LN": (".L", "GBP"),
    "JP": (".T", "JPY"),
    "JT": (".T", "JPY"),
    "HK": (".HK", "HKD"),
    "SW": (".SW", "CHF"),
    "SE": (".SW", "CHF"),
    "VX": (".SW", "CHF"),
    "GY": (".DE", "EUR"),
    "GR": (".DE", "EUR"),
    "FP": (".PA", "EUR"),
    "NA": (".AS", "EUR"),
    "BB": (".BR", "EUR"),
    "ID": (".IR", "EUR"),
    "IM": (".MI", "EUR"),
    "SM": (".MC", "EUR"),
    "PL": (".LS", "EUR"),
    "AV": (".VI", "EUR"),
    "FH": (".HE", "EUR"),
    "GA": (".AT", "EUR"),
    "DC": (".CO", "DKK"),
    "SS": (".ST", "SEK"),
    "NO": (".OL", "NOK"),
    "CN": (".TO", "CAD"),
    "CT": (".TO", "CAD"),
    "AU": (".AX", "AUD"),
    "NZ": (".NZ", "NZD"),
    "SP": (".SI", "SGD"),
    "HB": (".BD", "HUF"),
    "CK": (".PR", "CZK"),
    "KS": (".KS", "KRW"),
    "KQ": (".KQ", "KRW"),
    "TT": (".TW", "TWD"),
    # OpenFIGI answers these long names for Taiwanese listings (live check, plan 2h-b)
    "TT (Taiwan Stock Exchange)": (".TW", "TWD"),
    "TT (Taipei Stock Exchange)": (".TWO", "TWD"),
    "KK": (".KW", "KWD"),
    "CG": (".SS", "CNY"),
    "CS": (".SZ", "CNY"),
    "CH": (".SS", "CNY"),  # by code: .SS or .SZ, see yf_symbol
    "IN": (".NS", "INR"),
    "IS": (".NS", "INR"),
    "IB": (".BO", "INR"),
    "IJ": (".JK", "IDR"),
    "MK": (".KL", "MYR"),
    "TB": (".BK", "THB"),
    "PM": (".PS", "PHP"),
    "BZ": (".SA", "BRL"),
    "MM": (".MX", "MXN"),
    "CI": (".SN", "CLP"),
    "SJ": (".JO", "ZAR"),
    "IT": (".TA", "ILS"),
    "TI": (".IS", "TRY"),
    "AB": (".SR", "SAR"),
    "QD": (".QA", "QAR"),
    "PW": (".WA", "PLN"),
}

# ISIN country prefix -> home exchange codes, best first
PRIMARY_BY_COUNTRY: dict[str, list[str]] = {
    "US": ["US", "UN", "UW", "UQ", "UA"],
    "GB": ["LN"],
    "JP": ["JP", "JT"],
    "HK": ["HK"],
    "CH": ["SW", "SE", "VX"],
    "DE": ["GY", "GR"],
    "FR": ["FP"],
    "NL": ["NA"],
    "BE": ["BB"],
    "IE": ["ID"],
    "IT": ["IM"],
    "ES": ["SM"],
    "PT": ["PL"],
    "AT": ["AV"],
    "FI": ["FH"],
    "GR": ["GA"],
    "DK": ["DC"],
    "SE": ["SS"],
    "NO": ["NO"],
    "CA": ["CT", "CN"],
    "AU": ["AU"],
    "NZ": ["NZ"],
    "SG": ["SP"],
    "HU": ["HB"],
    "CZ": ["CK"],
    "KR": ["KS", "KQ"],
    "TW": ["TT", "TT (Taiwan Stock Exchange)", "TT (Taipei Stock Exchange)"],
    "KW": ["KK"],
    "CN": ["CG", "CS", "CH", "HK"],
    "IN": ["IN", "IS", "IB"],
    "ID": ["IJ"],
    "MY": ["MK"],
    "TH": ["TB"],
    "PH": ["PM"],
    "BR": ["BZ"],
    "MX": ["MM"],
    "CL": ["CI"],
    "ZA": ["SJ"],
    "IL": ["IT"],
    "TR": ["TI"],
    "SA": ["AB"],
    "QA": ["QD"],
    "PL": ["PW"],
}

FALLBACK_ORDER: list[str] = [
    "HK", "LN", "JP", "CT", "AU", "FP", "NA", "GY", "SW", "KS", "TT", "TT (Taiwan Stock Exchange)", "TT (Taipei Stock Exchange)", "US",
]  # fmt: skip

_SUFFIX_CURRENCY: dict[str, str] = {
    suffix: ccy for suffix, ccy in EXCHANGES.values() if suffix
}
_US_TICKER = re.compile(r"^[A-Z]{1,5}(-[A-Z]{1,2})?$")


def _normalise(ticker: str | None) -> str:
    t = (ticker or "").strip().upper()
    if t.endswith(("/", "*")):
        t = t[:-1]
    return re.sub(r"[/. ]", "-", t)


def yf_symbol(exch_code: str, ticker: str | None) -> str | None:
    """yfinance symbol for an OpenFIGI listing, or None for an unknown exchange."""
    if exch_code not in EXCHANGES:
        return None
    suffix = EXCHANGES[exch_code][0]
    t = _normalise(ticker)
    if not t:
        return None
    if exch_code == "HK" and t.isdigit():
        t = (t.lstrip("0") or "0").zfill(4)
    elif exch_code in ("KS", "KQ") and t.isdigit():
        t = t.zfill(6)
    elif exch_code == "CH":
        suffix = ".SS" if t[:1] in ("6", "9") else ".SZ"
    return t + suffix


def us_symbol(ticker: str | None) -> str | None:
    """Normalised US symbol from a holdings row, or None if it doesn't look like one."""
    t = _normalise(ticker)
    return t if _US_TICKER.match(t) else None


def currency_of(symbol: str) -> str:
    """Currency implied by a yfinance symbol's suffix (USD with no known suffix)."""
    if "=" in symbol or "." not in symbol:
        return "USD"
    return _SUFFIX_CURRENCY.get("." + symbol.rsplit(".", 1)[1], "USD")


def fx_symbol(currency: str) -> str | None:
    return None if currency == "USD" else f"{currency}USD=X"


def choose_listing(
    rows: list[dict], isin: str | None, holding_currency: str | None
) -> dict | None:
    """Pick the best equity listing among OpenFIGI rows, or None."""
    primary = PRIMARY_BY_COUNTRY.get(isin[:2].upper(), []) if isin else []
    n = len(FALLBACK_ORDER)

    def key(row: dict) -> tuple:
        code = row["exchCode"]
        ccy_miss = 0 if holding_currency is None else int(
            EXCHANGES[code][1] != holding_currency
        )
        home = code in primary
        if code in FALLBACK_ORDER and code not in _US_CODES:
            fb = FALLBACK_ORDER.index(code)
        elif code in _US_CODES:
            fb = n + 1  # US listing of a non-US ISIN: last resort
        else:
            fb = n
        return (
            ccy_miss,
            0 if home else 1,
            primary.index(code) if home else 0,
            fb,
            row.get("figi") != row.get("compositeFIGI"),
            len(row["ticker"]),
            row["ticker"],
        )

    usable = [
        r
        for r in rows
        if r.get("marketSector") == "Equity"
        and r.get("ticker")
        and yf_symbol(r.get("exchCode", ""), r.get("ticker", "")) is not None
    ]
    return min(usable, key=key) if usable else None
