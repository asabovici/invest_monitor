# Demo reset in the Rayfin app — design

Status: approved 2026-12-29. Plan 2 item (spec `2026-12-27-rayfin-frontend-design.md`, item 6: seed and reset act only
on `data_demo/` and refuse the live one).

## Why

Parity with Streamlit's "Reset demo data", so the demo can be rebuilt without Streamlit. The user's requirement:
**every screen works right after a reset.** Today `src/demo.py`'s `seed()` builds portfolios, synthetic prices and two
fund profiles but no daily metrics, so Performance and Attribution are empty after a Streamlit or CLI reset until a
separate `metrics refresh`.

## Approaches

- **A. Seed calculates metrics (chosen).** `seed()` runs `AttributionEngine.refresh_all()` after creating the
  portfolios, so Streamlit's toggle/reset, `invest-monitor demo seed --reset` and the new endpoint all end with a
  working demo. Same code size as B; fixes the other two clients for free.
- B. Only the new endpoint refreshes metrics. Streamlit and the CLI keep producing a demo with empty metrics screens.

## Design

- `src/demo.py`
  - `seed()`: after portfolios and prices, run `AttributionEngine(db).refresh_all()` when `with_prices` is true.
    Still idempotent (returns early when already seeded). Measured: seed + metrics under 1 s.
  - `reset()`: remove everything in the demo folder **except `sector_betas.parquet`** (20 years of sector ETF data
    from Yahoo Finance, read only by Streamlit's Stress tab; it can't be rebuilt offline).
- `src/services/demo.py`: `reset_demo(data_dir: str = DEMO_DATA_DIR) -> DemoResetResult`. Refuses any folder whose
  name is not `data_demo` (message phrased for a 400). Resets, seeds, and clears the cached `Database` for that folder
  (`_get_db`) so later requests see the new data. Result: portfolios created, metric days calculated, files kept.
- `POST /demo/reset` (new router, prefix `/demo`, added to `web/vite.config.ts`). Always acts on `data_demo/`; it does
  not read `X-Data-Dir`, so it cannot be pointed at the live folder.
- Rail, under Demo: "Reset demo data", confirmation listing what is deleted (portfolios you added, trades, groups,
  production run history; sector betas kept). When the demo has no portfolios the button reads "Set up demo data" and
  skips the confirmation. Afterwards: scope to All, rail refetched, every screen remounted.
- Switching to Demo does not write (Streamlit seeds on switch; here only the button writes).

## Tests

- A reset into a temporary `data_demo` gives data on Dashboard, Performance, Attribution, Risk and Income.
- Any folder not named `data_demo` is refused; the endpoint ignores `X-Data-Dir`.
- `sector_betas.parquet` survives a reset; anything else added (a trade, a group) does not.

## Verification of the existing suite

After building: reset a **copy** of the demo, run the full suite against it, report what breaks. Not fixed here.

## Not included

Moving the tests off the real `data_demo/`; fetching sector betas.

## Left to the builder

Exact copy of the confirmation; result schema field names; where the button sits in the rail's Dataset block.
