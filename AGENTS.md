# AGENTS.md — nextcloud-hermes-tools

You are working in `nextcloud-hermes-tools`, a Hermes Agent **directory plugin** that
gives the agent the `nc_*` toolset (files, search, shares, Talk, calendar, tasks, contacts,
notes, activity, tags, trashbin, comments, generic OCS, ...) against one Nextcloud server.
Python 3.10+, MIT.

The repo root **is** the plugin directory: install = `git clone <repo>
~/.hermes/plugins/nextcloud-tools` + `hermes plugins enable nextcloud-tools` (user
plugins are opt-in via `plugins.enabled` — nothing loads until enabled). Root
`__init__.py` is a thin loader that mounts `src/` as the `nextcloud_tools` package;
`plugin.yaml` stays at the root for Hermes discovery. MUST NOT add `pyproject.toml` /
`setup.py` — the repo deliberately has no packaging config.

**Style:** clear instructions in this file use imperative RFC 2119 keywords — `MUST` /
`MUST NOT` for hard requirements (`NEVER` = `MUST NOT`, `AVOID` = `SHOULD NOT`).

When editing files, re-read first — NEVER guess line numbers or edit anchors; if a multi-part edit is rejected, apply the fixes as separate single edits; if a file gets mangled, rewrite it wholesale.

## Do this first

```bash
python3 -m venv .venv && .venv/bin/pip install -q httpx pytest
.venv/bin/python -m py_compile __init__.py src/*.py tests/*.py   # syntax check
.venv/bin/python -m pytest tests -q                              # full suite
```

MUST run both commands before finishing ANY change. Tests MUST use `httpx.MockTransport`
only — MUST NOT open real sockets. `httpx` is imported lazily so the package imports
with the stdlib alone. There is no linter, formatter, or CI config: MUST match the
surrounding style by hand. Every module MUST start with
`from __future__ import annotations` and MUST use type hints and docstrings.

## Layout

| Path | What |
|---|---|
| `plugin.yaml` | Hermes manifest: `provides_tools` (all `nc_*`), `provides_hooks` (`pre_tool_call`, `post_tool_call`, `on_session_start`), `requires_env` (the three `NC_*`), `optional_env` (`TALK_*` fallbacks), `config_schema` (settings incl. `disabled_tools`) |
| `__init__.py` | Root loader; exposes `register` / `TOOLSET` from `src/` |
| `src/__init__.py` | `register(ctx)`: iterates tool modules, skips `disabled_tools`, registers each tool with `check_fn=client.configured` + `requires_env` = the three `NC_*` names (`list(client.ENV_ALIASES.values())`; the `TALK_*` fallbacks are declared under `optional_env` in `plugin.yaml` and resolved at runtime via `ENV_ALIASES`); registers host redaction patterns (`client.register_host_redaction`); registers `guardrails.guard` as `pre_tool_call`, `stats.observe` as `post_tool_call`, `compat.on_session_start` as `on_session_start`; runs `compat.check_hermes_version()` (no network in `register()`) |
| `src/client.py` | HTTP layer: secret resolution, per-call config, `enc_path`, `redact`, `ok`/`err`, the `@tool` wrapper, cached client + retry, DAV helpers, OCS helper, read-back verification |
| `src/guardrails.py` | `pre_tool_call` hook: READ_ONLY / WRITES / DESTRUCTIVE frozensets + arg-dispatch for `nc_comments` / `nc_ocs`; never raises, fails toward approve |
| `src/compat.py` | Version check vs tested ranges: Hermes version at `register()` (no network), Nextcloud `/status.php` probe once per process via the `on_session_start` hook; INFO within range, WARNING outside |
| `src/schemas.py` | JSON schemas for every tool via the `_s(description, properties, required)` helper |
| `src/tools_*.py` | One module per area (files, search, shares, talk, cal, contacts, notes, misc); each ends with `TOOLS = [("nc_x", schemas.NC_X, client.tool(_x)), ...]` |
| `src/dav.py` | Multistatus parsing; props matched by local tag name (namespace-prefix agnostic) |
| `src/ical.py`, `src/vcard.py` | Stdlib-only ICS / vCard parsers + builders — no dateutil, no extra deps |
| `src/dashboard_store.py` | Persists per-tool enable/disable to `config.yaml`; reads `plugin.yaml` via regex (no yaml import) so tests can import it |
| `dashboard/` | Legacy web-dashboard tab (Hermes `hermes dashboard`, `__HERMES_PLUGIN_SDK__`): `plugin_api.py` (host-only, fastapi, shared backend) + `manifest.json` + `dist/index.js` |
| `desktop/` | Desktop Plugin SDK / gateway Webapp page: `plugin.js` (single ESM, unified-package mode — the Electron shell copies it to `desktop-plugins/nextcloud-tools/`; opt-in via Capabilities → Plugins). Imports ONLY `@hermes/plugin-sdk`, `react`, `react/jsx-runtime`; `jsx()`, no build step |
| `mock/` | Manual-testing mock of the dashboard host: stdlib server (`mock_server.py`) + mock SDK (`mock_sdk.js`) serving the real `dashboard/dist/` bundle; runtime state in git-ignored `mock/state.json`. Opens a real socket, so it MUST NOT live under `tests/` |
| `tests/` | pytest; `conftest.py` loads `src/` via importlib and provides `fake_ctx`, `call`, `nc` (MockTransport recording every request) fixtures + `multistatus` / `ocs_ok` / `ocs_err` helpers |

