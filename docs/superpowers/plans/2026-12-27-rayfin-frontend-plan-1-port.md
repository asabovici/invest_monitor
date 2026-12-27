# Rayfin Front End, Plan 1: Spike, Shell and Port of the Ten Screens

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the ten existing React screens inside a Rayfin-scaffolded app in `web/`, served locally with `rayfin-local`, reading from FastAPI.

**Architecture:** `web/` is a Rayfin project (scaffold + `rayfin/` folder) whose React code is ported from `feature/new-front-end`. The browser reaches FastAPI through the Vite proxy with plain `fetch`. Rayfin's data, functions and connectors are not used.

**Tech Stack:** Rayfin scaffold (`@microsoft/create-rayfin`), `rayfin-local` 0.3.4, React 19, Vite, TypeScript; FastAPI and pytest on the Python side. Node 22 is installed.

**Spec:** `docs/superpowers/specs/2026-12-27-rayfin-frontend-design.md`. This plan covers its phases 0 to 2 only. Later plans: (2) API gap work with its screens, (3) agent chat, production and scheduler, (4) parity check and retiring Streamlit.

## Global Constraints

- FastAPI is the only backend. No financial logic in TypeScript.
- Rayfin's data service, functions and connectors are not used. The app calls FastAPI with plain `fetch`.
- Local only: FastAPI on `127.0.0.1:8000`, no auth, no Fabric deployment.
- Every FastAPI router prefix is listed in the Vite proxy.
- Streamlit is not touched or removed in this plan.
- If `rayfin-local serve` cannot start the scaffold, STOP and report. Do not fall back to plain Vite on your own.
- Commit messages end with the attribution lines in the session's system-reminder.

## Review Focus

There is no JS test runner and none is added (YAGNI). What Python tests can pin is pinned; the rest is a manual step in Task 4.

1. A proxy prefix missing from `web/vite.config.ts` makes a healthy API look down. Pinned by `tests/test_frontend_proxy.py` (Task 2).
2. A path in `web/src/api.ts` with no matching FastAPI route. Pinned by `tests/test_web_api_paths.py` (Task 3).
3. A scope from the live dataset sent to demo (stale portfolio name, 404). Expected: switching dataset resets to "All portfolios". Manual (Task 4).
4. Empty portfolios must stay out of the scope selector. Manual (Task 4).
5. Constant-price holdings (cash, held-to-maturity bonds) show n/a on Correlation, not 0. Manual on SCHAB (Task 4).

---

### Task 1: Branch and Rayfin spike

**Files:**
- Create: `web/` (scaffold output), `web/RAYFIN_NOTES.md`
- Modify: none

**Interfaces:**
- Produces: `web/` containing a runnable Rayfin project, and `web/RAYFIN_NOTES.md` recording: the template id used, which scaffold files are kept, the command that starts it, and the ports in use (who serves :5173, who serves the backend). Later tasks read this file.

- [ ] **Step 1:** Create `feature/rayfin-frontend` from `feature/new-front-end`. Leave the untracked `data/audit_log.jsonl` alone.
- [ ] **Step 2:** List templates with `npx @microsoft/create-rayfin@latest --list-templates`. Scaffold the plainest one into `web/` with `npm create @microsoft/rayfin@latest web -- --template <id>`. Do not install the unscoped `rayfin` npm package; it is a placeholder.
- [ ] **Step 3:** From `web/`, run `npm install` then `rayfin-local serve` with no entities beyond what the template ships. Confirm it starts and the page loads. Expected: backend on :7171 and app on :5173 per the rayfin-local README.
- [ ] **Step 4:** Replace the template's entities and functions with nothing (or the minimum `rayfin.yml` that still starts). Re-run `rayfin-local serve`. Record whether it still starts.
- [ ] **Step 5:** Add a one-line `fetch('/health')` call to the scaffold's page and a Vite proxy entry for `/health` to `http://127.0.0.1:8000`. With `uv run invest-monitor serve` running, confirm the response reaches the page. Record the working proxy setup.
- [ ] **Step 6:** Write `web/RAYFIN_NOTES.md` with the findings above. **Gate:** if Step 3 or 4 fails, stop here, commit the notes, and report to the user.
- [ ] **Step 7:** Commit `web/` (excluding `node_modules`, `.rayfin-local/`; add both to `web/.gitignore`).

### Task 2: Port the shell and screens

**Files:**
- Create: `web/src/` (copied from `frontend/src` on this branch), `web/CLAUDE.md` (moved from `frontend/CLAUDE.md`, paths updated)
- Modify: `web/package.json`, `web/vite.config.ts`, `web/index.html`, `tests/test_frontend_proxy.py`

**Interfaces:**
- Consumes: `web/RAYFIN_NOTES.md` (which scaffold files stay).
- Produces: `web/src/App.tsx` default export rendering the ten views with hash routing, `web/src/api.ts` fetchers unchanged, and the full 17-prefix proxy list in `web/vite.config.ts`.

