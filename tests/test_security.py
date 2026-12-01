"""Security: redaction, secret cache key, and argument/traversal rejection."""

import base64
import json

import httpx
import pytest

from nextcloud_tools import client


# --- client security: cache key covers password/timeout; redaction never leaks ---


def test_get_client_rebuilds_on_password_and_timeout_change(monkeypatch):
    from conftest import FakeCtx

    monkeypatch.setenv("TALK_SERVER_URL", "https://nc.example")
    monkeypatch.setenv("TALK_USER", "bot")
    monkeypatch.setenv("TALK_APP_PASSWORD", "pw-one")
    monkeypatch.setattr(client, "_CLIENT", None)
    monkeypatch.setattr(client, "_CLIENT_KEY", None)
    client.configure(FakeCtx())
    try:
        c1 = client.get_client()
        assert client.get_client() is c1  # same key -> cached
        assert client._CLIENT_KEY == ("https://nc.example", "bot", "pw-one", "", 30.0)
        monkeypatch.setenv("TALK_APP_PASSWORD", "pw-two")
        c2 = client.get_client()
        assert c2 is not c1 and client._CLIENT_KEY[2] == "pw-two"
        client.configure(FakeCtx({"request_timeout": 5.0}))
        c3 = client.get_client()
        assert c3 is not c2 and client._CLIENT_KEY[4] == 5.0
    finally:
        client.configure(FakeCtx())


def test_redact_strips_url_userinfo(nc):
    out = client.redact("connect to https://bot:s3cret-pw@nc.example/remote.php failed")
    assert out == "connect to https://***:***@nc.example/remote.php failed"
    assert "s3cret-pw" not in out and "bot" not in out


def test_redact_leaves_clean_urls_alone(nc):
    assert client.redact("https://nc.example/remote.php/x") == "https://nc.example/remote.php/x"


def test_redact_strips_urlencoded_password(nc, monkeypatch):
    monkeypatch.setenv("NC_APP_PASSWORD", "pw with space")
    out = client.redact("leak pw%20with%20space and pw with space")
    assert "pw%20with%20space" not in out and "pw with space" not in out
    assert out == "leak *** and ***"


def test_redact_never_raises_when_lookup_fails(monkeypatch):
    def boom(name):
        raise RuntimeError("secret scope down")

    monkeypatch.setattr(client, "_lookup", boom)
    out = client.redact("Authorization: Basic abc123")
    assert "abc123" not in out and "Authorization:" in out


def test_err_suppresses_message_if_redact_fails(monkeypatch):
    def boom(text):
        raise RuntimeError("scope down")

    monkeypatch.setattr(client, "redact", boom)
    res = json.loads(client.err("raw secret text"))
    assert res["ok"] is False and res["error"] == "internal error (message suppressed)"


# --- redaction through redact()/err() (moved from test_client) ---


def test_redaction_strips_password_b64_and_auth_header(nc):
    token = base64.b64encode(b"bot:s3cret-pw").decode()
    text = f"connect failed bot:s3cret-pw; Authorization: Basic {token}; Bearer {token}"
    out = client.redact(text)
    assert "s3cret-pw" not in out
    assert token not in out
    assert "Authorization: Basic ***" in out
    assert "Bearer ***" in out


def test_err_json_redacts_password(nc):
    res = json.loads(client.err("failed with s3cret-pw inside"))
    assert res["ok"] is False
    assert "s3cret-pw" not in res["error"]
    assert "***" in res["error"]


def test_redaction_strips_both_spellings(nc, monkeypatch):
    monkeypatch.setenv("NC_APP_PASSWORD", "nc-pw")
    assert client.redact("leak nc-pw and s3cret-pw") == "leak *** and ***"


# --- enc_path unit checks ---


def test_enc_path_rejects_dot_segments():
    for bad in ("..", "/..", "a/../b", "/a/./b", "%2e%2e", "a/%2e%2e/b"):
        with pytest.raises(client.NcError) as ei:
            client.enc_path(bad)
        assert ei.value.status == 400


def test_enc_path_clean_segments_unchanged():
    assert client.enc_path("/a b/c.txt") == "/a%20b/c.txt"
    assert client.enc_path("/") == "/"