## Hard rules

- Handlers NEVER raise. Wrap every handler with `@client.tool` and return a JSON string
  via `client.ok(**kw)` / `client.err(msg, **kw)` — `{"ok": true, ...}` or
  `{"ok": false, "error": ...}`.
- Every tool is registered with `check_fn=client.configured`: tools fail closed until
  `NC_SERVER_URL` / `NC_USER` / `NC_APP_PASSWORD` resolve. Settings are read fresh on
  every call via `client.get_config(key, default)`.
- Credentials come from the profile's `.env` via `agent.secret_scope.get_secret_str` —
  NEVER `os.getenv` for secrets. `NC_*` preferred, `TALK_*` per-variable fallback (first
  non-empty wins). Never put secrets in code, config, or output; all error strings go
  through `client.redact()` (strips app password, its base64 + URL-encoded forms, and
  `Authorization` values).
- NEVER send a request with unencoded or traversing paths: build paths with
  `client.enc_path` (encodes every segment) + `files_dav` / `cal_dav` / `book_dav` /
  `abs_url`, and reject `..` segments / leading `/` BEFORE any request.
- Every write MUST be verified by read-back before returning `ok: true`: sha256 for
  content (`put_verified` / `verify_file_content`), `verify_exists`, delete via
  `verify_gone` (404).
- DAV quirks are load-bearing, do not "clean them up": explicit `Depth` on every
  PROPFIND; accept 200 AND 207; MOVE 423 (files_lock) → GET bytes → PUT destination →
  DELETE source; HTML-escaped etags must be unescaped before `If-Match`.
- Retry at most once (0.5 s backoff), only for `client.RETRY_SAFE_METHODS`
  (GET/HEAD/OPTIONS/PROPFIND/REPORT), only on connect/read/protocol errors.
- The Hermes host passes tool args verbatim and NEVER injects schema `default`s (verified
  against /opt/hermes tools/arg_coercion.py::coerce_tool_args). Handlers MUST distinguish
  omitted keys via `"key" in args` from explicitly-sent empty values; never rely on schema
  defaults being present.
- Writes and destructive ops are gated by the `pre_tool_call` hook
  (`hard_block_destructive: true` hard-blocks destructive ops). Classify every new tool in
  `src/guardrails.py`.
- `register()` MUST NOT perform network I/O: `hermes plugins doctor` runs it with direct
  socket connections blocked, and it runs under a load deadline. Defer probes to a hook
  (see `compat.on_session_start`).

## Code best practices

