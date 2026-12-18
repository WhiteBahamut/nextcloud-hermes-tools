"""Smoke check for the mock harness — stdlib only, CI-safe.

Starts mock_server in-process on an ephemeral port (127.0.0.1:0), fetches the
harness assets and exercises the plugin API exactly the way the UIs do, including
the live host's error semantics (400 unknown tool, 422 body validation, lax bool
coercion), ?profile= scoping, fault injection, static ETag/HEAD/304, the 404 shape,
and a second --base-path instance. Asserts status codes and JSON shapes, restores
mock/state.json (and .bak) exactly as found, then shuts the servers down in-process.
No stray listeners: shutdown() + server_close() + thread join in a finally.

Run:  python3 mock/smoke_desktop.py     (exit 0 on success)
Not part of the pytest suite (which is httpx.MockTransport-only).
"""

from __future__ import annotations

import json
import re
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

MOCK_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(MOCK_ROOT))

import mock_server  # noqa: E402

API = "/api/plugins/nextcloud-tools"

_failures: list[str] = []

# The GUARANTEED-COMPILED host utility classes (the host's Tailwind build only
# emits tokens its own source uses) — one literal token per line.
HOST_CLASSES = (MOCK_ROOT / "host_classes.txt").read_text(encoding="utf-8").split()

# A style= value must be a var(--…) / color-mix() / calc() reference, or a plain
# layout value (lengths, keywords, grid templates) — never a color literal.
_STYLE_STR = re.compile(
    r"^(var\(--[a-z0-9-]+\)"
    r"|color-mix\(in srgb, var\(--[a-z0-9-]+\) [0-9]+%, transparent\)"
    r"|calc\(.*\)"
    r"|[0-9][0-9.]*(rem|px|%)?( .*)?"
    r"|[a-z]+( [a-z]+)*)$"
)


def _allowed_class(token: str) -> bool:
    """Literal allowlist entry, or a 'prefix-*' entry (e.g. sm:grid-cols-*)."""
    if token in HOST_CLASSES:
        return True
    return any(e.endswith("*") and token.startswith(e[:-1]) for e in HOST_CLASSES)


def _const_section(js: str) -> str:
    """The style-const block: class string consts + style object consts."""
    return js[js.index("const ROOT ="):js.index("const FALLBACK_ATOM")]


def _class_tokens(js: str) -> set:
    """Every class token used in a className:/cn(...) string literal, plus the
    string consts (const NAME = '…') in the style-const section."""
    tokens: set = set()
    for m in re.finditer(r"=\s*'([^']*)'", _const_section(js)):
        tokens.update(m.group(1).split())
    for m in re.finditer(r"className:", js):
        i = m.end()
        depth = 0
        expr: list = []
        while i < len(js):
            ch = js[i]
            if depth == 0 and ch in ",\n":
                break
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            expr.append(ch)
            i += 1
        for s in re.finditer(r"'([^']*)'", "".join(expr)):
            tokens.update(s.group(1).split())
    return tokens


def _style_regions(js: str) -> list:
    """Every style: expression (ternaries included) plus the style object consts."""
    regions: list = []
    for m in re.finditer(r"\bstyle:", js):
        i = m.end()
        depth = 0
        buf: list = []
        while i < len(js):
            ch = js[i]
            if depth == 0 and ch in ",\n":
                break
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                if depth == 0:
                    break
                depth -= 1
            buf.append(ch)
            i += 1
        regions.append("".join(buf))
    for m in re.finditer(r"const [A-Z_]+ = (\{[^{}]*\})", _const_section(js)):
        regions.append(m.group(1))
    return regions


def _style_violation(region: str) -> str:
    if re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", region):
        return "color literal in style block"
    for s in re.finditer(r"'([^']*)'", region):
        if not _STYLE_STR.match(s.group(1)):
            return "unexpected style value: " + s.group(1)
    return ""


def check(label: str, cond: bool, extra: str = "") -> None:
    status = "ok" if cond else "FAIL"
    print(f"  [{status}] {label}" + (f" — {extra}" if extra else ""))
    if not cond:
        _failures.append(label)


