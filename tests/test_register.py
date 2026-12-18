import logging
import re
from pathlib import Path

import nextcloud_tools as pkg
from nextcloud_tools import client


def test_registers_56_tools_under_nextcloud_toolset(fake_ctx):
    assert len(fake_ctx.tools) == 56
    assert {t["toolset"] for t in fake_ctx.tools.values()} == {"nextcloud"}
    for name, t in fake_ctx.tools.items():
        assert isinstance(t["schema"]["parameters"], dict), name
        assert t["schema"]["description"], name
        assert callable(t["handler"]), name
        assert t["check_fn"] is client.configured, name
        assert t["requires_env"] == ["NC_SERVER_URL", "NC_USER", "NC_APP_PASSWORD"], name


def test_registers_pre_and_post_tool_call_hooks(fake_ctx):
    assert [h[0] for h in fake_ctx.hooks] == ["pre_tool_call", "post_tool_call", "on_session_start"]


def test_manifest_provides_tools_matches_registered(fake_ctx):
    manifest = (Path(__file__).resolve().parent.parent / "plugin.yaml").read_text()
    provided = set(re.findall(r"^  - (nc_\w+)$", manifest, re.M))
    assert len(provided) == 56
    assert provided == set(fake_ctx.tools)
    assert "kind:" not in manifest  # only 5 valid kinds exist; omission = standalone
    req_block = manifest.split("optional_env:", 1)[0]  # rich entries under requires_env
    for var in ("NC_SERVER_URL", "NC_USER", "NC_APP_PASSWORD"):
        assert f"- name: {var}" in req_block
    # TALK_* fallback names are declared under optional_env (visible in install
    # prompts / `hermes plugins config`) but never gate the load
    assert "optional_env:" in manifest
    for var in ("TALK_SERVER_URL", "TALK_USER", "TALK_APP_PASSWORD"):
        assert f"- name: {var}" in manifest


def test_readme_documents_every_registered_tool(fake_ctx):
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text()
    missing = sorted(name for name in fake_ctx.tools if name not in readme)
    assert missing == []  # a new nc_* tool without a README row fails here
    assert not re.search(r"All \d+ tools", readme)  # no hardcoded tool count


def test_register_warns_when_plain_nc_ocs_is_ungated(caplog):
    import conftest

    with caplog.at_level(logging.WARNING, logger="nextcloud_tools"):
        conftest.make_caller(settings={"ungated_tools": ["nc_ocs"]})
    assert any("nc_ocs" in r.message and "ALL methods" in r.message for r in caplog.records)
    # a per-method entry (nc_ocs:GET) must not trigger the warning
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="nextcloud_tools"):
        conftest.make_caller(settings={"ungated_tools": ["nc_ocs:GET"]})
    assert not any("nc_ocs" in r.message for r in caplog.records)


def test_configured_gating(monkeypatch):
    for var in client.KNOWN_ENV:
        monkeypatch.delenv(var, raising=False)
    assert client.configured() is False
    monkeypatch.setenv("TALK_SERVER_URL", "https://nc.example")
    assert client.configured() is False
    monkeypatch.setenv("TALK_USER", "bot")
    assert client.configured() is False
    monkeypatch.setenv("TALK_APP_PASSWORD", "pw")
    assert client.configured() is True
    # NC_* spelling only (TALK_* absent) also satisfies gating
    for var in ("TALK_SERVER_URL", "TALK_USER", "TALK_APP_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NC_SERVER_URL", "https://nc.example")
    monkeypatch.setenv("NC_USER", "bot")
    monkeypatch.setenv("NC_APP_PASSWORD", "pw")
    assert client.configured() is True
    # both spellings set: still True
    monkeypatch.setenv("TALK_SERVER_URL", "https://talk.example")
    monkeypatch.setenv("TALK_USER", "talkbot")
    monkeypatch.setenv("TALK_APP_PASSWORD", "talkpw")
    assert client.configured() is True


def test_register_registers_host_redaction_patterns(monkeypatch):
    import conftest

    monkeypatch.setenv("NC_SERVER_URL", "https://nc.example")
    monkeypatch.setenv("NC_USER", "bot")
    monkeypatch.setenv("NC_APP_PASSWORD", "s3cret-pw")
    recorded = {}

    class CtxWithRedact(conftest.FakeCtx):
        def register_redaction_patterns(self, patterns):
            recorded["patterns"] = list(patterns)
            return len(patterns)

    ctx = CtxWithRedact()
    client.configure(ctx)
    pkg.register(ctx)
    pats = recorded.get("patterns", [])
    import base64 as b64
    import re as _re
    assert _re.escape("s3cret-pw") in pats
    assert _re.escape(b64.b64encode(b"bot:s3cret-pw").decode()) in pats
    assert len(ctx.tools) == 56


def test_register_host_redaction_best_effort_without_host_method():
    import conftest

    # FakeCtx has no register_redaction_patterns -> 0, never raises
    ctx = conftest.FakeCtx()
    client.configure(ctx)
    assert client.register_host_redaction(ctx) == 0
    pkg.register(ctx)  # must not raise
    assert len(ctx.tools) == 56


def test_register_is_idempotent_name_set():
    import conftest

    _ctx, _call = conftest.make_caller()
    assert len(_ctx.tools) == 56
    assert pkg.TOOLSET == "nextcloud"


def test_disabled_tools_skip_registration():
    import conftest

    # one tool disabled -> 55 registered, that tool absent, hook still registered
    ctx, _ = conftest.make_caller(settings={"disabled_tools": ["nc_file_delete"]})
    assert len(ctx.tools) == 55  # 56 registered minus nc_file_delete
    assert "nc_file_delete" not in ctx.tools
    assert "nc_file_list" in ctx.tools
    assert [h[0] for h in ctx.hooks] == ["pre_tool_call", "post_tool_call", "on_session_start"]
    assert client.settings()["disabled_tools"] == ["nc_file_delete"]

    # unknown names are ignored silently; non-list/None never raise
    ctx2, _ = conftest.make_caller(settings={"disabled_tools": ["nc_not_a_tool"]})
    assert len(ctx2.tools) == 56
    ctx3, _ = conftest.make_caller(settings={"disabled_tools": None})
    assert len(ctx3.tools) == 56
    assert client.settings()["disabled_tools"] == []

    # default (key absent) still registers all 56
    ctx4, _ = conftest.make_caller()
    assert len(ctx4.tools) == 56
    assert client.settings()["disabled_tools"] == []
