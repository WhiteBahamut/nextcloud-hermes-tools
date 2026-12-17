# Local mock of the Hermes dashboard host (nextcloud-tools tab)

Lets you click through the real UIs in a browser without a Hermes host or a
Nextcloud server:

```
python3 mock/mock_server.py          # http://127.0.0.1:8787/        (legacy dashboard tab)
                                     # http://127.0.0.1:8787/desktop  (Desktop Plugin SDK page)
python3 mock/mock_server.py --port 9000
python3 mock/mock_server.py --base-path /bp   # same, served under /bp/ (host path-prefix parity)
python3 mock/smoke_desktop.py        # CI-safe smoke check, exits 0 on success
```

- `/` — legacy harness: renders the actual `dashboard/dist/` bundle against a
  mock `window.__HERMES_PLUGIN_SDK__`.
- `/desktop` — new harness: loads the REAL `desktop/plugin.js` (served raw at
  `/desktop/plugin.js`) through an import map (`@hermes/plugin-sdk` →
  `./mock/desktop_sdk_flat.js`, `react` → `./mock/react.js`,
  `react/jsx-runtime` → `./mock/jsx-runtime.js` — `./`-prefixed so they parse as
  relative URLs, not bare specifiers), registers it against a mock plugin ctx, and
  renders a desktop-like shell (rail with the `sidebar.nav` entries, main pane with
  the active `routes` contribution, toast area, profile switcher, theme picker).
  The server injects `<base href>` + `window.__MOCK_BASE__`/`__MOCK_PROFILES__` into
  every harness HTML, so the same pages work under `--base-path`.
  Add `?nosocket=1` to make `ctx.socket` a no-op (the stdlib server cannot do
  WebSocket; normally it polls as a fallback).

**No stray listeners:** the server opens a real socket. When you run it
manually, always record the PID (`python3 mock/mock_server.py & echo $!`) and
`kill <pid>` afterwards. `smoke_desktop.py` starts the server in-process on an
ephemeral port and shuts it down in a `finally` — nothing is left listening.

This folder is a manual-testing harness, not part of the plugin runtime and
not part of the test suite — the server opens a real socket, so it must never
live under `tests/` (tests are `httpx.MockTransport`-only, no real sockets).

| File | Role |
|---|---|
| `mock_server.py` | stdlib-only HTTP server: static files + the plugin API below; logs every `/api/` call as `API <METHOD> <path> -> <status>` |
| `index.html` | legacy harness page: theme tokens (`--color-*` / shadcn fallbacks) + mock component chrome |
| `desktop.html` | Desktop-SDK harness page: import map + shell (rail/main/toasts) + `--ui-*` token aliases + mini utility classes |
| `mock_sdk.js` | legacy mock SDK (mini-React + components + `__HERMES_PLUGINS__.register`) — unchanged |
| `desktop_sdk.js` | mock of `@hermes/plugin-sdk`: area constants, `host` (atoms, notify, request stub), `useValue`/`atom`/`computed`, minimal React Query (`useQuery`/`useMutation`/`queryClient`), `ui.*` kit, `makePluginCtx` (`register`/`registerMany`/`rest`/`socket` polling/`storage`/stubs) |
| `react.js` / `jsx-runtime.js` | mini-React ESM core (same renderer approach as `mock_sdk.js`, jsx-runtime element shape) + the `jsx`/`jsxs`/`Fragment` entry |
| `smoke_desktop.py` | stdlib smoke check: ephemeral-port server, asset + API + error-semantics assertions, clean shutdown, restores `state.json` |
| `state.json` | runtime state — git-ignored, delete to reset (atomic writes, `.bak` fallback, flock-guarded) |
| `profiles.json` | optional git-ignored list of profile names for the desktop harness `<select>` (default `["default", "pia-local"]`) |

## Wire contract (same as `dashboard/plugin_api.py` + the host layers above it)

All three routes take an optional `?profile=<name>` (default `default`) that scopes
the request to that profile's settings:

- `GET /api/plugins/nextcloud-tools/tools[?profile=P]` → `{"tools": [{name, description, parameters, endpoint, returns, example, errors, gate, enabled, guarded}]}`
- `PUT /api/plugins/nextcloud-tools/tools/{name}[?profile=P]` body `{"enabled": bool}` → `{"ok": true, "disabled_tools": [...]}`
- `PUT /api/plugins/nextcloud-tools/tools/{name}/guardrails[?profile=P]` body `{"enabled": bool}` → `{"ok": true, "ungated_tools": [...]}`

Error semantics (matched exactly):

- `{name}` is not a known `nc_*` tool → `400 {"detail": "unknown nc_* tool: '<name>'"}` (single-quoted, any name — not only `nc_`-prefixed).
- Malformed JSON / non-object body / missing `enabled` / non-coercible `enabled` → `422 {"detail": [ {"loc": [...], "msg": ..., "type": ..., "input": ...}, ... ]}` (pydantic shape; malformed JSON gets `loc: ["body", <pos>]`).
- Pydantic **lax** bool coercion is accepted: `true/false`, `1/0`, `"true"/"false"`, `"1"/"0"`, `"yes"/"no"`, `"on"/"off"` (case-insensitive).
- Unknown route (anything else, incl. unknown `/api/...` paths) → `404 {"detail": "Not Found"}` (Starlette default).
- Fault injection (mock-only): set `"simulate"` in `state.json` to `"disabled"` → every `/api/plugins/nextcloud-tools/...` request returns `404 {"detail": "Plugin not found"}`; `"managed"` → `403 {"detail": "<message>"}`; `"unauth"` → `401 {"detail": "Not authenticated"}`; `null` (default) = off.