- [ ] **Step 1: Update the failing test first.** Change `VITE_CONFIG` in `tests/test_frontend_proxy.py` to `ROOT / "web" / "vite.config.ts"` and its skip message. Run `uv run --extra dev python -m pytest tests/test_frontend_proxy.py -q`. Expected: FAIL, the prefixes are missing from `web/vite.config.ts`.
- [ ] **Step 2:** Copy `frontend/src/**` to `web/src/**`, replacing the scaffold's `src`. Keep the scaffold's `main.tsx` mount only if `RAYFIN_NOTES.md` says Rayfin needs it; otherwise use ours.
- [ ] **Step 3:** Merge `web/package.json` with `frontend/package.json`: keep our scripts (`dev`, `build`, `lint`), keep the scaffold's Rayfin dev dependencies, drop Tailwind and `react-router-dom` unless a kept scaffold file imports them. Our hash router stays.
- [ ] **Step 4:** In `web/vite.config.ts` keep the Rayfin dev plugin the scaffold needs and add our proxy block verbatim from `frontend/vite.config.ts`. Keep the "every router prefix must be listed" comment.
- [ ] **Step 5:** Run `cd web && npm install && npm run build && npm run lint`. Expected: both clean.
- [ ] **Step 6:** Run the proxy test again. Expected: PASS.
- [ ] **Step 7:** Move `frontend/CLAUDE.md` to `web/CLAUDE.md`; replace `npm run dev` instructions with the command from `RAYFIN_NOTES.md`. Commit.

### Task 3: API contract test

**Files:**
- Create: `tests/test_web_api_paths.py`
- Test: same file

**Interfaces:**
- Consumes: `web/src/api.ts`; the FastAPI app object imported the way `tests/api/` does.
- Produces: `test_every_api_ts_path_is_a_mounted_route`.

- [ ] **Step 1: Write the test.** Extract every path literal passed to `get`/`post`/`put`/`del` in `web/src/api.ts` (string or template literal, starting `/`). Cut at the first `?` or `${qs`; replace each `${...}` with `{}`. Build the set of FastAPI paths from `app.openapi()["paths"]` with each `{name}` replaced by `{}`. Assert that each extracted path with its HTTP verb appears in that set. Skip with a reason if `web/` is absent.
- [ ] **Step 2:** Run `uv run --extra dev python -m pytest tests/test_web_api_paths.py -q`. If any path is reported missing, decide whether it is a test parsing bug or a real mismatch; fix the parser or `api.ts` accordingly. Expected end state: PASS.
- [ ] **Step 3:** Commit.

### Task 4: Run and verify against live data

**Files:**
- Create: `docs/superpowers/parity/checklist.md`

**Interfaces:**
- Produces: the parity checklist, one row per Streamlit feature in the spec's "Screen inventory to deliver", with columns `Feature | Streamlit location | New app | Status`. The ten ported screens are marked `ported, verified` or `ported, issue: ...` after this task; everything else is `todo (plan N)`.

- [ ] **Step 1:** Start `uv run invest-monitor serve` and the Rayfin app. Open each of the ten views, unscoped and scoped to SCHAB. Expected: no "API isn't responding" card.
- [ ] **Step 2: Manual checks.** (a) Switch Live to Demo while scoped to SCHAB; expected: scope resets to All and no 404. (b) The scope list has no empty portfolios. (c) Correlation on SCHAB shows `CASH_SCHWAB` and `TSY_475_20431115` as n/a and lists them in the note. (d) At 400px width no screen scrolls the page sideways. (e) Performance "Return by holding" Top 10 / Bottom 10 / All switch and the heading changes.
- [ ] **Step 3:** Compare headline numbers with Streamlit on the live dataset: total value, total return, and VaR for SCHAB. Record both in the checklist. Expected: they agree; if not, record the difference and stop for the user.
- [ ] **Step 4:** Write `docs/superpowers/parity/checklist.md` and commit.

### Task 5: Retire the superseded `frontend/`

**Files:**
- Delete: tracked files under `frontend/`
- Modify: `README.md` (front-end section), `AGENTS.md` only if it names `frontend/`

**Interfaces:** none.

- [ ] **Step 1:** `grep -rn "frontend/" --include=*.py --include=*.md --include=*.toml .` outside `node_modules`; update every live reference to `web/`.
- [ ] **Step 2:** `git rm -r frontend` (the untracked `node_modules`/`dist` there are not tracked and can be removed by the user).
- [ ] **Step 3:** Re-run `uv run --extra dev python -m pytest tests/test_frontend_proxy.py tests/test_web_api_paths.py -q` and `cd web && npm run build && npm run lint`. Expected: all pass.
- [ ] **Step 4:** Commit.

---

**Done when:** `rayfin-local serve` shows all ten screens against the live API, the two tests pass, and the checklist exists. Streamlit still works unchanged.
