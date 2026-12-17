"""Schema hygiene: every NC_* schema property carries a non-empty description."""

from nextcloud_tools import schemas


def test_every_schema_property_has_description():
    checked = 0
    for name in sorted(dir(schemas)):
        if not name.startswith("NC_"):
            continue
        schema = getattr(schemas, name)
        props = schema["parameters"]["properties"]
        for prop, spec in props.items():
            assert isinstance(spec, dict) and spec.get("description"), (
                f"{name}.{prop} is missing a description"
            )
            checked += 1
    assert checked > 100  # guard against the sweep silently matching nothing


def test_every_tool_description_is_short():
    checked = 0
    for name in sorted(dir(schemas)):
        if not name.startswith("NC_"):
            continue
        description = getattr(schemas, name)["description"]
        assert isinstance(description, str) and 0 < len(description) <= 140, (
            f"{name} description must be a non-empty string of at most 140 chars"
        )
        checked += 1
    assert checked == 56  # guard against the sweep silently matching the wrong set


def test_every_tool_has_api_doc_entry():
    checked = 0
    for name in sorted(dir(schemas)):
        if not name.startswith("NC_"):
            continue
        doc = schemas.DOCS.get(name.lower())
        assert isinstance(doc, dict), f"{name} is missing from schemas.DOCS"
        assert doc.get("endpoint") and doc.get("returns") and doc.get("example"), (
            f"{name} DOCS entry needs non-empty endpoint, returns and example"
        )
        assert isinstance(doc.get("errors"), list), f"{name} DOCS errors must be a list"
        checked += 1
    assert checked == 56  # guard against the sweep silently matching the wrong set
    # DOCS keys are exactly the tool names — no stale entries
    assert set(schemas.DOCS) == {n.lower() for n in dir(schemas) if n.startswith("NC_")}
