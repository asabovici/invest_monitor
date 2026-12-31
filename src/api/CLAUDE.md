# FastAPI HTTP layer

This is the only place in the codebase that knows about HTTP. Routers are
thin: parse the request, call a service function, return the result.
Business logic lives in `src/services/`.

## Layout

```
src/api/
├── main.py              # `app = FastAPI(...)`, mounts middleware/routers/handlers
├── deps.py              # Shared FastAPI dependencies (data_dir_dep + allowlist)
├── errors.py            # Global ValueError → HTTP exception handler
├── middleware.py        # Body-size-limit ASGI middleware
├── auth.py              # Opt-in API-key auth (env-var-gated)
├── rate_limit.py        # Opt-in token-bucket rate limit (env-var-gated)
├── routers/             # One file per resource
│   ├── agents.py
│   ├── assets.py
│   ├── dashboard.py
│   ├── demo.py
│   ├── exposure.py
│   ├── fund_holdings.py
│   ├── income.py
│   ├── risk.py
│   ├── benchmarks.py
│   ├── groups.py
│   ├── portfolios.py
│   ├── prices.py
│   ├── production.py
│   ├── reports.py
│   ├── scenarios.py
│   ├── summaries.py
│   ├── trades.py
│   ├── trading_graph.py
│   └── wealth.py
└── schemas/             # Back-compat re-export shim → src/services/schemas/
```

Boot with `uvicorn src.api.main:app` or `invest-monitor serve`.

## Endpoint surface

Hit `GET /openapi.json` (or `/docs` for Swagger) on a running server for
the authoritative list. High-level groupings:

