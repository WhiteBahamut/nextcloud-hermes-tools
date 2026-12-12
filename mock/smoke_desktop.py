"""Smoke check for the Desktop Plugin SDK mock harness — stdlib only, CI-safe.

Starts mock_server in-process on an ephemeral port (127.0.0.1:0), fetches the
new harness assets and exercises the plugin API exactly the way the new UI
does (GET /tools, then one PUT on /tools/{name} and one on .../guardrails),
asserts status codes and JSON shapes, then shuts the server down in-process.
No stray listeners: shutdown() + server_close() + thread join in a finally.

Run:  python3 mock/smoke_desktop.py     (exit 0 on success)
Not part of the pytest suite (which is httpx.MockTransport-only).
"""

from __future__ import annotations

import json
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


def check(label: str, cond: bool, extra: str = "") -> None:
    status = "ok" if cond else "FAIL"
    print(f"  [{status}] {label}" + (f" — {extra}" if extra else ""))
    if not cond:
        _failures.append(label)


def fetch(base: str, path: str, method: str = "GET", body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
            return r.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def main() -> int:
    server = mock_server.make_server("127.0.0.1", 0)  # ephemeral port
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    try:
        print(f"smoke: mock server on {base}")

        # --- new harness assets ---
        code, raw = fetch(base, "/desktop")
        text = raw.decode("utf-8", "replace")
        check("GET /desktop -> 200 html", code == 200 and "<html" in text.lower())
        check("/desktop has import map for @hermes/plugin-sdk", '"@hermes/plugin-sdk": "/mock/desktop_sdk_flat.js"' in text)
        check("/desktop loads the real /desktop/plugin.js", 'import("/desktop/plugin.js")' in text)

        code, raw = fetch(base, "/desktop/plugin.js")
        js = raw.decode("utf-8", "replace")
        check("GET /desktop/plugin.js -> 200, real plugin file", code == 200 and "@hermes/plugin-sdk" in js and "ROUTES_AREA" in js)

        for asset in ("/mock/desktop_sdk_flat.js", "/mock/react.js", "/mock/jsx-runtime.js"):
            code, raw = fetch(base, asset)
            check(f"GET {asset} -> 200 js", code == 200 and "export" in raw.decode("utf-8", "replace"))
        code, raw = fetch(base, "/mock/desktop_sdk_flat.js")
        sdk = raw.decode("utf-8", "replace")
        for export_name in ("useQuery", "useMutation", "queryClient", "useValue", "makePluginCtx", "ROUTES_AREA", "SIDEBAR_NAV_AREA", "host", "Button", "Badge", "Switch", "Input", "SearchField", "Skeleton", "Checkbox"):
            check(f"desktop_sdk_flat.js exports {export_name}", export_name in sdk)

        # --- legacy harness still served ---
        for asset in ("/", "/mock-sdk.js", "/dist/index.js", "/dist/style.css", "/manifest.json"):
            code, _ = fetch(base, asset)
            check(f"legacy GET {asset} -> 200", code == 200)

        # --- plugin API: exactly what ctx.rest calls ---
        code, raw = fetch(base, API + "/tools")
        payload = json.loads(raw)
        tools = payload.get("tools", [])
        check("GET /api/plugins/nextcloud-tools/tools -> 200 with tools", code == 200 and isinstance(tools, list) and len(tools) > 0,
              f"{len(tools)} tools")
        if tools:
            t0 = tools[0]
            check("tool entry shape {name, gate, enabled, guarded, description, parameters}",
                  all(k in t0 for k in ("name", "gate", "enabled", "guarded", "description", "parameters")))

        name = tools[0]["name"] if tools else "nc_file_list"
        before = next((t for t in tools if t["name"] == name), None)

        code, raw = fetch(base, f"{API}/tools/{name}", method="PUT", body={"enabled": not (before and before["enabled"])})
        body = json.loads(raw)
        check(f"PUT /tools/{name} -> 200 ok:true", code == 200 and body.get("ok") is True and "disabled_tools" in body)

        code, raw = fetch(base, f"{API}/tools/{name}/guardrails", method="PUT", body={"enabled": False})
        body = json.loads(raw)
        check(f"PUT /tools/{name}/guardrails -> 200 ok:true", code == 200 and body.get("ok") is True and "ungated_tools" in body)

        code, raw = fetch(base, API + "/tools")
        after = next((t for t in json.loads(raw)["tools"] if t["name"] == name), {})
        check("GET after PUTs reflects the toggles",
              after.get("enabled") is (not (before and before["enabled"])) and after.get("guarded") is False)

        code, raw = fetch(base, f"{API}/tools/nc_no_such_tool", method="PUT", body={"enabled": True})
        check("PUT unknown tool -> 400 detail", code == 400 and "detail" in json.loads(raw))

        # restore the toggle so the smoke leaves mock/state.json as it found it
        if before is not None:
            fetch(base, f"{API}/tools/{name}", method="PUT", body={"enabled": before["enabled"]})
            fetch(base, f"{API}/tools/{name}/guardrails", method="PUT", body={"enabled": before["guarded"]})
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    if _failures:
        print(f"SMOKE FAILED: {len(_failures)} check(s): {', '.join(_failures)}")
        return 1
    print("SMOKE OK — all checks passed, server shut down cleanly")
    return 0


if __name__ == "__main__":
    sys.exit(main())
