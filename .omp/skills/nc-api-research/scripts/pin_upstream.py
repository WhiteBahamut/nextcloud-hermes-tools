#!/usr/bin/env python3
"""Manage pinned upstream sources (``upstream_pins.json``) with a sha256 lock.

Determinism mechanism for offline API validation: every pin is content-addressed by
sha256 in ``upstream_lock.json`` and cached under ``.cache/upstream/``. With an intact
cache + lock the default mode performs NO network access and rewrites nothing, so
repeated runs are byte-identical. Network is needed only when a pin is missing from the
cache or the lock does not match yet.

Usage (run from this directory, or pass --dir <dir>; paths default to this file's dir):

    python3 pin_upstream.py                # verify/fill cache against the lock
    python3 pin_upstream.py --update-lock  # re-download every pin, rewrite the lock
    python3 pin_upstream.py --offline      # no network; fail if cache+lock incomplete

Exit 0 iff every pin is cached and lock-consistent. A fetch URL that 404s fails with the
URL — fix by updating the pin in upstream_pins.json, never by guessing a new path
inside a check script. A pin whose fetched bytes differ from the lock in default mode
fails loudly naming the pin: that is the releases-feed tripwire — upstream moved, accept
the new bytes ONLY via a deliberate --update-lock.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PINS_FILE = HERE / "upstream_pins.json"
LOCK_FILE = HERE / "upstream_lock.json"
CACHE = HERE / ".cache" / "upstream"
UA = {"User-Agent": "nc-api-research-pin_upstream/1.0 (pinned offline validation)"}
TIMEOUT = 60


def sha256_hex(data: bytes) -> str:
    """Hex sha256 of ``data``."""
    return hashlib.sha256(data).hexdigest()


def load_json(path: Path) -> dict:
    """Parse a JSON file; a missing file yields an empty dict."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def fetch(url: str) -> bytes:
    """Download ``url`` with the pinned user agent."""
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.read()


def write_lock(pins: dict[str, dict], lock: dict) -> None:
    """Rewrite ``upstream_lock.json`` with sorted pins, preserving the pins comment."""
    body = {
        "comment": load_json(PINS_FILE).get("comment", ""),
        "pins": {name: lock["pins"][name] for name in sorted(lock["pins"])},
    }
    LOCK_FILE.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--update-lock", action="store_true", help="re-download all pins, rewrite the lock")
    ap.add_argument("--offline", action="store_true", help="no network; require cache+lock to match")
    args = ap.parse_args()

    pins: dict[str, dict] = load_json(PINS_FILE).get("pins", {})
    lock: dict = load_json(LOCK_FILE)
    lock.setdefault("pins", {})
    lock["pins"] = {k: v for k, v in lock["pins"].items() if k in pins}  # prune removed pins
    CACHE.mkdir(parents=True, exist_ok=True)
    for stale in CACHE.iterdir():  # prune cache files of removed pins
        if stale.is_file() and stale.name not in pins:
            stale.unlink()

    failures: list[str] = []
    lock_changed = False
    for name in sorted(pins):
        url = pins[name]["url"]
        cache_file = CACHE / name
        want = lock["pins"].get(name)

        data: bytes | None = None
        if cache_file.is_file():
            data = cache_file.read_bytes()
            if want is not None and sha256_hex(data) != want["sha256"]:
                data = None  # cache does not match the lock -> refetch (or fail offline)
        if data is None:
            if args.offline:
                failures.append(f"{name}: not in cache or lock-mismatched, --offline forbids network ({url})")
                continue
            try:
                data = fetch(url)
            except (urllib.error.URLError, OSError) as exc:
                failures.append(f"{name}: fetch failed for {url}: {exc}")
                continue
            cache_file.write_bytes(data)

        digest = sha256_hex(data)
        if want is not None and (digest != want["sha256"] or want.get("bytes") != len(data)):
            if args.update_lock:
                lock_changed = True
            else:
                failures.append(
                    f"{name}: fetched bytes differ from lock (sha256 {digest[:12]}…, {url}) "
                    f"— upstream changed; re-run the nc-compat-* skills and accept via --update-lock"
                )
                continue
        lock["pins"][name] = {"url": url, "sha256": digest, "bytes": len(data)}
        lock_changed = True if args.update_lock else lock_changed

    if args.update_lock:
        write_lock(pins, lock)
        print(f"lock updated: {len(lock['pins'])} pins")
    if failures:
        for f in failures:
            print(f"FAIL {f}", file=sys.stderr)
        return 1
    print(f"ok: {len(pins)} pins cached and lock-consistent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
