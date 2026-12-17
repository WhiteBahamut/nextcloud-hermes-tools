---
name: nc-desktop-page
description: Step-by-step runbook for changing desktop/plugin.js (Hermes Desktop Plugin SDK / gateway Webapp page) and its mock harness — import allowlist with flat named exports, jsx()-only UI, ctx.rest wire contract, --ui-* tokens, active-profile rule, verification commands
---

# Working on `desktop/plugin.js` (Desktop Plugin SDK / Webapp page)

Source of truth for the invariants: `AGENTS.md` → "Desktop / Webapp UI work" plus the
header docstring of `desktop/plugin.js` itself. This runbook is the step-by-step
procedure. The legacy dashboard tab (`dashboard/`) is a DIFFERENT surface — its rules live
in the `nc-dashboard-foundations` skill; do not mix the two.

## 1. Keep the file shape
- `desktop/plugin.js` MUST stay a single ESM file with default export
  `{ id: 'nextcloud-tools', register(ctx) }`; no build step — the Electron shell copies
  it to `desktop-plugins/nextcloud-tools/` and hot-reloads it uncompiled.

## 2. Imports MUST stay in the allowlist
- The only importable specifiers are `@hermes/plugin-sdk`, `react`, `react/jsx-runtime`.
- MUST import the SDK ui kit as FLAT named exports (`Badge as UiBadge`, `Button as
  UiButton`, …) — NEVER a `ui` namespace (`import * as ui` / `ui.Button`); that broke the
  page once (fix commit `f00ed48`).
- MUST run `python3 .omp/skills/nc-desktop-page/scripts/check_desktop_imports.py` after
  any import change — it fails on any non-allowlisted specifier, any namespace import of
  the SDK, and a missing `export default` with `id` + `register`.

## 3. UI MUST be jsx()-only
- MUST build UI with `jsx()` / `jsxs()` imported from `react/jsx-runtime` — no JSX
  syntax anywhere in the file.
- MUST use the SDK components (Button, Badge, Input, SearchField, Switch, Checkbox,
  Skeleton, …) and areas (`ROUTES_AREA`, `SIDEBAR_NAV_AREA`); contributions go through
  `register` / `registerMany`.

## 4. Data MUST go through `ctx.rest` against the unchanged backend
- MUST use `useQuery` / `useMutation` + `ctx.rest` against the
  `/api/plugins/nextcloud-tools/` namespace of `dashboard/plugin_api.py`. Wire contract
  (never rename one side): `GET /tools`, `PUT /tools/{name}` body `{"enabled": bool}`,
  `PUT /tools/{name}/guardrails` body `{"enabled": bool}`.
- The page MUST act on the ACTIVE profile: read it from `host.state.profile` (display it
  on every screen; a profile switch changes the query key and refetches) — NEVER pass
  `?profile=` explicitly.

## 5. Feedback + styling
- Toasts MUST go through `host.notify`; shared UI state via `host.state` + `useValue`.
- Styling MUST use `var(--ui-*)` tokens only — no color literals — and the font floor is
  0.75rem, so the page renders in both desktop shells and the browser webapp, light AND
  dark host themes.

## 6. Verify before finishing
- MUST run from the repo root, in this order:
  1. `python3 .omp/skills/nc-desktop-page/scripts/check_desktop_imports.py`
  2. `python3 mock/smoke_desktop.py` — the mock harness smoke test opens a real socket on
     127.0.0.1 by design; it MUST NOT be moved under `tests/`.
- For a manual browser pass: `python3 mock/mock_server.py`, then open
  `http://127.0.0.1:8787/desktop` — it serves the REAL `desktop/plugin.js` uncompiled
  through the mock SDK import map.

Supporting file: `scripts/check_desktop_imports.py` (import allowlist + export-shape
guard).
