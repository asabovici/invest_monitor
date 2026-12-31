import pytest

from src.data.symbols import (
    EXCHANGES,
    PRIMARY_BY_COUNTRY,
    choose_listing,
    currency_of,
    fx_symbol,
    us_symbol,
    yf_symbol,
)


@pytest.mark.parametrize(
    "exch,ticker,expected",
    [
        ("JP", "7203", "7203.T"),
        ("HK", "700", "0700.HK"),
        ("HK", "80700", "80700.HK"),
        ("LN", "BT/A", "BT-A.L"),
        ("LN", "RR/", "RR.L"),
        ("CT", "BBD/B", "BBD-B.TO"),
        ("US", "BRK.B", "BRK-B"),
        ("MM", "WALMEX*", "WALMEX.MX"),
        ("CH", "600519", "600519.SS"),
        ("CH", "900901", "900901.SS"),
        ("CH", "000001", "000001.SZ"),
        ("CH", "300750", "300750.SZ"),
        ("KS", "5930", "005930.KS"),
        ("KQ", "35720", "035720.KQ"),
        ("US", " aapl ", "AAPL"),
        ("LN", "BT A", "BT-A.L"),
        ("TT (Taiwan Stock Exchange)", "2330", "2330.TW"),
        ("TT (Taipei Stock Exchange)", "3443", "3443.TWO"),
        ("KK", "NBK", "NBK.KW"),
        ("XX", "ABC", None),
        ("HK", "00700", "0700.HK"),
        ("HK", "0", "0000.HK"),
        ("LN", None, None),
        ("LN", "", None),
        ("LN", "  ", None),
        ("LN", "/", None),
    ],
)
def test_yf_symbol(exch, ticker, expected):
    assert yf_symbol(exch, ticker) == expected


def test_us_symbol():
    assert us_symbol("BRK.B") == "BRK-B"
    assert us_symbol("aapl") == "AAPL"
    assert us_symbol("7203") is None
    assert us_symbol("005930") is None
    assert us_symbol("ABCDEFG") is None
    assert us_symbol("") is None


def test_currency_of():
    assert currency_of("7203.T") == "JPY"
    assert currency_of("AAPL") == "USD"
    assert currency_of("JPYUSD=X") == "USD"
    assert currency_of("600519.SS") == "CNY"
    assert currency_of("000001.SZ") == "CNY"
    assert currency_of("BT-A.L") == "GBP"
    assert currency_of("0700.HK") == "HKD"


def test_fx_symbol():
    assert fx_symbol("JPY") == "JPYUSD=X"
    assert fx_symbol("USD") is None


def test_every_exchange_has_a_home_country():
    homed = {code for codes in PRIMARY_BY_COUNTRY.values() for code in codes}
    assert set(EXCHANGES) - {"UN", "UW", "UQ", "UA", "UR", "UP"} <= homed


def _row(exch, ticker, composite=False, sector="Equity"):
    figi = f"BBG{exch}{ticker}"
    return {
        "figi": figi,
        "compositeFIGI": figi if composite else "BBGCOMPOSITE",
        "ticker": ticker,
        "exchCode": exch,
        "marketSector": sector,
        "securityType": "Common Stock",
        "name": "X",
    }


NOISE = [_row("GR", "ZZZ"), _row("E1", "ZZZ"), _row("B3", "ZZZ"), _row("UP", "ZZZZF")]


def test_toyota():
    rows = [
        _row("JT", "7203"),
        _row("JP", "7203", composite=True),
        _row("GR", "TOM"),
        _row("US", "TOYOF"),
        _row("LN", "TYT"),
    ] + NOISE
    best = choose_listing(rows, "JP3633400001", "JPY")
    assert (best["exchCode"], best["ticker"]) == ("JP", "7203")


def test_nestle():
    rows = [
        _row("GY", "NESR"),
        _row("US", "NSRGF"),
        _row("SE", "NESN"),
        _row("SW", "NESN"),
    ] + NOISE
    best = choose_listing(rows, "CH0038863350", "CHF")
    assert yf_symbol(best["exchCode"], best["ticker"]) == "NESN.SW"