General principles for every change in `src/`, `tests/`, `dashboard/`, `mock/`. Where a
principle here conflicts with a Hard rule above, the Hard rule wins. `dashboard/` and
`mock/` additionally have their own invariants (ES5 bundle, SDK contract, AA contrast)
covered by the `nc-dashboard-foundations` skill — the more specific rule wins there.

- **KISS — Keep It Simple, Stupid.** Choose the simplest implementation that satisfies the
  requirement. MUST NOT add options, parameters, or branches for hypothetical future
  needs; readability beats cleverness.
- **YAGNI — You Aren't Gonna Need It.** MUST NOT build speculative features, speculative
  config knobs, or abstractions with no current caller. When a second caller appears,
  extract the shared helper then — not before.
- **Single layer of abstraction.** Within one function, operate at one level of
  abstraction: handlers orchestrate, `client.py` does HTTP, `dav.py` / `ical.py` /
  `vcard.py` parse. Do not mix request building, response parsing, and result formatting
  in the same function — push each concern down a layer.
- **Inversion of Control (DI).** Dependencies (HTTP client, config, secret scope) MUST be
  injectable, not hard-wired deep in business logic: `client.get_client` is the seam tests
  monkeypatch, `client.get_config` reads settings fresh per call, handlers take everything
  they need from `args` + `client`. No DI framework — plain parameters and small factory
  functions.
- **Clean Code.** Meaningful names over comments; small functions with one purpose; guard
  clauses / early returns instead of deep nesting; no dead or commented-out code. Style
  rules (hand-matched style, module headers, type hints, docstrings): see "Do this
  first".
- **DRY — no/less code duplication.** Extract shared logic only when a second real use
  exists (see YAGNI); prefer data (frozensets like `guardrails.READ_ONLY`, lookup tables,
  dicts) over repeated branches; parametrize near-duplicate tests with
  `@pytest.mark.parametrize` instead of copying them.
- **Structured logging.** stdlib `logging` only (no new deps): module-level
  `log = logging.getLogger(__name__)`, lazy `%s`-style args (never f-strings in the log
  call), DEBUG for request/response detail, INFO for successful tool calls, WARNING for
  HTTP failures, ERROR for unexpected exceptions. Any message that may contain
  credentials, tokens, or user data MUST be redacted — via `client.redact()` or the
  logging helpers inside `client.py`; NEVER log secrets or `Authorization` values. The
  private `_log_safe` / `_redact_args` helpers MUST stay inside `client.py` — never
  import them, nor call them as `client._log_safe`, from another module; outside
  `client.py` use `client.redact()` (which never raises). The
  plugin attaches no handlers of its own; records propagate to the host root logger, and
  the level comes from the `log_level` setting.
- **Metrics.** In-process, dependency-free counters only, kept in `src/stats.py` and fed by
  the `post_tool_call` hook: per-tool calls / ok / error / latency in a lock-guarded dict,
  exposed via `snapshot()`. Observers MUST never raise and MUST never block or alter a tool
  call; never send metrics anywhere.
- **BDD test cases.** Tests MUST read as executable behavior specs: name them
  `test_<subject>_<behavior>[_when_<condition>]`, structure each body as arrange (Given) → act
  (When) → assert (Then), one behavior per test, covering happy path + failure + boundary
  per tool. Use `httpx.MockTransport` only and the shared `conftest.py` helpers (`nc`,
  `call`, `multistatus`, `ocs_ok`, `ocs_err`, `put_get_state_handler`) instead of
  rebuilding payloads per file.

## Hermes plugin contract (from the official docs)

Verified against the official Hermes docs at
`hermes-agent.nousresearch.com/docs/developer-guide/plugins` (plus
`user-guide/features/plugins.md`, `hooks.md`, `extending-the-dashboard.md`,
`plugins/public-api.md`) and the pinned Hermes source (`hermes_cli/plugins*.py`,
`hermes_cli/data/plugin_api.json`). The load-bearing facts for this repo:

