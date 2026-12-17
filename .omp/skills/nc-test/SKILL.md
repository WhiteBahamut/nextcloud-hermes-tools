---
name: nc-test
description: Runbook for writing, reviewing, and deduplicating tests in tests/ for nextcloud-hermes-tools — BDD naming, conftest fixtures, MockTransport-only, request assertions, read-back pairs, parametrize, verify commands
---

# Testing `nc_*` tools

Source of truth for the invariants: `AGENTS.md` → "Do this first" (verify commands) and
"Code best practices" → "BDD test cases". This runbook is the step-by-step procedure and
MUST NOT duplicate those rules.

## 1. Use the shared fixtures — never rebuild payloads
- MUST use the `nc` + `call` fixtures from `tests/conftest.py`: `nc` monkeypatches
  `client.get_client` to an `httpx.MockTransport` client that records every request in
  `nc.requests`; `call(name, args)` invokes a registered tool and returns the parsed dict.
- MUST build DAV/OCS payloads with the shared helpers `multistatus(...)`, `ocs_ok(...)`,
  `ocs_err(...)`, `put_get_state_handler(...)` from `conftest` (import them like
  `tests/test_search.py` does: `import conftest` / `from conftest import ocs_ok`).
- When a second test file needs the same payload, MUST move the builder into
  `tests/conftest.py` — MUST NOT copy it into each file.

## 2. Name and structure each test as a behavior spec
- Name MUST be `test_<subject>_<behavior>[_when_<condition>]`.
- Body MUST read arrange (Given) → act (When) → assert (Then); one behavior per test.
- MUST cover happy path + failure + boundary per tool; MUST parametrize near-duplicates
  with `@pytest.mark.parametrize` instead of copying test bodies.

## 3. MockTransport only — no real sockets
- Tests MUST use `httpx.MockTransport` only (via the `nc` fixture) and MUST NOT open real
  sockets. The `mock/` harness opens a real socket by design — it MUST NOT live under
  `tests/`.
- For retry tests MUST use the `retry_counter` fixture (patches the 0.5 s backoff out).

## 4. Assert on the requests, not just the result
- Behavior that shapes HTTP (method, path, order, headers, body) MUST be asserted on
  `nc.requests` via `nc.methods()` / `nc.find(method, path_part)`, in addition to the
  returned `{"ok": ...}` dict.
- Pre-request rejections (e.g. `..` segments, leading `/`) MUST assert `nc.requests == []`
  — the rejection happened before any request was sent.

## 5. Writes need the read-back pair
- Every write tool MUST have (a) a happy-path test proving the read-back verification ran
  and (b) a mismatch test returning `{"ok": false}` (pattern: `put_get_state_handler(state)`
  vs `put_get_state_handler({}, get_fallback="tampered")`, cf. `test_file_put_readback_*`).

## 6. Reviewing / deduplicating existing tests
- MUST scan for duplicated payload builders or near-duplicate bodies; extract the shared
  part into `conftest.py` or parametrize the test.
- MUST keep one behavior per test; a test asserting two unrelated behaviors MUST be split.

## 7. Verify before finishing
- MUST run from the repo root:
  `.venv/bin/python -m py_compile __init__.py src/*.py tests/*.py` and
  `.venv/bin/python -m pytest tests -q`. Both MUST pass.

Copy-paste skeletons (happy path, traversal rejection, write read-back pair, OCS error):
`references/test-templates.py`.