def test_taiwan_long_exchange_names():
    rows = [_row("TT (Taiwan Stock Exchange)", "3443"), _row("UV", "3443")] + NOISE
    best = choose_listing(rows, "TW0003443008", "TWD")
    assert yf_symbol(best["exchCode"], best["ticker"]) == "3443.TW"
    assert currency_of("3443.TWO") == "TWD"


def test_kuwait():
    best = choose_listing([_row("KK", "NBK"), _row("XL", "NBK")] + NOISE, "KW0EQ0100010", None)
    assert yf_symbol(best["exchCode"], best["ticker"]) == "NBK.KW"
    assert currency_of("NBK.KW") == "KWD"


def test_tencent():
    rows = [
        _row("SW", "700"),
        _row("US", "TCTZF"),
        _row("HK", "80700"),
        _row("HK", "700"),
    ] + NOISE
    best = choose_listing(rows, "KYG875721634", "HKD")
    assert yf_symbol(best["exchCode"], best["ticker"]) == "0700.HK"
    # no holding currency: HK wins on fallback order
    best = choose_listing(rows, "KYG875721634", None)
    assert yf_symbol(best["exchCode"], best["ticker"]) == "0700.HK"


def test_samsung():
    rows = [_row("KS", "005930"), _row("GR", "SSU"), _row("US", "SSNLF")] + NOISE
    best = choose_listing(rows, "KR7005930003", "KRW")
    assert yf_symbol(best["exchCode"], best["ticker"]) == "005930.KS"


def test_shell():
    rows = [_row("GY", "R6C0"), _row("US", "RYDAF"), _row("LN", "SHEL")] + NOISE
    best = choose_listing(rows, "GB00BP6MXD84", "GBP")
    assert yf_symbol(best["exchCode"], best["ticker"]) == "SHEL.L"


def test_german_exchange_home_only_for_de_isin():
    rows = [_row("GY", "SAP"), _row("LN", "SAPL")]
    # DE ISIN, no currency hint: GY is home
    assert choose_listing(rows, "DE0007164600", None)["exchCode"] == "GY"
    # GB ISIN: LN is home, GY is not
    assert choose_listing(rows, "GB0000000000", None)["exchCode"] == "LN"


def test_us_listing_of_foreign_isin_is_last_resort():
    rows = [_row("US", "ABC"), _row("AU", "ABC")]
    assert choose_listing(rows, "XX0000000000", None)["exchCode"] == "AU"
    assert choose_listing([_row("US", "ABC")], "XX0000000000", None)["exchCode"] == "US"


def test_currency_rank_beats_home():
    rows = [_row("LN", "AAA"), _row("US", "AAA")]
    assert choose_listing(rows, "GB0000000000", "USD")["exchCode"] == "US"


def test_tie_breaks_composite_then_short_ticker_then_alpha():
    rows = [_row("US", "BB"), _row("US", "A"), _row("US", "AA")]
    assert choose_listing(rows, "US0000000000", "USD")["ticker"] == "A"
    rows = [_row("US", "BB"), _row("US", "CCC", composite=True)]
    assert choose_listing(rows, "US0000000000", "USD")["ticker"] == "CCC"
    rows = [_row("US", "BB"), _row("US", "AA")]
    assert choose_listing(rows, "US0000000000", "USD")["ticker"] == "AA"


def test_none_when_no_usable_rows():
    assert choose_listing([_row("E1", "X"), _row("B3", "Y")], "JP3633400001", "JPY") is None
    assert choose_listing([_row("JP", "7203", sector="Corp")], "JP3633400001", "JPY") is None
    assert choose_listing([], None, None) is None


def test_missing_isin():
    rows = [_row("US", "AAA"), _row("LN", "AAA")]
    assert choose_listing(rows, None, None)["exchCode"] == "LN"


def test_missing_ticker_rows_dropped():
    no_ticker = _row("US", "X")
    del no_ticker["ticker"]
    rows = [no_ticker, {**_row("US", "Y"), "ticker": None}, _row("US", "OK")]
    assert choose_listing(rows, "US0000000000", "USD")["ticker"] == "OK"
    assert choose_listing(rows[:2], "US0000000000", "USD") is None


def test_us_symbol_none_and_empty():
    assert us_symbol(None) is None
    assert us_symbol("  ") is None
