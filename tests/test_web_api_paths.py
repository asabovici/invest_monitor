"""Every request path in the web app's `api.ts` must be a real FastAPI route.

A typo or a renamed route in `api.ts` only shows up at runtime as a 404 on one
screen. This test reads the fetchers' path literals and checks each, with its
HTTP verb, against the app's OpenAPI paths.
"""

import re
from pathlib import Path

import pytest

from src.api.main import app

API_TS = Path(__file__).resolve().parents[1] / "web" / "packages" / "frontend" / "src" / "api.ts"

pytestmark = pytest.mark.skipif(not API_TS.exists(), reason="web/ is not present in this checkout")

SRC = API_TS.parent
_VERBS = {"get": "get", "post": "post", "put": "put", "patch": "patch", "del": "delete"}

# get<T>('/x') / post<T>(`/x/${id}`, ...): the first argument of a request helper.
_CALL = re.compile(r"\b(get|post|put|patch|del)<[^(]*>\(\s*([`'])(/.*?)\2", re.S)
# Any call of a helper, parseable or not. `function get<T>` is a definition, not a call.
_ANY_CALL = re.compile(r"(?<!function )\b(?:get|post|put|patch|del)<")


def _normalise(path: str) -> str:
    """Drop the query string and turn every parameter into `{}`."""
    path = path.split("${qs", 1)[0].split("?", 1)[0]
    path = re.sub(r"\$\{[^}]*\}", "{}", path)
    return re.sub(r"\{[^}]*\}", "{}", path)


def _calls() -> set[tuple[str, str]]:
    return {(_VERBS[verb], _normalise(path)) for verb, _, path in _CALL.findall(API_TS.read_text())}


def _routes() -> set[tuple[str, str]]:
    found = set()
    for path, methods in app.openapi()["paths"].items():
        for verb in methods:
            found.add((verb, _normalise(path)))
    return found


def test_every_api_ts_path_is_a_mounted_route():
    missing = _calls() - _routes()
    assert not missing, f"api.ts calls {sorted(missing)}, which no FastAPI route serves"


def test_calls_were_actually_found():
    """Guard the guard: a parsing change must not turn this into a no-op."""
    calls = _calls()
    assert len(calls) >= 8, f"only parsed {sorted(calls)} - the regex likely broke"
    assert ("get", "/dashboard") in calls
    assert ("post", "/scenarios/stress/{}") in calls


def test_every_helper_call_was_parsed():
    """A call with a non-literal path, or a new helper verb, would otherwise be skipped silently."""
    text = API_TS.read_text()
    assert len(_ANY_CALL.findall(text)) == len(_CALL.findall(text)), (
        "api.ts has a request-helper call whose path this test cannot read; "
        "use a string or template literal starting with '/', or extend _CALL"
    )


def test_only_api_ts_calls_fetch():
    """A view that calls fetch() itself bypasses both the helpers and this contract test."""
    offenders = [
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.ts*")
        if path != API_TS and re.search(r"\bfetch\(", path.read_text())
    ]
    assert not offenders, f"{offenders} call fetch() directly; route them through api.ts"


def test_path_segments_go_through_seg_not_raw_encodeURIComponent():
    """`encodeURIComponent('..')` is `..`, which a browser resolves as a path step, so
    `DELETE /portfolios/P/positions/..` would reach the server as `DELETE /portfolios/P`.
    Every path segment must go through `seg()`, which refuses `.` and `..`."""
    source = API_TS.read_text()
    helper = source.index("const seg = ")
    body_end = source.index("\n}\n", helper)
    elsewhere = source[:helper] + source[body_end:]
    assert "encodeURIComponent(" not in elsewhere, (
        "api.ts calls encodeURIComponent outside seg(); use seg(value) for path segments"
    )
