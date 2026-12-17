import re
from pathlib import Path

import pytest

from nextcloud_tools import dashboard_store, schemas


def test_list_tool_names_returns_56_in_manifest_order():
    names = dashboard_store.list_tool_names()
    assert len(names) == 56
    assert names[0] == "nc_file_list"
    assert names[-1] == "nc_file_version_restore"
    assert all(n.startswith("nc_") for n in names)


@pytest.mark.parametrize("getter,key", [
    (dashboard_store.get_disabled_tools, "disabled_tools"),
    (dashboard_store.get_ungated_tools, "ungated_tools"),
])
def test_get_tools_tolerates_missing_or_wrong_typed_sections(getter, key):
    assert getter({}) == []
    assert getter({"plugins": None}) == []
    assert getter({"plugins": {"entries": None}}) == []
    cfg = {"plugins": {"entries": {"nextcloud-tools": {"settings": None}}}}
    assert getter(cfg) == []
    cfg = {"plugins": {"entries": {"nextcloud-tools": {"settings": {key: "oops"}}}}}
    assert getter(cfg) == []


@pytest.mark.parametrize("getter,key,sample", [
    (dashboard_store.get_disabled_tools, "disabled_tools", "nc_file_delete"),
    (dashboard_store.get_ungated_tools, "ungated_tools", "nc_file_put"),
])
def test_get_tools_reads_nested_list(getter, key, sample):
    cfg = {"plugins": {"entries": {"nextcloud-tools": {"settings": {key: [sample]}}}}}
    assert getter(cfg) == [sample]


@pytest.mark.parametrize("setter,key,first", [
    (dashboard_store.set_tool_enabled, "disabled_tools", "nc_file_delete"),
    (dashboard_store.set_tool_guarded, "ungated_tools", "nc_file_put"),
])
def test_set_tool_flag_roundtrip_sorted_idempotent(setter, key, first):
    config = {}
    assert setter(config, first, False) == [first]
    assert config["plugins"]["entries"]["nextcloud-tools"]["settings"][key] == [first]
    # second call keeps the list sorted
    assert setter(config, "nc_cal_delete", False) == ["nc_cal_delete", first]
    # idempotent
    assert setter(config, "nc_cal_delete", False) == ["nc_cal_delete", first]
    # re-enabling removes
    assert setter(config, first, True) == ["nc_cal_delete"]
    assert setter(config, "nc_cal_delete", True) == []
    # enabling a never-disabled tool is a no-op
    assert setter(config, "nc_file_list", True) == []


@pytest.mark.parametrize("setter,key", [
    (dashboard_store.set_tool_enabled, "disabled_tools"),
    (dashboard_store.set_tool_guarded, "ungated_tools"),
])
def test_set_tool_flag_rejects_unknown_name_before_mutating(setter, key):
    config = {}
    with pytest.raises(ValueError):
        setter(config, "nc_not_a_tool", False)
    assert config == {}


@pytest.mark.parametrize("setter,key", [
    (dashboard_store.set_tool_enabled, "disabled_tools"),
    (dashboard_store.set_tool_guarded, "ungated_tools"),
])
def test_set_tool_flag_preserves_sibling_settings(setter, key):
    config = {
        "plugins": {
            "entries": {
                "nextcloud-tools": {"settings": {"max_results": 5, key: ["nc_ocs"]}}
            }
        }
    }
    assert setter(config, "nc_ocs", True) == []
    settings = config["plugins"]["entries"]["nextcloud-tools"]["settings"]
    assert settings["max_results"] == 5
    assert settings[key] == []


def test_classify_gate_static_labels():
    assert dashboard_store.classify_gate("nc_file_list") == "read"
    assert dashboard_store.classify_gate("nc_file_put") == "write"
    assert dashboard_store.classify_gate("nc_file_delete") == "destructive"
    assert dashboard_store.classify_gate("nc_comment_list") == "read"
    assert dashboard_store.classify_gate("nc_comment_add") == "write"
    assert dashboard_store.classify_gate("nc_comment_delete") == "destructive"
    assert dashboard_store.classify_gate("nc_ocs") == "mixed"


