import pytest

from src.identifiers import (
    clean_identifier,
    isin_check_digit,
    isin_country,
    normalise_cusip,
    normalise_edgar_id,
    normalise_isin,
)


@pytest.mark.parametrize("raw,expected", [("037833100", "037833100"), (" 67066g104 ", "67066G104")])
def test_cusip_accepts_and_upper_cases(raw, expected):
    assert normalise_cusip(raw) == expected


@pytest.mark.parametrize("raw,phrase", [("037833101", "check digit"), ("03783310", "9 characters"), ("03783310!", "9 characters")])
def test_cusip_refuses(raw, phrase):
    with pytest.raises(ValueError, match=phrase):
        normalise_cusip(raw)


@pytest.mark.parametrize("raw,expected", [("us0378331005", "US0378331005"), ("GB0031348658", "GB0031348658"), ("US67066G1040", "US67066G1040")])
def test_isin_accepts(raw, expected):
    assert normalise_isin(raw) == expected


@pytest.mark.parametrize("raw,phrase", [("US0378331006", "check digit"), ("US03783310", "12 characters"), ("1S0378331005", "12 characters")])
def test_isin_refuses(raw, phrase):
    with pytest.raises(ValueError, match=phrase):
        normalise_isin(raw)


def test_edgar_id_series_only():
    assert normalise_edgar_id("s000002848") == "S000002848"
    with pytest.raises(ValueError, match="series id"):
        normalise_edgar_id("36405")
    with pytest.raises(ValueError, match="series id"):
        normalise_edgar_id("S12")


def test_isin_country():
    assert isin_country("GB0031348658") == "GB"


def test_isin_check_digit():
    assert isin_check_digit("US037833100") == "5"


@pytest.mark.parametrize("raw", [None, "", " ", "N/A", "nan", "None", "<NA>", "000000000", float("nan")])
def test_clean_identifier_placeholders_are_none(raw):
    assert clean_identifier(raw) is None


def test_clean_identifier_keeps_values():
    assert clean_identifier(" US0378331005 ") == "US0378331005"