- **Discovery & manifest.** A directory plugin is `~/.hermes/plugins/<name>/{plugin.yaml,
  __init__.py with register(ctx)}`; user plugins load only when listed in `plugins.enabled`.
  `requires_hermes` is a load-blocking SemVer floor. Manifest v1 is supported forever (v2
  additive); unknown fields warn and are ignored. `provides_tools` / `provides_hooks` do
  NOT gate loading — they drive `hermes plugins validate` drift checks and catalog display,
  so keep them exactly in sync with what `register()` registers (doctor fails on drift).
  `requires_env` (simple list or rich `{name, description, url, secret: true}`) is prompted
  at install and warned at load when missing; the real runtime gate is per-tool `check_fn`
  (per-tool `requires_env` is UI display only). `optional_env` never gates — used here for
  the `TALK_*` fallbacks. `config_schema` types: `str`/`int`/`float`/`bool`/`list`/`dict`
  (+ aliases) and `secret` (the value lives in `.env`, read via secret_scope — never in
  config.yaml); mismatches warn, never fail.
- **ctx surface & handlers.** `register_tool(name, toolset, schema, handler, check_fn=,
  requires_env=, description=, ...)`; `register_hook(name, cb)`;
  `get_config`/`set_config` read plugin-relative `plugins.entries.<id>.settings.<key>`
  (traversal rejected). Handlers are `handler(args, **kwargs) -> JSON string` and MUST
  never raise; the host's arg coercion repairs present values only and NEVER injects schema
  defaults. Hook callbacks MUST accept `**kwargs` (doctor errors otherwise); payloads are
  additive keyword fields. `pre_tool_call` is the only fail-closed hook (raise/timeout ⇒
  block): return `None` | `{"action": "block", "message"}` (message required) |
  `{"action": "approve", "message"?, "rule_key"?}` | `{"action": "modify", "args"}`;
  precedence block > approve > none. `post_tool_call` is a timeout-bounded fail-open
  observer. A raise in `register()` disables only this plugin.
- **Secrets & imports.** Read secrets only via `agent.secret_scope.get_secret_str(name,
  default="")` (public API; profile-scoped; raises `UnscopedSecretError` fail-closed under
  multiplex with no scope). Never read `.env`/`auth.json` directly. `src/` MUST NOT import
  other Hermes modules — `hermes plugins validate` warns on any import not in
  `hermes_cli/data/plugin_api.json` (rendered as `plugins/public-api.md`). For host-wide
  scrubbing of our credentials use `ctx.register_redaction_patterns([...])` /
  `ctx.redact_text(...)` — see `client.register_host_redaction`.
- **Compat policy.** No `PLUGIN_API_VERSION` — the contract is behavior-based and additive:
  documented `ctx` methods are never removed/renamed, new params are optional keyword-only,
  hook payloads grow by added kwargs, deprecations ship a replacement + once-per-process
  warning and stay supported ≥ 2 minor releases. Old internal import paths are NOT API (the
  Sep-2026 decomposition removed them; `hermes plugins compat` is gone — use
  `public-api.md`). Before releases run `hermes plugins validate <repo> --install-deps`
  and `hermes plugins doctor <repo> --ci`.
- **Dashboard.** `dashboard/manifest.json`: `name`/`label`/`description?`/`icon?` (Lucide
  name)/`version?`/`tab: {path (required), position: "end"|"after:<seg>"|"before:<seg>"}`/
  `entry`/`css?`/`api?`. The bundle is a single IIFE on `window.__HERMES_PLUGIN_SDK__` +
  `window.__HERMES_PLUGINS__.register(<name matching manifest>, …)`. `plugin_api.py` must
  export a FastAPI `router`, mounted at `/api/plugins/<name>/` behind dashboard auth; with
  the default `plugins.isolation: in_process` handlers run on the gateway event loop —
  never block it (use `asyncio.to_thread`). Its host imports (`hermes_cli.config` is
  public; `hermes_cli.plugins_settings` and `hermes_cli.web_routers._common` are NOT) MUST
  be re-checked against `public-api.md` on every Hermes upgrade (nc-compat-hermes step 8).
