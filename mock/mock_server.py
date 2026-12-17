"""Local mock of the Hermes dashboard host for the nextcloud-tools tab — NOT for production.

Serves, on one port (default http://127.0.0.1:8787/):
  GET /                                  -> mock/index.html (LEGACY harness page)
  GET /desktop                           -> mock/desktop.html (Desktop Plugin SDK harness page)
  GET /mock-sdk.js                       -> legacy mock SDK (mini-React + components)
  GET /mock/desktop_sdk.js               -> mock of @hermes/plugin-sdk (import-mapped in desktop.html)
  GET /mock/react.js, /mock/jsx-runtime.js -> mini-React ESM core + jsx runtime
  GET /desktop/plugin.js                 -> the REAL desktop/plugin.js, raw and uncompiled
  GET /dist/index.js, /dist/style.css    -> the REAL dashboard bundle, unmodified
  GET /manifest.json                     -> the real dashboard/manifest.json
  GET /themes                            -> {"themes": [{name, label, description, fontUrl, builtin}]}
  GET /themes/<name>.css                 -> that theme compiled to CSS (mock/themes.py)
  GET /api/plugins/nextcloud-tools/tools[?profile=P] -> {"tools": [...]}
  PUT /api/plugins/nextcloud-tools/tools/{name}[?profile=P]            body {"enabled": bool}
      -> {"ok": true, "disabled_tools": [...]}
  PUT /api/plugins/nextcloud-tools/tools/{name}/guardrails[?profile=P] body {"enabled": bool}
      -> {"ok": true, "ungated_tools": [...]}

Wire contract (mirrors dashboard/plugin_api.py plus the host layers above it):
  - PUT matches ANY {name}; an unknown name -> 400 {"detail": "unknown nc_* tool: '<name>'"}
    (single-quoted — str(ValueError) from dashboard_store._set_str_list).
  - Malformed JSON / non-object body / missing "enabled" / non-coercible "enabled"
    -> 422 {"detail": [ {"loc": [...], "msg": ..., "type": ...}, ... ]} (pydantic shape).
    Lax bool coercion accepts true/false, 1/0, "true"/"false", "1"/"0", "yes"/"no",
    "on"/"off" (case-insensitive).
  - Unknown route (anything else, incl. unknown /api/ paths) -> 404 {"detail": "Not Found"}.
  - Mock-only fault injection via the state.json "simulate" key: "disabled" ->
    404 {"detail": "Plugin not found"}, "managed" -> 403, "unauth" ->
    401 {"detail": "Not authenticated"} on every /api/plugins/nextcloud-tools/... request.
  - ?profile=<name> scopes all three routes to that profile's settings (default "default").

Every /api/ request is logged to stderr as "API <METHOD> <path> -> <status>".

Tool names, parameter docs and gate classes come from the real src/dashboard_store.py
(imported the same way dashboard/plugin_api.py imports it). Toggle state lives in
mock/state.json (git-ignored), keyed per profile and holding every config_schema key
with its plugin.yaml default:
  {"simulate": null, "profiles": {"default": {"disabled_tools": [], "ungated_tools": [], ...}}}
A legacy flat {"disabled_tools": ..., "ungated_tools": ...} file is read as the "default"
profile. Writes are atomic (state.json.tmp + os.replace, previous kept as state.json.bak,
corrupt primary falls back to the .bak) and guarded by an flock on state.json.lock so two
mock server processes cannot race. The real ~/.hermes/config.yaml is NEVER touched.
Delete state.json to reset.

--base-path PREFIX serves every route under PREFIX/ and injects <base href="PREFIX/">
plus window.__MOCK_BASE__ / window.__MOCK_PROFILES__ into the harness HTML, so the pages
(and the raw bundles they load, via the mock SDK shims) reference PREFIX + path.

Stdlib only — no fastapi/hermes_cli needed. Run:
    python3 mock/mock_server.py [--host 127.0.0.1] [--port 8787] [--base-path /prefix]
"""

from __future__ import annotations

import argparse
import ast
import copy
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

MOCK_ROOT = Path(__file__).resolve().parent
DASH_ROOT = MOCK_ROOT.parent / "dashboard"
PLUGIN_ROOT = DASH_ROOT.parent
STATE_FILE = MOCK_ROOT / "state.json"
STATE_BAK = MOCK_ROOT / "state.json.bak"
STATE_TMP = MOCK_ROOT / "state.json.tmp"
STATE_LOCK = MOCK_ROOT / "state.json.lock"
PROFILES_FILE = MOCK_ROOT / "profiles.json"
DEFAULT_PROFILES = ["default", "pia-local"]