Statics get `ETag` (sha1 of the body) + `Cache-Control`, support `HEAD` and conditional
`GET` (`If-None-Match` → `304`), and the server sends no identifying `Server` header.
With `--base-path /bp` every route (and every URL the harness pages use) is served under
`/bp/...`; the HTML gets `<base href="/bp/">` + `window.__MOCK_BASE__` / `window.__MOCK_PROFILES__`
injected, and the mock SDK shims prepend the base to absolute API paths, so the raw
`dashboard/dist/index.js` works unmodified.

Tool names, descriptions, parameter docs and gate classes are read live from
`src/dashboard_store.py` (same import trick as `plugin_api.py`), so the mock
always matches the plugin. State is persisted only to `state.json` in this format —
the real `~/.hermes/config.yaml` is never touched:

```json
{
  "simulate": null,
  "profiles": {
    "default": { "disabled_tools": [], "ungated_tools": [], "hard_block_destructive": false, "…": "…" }
  }
}
```

Each profile node holds **every `config_schema` key from `plugin.yaml` at its declared
default** (parsed with regex, stdlib only — no yaml import), so the
`hard_block_destructive` / `ungated_tools` / `nc_ocs:<METHOD>` interplay is visible in the
harness state. A legacy flat `{"disabled_tools": …, "ungated_tools": …}` file is read as the
`"default"` profile. Writes validate against `config_schema` (unknown key / wrong type →
`400 {"detail": "<ValueError text>"}`), are atomic (`state.json.tmp` + `os.replace`, previous
kept as `state.json.bak`, corrupt primary falls back to the `.bak`), and are guarded by an
`flock` on `state.json.lock` so two mock processes cannot race.

## Theme picker (preview real dashboard themes)

The banner has a **Theme** select with two kinds of entries:

- `Mock light (zinc) — built-in` — the inline tokens in `index.html` (the original
  mock look); selecting it removes any injected theme overrides.
- every `mock/*.yaml` — a Hermes theme file, compiled by `mock/themes.py` and
  injected exactly like the host does: `--color-*` tokens from
  `palette`/`colorOverrides`, `--component-*` from `componentStyles`,
  typography/layout rules, the raw `customCSS` block, and the `fontUrl` `<link>`.
  (`nord.yaml` in this repo is kept as a reference CLI skin: a `colors:` skin has
  no `palette`, so it compiles to the layer defaults — black background, white
  midground, alpha-0 foreground. Pick it to preview that raw host gap, which the
  tab's `var(--midground, …)` text chains now defend against.)

The choice persists in `localStorage` (`nc-mock-theme`), and `?theme=nord` in the
URL deep-links a theme (it wins over the saved one), so headless screenshots work:

```
CHROME=.omp/puppeteer/chrome/linux-150.0.7871.24/chrome-linux64/chrome
$CHROME --headless=new --no-sandbox --disable-gpu --window-size=1440,2400 \
  --screenshot=/tmp/nord.png --virtual-time-budget=6000 "http://127.0.0.1:8787/?theme=nord"
```

New routes (mock-only, not part of the plugin wire contract):

- `GET /themes` → `{"themes": [{name, label, description, fontUrl, builtin}]}`
- `GET /themes/<name>.css` → compiled theme stylesheet (`__default__` → empty sheet)

Drop any `~/.hermes/dashboard-themes/*.yaml` into `mock/` to preview it. The mock
also models the host DS `@layer base` code-chip rule and the `<Backdrop/>`
vignette/grain (driven by `palette.warmGlow` / `palette.noiseOpacity`), so a
theme's `customCSS` interacts with them the same way as in the real host.

Gotcha the mock reproduces faithfully: for **user** themes the host derives the
shadcn base tokens from the palette *layers* (`--background` / `--midground` /
`--foreground`, alpha applied; bootstrap also sets `--background-base` /
`--midground-base` with alpha dropped), and `--color-foreground` resolves
through the **foreground** layer. A theme with `foreground` at alpha 0 (the
default "invisible overlay") therefore gets a transparent `--color-foreground`
on the live host — every `var(--color-foreground, …)` text goes invisible.
`mock/nord.yaml` compensates with `!important` pins in `customCSS`
(`--color-foreground: var(--midground) !important`, same for `--selection-bg`),
which beat the inline vars `applyTheme()` writes on `<html>`. If you write a dark
theme with an alpha-0 foreground layer, copy those pins.

## Limitations vs the real host

- The SDK is a small full-rebuild renderer, not real React; hook state is keyed
  by component path (fine for this single page).
- No auth/session token — `fetch`/`ctx.rest` are plain `fetch`. (The 401/403/404
  host-layer responses can be simulated via the `"simulate"` switch in `state.json`.)
- Everything is same-origin, so no CORS handling.
- `desktop.html` provides only the handful of utility classes `desktop/plugin.js`
  uses (the real app ships Tailwind); `--ui-*` tokens alias the `--color-*`
  theme vars so `themes/<name>.css` themes flow through.
- `ctx.socket` is a polling fallback (stdlib cannot do WebSocket); `?nosocket=1`
  exercises the plugin's no-socket path. `ctx.preview`/`pet`/`os`/`runAction` are
  inert stubs.
- Per-profile state is real (`?profile=` on all three routes, keyed in `state.json`),
  but the mock has no notion of profile *credentials* — every profile sees the same
  tool list, only toggles/config differ.
