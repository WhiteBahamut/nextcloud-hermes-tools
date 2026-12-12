# nextcloud-hermes-tools

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)

A native [Hermes Agent](https://github.com/NousResearch/hermes-agent) **directory plugin** that gives the agent first-class **Nextcloud tools** — files, full-text search, shares, Talk rooms, calendar, tasks, contacts, notes, activity and more — as real tool calls with schemas, instead of shelling out to curl.

All `nc_*` tools live in the `nextcloud` toolset. Every handler returns a JSON string and never raises; every write is verified by read-back; a `pre_tool_call` hook gates writes/destructive ops through the approval system.

## Table of Contents

- [nextcloud-hermes-tools](#nextcloud-hermes-tools)
  - [Table of Contents](#table-of-contents)
  - [Requirements](#requirements)
  - [Tools](#tools)
  - [Install](#install)
  - [Usage](#usage)
  - [Configuration](#configuration)
  - [Security](#security)
  - [Development](#development)
  - [Contributing](#contributing)
  - [Support](#support)
  - [License](#license)

## Requirements

- [Hermes Agent](https://github.com/NousResearch/hermes-agent) **v0.23.x** — verified compatible and enforced via `requires_hermes: ">=0.23.0"` in `plugin.yaml` (tested line `HERMES_TESTED` in `src/compat.py`)
- Python 3.10+ (Hermes host provides this)
- `httpx` (core Hermes dependency, always present in-host)
- A Nextcloud instance **v33–35** (tested range `NC_TESTED_MAJOR_MIN/MAX` in `src/compat.py`) with an app password for the bot account

## Tools

| Tool | API | Notes |
|---|---|---|
| `nc_file_list` / `nc_file_get` / `nc_file_put` / `nc_file_mkdir` / `nc_file_move` / `nc_file_copy` / `nc_file_delete` | WebDAV `/remote.php/dav/files/<user>/` | Server quirks baked in: explicit `Depth`, accept 200 **and** 207 on PROPFIND, URL-encoded paths, MOVE 423 (`files_lock`) → GET bytes → PUT → DELETE fallback, read-back verification after every write, delete verified 404 |
| `nc_search` | OCS `/ocs/v2.php/search/providers/<id>/search` | Cross-app: `files`, `fulltextsearch` (matches **inside** file content), `talk-message`, `calendar`, `tasks`, `contacts`, `notes`, …; a missing provider is a per-provider error, never a failed call |
| `nc_file_search` | iterative depth-1 PROPFIND walk + local filter | Fallback; server-side DAV `SEARCH` is NotImplemented; never sends `Depth: infinity` — `recursive` (default true) walks the subtree, capped at `max_folders` (default 200) |
| `nc_share_list` / `nc_share_create` / `nc_share_edit` / `nc_share_delete` | OCS files_sharing API | `shareType=0`, `permissions=31`; create verified via GET read-back |
| `nc_talk_rooms` / `nc_talk_messages` / `nc_talk_send` / `nc_talk_delete` / `nc_talk_react` | Talk OCS v4 | DMs filtered (settings `talk_include_dms`, `talk_skip_tokens`), chat always `lookIntoFuture=0`, send verified by chat read-back |
| `nc_cal_list` / `nc_cal_list_calendars` / `nc_cal_create` / `nc_cal_edit` / `nc_cal_delete` | CalDAV REPORT time-range + PUT/DELETE `If-Match` | Client-side RRULE expansion (cap 500), all-day `VALUE=DATE`, etags arrive HTML-escaped → unescaped before `If-Match`; shared calendars addressed by DAV dir `<name>_shared_by_<Owner>` |
| `nc_task_list` / `nc_task_create` / `nc_task_complete` / `nc_task_reopen` | VTODO via CalDAV | `NEEDS-ACTION`/`COMPLETED`; completion sets `STATUS:COMPLETED` + `COMPLETED` timestamp; reopen sets `STATUS:NEEDS-ACTION`, drops `COMPLETED`, `PERCENT-COMPLETE:0`; `nc_task_list` includes completed by default |
| `nc_contact_list` / `nc_contact_list_books` / `nc_contact_search` / `nc_contact_get` / `nc_contact_create` / `nc_contact_edit` | CardDAV | CDATA stripping, vCard line unfolding, vCard 4.0 writes |
| `nc_note_list` / `nc_note_get` / `nc_note_create` / `nc_note_edit` / `nc_note_delete` | `/index.php/apps/notes/api/v1/notes` | OCS path 998s on some servers → verified WebDAV `Notes/` fallback (title ↔ `<title>.txt`) |
| `nc_activity` / `nc_notifications` | activity / notifications APIs | Bot account's own feed |
| `nc_tag_list` / `nc_tag_assign` / `nc_tag_unassign` | systemtags DAV | PROPPATCH `oc:systemtags` + verified read-back |
| `nc_trash_list` / `nc_trash_restore` / `nc_trash_empty` | trashbin DAV | Restore = MOVE to original location with `Overwrite: F` |
| `nc_comment_list` / `nc_comment_add` / `nc_comment_delete` | comments DAV | list read-only; add write-gated; delete destructive; `path` resolved to `oc:fileid` |
| `nc_ocs` | generic OCS v2 escape hatch | Traversal (`..`, leading `/`) rejected before any request |
| `nc_file_unlock` | files_lock OCS `DELETE /ocs/v2.php/apps/files_lock/lock/<fileId>` | force-unlock as file owner; verified by PROPFIND `nc:lock` read-back; folders rejected |
| `nc_file_versions` / `nc_file_version_restore` | versions DAV | list = PROPFIND `/remote.php/dav/versions/<user>/versions/<fileid>/` (each version name = its unix timestamp); restore = MOVE of the version href to `/remote.php/dav/versions/<user>/restore`, verified by sha256 read-back of the live file; `version` traversal rejected before any request |
| `nc_version` | `GET /status.php` | returns only `version` and `versionstring` from the public flat-JSON status endpoint (no OCS envelope) |
| `nc_capabilities` | OCS `GET cloud/capabilities` | curated `nc_ocs` wrapper: `apps` = enabled app ids with versions (check deck/forms/collectives/mail first), `capabilities` = full tree |
| `nc_user_info` | OCS `GET cloud/user` | curated `nc_ocs` wrapper: bot profile (id/displayname/email) + quota {free,used,total,relative} |

## Install

The repo root **is** the plugin directory — clone it into one profile's plugins dir. Source files live in `src/`; the root `__init__.py` is a thin loader that mounts `src/` as the `nextcloud_tools` package, and `plugin.yaml` stays at the root for Hermes discovery.

```bash
git clone <this-repo-url> ~/.hermes/plugins/nextcloud-tools
hermes plugins doctor nextcloud-tools   # validate discovery + registration
hermes plugins enable nextcloud-tools   # enabling the plugin turns the "nextcloud" toolset on by default
# or in config.yaml: plugins.enabled: ["nextcloud-tools"]
```

No separate toolset step is required: once the plugin is in `plugins.enabled`, the
`nextcloud` toolset is on by default (upstream `_enabled_plugin_toolsets`). Contingency:
if the profile has a saved tool selection (`platform_toolsets.<platform>`, written by
`hermes tools`) in which `nextcloud` was unchecked, re-check it in `hermes tools` —
enabling the plugin via the CLI re-adds it automatically.

Profile isolation comes from placement: one copy per profile's `~/.hermes/plugins/`, each profile with its own `NC_*` (or `TALK_*`) in its own `.env`.

## Usage

Once enabled, the agent calls tools directly — no curl, no shell:

```
nc_file_list(path="/Documents")
nc_search(query="quarterly report", providers=["files", "fulltextsearch"])
nc_talk_send(token="abc123", message="Standup moved to 10:00")
nc_cal_create(summary="Dentist", start="2026-11-10T14:00:00", end="2026-11-10T15:00:00")
nc_note_create(title="Ideas", content="...")
```

Every call returns a JSON string. Read-only calls pass through the normal approval policy; writes and destructive ops go through the approval gate (see [Security](#security)).

## Configuration

Configuration is per profile: credentials go in the active profile's `.env`,
optional tuning goes in `config.yaml` under the plugin's settings. Every tool
carries `check_fn=client.configured`, which fails closed — until all three
credentials resolve, the tools are inert.

### 1. Create a bot account and an app password

In Nextcloud, log in as the dedicated bot account → **Settings → Security →
App passwords** → create one (e.g. `hermes`). Use that app password below —
never the login password. It is revocable per app at any time without touching
the account password.

### 2. Credentials in the active profile's `.env`

```bash
# the active profile's .env
NC_SERVER_URL=https://cloud.example.com
NC_USER=Hermes            # bot account, one per profile
NC_APP_PASSWORD=xxxxx-xxxxx-xxxxx-xxxxx-xxxxx   # app password, never the login password
# TALK_SERVER_URL / TALK_USER / TALK_APP_PASSWORD also accepted as fallback
```

`NC_*` is the preferred spelling; the `TALK_*` names — re-used from the
[`nextcloud-talk-platform`](https://hermes-agent.nousresearch.com/docs/plugins/nextcloud-talk-platform)
plugin, so one `.env` can serve both — are the fallback. Each variable resolves
independently — `NC_*` first,
and an empty `NC_*` falls through to its `TALK_*` counterpart (first non-empty
wins). Secrets are read profile-scoped via `agent.secret_scope.get_secret_str`
(never `os.getenv`), so one profile's token can never be used by another;
one plugin copy per profile (`~/.hermes/plugins/`) keeps profiles isolated.

### 3. Enable the plugin and check the toolset

See [Install](#install). Enabling `nextcloud-tools` turns the `nextcloud`
toolset on by default; if the profile has a saved tool selection, make sure
`nextcloud` is checked in `hermes tools`.

### 4. Optional settings in `config.yaml`

```yaml
plugins:
  enabled: ["nextcloud-tools"]
  entries:
    nextcloud-tools:
      settings:
        ca_bundle: ""            # PEM path for an internal CA; empty = system CAs
        default_search_providers: ["files", "fulltextsearch", "talk-message", "calendar", "tasks"]
        max_results: 20
        request_timeout: 30.0
        talk_include_dms: false  # include 1:1 DM rooms in nc_talk_rooms
        talk_skip_tokens: []     # room tokens always excluded (gateway-polled DM)
        hard_block_destructive: false  # true = hard-block destructive ops instead of approval gate
```

Settings are read fresh on every call — no restart needed.

| Key | Type | Default | Effect |
|---|---|---|---|
| `ca_bundle` | str | `""` | Path to a PEM CA bundle for servers with an internal CA; empty = system CAs |
| `default_search_providers` | list | `["files", "fulltextsearch", "talk-message", "calendar", "tasks"]` | Providers queried by `nc_search` when its `providers` argument is empty |
| `max_results` | int | `20` | Per-provider result cap for `nc_search` when its `limit` is 0 |
| `request_timeout` | float | `30.0` | HTTP request timeout (s); changing it — or rotating the app password — rebuilds the client immediately, no stale auth |
| `talk_include_dms` | bool | `false` | Include 1:1 DM rooms in `nc_talk_rooms` |
| `talk_skip_tokens` | list | `[]` | Talk room tokens always excluded from `nc_talk_rooms` (e.g. the gateway-polled DM) |
| `hard_block_destructive` | bool | `false` | `true` = destructive ops hard-blocked by the `pre_tool_call` hook instead of routed to the approval gate |

### 5. Verify the setup

```bash
hermes plugins doctor nextcloud-tools   # validate discovery + registration
hermes tools                            # confirm the "nextcloud" toolset is checked
```

Then a read-only smoke test from the agent — every call returns a JSON string,
`ok: false` + `error` on failure (credentials, rejected path traversal, server
error; secrets are redacted from error strings):

```
nc_file_list(path="/")
nc_search(term="quarterly report")
```

## Web UI (legacy dashboard tab + Desktop/Webapp page)

The plugin ships two frontends over one shared backend
(`dashboard/plugin_api.py`, mounted at `/api/plugins/nextcloud-tools/`):

- **Legacy web dashboard** (`hermes dashboard`): `dashboard/manifest.json` +
  `dashboard/dist/` (IIFE on `window.__HERMES_PLUGIN_SDK__`). Kept for Hermes
  versions without the Desktop app.
- **Desktop app / gateway Webapp** (`hermes desktop`, `hermes webapp`):
  `desktop/plugin.js` — a single ESM file (Desktop Plugin SDK, no build step)
  that the Electron shell copies to `desktop-plugins/nextcloud-tools/`. It is
  opt-in via **Capabilities → Plugins**, contributes the route `/nextcloud-tools`
  plus a "Nextcloud" rail entry, and reuses the same `GET /tools` /
  `PUT /tools/{name}` / `PUT /tools/{name}/guardrails` endpoints through
  `ctx.rest`.

Both pages manage the same per-tool settings: enable/disable (applies on next
agent start) and the approval gate (applies immediately), plus search, category
/ gate / state filters, and full parameter docs per tool. Because the plugin is
installed in multiple Hermes profiles, the Desktop/Webapp page always acts on the
**active profile** (`host.state.profile`; `ctx.rest` is scoped to that profile's
backend) and shows the profile it is editing — it never touches another account.

## Security

- App password only (revocable per app in Nextcloud → Settings → Security); stored in the profile's `.env`, never in config or code.
- Profile-scoped secret reads via `agent.secret_scope.get_secret_str` — one profile's token can never be used by another; never `os.getenv`.
- Read-only `nc_*` tools pass through the normal approval policy; **writes** are routed to the approval gate and **destructive** ops (delete, share-delete, trash-empty, comment-delete) additionally require explicit confirmation — or are hard-blocked with `hard_block_destructive: true`. The hook fails closed: any internal error blocks the call.
- All writes verified by read-back (sha256 for content, PROPFIND/GET for existence) before `ok: true` is returned.
- No secrets in output: the client redacts the app password, `base64(user:password)` and `Authorization` header values from every error string.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -q httpx pytest
.venv/bin/python -m py_compile __init__.py src/*.py tests/*.py
.venv/bin/python -m pytest tests -q
```

Tests use `httpx.MockTransport` only — no real sockets. `httpx` itself is imported lazily, so the package imports with the stdlib alone; in the Hermes host it is a core dependency.

## Contributing

Contributions welcome. Please:

1. Fork the repo and create a feature branch (`git checkout -b feat/my-change`).
2. Keep changes scoped — one logical change per PR.
3. Run the test suite before submitting: `.venv/bin/python -m pytest tests -q`.
4. Open a PR with a clear description of what changed and why.

Bug reports and feature requests: please use [GitHub Issues](../../issues).

## Support

- **Issues / bugs:** [GitHub Issues](../../issues)
- **Hermes Agent questions:** [Hermes Agent repo](https://github.com/NousResearch/hermes-agent)

## License

[MIT](LICENSE)