# Load the plugin package the same way dashboard/plugin_api.py does, so the
# relative imports in dashboard_store (from . import schemas / .guardrails) resolve.
if "nextcloud_tools" not in sys.modules:
    _spec = importlib.util.spec_from_file_location(
        "nextcloud_tools",
        PLUGIN_ROOT / "src" / "__init__.py",
        submodule_search_locations=[str(PLUGIN_ROOT / "src")],
    )
    _pkg = importlib.util.module_from_spec(_spec)
    sys.modules["nextcloud_tools"] = _pkg
    _spec.loader.exec_module(_pkg)

from nextcloud_tools import dashboard_store  # noqa: E402

from themes import list_themes, theme_css  # noqa: E402

API_PREFIX = "/api/plugins/nextcloud-tools"
_PUT_RE = re.compile(r"^" + re.escape(API_PREFIX) + r"/tools/([^/]+)(/guardrails)?$")
_THEME_CSS_RE = re.compile(r"^/themes/([A-Za-z0-9_.-]+)\.css$")

# Mock-only fault injection (the host layers above the route), keyed by state.json's
# "simulate" value. None/anything-else = off.
_SIMULATE = {
    "disabled": (404, {"detail": "Plugin not found"}),
    "managed": (403, {"detail": "Permission denied: plugin settings are administrator-managed"}),
    "unauth": (401, {"detail": "Not authenticated"}),
}

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
}

_lock = threading.Lock()


# -- plugin.yaml config_schema (regex-parsed, stdlib only — no yaml import) ------


def _parse_scalar(raw: str):
    """Parse a single-line YAML flow scalar from plugin.yaml (default: ...)."""
    if raw.startswith("[") or raw.startswith("{"):
        try:
            return json.loads(raw)
        except ValueError:
            return ast.literal_eval(raw)
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        try:
            return json.loads(raw)
        except ValueError:
            return raw[1:-1]
    if raw == "true":
        return True
    if raw == "false":
        return False
    if raw in ("null", "~", ""):
        return None
    try:
        return int(raw)
    except ValueError:
        pass
    try:
        return float(raw)
    except ValueError:
        pass
    return raw


def _parse_config_schema() -> dict:
    """{key: {"type": str, "default": value}} from plugin.yaml's config_schema block."""
    text = (PLUGIN_ROOT / "plugin.yaml").read_text(encoding="utf-8")
    schema: dict = {}
    in_schema = False
    key = None
    for line in text.splitlines():
        if re.match(r"^config_schema:\s*$", line):
            in_schema = True
            continue
        if not in_schema:
            continue
        if re.match(r"^\S", line):  # next top-level key ends the block
            break
        m = re.match(r"^  ([A-Za-z_]\w*):\s*$", line)
        if m:
            key = m.group(1)
            schema[key] = {"type": "str", "default": None}
            continue
        if key is None:
            continue
        m = re.match(r"^    type:\s*(\S+)\s*$", line)
        if m:
            schema[key]["type"] = m.group(1)
            continue
        m = re.match(r"^    default:\s*(.*?)\s*$", line)
        if m:
            schema[key]["default"] = _parse_scalar(m.group(1))
    return schema


CONFIG_SCHEMA = _parse_config_schema()

_TYPE_CHECKS = {
    "str": lambda v: isinstance(v, str),
    "string": lambda v: isinstance(v, str),
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "float": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "double": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "bool": lambda v: isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "list": lambda v: isinstance(v, list),
    "array": lambda v: isinstance(v, list),
    "dict": lambda v: isinstance(v, dict),
    "object": lambda v: isinstance(v, dict),
    "map": lambda v: isinstance(v, dict),
}


def _validate_settings(settings: dict) -> None:
    """Validate a settings node against plugin.yaml's config_schema (live-writer parity).

    Raises ValueError (unknown key / wrong type) — the caller turns that into a 400.
    """
    for key, value in settings.items():
        spec = CONFIG_SCHEMA.get(key)
        if spec is None:
            raise ValueError(f"unknown config_schema key: {key!r}")
        check = _TYPE_CHECKS.get(str(spec["type"]).lower())
        if check is not None and not check(value):
            raise ValueError(
                f"config key {key!r} expects type {spec['type']}, got {type(value).__name__}"
            )


# -- state ----------------------------------------------------------------------


def _default_settings() -> dict:
    """A fresh settings node: every config_schema key at its declared default."""
    return {key: copy.deepcopy(spec["default"]) for key, spec in CONFIG_SCHEMA.items()}


