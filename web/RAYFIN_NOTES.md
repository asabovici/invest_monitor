# Rayfin spike notes (2026-12-27)

Result: **passes the gate.** `rayfin-local serve` (0.3.4) starts the scaffold with no entities, and a Vite proxy to FastAPI works under it.

- **Template:** `blankapp` (`npm create @microsoft/rayfin@latest web -- --template blankapp`). Other ids: `dataapp`, `gettingstartedauth`, `todoapp`.
- **Layout is an npm workspace**, not a single package. The React app is `web/packages/frontend/` (its `src/`, `vite.config.ts`, `index.html`). `packages/data` and `packages/shared` are Rayfin entity/shared code we do not use. Rayfin config is `web/rayfin/rayfin.yml` (data, functions, storage all disabled).
- **Install:** the scaffold's own `npm install` crashes in npm 10.9.9's resolver (`Cannot read properties of null (reading 'edgesOut')`, `#loadPeerSet`). `npm install --legacy-peer-deps` works. Run it from `web/`.
- **Install rayfin-local** (not on npm): `curl -fsSL https://raw.githubusercontent.com/microsoft/rayfin-local/main/install.sh | sh` (Linux x64, macOS Apple Silicon), or `cargo install --locked --git https://github.com/microsoft/rayfin-local rayfin-local`. Check with `rayfin-local --version` (0.3.4 was used). Needs Node 20 or later.
- **Start:** from `web/`, `npm run dev` (which runs `RAYFIN_TELEMETRY_OPTOUT=1 rayfin-local serve`). It starts Vite itself on :5173 and its backend on :7171. FastAPI stays on :8000 (`uv run invest-monitor serve`).
- **Proxy:** `server.proxy` in `packages/frontend/vite.config.ts` works. `/health` through :5173 returned FastAPI's JSON.
- **Warning to expect:** rayfin-local supports SDK 1.36 or 2.0 and warns that `@microsoft/rayfin-client` 2.1.0 is unsupported. We don't use the client.
- **Auth bootstrap:** the scaffold's `main.tsx` awaits `bootstrapAuth()` (Fabric sign-in). Our app does not use Rayfin auth, so we replace `main.tsx` and do not call it.
- **Scaffold tooling:** it ships Tailwind, ESLint and vitest. We keep our own CSS and oxlint; see Task 2 for what is dropped.
- **Telemetry:** Rayfin tools collect anonymous usage data. Set `RAYFIN_TELEMETRY_OPTOUT=1` to opt out; it was set for every command in this spike.
