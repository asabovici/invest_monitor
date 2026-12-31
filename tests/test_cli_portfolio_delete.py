"""`invest-monitor portfolio delete` removes a portfolio's trades too, so it asks first."""

from click.testing import CliRunner

from src.cli import cli
from src.services.portfolios import create_portfolio, list_portfolio_names


def _run(tmp_path, *args, **kw):
    return CliRunner().invoke(cli, ["portfolio", "delete", "P", "--data-dir", str(tmp_path), *args], **kw)


def test_delete_asks_first_and_declining_keeps_the_portfolio(tmp_path):
    create_portfolio(str(tmp_path), "P")
    result = _run(tmp_path, input="n\n")
    assert result.exit_code != 0
    assert "P" in list_portfolio_names(str(tmp_path))
    assert "trade history" in result.output and "cannot be undone" in result.output


def test_delete_with_yes_skips_the_question(tmp_path):
    create_portfolio(str(tmp_path), "P")
    result = _run(tmp_path, "--yes")
    assert result.exit_code == 0, result.output
    assert list_portfolio_names(str(tmp_path)) == []


def test_delete_confirmed_at_the_prompt_deletes(tmp_path):
    create_portfolio(str(tmp_path), "P")
    assert _run(tmp_path, input="y\n").exit_code == 0
    assert list_portfolio_names(str(tmp_path)) == []
