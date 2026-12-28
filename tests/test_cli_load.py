"""`invest-monitor load` reports a refused name or ticker as a message, not a traceback."""

from click.testing import CliRunner

from src.cli import cli


def _csv(tmp_path, ticker="AAPL"):
    f = tmp_path / "p.csv"
    f.write_text(f"Ticker,Name,Type,Quantity,CostBasis,Currency,Sector\n{ticker},Apple,Stock,1,10,USD,Tech\n")
    return str(f)


def test_load_reports_an_invalid_ticker_cleanly(tmp_path):
    result = CliRunner().invoke(cli, ["load", _csv(tmp_path, ".."), "--data-dir", str(tmp_path / "d")])
    assert result.exit_code != 0
    assert "Invalid ticker" in result.output
    assert "Traceback" not in result.output and not isinstance(result.exception, ValueError)


def test_load_reports_an_invalid_name_cleanly(tmp_path):
    result = CliRunner().invoke(cli, ["load", _csv(tmp_path), "--name", "a/b", "--data-dir", str(tmp_path / "d")])
    assert result.exit_code != 0
    assert "cannot contain" in result.output
    assert not isinstance(result.exception, ValueError)


def test_load_still_works(tmp_path):
    result = CliRunner().invoke(cli, ["load", _csv(tmp_path), "--name", "Ok", "--data-dir", str(tmp_path / "d")])
    assert result.exit_code == 0, result.output
    assert "Saved portfolio 'Ok'" in result.output