def _read_json_object(path: Path):
    """The JSON object stored at path, or None when missing/corrupt/not an object."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _empty_state() -> dict:
    return {"simulate": None, "profiles": {"default": _default_settings()}}


def _normalize_state(data: dict) -> dict:
    profiles = data.get("profiles")
    if not isinstance(profiles, dict):
        # legacy flat state file: the whole node (minus meta keys) is the default profile
        profiles = {
            "default": {k: v for k, v in data.items() if k not in ("simulate", "profiles")}
        }
    simulate = data.get("simulate")
    if simulate not in _SIMULATE:
        simulate = None
    return {"simulate": simulate, "profiles": profiles}


def _load_state() -> dict:
    """The persisted state; falls back to state.json.bak when the primary is corrupt."""
    data = _read_json_object(STATE_FILE)
    if data is None:
        data = _read_json_object(STATE_BAK)
    return _normalize_state(data) if data is not None else _empty_state()


def _save_state(state: dict) -> None:
    """Atomic write: tmp file + os.replace; the previous state.json is kept as .bak."""
    STATE_TMP.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if STATE_FILE.exists():
        shutil.copy2(STATE_FILE, STATE_BAK)
    os.replace(STATE_TMP, STATE_FILE)


def _profile_settings(state: dict, profile: str) -> dict:
    """The settings node for profile with config_schema defaults filled in (read-only)."""
    settings = _default_settings()
    stored = state["profiles"].get(profile)
    if isinstance(stored, dict):
        settings.update(stored)
    return settings


def _profile_settings_mut(state: dict, profile: str) -> dict:
    """The persisted settings node for profile, created/default-filled when missing."""
    profiles = state["profiles"]
    stored = profiles.get(profile)
    if not isinstance(stored, dict):
        stored = _default_settings()
        profiles[profile] = stored
    else:
        for key, spec in CONFIG_SCHEMA.items():
            if key not in stored:
                stored[key] = copy.deepcopy(spec["default"])
    return stored


def _wrap(settings: dict) -> dict:
    """Wrap the flat settings node in the config shape dashboard_store expects."""
    return {"plugins": {"entries": {"nextcloud-tools": {"settings": settings}}}}


def _tools_payload(profile: str) -> dict:
    """Same shape as plugin_api.list_tools: names/docs/gates live, toggles from state.json."""
    state = _load_state()
    settings = _profile_settings(state, profile)
    disabled = set(dashboard_store.get_disabled_tools(_wrap(settings)))
    ungated = set(dashboard_store.get_ungated_tools(_wrap(settings)))
    return {
        "tools": [
            {
                "name": name,
                "gate": dashboard_store.classify_gate(name),
                "enabled": name not in disabled,
                "guarded": name not in ungated,
                **dashboard_store.tool_doc(name),
            }
            for name in dashboard_store.list_tool_names()
        ]
    }


# -- PUT body validation (pydantic-lax parity) ----------------------------------

_BOOL_TRUE = {"true", "1", "yes", "on"}
_BOOL_FALSE = {"false", "0", "no", "off"}


def _coerce_bool(value):
    """Pydantic-lax bool coercion -> (ok, bool). Accepts bool, 0/1, and the lax strings."""
    if isinstance(value, bool):
        return True, value
    if isinstance(value, int) and value in (0, 1):
        return True, bool(value)
    if isinstance(value, str):
        low = value.lower()
        if low in _BOOL_TRUE:
            return True, True
        if low in _BOOL_FALSE:
            return True, False
    return False, None


def _validate_toggle_body(raw: bytes):
    """Validate a {"enabled": bool} body the way FastAPI/pydantic does -> (enabled, error).

    error is a 422 payload {"detail": [error objects]} or None; enabled is the coerced
    bool or None.
    """
    try:
        body = json.loads(raw)
    except ValueError as exc:
        pos = getattr(exc, "pos", 0)
        return None, {"detail": [{
            "type": "json_invalid",
            "loc": ["body", pos],
            "msg": str(exc) or "Invalid JSON",
            "input": raw.decode("utf-8", "replace"),
        }]}
    if not isinstance(body, dict):
        return None, {"detail": [{
            "type": "model_attributes_type",
            "loc": ["body"],
            "msg": "Input should be a valid dictionary or object to extract fields from",
            "input": body,
        }]}
    if "enabled" not in body:
        return None, {"detail": [{
            "type": "missing",
            "loc": ["body", "enabled"],
            "msg": "Field required",
            "input": body,
        }]}
    ok, enabled = _coerce_bool(body["enabled"])
    if not ok:
        return None, {"detail": [{
            "type": "bool_parsing",
            "loc": ["body", "enabled"],
            "msg": "Input should be a valid boolean, unable to interpret input",
            "input": body["enabled"],
        }]}
    return enabled, None


def _handle_put(name: str, guardrails: bool, enabled: bool, profile: str) -> tuple[int, dict]:
    """Apply one toggle for one profile; cross-process-safe via flock on state.json.lock."""
    with _lock:
        with open(STATE_LOCK, "w") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            state = _load_state()
            settings = _profile_settings_mut(state, profile)
            config = _wrap(settings)
            try:
                if guardrails:
                    result = dashboard_store.set_tool_guarded(config, name, enabled)
                    key = "ungated_tools"
                else:
                    result = dashboard_store.set_tool_enabled(config, name, enabled)
                    key = "disabled_tools"
            except ValueError as exc:
                return 400, {"detail": str(exc)}
            try:
                _validate_settings(settings)
            except ValueError as exc:
                return 400, {"detail": str(exc)}
            _save_state(state)
    return 200, {"ok": True, key: result}


# -- harness HTML injection + static serving ---------------------------------------


def _read_profiles() -> list:
    """mock/profiles.json when present, else the default profile list."""
    try:
        data = json.loads(PROFILES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if isinstance(data, list) and data and all(isinstance(p, str) and p for p in data):
        return data
    return list(DEFAULT_PROFILES)


def _inject_html_head(raw: bytes, base: str) -> bytes:
    """Inject <base> + window.__MOCK_BASE__/__MOCK_PROFILES__ right after <head>.

    The harness pages use relative URLs (resolved through <base>) and the mock SDK
    shims prepend window.__MOCK_BASE__ to absolute API paths, so everything works
    under --base-path as well as at the root.
    """
    base_href = (base + "/") if base else "/"
    head = (
        '<base href="' + base_href + '">'
        "<script>window.__MOCK_BASE__ = " + json.dumps(base) + ";"
        "window.__MOCK_PROFILES__ = " + json.dumps(_read_profiles()) + ";</script>"
    )
    text = raw.decode("utf-8")
    if "<head>" in text:
        return text.replace("<head>", "<head>" + head, 1).encode("utf-8")
    return raw


def _etag_matches(header: str, etag: str) -> bool:
    if header.strip() == "*":
        return True
    return any(part.strip().strip('"') == etag for part in header.split(","))


class MockHandler(BaseHTTPRequestHandler):
    # No identifying Server header (host parity) — send only the status line + Date.
    def send_response(self, code, message=None):
        self.send_response_only(code, message)
        self.send_header("Date", self.date_time_string())

    # -- helpers -----------------------------------------------------------
    def _base(self) -> str:
        return getattr(self.server, "base_path", "")

    def _route_path(self):
        """(path with base stripped, raw query); path None = outside the base path."""
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        base = self._base()
        if base:
            if not path.startswith(base + "/"):
                return None, parsed.query
            path = path[len(base):]
        return path, parsed.query

    def _profile(self, query: str) -> str:
        values = parse_qs(query).get("profile")
        return values[0] if values else "default"

    def _send_json(self, code: int, obj: dict, head: bool = False) -> None:
        if urlparse(self.path).path.startswith("/api/") or (
            self._base() and unquote(urlparse(self.path).path).startswith(self._base() + "/api/")
        ):
            sys.stderr.write("API %s %s -> %s\n" % (self.command, urlparse(self.path).path, code))
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if not head:
            self.wfile.write(raw)

    def _send_bytes(self, raw: bytes, content_type: str, head: bool = False,
                    cache: str = "no-cache") -> None:
        """StaticFiles-style serving: sha1 ETag + Cache-Control, HEAD, If-None-Match -> 304."""
        etag = hashlib.sha1(raw).hexdigest()
        if self.command == "GET":
            inm = self.headers.get("If-None-Match")
            if inm and _etag_matches(inm, etag):
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", cache)
                self.end_headers()
                return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", cache)
        self.end_headers()
        if not head:
            self.wfile.write(raw)

    def _send_file(self, path: Path, head: bool = False) -> None:
        try:
            raw = path.read_bytes()
        except OSError:
            self._send_json(404, {"detail": "Not Found"})
            return
        if path.suffix == ".html":
            raw = _inject_html_head(raw, self._base())
        self._send_bytes(raw, _CONTENT_TYPES.get(path.suffix, "application/octet-stream"), head=head)

    def _static(self, root: Path, rel: str, head: bool = False) -> None:
        """Serve root/rel with a path-traversal guard (resolved path must stay under root)."""
        candidate = (root / rel).resolve()
        if candidate != root.resolve() and root.resolve() not in candidate.parents:
            self._send_json(404, {"detail": "Not Found"})
            return
        if not candidate.is_file():
            self._send_json(404, {"detail": "Not Found"})
            return
        self._send_file(candidate, head=head)

    def _fault(self, path: str):
        """Mock-only fault injection for the plugin API namespace -> (code, body) | None."""
        if not path.startswith(API_PREFIX):
            return None
        sim = _SIMULATE.get(_load_state().get("simulate"))
        return sim if sim else None

    def log_message(self, fmt: str, *args) -> None:  # quieter logs
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    # -- routes ------------------------------------------------------------
    def do_GET(self) -> None:
        self._route_get(head=False)

    def do_HEAD(self) -> None:
        self._route_get(head=True)

    def _route_get(self, head: bool) -> None:
        raw_path = unquote(urlparse(self.path).path)
        base = self._base()
        if base and raw_path == base:
            self.send_response(301)
            self.send_header("Location", base + "/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        path, query = self._route_path()
        if path is None:
            self._send_json(404, {"detail": "Not Found"})
            return
        fault = self._fault(path)
        if fault:
            self._send_json(fault[0], fault[1], head=head)
            return
        profile = self._profile(query)
        if path in ("/", "/index.html"):
            self._send_file(MOCK_ROOT / "index.html", head=head)
        elif path in ("/desktop", "/desktop.html"):
            self._send_file(MOCK_ROOT / "desktop.html", head=head)
        elif path == "/desktop/plugin.js":
            # the REAL desktop half, served raw/uncompiled like the Electron shell loads it
            self._send_file(PLUGIN_ROOT / "desktop" / "plugin.js", head=head)
        elif path == "/mock-sdk.js":
            self._send_file(MOCK_ROOT / "mock_sdk.js", head=head)
        elif path.startswith("/mock/"):
            self._static(MOCK_ROOT, path[len("/mock/"):], head=head)
        elif path == "/manifest.json":
            self._send_file(DASH_ROOT / "manifest.json", head=head)
        elif path == "/themes":
            self._send_json(200, {"themes": list_themes(MOCK_ROOT)}, head=head)
        elif (m := _THEME_CSS_RE.match(path)):
            try:
                css = theme_css(MOCK_ROOT, m.group(1))
            except ValueError:
                self._send_json(404, {"detail": "Not Found"})
                return
            self._send_bytes(css.encode("utf-8"), "text/css; charset=utf-8", head=head, cache="no-store")
        elif path.startswith("/dist/"):
            self._static(DASH_ROOT, path.lstrip("/"), head=head)
        elif path == API_PREFIX + "/tools":
            with _lock:
                self._send_json(200, _tools_payload(profile), head=head)
        else:
            self._send_json(404, {"detail": "Not Found"})

    def do_PUT(self) -> None:
        path, query = self._route_path()
        if path is None:
            self._send_json(404, {"detail": "Not Found"})
            return
        fault = self._fault(path)
        if fault:
            self._send_json(fault[0], fault[1])
            return
        m = _PUT_RE.match(path)
        if not m:
            self._send_json(404, {"detail": "Not Found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        raw = self.rfile.read(length) if length > 0 else b""
        enabled, error = _validate_toggle_body(raw)
        if error is not None:
            self._send_json(422, error)
            return
        code, obj = _handle_put(m.group(1), bool(m.group(2)), enabled, self._profile(query))
        self._send_json(code, obj)


def make_server(host: str, port: int, base_path: str = "") -> ThreadingHTTPServer:
    """Build the mock server (also used in-process by smoke_desktop.py on port 0)."""
    base = "/" + base_path.strip("/") if base_path.strip("/") else ""
    server = ThreadingHTTPServer((host, port), MockHandler)
    server.daemon_threads = True
    server.base_path = base
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Local mock host for the nextcloud-tools dashboard tab.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--base-path", default="",
                        help="serve every route under this prefix (e.g. /bp) and prefix the harness URLs")
    args = parser.parse_args()
    server = make_server(args.host, args.port, args.base_path)
    base = server.base_path
    root = f"http://{args.host}:{args.port}{base}/"
    print(f"mock dashboard: {root}  (legacy)  {root}desktop  (Desktop SDK)")
    print(f"state: {STATE_FILE}")
    print("Ctrl-C to stop. Delete state.json to reset toggles.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