- **Toolsets.** A plugin toolset is on for every platform until the user saves a choice in
  `hermes tools`; `default_platforms=` on `register_tool` scopes it from the start.

## Adding a new `nc_*` tool

See the `nc-add-tool` skill (`.omp/skills/nc-add-tool/SKILL.md`).

## Dashboard UI/UX work

See the `dashboard-designer` agent (`.omp/agents/dashboard-designer.md`) and its skills
(`.omp/skills/nc-dashboard-*/SKILL.md`) — use it to review, improve, and apply changes to
`dashboard/`.

## Desktop / Webapp UI work

`desktop/plugin.js` is the Desktop Plugin SDK page (also served by the gateway Webapp).
Rules: single ESM file, default export `{ id: 'nextcloud-tools', register(ctx) }`, imports
ONLY `@hermes/plugin-sdk` / `react` / `react/jsx-runtime`, UI via `jsx()`/`jsxs()` (no JSX
syntax), components from `ui.*`, data via `useQuery`/`useMutation` + `ctx.rest` against the
unchanged `dashboard/plugin_api.py` namespace, toasts via `host.notify`, styling with
`var(--ui-*)` tokens only (no color literals, font floor 0.75rem). The desktop half is
app-level and opt-in (`defaultEnabled: false`); the page acts on the ACTIVE profile
(`host.state.profile`, profile-aware `ctx.rest`) — never send `?profile=` explicitly.

## Compatibility checks

See the `nc-compat-hermes` and `nc-compat-nextcloud` skills (`.omp/skills/`) for the regular Hermes/Nextcloud compatibility watchlist.

Compat MUST be verifiable without installing the hosts: check against the pinned git-tag
source — PyPI lags GitHub releases and pip-installing a tag fails on self-referential
extras. For per-version Nextcloud API truth prefer machine-readable sources over the
wiki: the app-store platform API (`apps.nextcloud.com/api/v1/platform/<ver>/apps.json`),
per-major docs branches, GitHub changelog assets, app docs at raw tags; live truth via
`/status.php` + `cloud/capabilities`.

## Offline validation

API-validation scripts MUST be offline and deterministic: committed pinned upstream
bytes with a sha256 lock (`upstream_pins.json` / `upstream_lock.json`) under the owning
agent's `.omp/agents/<name>/scripts/`; only caches and scratch venvs are git-ignored.
The releases-feed pin is the deliberate tripwire — it MUST FAIL loudly when upstream
publishes a new release.

## Git

Conventional commits — `feat:` / `fix:` / `perf:` / `security:` / `docs:` + short
description (see `git log`). One logical change per PR.

Before committing changes to `src/`, MUST run the `nc-tool-review` and
`nc-security-audit` subagents (via the `task` tool).

**Version bump is mandatory:** every commit MUST also bump `version:` in
`plugin.yaml` (line 2) so Hermes sees the new version after `git pull`.
Semver mapped from the conventional-commit type: `fix:` / `perf:` /
`security:` / `docs:` → patch, `feat:` → minor, breaking change (`!` suffix
or `BREAKING CHANGE` footer) → major. The `dashboard/manifest.json` version
is the dashboard tab's own version, not the plugin version — do not sync it.

## Never

- MUST NOT add new third-party dependencies (runtime: `httpx` only; tests: `pytest` only).
- MUST NOT use curl/shell workarounds for Nextcloud APIs — everything MUST go through `src/client.py`.
- MUST NOT make real network calls in tests; MUST NOT change the Hermes host itself.
- `dashboard/plugin_api.py` is host-only (fastapi) — MUST NOT be imported from the CLI
  plugin or tests; MUST keep its wire contract with `dist/index.js` (`GET /tools`, `PUT /tools/{name}`) in sync on both sides.
- `src/` MUST NOT import Hermes internals beyond the public plugin API
  (`hermes_cli/data/plugin_api.json` → `plugins/public-api.md`) — the only allowed host
  import is `agent.secret_scope.get_secret_str`. `hermes plugins validate` warns on others.