# --- argument validation & traversal: rejected before any request (no HTTP call is made) ---
# status is asserted where the rejection is an NcError (wrapper adds status=400);
# plain client.err rejections carry no status field.

@pytest.mark.parametrize("tool,args,err,status", [
    # nc_file_unlock / nc_file_versions / nc_file_version_restore
    ("nc_file_unlock", {"path": "/a.txt", "file_id": "12/../../x"}, "file_id must be numeric", 400),
    ("nc_file_unlock", {"path": "/../x"}, "traversal", 400),
    ("nc_file_versions", {}, "path or file_id", None),
    ("nc_file_version_restore", {"path": "/a.txt"}, "version required", None),
    ("nc_file_version_restore", {"path": "/a.txt", "file_id": "42", "version": "../evil"}, "traversal", None),
    # path-only form: the version is validated BEFORE the path->oc:fileid PROPFIND
    ("nc_file_version_restore", {"path": "/a.txt", "version": "../evil"}, "traversal", None),
    # file_id given, but the path itself traverses: rejected before the MOVE
    ("nc_file_version_restore", {"path": "../x", "file_id": "42", "version": "1700000001"}, "traversal", None),
    # nc_file_put / nc_file_get / nc_file_copy
    ("nc_file_put", {"path": "/x.txt"}, "empty content", None),
    ("nc_file_put", {"path": "/x.txt", "content": ""}, "empty content", None),
    ("nc_file_get", {"path": "/a.txt", "max_bytes": -5}, "invalid max_bytes", None),
    ("nc_file_copy", {"source": "/../x.txt", "destination": "/y.txt"}, "traversal", 400),
    ("nc_file_copy", {"source": "/a.txt", "destination": "/a.txt"}, "same path", None),
    # nc_share_edit with no editable field
    ("nc_share_edit", {"id": 5}, "nothing to edit", None),
    # nc_cal_create datetime-shape validation
    ("nc_cal_create", {"calendar": "personal", "summary": "X", "start": "2026-11-20", "end": "2026-11-21"},
     "all_day", None),
    ("nc_cal_create", {"calendar": "personal", "summary": "X",
                       "start": "2026-11-16T09:00:00Z", "end": "2026-11-16T10:30:00+02:00"}, "offset style", None),
    # DAV path traversal through a files tool
    ("nc_file_get", {"path": "../../x"}, "traversal", 400),
    ("nc_file_get", {"path": "/a/./b"}, "traversal", 400),
    ("nc_file_get", {"path": "%2e%2e/x"}, "traversal", 400),
    # comments: file_id must be numeric
    ("nc_comment_list", {"file_id": "12/../../x"}, "file_id must be numeric", 400),
    # nc_ocs: plain, leading-slash, and percent-encoded traversal paths
    ("nc_ocs", {"path": "/apps/x"}, "traversal", None),
    ("nc_ocs", {"path": "apps/../secret"}, "traversal", None),
    ("nc_ocs", {"path": "a/../../b"}, "traversal", None),
    ("nc_ocs", {"path": ".."}, "traversal", None),
    ("nc_ocs", {"method": "GET", "path": "apps/%2e%2e%2f%2e%2e%2fstatus.php"}, "traversal", None),
    ("nc_ocs", {"method": "GET", "path": "apps/..%2fsecret"}, "traversal", None),
    ("nc_ocs", {"method": "GET", "path": "a%2f..%2fb"}, "traversal", None),
    # ... and the same rejection for every writable method
    ("nc_ocs", {"method": "POST", "path": "apps/../secret"}, "traversal", None),
    ("nc_ocs", {"method": "PUT", "path": "apps/../secret"}, "traversal", None),
    ("nc_ocs", {"method": "DELETE", "path": "apps/../secret"}, "traversal", None),
    ("nc_ocs", {"method": "PATCH", "path": "apps/../secret"}, "traversal", None),
])
def test_tool_args_rejected_before_any_request(nc, call, tool, args, err, status):
    nc.handler = lambda req: httpx.Response(500, text="must not be called")
    res = call(tool, args)
    assert res["ok"] is False and err in res["error"], (tool, args)
    if status is not None:
        assert res.get("status") == status, (tool, args)
    assert nc.requests == []  # rejection never becomes an HTTP request
