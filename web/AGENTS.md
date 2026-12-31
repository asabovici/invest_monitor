# Agent notes for `web/`

This is a Rayfin-scaffolded project, but **only the scaffold and `rayfin-local` are used**. The app is the
React code in `packages/frontend/`, reading from FastAPI at `src/api/` over a Vite proxy.

Read `CLAUDE.md` (conventions) and `RAYFIN_NOTES.md` (how it runs) before changing anything.

Do not add Rayfin entities, functions, connectors, the data client or Rayfin auth. The design spec
(`docs/superpowers/specs/2026-12-27-rayfin-frontend-design.md`) rules them out. No financial logic in TypeScript.

Gates: `cd packages/frontend && npm run build && npm run lint`, and from the repo root
`uv run --extra dev python -m pytest tests/test_frontend_proxy.py tests/test_web_api_paths.py`.