| Prefix | What it covers |
|---|---|
| `/portfolios` | List / detail, create / delete (delete also removes the portfolio's trades, group memberships and daily metrics; irreversible) / load-csv / update-positions, per-position `POST {name}/positions` (add, blends cost), `PATCH` and `DELETE {name}/positions/{ticker}`, plus convenience `{name}/groups` and `{name}/trades` reads |
| `/assets` | Security master: list, add (`POST`), edit one asset (`PATCH {ticker}`); no delete. Assets carry `cusip`, `isin` (check digit validated) and `edgar_id` (ETF/Fund only) |
| `/fund-holdings` | ETF/fund holdings: list funds with the snapshot in use; `POST /refresh` (JSON body `{tickers?}`, at most 100, rate-limited, 400 without `EDGAR_IDENTITY`) pulls the latest SEC N-PORT; CSV upload of a vendor snapshot; paged holdings of a snapshot (rows carry `underlying_key`, `symbol`, `symbol_source`, `priced`); delete a snapshot; `GET` also returns `underlyings` coverage (`total`, `mapped`, `priced`, `last_priced_at`) and per-fund `priced_pct`; `PUT /underlyings/{key}/symbol` (body `{symbol}`, blank clears; 404 unknown key, 400 bad symbol or update in progress) sets a manual symbol |
| `/prices` | `/latest`, `/history`, `/returns` (prices plus daily and cumulative returns, at most 20 tickers; tickers with no stored price in the window are listed in `missing`), `/collect` (long-running) |
| `/reports/{kind}/{portfolio}` | `risk`, `exposure`, `income`, `correlation`, `attribution` |
| `/scenarios` | `/stress`, `/mc`, `/regimes` listings; `POST /stress/{portfolio}` runs |
| `/benchmarks` | List + `/{name:path}/{returns,stats}` + `/compare/{portfolio}`. Returns and stats take optional `start` / `end` (inclusive) and carry `proxies_used`, `proxies_missing` (no price file: counts as a 0% return at full weight) and `proxies_left_out` (a file but no price in the window: dropped, the others scaled up); either of the last two non-empty means the numbers are not the recipe's |
| `/demo` | `POST /reset`: empty `data_demo/` (sector betas kept; everything else goes, agent reports and summaries and job settings included) and seed it again, metrics included. A symlinked `data_demo` is refused (400). Takes no data-dir dependency, so `X-Data-Dir` is ignored and the live dataset can't be reached; the data-dir allowlist still applies to `data_demo`. Body must be JSON `{"confirm": true}` (blocks cross-site triggering). Rate-limited; one reset at a time. Synchronous, under a second |
| `/wealth` | `GET /presets` (forward-looking default, then historical regimes, each with returns, vols and correlations); `POST /projection?portfolio=&group=` (retirement projection: contributions until retirement, then fixed spending in today's dollars; Monte Carlo or deterministic periods; flat tax) |
| `/groups` | CRUD + atomic `/members` replace; per-member add/remove |
| `/trades` | List (with `?portfolio_name=` filter), record |
| `/agents` | `/kinds`, `/{kind}/sessions`, message / prime / history / end |
| `/summaries` | List, get, delete, `POST /from-session` |
| `/trading-graph/runs` | Start / get / resume / end (HITL pause is a real REST step) |
| `/production` | `/jobs`, `/jobs/{name}/run`, `/run-due`, `/runs`, `/metrics-refresh` |
| `/dashboard` | Aggregate snapshot for the Dashboard + Holdings screens |
| `/exposure` | Look-through by asset class and equity sector |
| `/risk` | Trailing risk metrics + Monte Carlo projection (`?years=&goal_amount=&monthly_contribution=`) |
| `/income` | Portfolio-wide income projection |
| `/health` | Liveness probe |

The screen endpoints (`/dashboard`, `/exposure`, `/risk`, `/income`,
`/performance`) take an optional `?portfolio=` to scope the payload to one
account, **or** `?group=` to scope it to a portfolio group's members;
omitting both spans every account, and sending both is a 400. An unknown
portfolio or group is a 404; a real-but-empty portfolio, or a group with no
non-empty member, is a 200 with zeroes on `/dashboard` and a 400 on the
others, which have nothing to compute.

### Screen endpoints vs resource endpoints

`/dashboard`, `/exposure`, `/risk` and `/income` are **screen-shaped**, not
resource-shaped: each returns everything one front-end view renders, in one
call. The alternative — composing from `/portfolios` + `/prices/history` —
costs a request per holding, which is dozens per page load.

They are additive. Nothing else was changed to accommodate them, and the
resource endpoints remain the general-purpose surface.

**Adding a screen endpoint means touching the frontend too:**
`web/packages/frontend/vite.config.ts` proxies an explicit list of router prefixes, and a
prefix missing from that list falls through to Vite, so the view reports
"the API isn't responding" with the server running fine. Keep the list in
step with `app.include_router(...)` in `main.py`.

## Conventions

### Routers do not catch ValueError

`src/api/errors.py:register_error_handlers` installs a global handler that
translates service-layer `ValueError`s based on the message phrasing:

| Phrase in message | HTTP status |
|---|---|
| `"not found"` or `"does not exist"` | 404 |
| `"already exists"` | 409 |
| anything else | 400 |

Routers stay clean — just call the service and return. If you need a new
status code, **change the service message** rather than reintroducing
`try/except` in the router. Phrasing is also documented in
`src/services/__init__.py`.

### `X-Data-Dir` header

Every endpoint that touches storage takes `data_dir: Annotated[str,
Depends(data_dir_dep)]`. The dependency resolves the data dir from:

1. `X-Data-Dir` request header, if present.
2. `INVEST_MONITOR_DATA_DIR` env var.
3. `"data"` fallback.

Mirrors the Streamlit sidebar's live/demo toggle. No URL changes needed
to switch datasets. Routes that don't touch storage (e.g. `/health`,
`/agents/kinds`) omit the dep.

**Path-traversal guard.** Setting `INVEST_MONITOR_ALLOWED_DATA_DIRS`
(comma-separated) enforces an allowlist — the resolved value must match
one of the entries or the dep raises 400. When the env var is unset (the
default) the legacy permissive behaviour is preserved so tests using
`tmp_path` keep working. The allowlist also validates the env-var
default, so a misconfigured `INVEST_MONITOR_DATA_DIR` can't slip
through.

### Auth (opt-in)

`APIKeyAuthMiddleware` is mounted by default but only activates when
`INVEST_MONITOR_API_KEY` is set. With auth enabled:

- Every endpoint except `/health`, `/docs`, `/redoc`, `/openapi.json`
  requires `Authorization: Bearer <key>` or `X-API-Key: <key>`.
- 401 with `WWW-Authenticate: Bearer realm="invest-monitor"` on missing
  or wrong credential.
- The middleware sits **outside** `BodySizeLimitMiddleware` so an
  unauthenticated caller can't even submit a body.

For network deployment combine three: `INVEST_MONITOR_API_KEY=<secret>`,
`INVEST_MONITOR_ALLOWED_DATA_DIRS=data`, and
`INVEST_MONITOR_RATE_LIMIT=10/60` (see below).

### Rate limit (opt-in)

`RateLimitMiddleware` token-buckets the long-running endpoints so a
single authenticated client can't exhaust the worker pool by hammering
`/prices/collect`, `/production/jobs/<name>/run`, `/production/run-due`,
`/production/metrics-refresh`, `/risk`, `/demo/reset` or `/wealth/projection`. Anything else (reads, CRUD, exempt
paths) is unlimited.

- **Config:** `INVEST_MONITOR_RATE_LIMIT="N/seconds"` (e.g. `10/60`) or
  just `"N"` (default window = 60 s). Unset → no-op.
- **Client id:** `sha256(api_key)[:16]` when an `Authorization: Bearer`
  or `X-API-Key` is present (so different authenticated clients each
  get their own budget); falls back to client IP, then `"anonymous"`.
- **Ordering:** mounted between auth and body-size so the execution
  order is **auth → rate-limit → body-size → app**. Anonymous traffic
  sees 401 (not 429), and the heavy-endpoint budget isn't spent parsing
  oversized bodies.
- **Response:** 429 with `Retry-After` seconds set to the time until
  the bucket regenerates one token.
- **State:** process-local dict. Behind a load balancer each instance
  has its own buckets — divide the limit by N instances or move to a
  shared backend later.
- **Test hook:** `src.api.rate_limit.reset_buckets()` clears the store
  for hermetic tests; see `tests/api/test_rate_limit.py`.

### `PUT /portfolios/{name}/positions` writes positions only

It replaces the portfolio's positions and nothing else: the assets table is
never written, so an asset's income rate, payment frequency, sector and
constituents survive. Tickers are matched case-insensitively, and a ticker
that is not in the security master is a 400 ("Unknown ticker(s): ..."), with
nothing written. Add the asset first. (It used to upsert an asset per
position, which reset `income_rate` to 0 and dropped fund constituents.)

The per-position routes (`POST`, `PATCH`, `DELETE`) change that one position
row and nothing else: no trade is recorded and no existing asset is touched.
That means a position edited here has no ledger behind it, so a later
back-dated trade in that ticker is refused ("outside the ledger"). `PATCH`
takes only the fields that change and refuses a quantity of zero (delete the
position instead). They return the updated `PortfolioDetail`.

### `POST /portfolios/load-csv` checks the whole file first

The CSV is parsed and validated before anything is written (`_parse_csv` in
`src/services/portfolios.py`), and the ingester builds every asset and position
before it saves any. A problem is a 400 that names file rows (header = row 1) and
lists the first five, so a bad `Type` on row 5 no longer leaves rows 1-4 in the
security master. Refused: a missing required column (`Ticker, Name, Type,
Quantity, CostBasis`), no data rows, an empty ticker or name, a bad ticker or
`Type`, a quantity that is not a number above 0 or a cost below 0 (so no short
positions), a ticker listed twice, and constituent lists of different length or
with non-numeric weights. `1,000` is not a number. Tickers are read as text, so
`0700` stays `0700`. A blank or absent `Sector` or `Currency` keeps the stored
value (`USD` and an empty sector for a new asset). `replace_existing` (default
`true`) set to `false` answers 409 for an exact existing name and writes nothing;
the Rayfin app uses it to ask before replacing. A replace never touches the
trade history or group memberships.

### Names and tickers are path segments

A portfolio name and a ticker both appear in URL paths (`/portfolios/{name}`,
`/portfolios/{name}/positions/{ticker}`, `/assets/{ticker}`) and a ticker is
also a file name under `prices/`. So both are validated where they enter:

- A ticker matches `[A-Za-z0-9^=._-]{1,32}` and is not made only of dots
  (`src/services/tickers.py`, the `Ticker` type and `is_valid_ticker`). This
  covers trades, add-position, assets and CSV import (checked before anything
  is written).
- A portfolio name is stripped, NFC-normalised, non-empty, at most 64
  characters, without `/`, `\`, control, invisible or text-direction
  characters, and not `.` or `..` (`clean_name` in
  `src/services/names.py`). It is also unique ignoring case
  (`_refuse_lookalike`): `tech` clashes with `Tech` on create and on CSV import
  (409), while the exact stored spelling still replaces. Reads and deletes stay
  exact-match.
- A group name follows the same rules and the same case look-alike 409
  (`src/services/names.py`, shared with portfolios); re-creating the exact name
  still just updates the description. Repeated members in a membership list are
  stored once.

The dots rule matters because a browser resolves `.` and `..` in a URL before
sending it: `DELETE /portfolios/P/positions/..` reaches the server as
`DELETE /portfolios/P`, which deletes the whole portfolio. The front end also
refuses them (`seg()` in `api.ts`).

### Schemas

The pydantic models live at `src/services/schemas/` — that's the canonical
home. `src/api/schemas/__init__.py` re-binds those submodules into
`sys.modules` so both import paths resolve to the same class (back-compat
with anything that already imports `from src.api.schemas.X`). New code
should prefer the `src.services.schemas` path.

### `{name:path}` for slashes

The benchmark catalogue has names like `60/40 Classic`. Routers use the
Starlette `:path` converter (`/{name:path}/...`) so URL-encoded slashes
survive routing. Every such route has a fixed suffix (`/returns`,
`/stats`, `/compare/{portfolio_name}`) so there's no parsing ambiguity.

### Body-size cap

`BodySizeLimitMiddleware` (10 MB default) sits in front of every route.
Two layers — `Content-Length` short-circuit + streamed-receive wrapper —
both return `413` with a JSON `detail`. The cap protects
`POST /portfolios/load-csv` mainly; non-CSV endpoints all fit in well
under a megabyte. Bump the cap by passing `max_bytes=...` when mounting.

### Long-running endpoints

Several endpoints are **synchronous** and can hold a worker for minutes:

- `POST /prices/collect` (yfinance per ticker)
- `POST /production/jobs/{name}/run` (especially `collect_prices` /
  `refresh_attribution`)
- `POST /production/run-due`
- `POST /production/metrics-refresh`

The top-level app description and the route docstrings both flag this.
For production workloads use `invest-monitor production run` from cron /
systemd rather than the HTTP endpoint. A streaming / background-job
version is planned in a later slice.

### Process-local sessions

`/agents/sessions/{id}` and `/trading-graph/runs/{id}` are keyed on
UUIDs held in process-local dicts in the service layer. Sessions / runs
do **not** survive a uvicorn restart. Clients should treat the ids as
short-lived; persistent context belongs in `/summaries`.

## Adding a new resource

1. Create or extend `src/services/<resource>.py` with the typed functions.
2. Add a pydantic schema at `src/services/schemas/<resource>.py`.
3. Add `src/api/routers/<resource>.py`:
   - `router = APIRouter(prefix="/<resource>", tags=["<resource>"])`
   - Thin functions: no try/except, just call the service.
   - Take `data_dir: Annotated[str, Depends(data_dir_dep)]` when storage is involved.
4. Mount in `src/api/main.py`: `app.include_router(<resource>.router)`.
5. Tests at `tests/api/test_<resource>.py` using `fastapi.testclient.TestClient`.
   See `tests/api/test_portfolios.py` for the shape.

## Layering invariant

**The API layer never imports `src.database`, `src.reporting`,
`src.attribution`, etc. directly.** Always go through `src/services/`.
If you find yourself reaching past the service layer from a router,
that's a missing service function.

The same rule applies to `src/app.py` and `src/cli.py`, enforced by
`tests/test_lint_domain_layering.py` — a ratchet that fails on any new
direct domain-class reference in those files.