def fetch(base: str, path: str, method: str = "GET", body=None, raw_body: bytes | None = None,
          headers: dict | None = None):
    """-> (status, body_bytes, headers). 3xx/4xx/5xx come back as (code, body, headers)."""
    if raw_body is not None:
        data = raw_body
    elif body is not None:
        data = json.dumps(body).encode("utf-8")
    else:
        data = None
    hdrs = dict(headers or {})
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(base + path, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def set_simulate(value) -> None:
    """Flip the mock-only fault-injection switch in state.json (read fresh per request)."""
    state = mock_server._load_state()
    state["simulate"] = value
    mock_server._save_state(state)


def start(server) -> tuple:
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return f"http://127.0.0.1:{port}", thread


def stop(server, thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def main() -> int:
    # snapshot runtime state so the smoke leaves mock/state.json (+ .bak) as it found them
    saved: dict = {}
    for name in ("state.json", "state.json.bak"):
        p = MOCK_ROOT / name
        saved[name] = p.read_bytes() if p.exists() else None
    lock_existed = (MOCK_ROOT / "state.json.lock").exists()

    server = mock_server.make_server("127.0.0.1", 0)  # ephemeral port
    base, thread = start(server)
    try:
        print(f"smoke: mock server on {base}")

        # --- harness assets ---
        code, raw, _ = fetch(base, "/desktop")
        text = raw.decode("utf-8", "replace")
        check("GET /desktop -> 200 html", code == 200 and "<html" in text.lower())
        check("/desktop has import map for @hermes/plugin-sdk (./-relative, base-resolved)",
              '"@hermes/plugin-sdk": "./mock/desktop_sdk_flat.js"' in text)
        check("/desktop loads the real desktop/plugin.js", 'import("./desktop/plugin.js")' in text)
        check("/desktop gets <base href=\"/\"> + __MOCK_BASE__/__MOCK_PROFILES__ injected",
              '<base href="/">' in text and "window.__MOCK_BASE__ = \"\";" in text
              and "window.__MOCK_PROFILES__" in text)
        check("/desktop defines no phantom --ui-* token aliases (real names only)",
              re.search(r"--ui-(?:text|card|muted|border|danger|warning|radius|font-mono)\s*:", text) is None
              and "--ui-text-primary:" in text and "--ui-stroke-secondary:" in text
              and "--dt-destructive:" in text and "--ui-status-warning:" in text)

        code, raw, _ = fetch(base, "/desktop/plugin.js")
        js = raw.decode("utf-8", "replace")
        check("GET /desktop/plugin.js -> 200, real plugin file",
              code == 200 and "@hermes/plugin-sdk" in js and "ROUTES_AREA" in js)
        check("plugin.js imports cn as a flat named SDK export",
              re.search(r"import\s*\{[^}]*\bcn\b", js, re.S) is not None)
        bad_classes = sorted(t for t in _class_tokens(js) if not _allowed_class(t))
        check("plugin.js className tokens are all guaranteed-compiled (mock/host_classes.txt)",
              not bad_classes, ", ".join(bad_classes[:8]))
        bad_styles = [v for r in _style_regions(js) if (v := _style_violation(r))]
        check("plugin.js style= blocks use only var(--…)/color-mix()/calc()/layout values (no #hex, no rgb()",
              not bad_styles, "; ".join(bad_styles[:3]))
        check("plugin.js reads host.state.viewport (responsive layout)",
              "host.state.viewport" in js)
        check("plugin.js references no phantom --ui-* token names",
              re.search(r"--ui-(?:text|card|muted|border|danger|warning|radius|font-mono)(?![a-z0-9-])", js) is None)
        check("plugin.js has no color literals", re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(", js) is None)

        for asset in ("/mock/desktop_sdk_flat.js", "/mock/react.js", "/mock/jsx-runtime.js"):
            code, raw, _ = fetch(base, asset)
            check(f"GET {asset} -> 200 js", code == 200 and "export" in raw.decode("utf-8", "replace"))
        code, raw, _ = fetch(base, "/mock/desktop_sdk_flat.js")
        sdk = raw.decode("utf-8", "replace")
        for export_name in ("useQuery", "useMutation", "queryClient", "useValue", "makePluginCtx",
                            "ROUTES_AREA", "SIDEBAR_NAV_AREA", "host", "cn", "Button", "Badge", "Switch",
                            "Input", "SearchField", "Skeleton", "Checkbox"):
            check(f"desktop_sdk_flat.js exports {export_name}", export_name in sdk)
        check("desktop_sdk_flat.js rest() sends ?profile=", "?profile=" in sdk)

        # --- legacy harness still served ---
        for asset in ("/", "/mock-sdk.js", "/dist/index.js", "/dist/style.css", "/manifest.json"):
            code, _, _ = fetch(base, asset)
            check(f"legacy GET {asset} -> 200", code == 200)

        # --- plugin API: exactly what ctx.rest calls ---
        code, raw, _ = fetch(base, API + "/tools")
        payload = json.loads(raw)
        tools = payload.get("tools", [])
        check("GET /api/plugins/nextcloud-tools/tools -> 200 with tools",
              code == 200 and isinstance(tools, list) and len(tools) > 0, f"{len(tools)} tools")
        if tools:
            t0 = tools[0]
            check("tool entry shape {name, gate, enabled, guarded, description, parameters, endpoint, returns, example, errors}",
                  all(k in t0 for k in ("name", "gate", "enabled", "guarded", "description", "parameters",
                                         "endpoint", "returns", "example", "errors")))

        name = next((t["name"] for t in tools if t["name"] != "nc_file_list"), "nc_file_list")
        before = next((t for t in tools if t["name"] == name), None)

        code, raw, _ = fetch(base, f"{API}/tools/{name}", method="PUT",
                             body={"enabled": not (before and before["enabled"])})
        body = json.loads(raw)
        check(f"PUT /tools/{name} -> 200 ok:true", code == 200 and body.get("ok") is True and "disabled_tools" in body)

        code, raw, _ = fetch(base, f"{API}/tools/{name}/guardrails", method="PUT", body={"enabled": False})
        body = json.loads(raw)
        check(f"PUT /tools/{name}/guardrails -> 200 ok:true",
              code == 200 and body.get("ok") is True and "ungated_tools" in body)

        code, raw, _ = fetch(base, API + "/tools")
        after = next((t for t in json.loads(raw)["tools"] if t["name"] == name), {})
        check("GET after PUTs reflects the toggles",
              after.get("enabled") is (not (before and before["enabled"])) and after.get("guarded") is False)

        # --- status-code parity with the live host ---
        code, raw, _ = fetch(base, f"{API}/tools/foo_bar", method="PUT", body={"enabled": True})
        check("PUT /tools/foo_bar (non-nc_ unknown) -> 400 with exact detail",
              code == 400 and json.loads(raw).get("detail") == "unknown nc_* tool: 'foo_bar'",
              json.loads(raw).get("detail", ""))

        code, raw, _ = fetch(base, f"{API}/tools/nc_file_list", method="PUT", body={"enabled": "maybe"})
        detail = json.loads(raw).get("detail")
        check("PUT {\"enabled\": \"maybe\"} -> 422, detail is a pydantic-style list",
              code == 422 and isinstance(detail, list) and detail
              and detail[0].get("type") == "bool_parsing" and detail[0].get("loc") == ["body", "enabled"],
              str(detail)[:120])

        code, raw, _ = fetch(base, f"{API}/tools/nc_file_list", method="PUT", body={})
        check("PUT {} (missing enabled) -> 422", code == 422 and isinstance(json.loads(raw).get("detail"), list))

        code, raw, _ = fetch(base, f"{API}/tools/nc_file_list", method="PUT", raw_body=b'{"enabled": ')
        detail = json.loads(raw).get("detail")
        check("PUT malformed JSON -> 422, detail list loc ['body', <pos>]",
              code == 422 and isinstance(detail, list) and detail and detail[0].get("loc", [None])[0] == "body")

        code, raw, _ = fetch(base, f"{API}/tools/nc_file_list", method="PUT", body={"enabled": "true"})
        check("PUT {\"enabled\": \"true\"} (lax coercion) -> 200 ok:true",
              code == 200 and json.loads(raw).get("ok") is True)

        code, raw, _ = fetch(base, f"{API}/tools/nc_no_such_tool", method="PUT", body={"enabled": True})
        check("PUT unknown nc_* tool -> 400 detail", code == 400 and "detail" in json.loads(raw))

        # --- per-profile state + ?profile= ---
        code, raw, _ = fetch(base, f"{API}/tools/nc_file_list?profile=pia-local",
                             method="PUT", body={"enabled": False})
        check("PUT /tools/nc_file_list?profile=pia-local -> 200", code == 200 and json.loads(raw).get("ok") is True)
        code, raw, _ = fetch(base, f"{API}/tools?profile=default")
        t_default = next((t for t in json.loads(raw)["tools"] if t["name"] == "nc_file_list"), {})
        code, raw, _ = fetch(base, f"{API}/tools?profile=pia-local")
        t_pia = next((t for t in json.loads(raw)["tools"] if t["name"] == "nc_file_list"), {})
        check("?profile= scoping: pia-local toggle absent from default, present in pia-local",
              t_default.get("enabled") is True and t_pia.get("enabled") is False)

        # --- fault injection (mock-only "simulate" switch) ---
        for sim, want_code, want_detail in (
            ("disabled", 404, "Plugin not found"),
            ("managed", 403, None),
            ("unauth", 401, "Not authenticated"),
        ):
            set_simulate(sim)
            code, raw, _ = fetch(base, API + "/tools")
            body = json.loads(raw)
            ok = code == want_code and (want_detail is None or body.get("detail") == want_detail)
            code2, raw2, _ = fetch(base, f"{API}/tools/nc_file_list", method="PUT", body={"enabled": True})
            ok = ok and code2 == want_code
            check(f"simulate={sim!r} -> {want_code} on GET and PUT", ok, str(body)[:80])
        set_simulate(None)
        code, raw, _ = fetch(base, API + "/tools")
        check("simulate reset -> GET /tools 200 again", code == 200)

        # --- transport niceties ---
        code, raw, hdrs = fetch(base, "/", method="HEAD")
        etag = hdrs.get("ETag", "")
        check("HEAD / -> 200, empty body, ETag present", code == 200 and raw == b"" and bool(etag), etag)
        code, raw, hdrs = fetch(base, "/", headers={"If-None-Match": etag})
        check("GET / with If-None-Match -> 304 empty body", code == 304 and raw == b"")
        code, raw, _ = fetch(base, "/nope")
        check("GET /nope -> 404 {\"detail\": \"Not Found\"}",
              code == 404 and json.loads(raw).get("detail") == "Not Found")
        code, raw, _ = fetch(base, f"{API}/nope", method="PUT", body={"enabled": True})
        check("PUT unknown /api route -> 404 {\"detail\": \"Not Found\"}",
              code == 404 and json.loads(raw).get("detail") == "Not Found")
    finally:
        stop(server, thread)
        # restore state.json / state.json.bak byte-for-byte
        for name, blob in saved.items():
            p = MOCK_ROOT / name
            if blob is None:
                p.unlink(missing_ok=True)
            else:
                p.write_bytes(blob)
        if not lock_existed:
            (MOCK_ROOT / "state.json.lock").unlink(missing_ok=True)

    # --- second instance under --base-path /bp ---
    bp_server = mock_server.make_server("127.0.0.1", 0, base_path="/bp")
    bp_base, bp_thread = start(bp_server)
    try:
        code, raw, _ = fetch(bp_base, "/bp/")
        check("base-path: GET /bp/ -> 200 html with <base href=\"/bp/\"> + __MOCK_BASE__=\"/bp\"",
              code == 200 and b'<base href="/bp/">' in raw and b'window.__MOCK_BASE__ = "/bp"' in raw)
        code, raw, _ = fetch(bp_base, "/bp/api/plugins/nextcloud-tools/tools")
        check("base-path: GET /bp/api/.../tools -> 200 with tools",
              code == 200 and len(json.loads(raw).get("tools", [])) > 0)
        code, raw, _ = fetch(bp_base, "/api/plugins/nextcloud-tools/tools")
        check("base-path: route outside the prefix -> 404 Not Found",
              code == 404 and json.loads(raw).get("detail") == "Not Found")
        code, raw, _ = fetch(bp_base, "/bp/nope")
        check("base-path: GET /bp/nope -> 404 Not Found",
              code == 404 and json.loads(raw).get("detail") == "Not Found")
    finally:
        stop(bp_server, bp_thread)

    if _failures:
        print(f"SMOKE FAILED: {len(_failures)} check(s): {', '.join(_failures)}")
        return 1
    print("SMOKE OK — all checks passed, server shut down cleanly, state restored")
    return 0


if __name__ == "__main__":
    sys.exit(main())
