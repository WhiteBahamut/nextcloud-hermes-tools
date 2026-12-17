#!/usr/bin/env python3
"""Guard the import surface and export shape of ``desktop/plugin.js``.

Stdlib-only, offline, deterministic. Scans the REAL ``desktop/plugin.js`` (located by
walking up from this file to the repo root, the directory containing ``AGENTS.md``) and
fails on:

  1. any import specifier outside the allowlist
     ``{"@hermes/plugin-sdk", "react", "react/jsx-runtime"}``;
  2. a namespace import of the SDK (``import * as ui from '@hermes/plugin-sdk'``) or a
     named import binding literally named ``ui`` — the ui kit MUST be imported as flat
     named exports (``Badge as UiBadge``, …); the ``ui.`` namespace broke the page once
     (fix commit f00ed48);
  3. a missing or malformed default export — MUST be ``export default { ... }`` carrying
     both ``id`` and ``register``.

Usage: ``python3 .omp/skills/nc-desktop-page/scripts/check_desktop_imports.py``
Exit 0 with one ``ok`` line per check; exit 1 listing every failure.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ALLOWLIST = {"@hermes/plugin-sdk", "react", "react/jsx-runtime"}
SDK = "@hermes/plugin-sdk"

IMPORT_RE = re.compile(
    r"""^\s*import\s+(?P<clause>[^'"]*?)\s*from\s*['"](?P<spec>[^'"]+)['"]"""
    r"""|\s*import\s*['"](?P<bare>[^'"]+)['"]""",
    re.MULTILINE,
)
EXPORT_DEFAULT_RE = re.compile(r"export\s+default\s*\{(?P<body>[^}]*)\}", re.DOTALL)


def repo_root() -> Path:
    """Walk up from this file to the directory containing ``AGENTS.md``."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "AGENTS.md").is_file():
            return parent
    raise SystemExit("repo root (dir containing AGENTS.md) not found")


def find_imports(source: str) -> list[tuple[int, str, str]]:
    """Return (line_no, clause, specifier) for every import statement in ``source``."""
    found: list[tuple[int, str, str]] = []
    for m in IMPORT_RE.finditer(source):
        spec = m.group("spec") or m.group("bare") or ""
        clause = (m.group("clause") or "").strip()
        line_no = source.count("\n", 0, m.start()) + 1
        found.append((line_no, clause, spec))
    return found


def check(source: str) -> list[str]:
    """Run all checks on ``source``; return a list of failure messages (empty = pass)."""
    failures: list[str] = []
    for line_no, clause, spec in find_imports(source):
        if spec not in ALLOWLIST:
            failures.append(f"line {line_no}: import specifier {spec!r} is not in the allowlist {sorted(ALLOWLIST)}")
            continue
        if spec == SDK:
            if clause.startswith("*"):
                failures.append(
                    f"line {line_no}: namespace import {clause!r} of the SDK is forbidden — "
                    "use flat named exports (e.g. 'Badge as UiBadge')"
                )
            for binding in re.findall(r"(\w+)\s*(?:,|$)", clause.strip("{}")):
                if binding == "ui":
                    failures.append(f"line {line_no}: named import 'ui' of the SDK is forbidden — use flat named exports")
    m = EXPORT_DEFAULT_RE.search(source)
    if m is None:
        failures.append("no 'export default { ... }' found — the plugin object MUST be the default export")
    else:
        body = m.group("body")
        if not re.search(r"\bid\b\s*:", body):
            failures.append("default export is missing 'id' (MUST be 'nextcloud-tools')")
        if not re.search(r"\bregister\b\s*[(:]", body):
            failures.append("default export is missing 'register'")
    return failures


def main() -> int:
    root = repo_root()
    plugin = root / "desktop" / "plugin.js"
    if not plugin.is_file():
        print(f"FAIL desktop/plugin.js not found at {plugin}", file=sys.stderr)
        return 1
    failures = check(plugin.read_text(encoding="utf-8"))
    imports = find_imports(plugin.read_text(encoding="utf-8"))
    print(f"ok: scanned {plugin.relative_to(root)} ({len(imports)} imports)")
    if failures:
        for f in failures:
            print(f"FAIL {f}", file=sys.stderr)
        return 1
    print("ok: all import specifiers in allowlist, SDK imported as flat named exports")
    print("ok: default export carries id + register")
    return 0


if __name__ == "__main__":
    sys.exit(main())