def test_classify_gate_covers_every_manifest_tool():
    mixed = {"nc_ocs"}
    for name in dashboard_store.list_tool_names():
        gate = dashboard_store.classify_gate(name)
        assert gate in ("read", "write", "destructive", "mixed"), name
        if name in mixed:
            assert gate == "mixed", name
        else:
            assert gate != "mixed", name


def test_tool_doc_known_tool_returns_live_schema():
    doc = dashboard_store.tool_doc("nc_file_put")
    assert doc["description"] == schemas.NC_FILE_PUT["description"]
    params = doc["parameters"]
    assert params is schemas.NC_FILE_PUT["parameters"]  # same object — no duplicated text
    assert params["type"] == "object"
    assert params["required"] == ["path"]
    assert set(params["properties"]) == {"path", "content", "content_base64", "content_type", "allow_empty"}


def test_tool_doc_merges_api_doc_fields_from_schemas_docs():
    doc = dashboard_store.tool_doc("nc_file_put")
    extra = schemas.DOCS["nc_file_put"]
    assert doc["endpoint"] == extra["endpoint"]
    assert doc["returns"] == extra["returns"]
    assert doc["example"] == extra["example"]
    assert doc["errors"] == extra["errors"]
    assert doc["endpoint"].startswith("PUT /remote.php/dav/")


def test_tool_doc_unknown_name_returns_empty_shape():
    assert dashboard_store.tool_doc("nc_not_a_tool") == {
        "description": "",
        "parameters": {"type": "object", "properties": {}, "required": []},
        "endpoint": "",
        "returns": "",
        "example": "",
        "errors": [],
    }


def test_tool_doc_covers_every_manifest_tool():
    checked = 0
    for name in dashboard_store.list_tool_names():
        doc = dashboard_store.tool_doc(name)
        assert isinstance(doc["description"], str) and doc["description"], name
        params = doc["parameters"]
        assert isinstance(params, dict) and isinstance(params.get("properties"), dict), name
        # the API-reference sections are present for every shipped tool
        assert doc["endpoint"] and doc["returns"] and doc["example"], name
        assert isinstance(doc["errors"], list), name
        checked += 1
    assert checked == 56  # guard against the sweep silently matching nothing


def test_plugin_api_writes_through_canonical_settings_writer():
    # plugin_api.py is host-only (fastapi / hermes_cli) and MUST NOT be imported here;
    # guard the write path statically instead: toggle writes MUST go through
    # hermes_cli.plugins_settings.save_plugin_settings (the ctx.set_config writer,
    # with managed-install / managed-key refusals), never a whole-config save_config.
    src = (Path(__file__).resolve().parent.parent / "dashboard" / "plugin_api.py").read_text(encoding="utf-8")
    assert "save_plugin_settings(" in src
    assert "save_config(" not in src


_CONFIG_SCHEMA_ENTRY_RE = re.compile(r"^  (\w+):\n((?:    .+\n)+)", re.M)


def test_config_schema_entries_have_label_type_default_description():
    # The host renders each config_schema key in the Desktop Settings->Plugins form and
    # `hermes plugins config` as `label or title or key`; every entry MUST carry all four
    # fields so the form shows a human label, a typed field, a default and help text.
    text = (Path(__file__).resolve().parent.parent / "plugin.yaml").read_text(encoding="utf-8")
    block = text.split("config_schema:", 1)[1]  # config_schema is the last manifest section
    entries = _CONFIG_SCHEMA_ENTRY_RE.findall(block)
    assert len(entries) == 11  # guard against the sweep silently matching nothing
    for key, body in entries:
        for field in ("label:", "type:", "default:", "description:"):
            assert re.search(rf"^    {re.escape(field)}", body, re.M), (key, field)
