"""Reference test skeletons for ``tests/test_<area>.py`` — copy, rename, adapt.

Not executed from this location: ``import conftest`` resolves only inside ``tests/``.
Every template follows AGENTS.md "BDD test cases": name =
``test_<subject>_<behavior>[_when_<condition>]``, body = arrange (Given) → act (When) →
assert (Then), one behavior per test. Real tool names/args from the current suite are
used so the templates are runnable once copied (``nc_file_list`` / ``nc_file_put`` /
``nc_search``).
"""

from __future__ import annotations

import pytest

from conftest import FILES_DAV, multistatus, ocs_err, ocs_ok, put_get_state_handler


def test_file_list_parses_multistatus_happy_path(nc, call):
    """Given a 207 multistatus, When nc_file_list runs, Then entries come back parsed."""
    nc.handler = lambda req: multistatus([
        (f"{FILES_DAV}/", '<d:resourcetype><d:collection/></d:resourcetype><oc:fileid>1</oc:fileid>'),
        (f"{FILES_DAV}/a%20b.txt", '<d:resourcetype/><d:getcontentlength>5</d:getcontentlength>'),
    ])
    res = call("nc_file_list", {"path": "/"})
    assert res["ok"] and res["count"] == 1  # the folder itself is not counted
    assert nc.requests[0].method == "PROPFIND"
    assert nc.requests[0].headers["Depth"] == "1"  # explicit Depth per PROPFIND
    assert res["entries"][0]["name"] == "a b.txt"  # href URL-decoded


@pytest.mark.parametrize("bad", ["../etc", "/abs", "a/../b"])
def test_file_list_rejects_traversal_before_any_request(nc, call, bad: str):
    """Given a traversing path, When the tool runs, Then it fails and no request was sent."""
    res = call("nc_file_list", {"path": bad})
    assert res["ok"] is False
    assert nc.requests == []


def test_file_put_readback_ok(nc, call):
    """Given a stateful DAV mock, When nc_file_put writes, Then PUT+GET both happened."""
    state: dict[str, str] = {}
    nc.handler = put_get_state_handler(state)
    res = call("nc_file_put", {"path": "/a.txt", "content": "hi"})
    assert res["ok"] is True
    assert nc.find("PUT", "/a.txt")
    assert nc.find("GET", "/a.txt")  # read-back verification ran


def test_file_put_readback_mismatch_fails(nc, call):
    """Given a server returning tampered bytes, When nc_file_put writes, Then ok=false."""
    nc.handler = put_get_state_handler({}, get_fallback="tampered")
    res = call("nc_file_put", {"path": "/a.txt", "content": "hi"})
    assert res["ok"] is False


def test_search_provider_failure_isolated(nc, call):
    """Given one provider failing, When nc_search runs, Then ok with a per-provider error."""
    def h(req):
        if "search/providers/files/" in req.url.path:
            return ocs_ok([{"id": "1", "name": "a.txt", "link": "https://nc.example/f/1"}])
        return ocs_err(404, "provider not installed on this server")

    nc.handler = h
    res = call("nc_search", {"term": "a", "providers": ["files", "deck"], "limit": 5})
    assert res["ok"] and res["count"] == 2
    by_provider = {r["provider"]: r for r in res["results"]}
    assert by_provider["files"]["name"] == "a.txt"
    assert "error" in by_provider["deck"]  # whole call still ok
