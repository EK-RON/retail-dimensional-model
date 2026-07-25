"""Tests for the transformation runner itself.

These never touch the real dataset. They check the machinery: that
dependencies are discovered from `ref()`, that the execution order respects
the graph, and that a broken graph fails loudly at build time rather than
producing a half-built warehouse.
"""

from __future__ import annotations

import pytest

from src import build


def write_model(tmp_path, layer: str, name: str, sql: str):
    directory = tmp_path / layer
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.sql"
    path.write_text(sql, encoding="utf-8")
    return path


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #
def test_dependencies_are_read_from_ref_calls(tmp_path):
    path = write_model(
        tmp_path, "marts", "fct_thing",
        "SELECT * FROM {{ ref('stg_a') }} JOIN {{ ref('stg_b') }} USING (id)",
    )
    model = build.Model.from_file(path)
    assert model.depends_on == {"stg_a", "stg_b"}
    assert model.layer == "marts"


def test_config_comments_are_parsed(tmp_path):
    path = write_model(
        tmp_path, "staging", "stg_a",
        "-- materialized: view\n-- description: a staging model\nSELECT 1",
    )
    model = build.Model.from_file(path)
    assert model.materialized == "view"
    assert model.description == "a staging model"


def test_materialization_defaults_to_table(tmp_path):
    path = write_model(tmp_path, "staging", "stg_a", "SELECT 1")
    assert build.Model.from_file(path).materialized == "table"


def test_compile_replaces_ref_and_source(tmp_path):
    path = write_model(
        tmp_path, "staging", "stg_a",
        "SELECT * FROM {{ source('raw') }} UNION ALL SELECT * FROM {{ ref('other') }}",
    )
    compiled = build.Model.from_file(path).compile()
    assert "{{" not in compiled
    assert build.SOURCES["raw"] in compiled
    assert "other" in compiled


def test_unknown_source_is_rejected(tmp_path):
    path = write_model(tmp_path, "staging", "stg_a", "SELECT * FROM {{ source('nope') }}")
    with pytest.raises(KeyError):
        build.Model.from_file(path).compile()


# --------------------------------------------------------------------------- #
# Graph resolution
# --------------------------------------------------------------------------- #
def test_order_respects_dependencies(tmp_path):
    write_model(tmp_path, "staging", "stg_a", "SELECT * FROM {{ source('raw') }}")
    write_model(tmp_path, "marts", "dim_b", "SELECT * FROM {{ ref('stg_a') }}")
    write_model(tmp_path, "marts", "fct_c",
                "SELECT * FROM {{ ref('dim_b') }} JOIN {{ ref('stg_a') }} USING (id)")

    order = build.resolve_order(build.discover(tmp_path))
    assert order.index("stg_a") < order.index("dim_b") < order.index("fct_c")


def test_cycle_is_detected(tmp_path):
    write_model(tmp_path, "marts", "a", "SELECT * FROM {{ ref('b') }}")
    write_model(tmp_path, "marts", "b", "SELECT * FROM {{ ref('a') }}")

    with pytest.raises(ValueError, match="cycle"):
        build.resolve_order(build.discover(tmp_path))


def test_reference_to_missing_model_is_detected(tmp_path):
    write_model(tmp_path, "marts", "a", "SELECT * FROM {{ ref('does_not_exist') }}")

    with pytest.raises(KeyError, match="unknown model"):
        build.resolve_order(build.discover(tmp_path))


def test_duplicate_model_names_are_rejected(tmp_path):
    write_model(tmp_path, "staging", "a", "SELECT 1")
    write_model(tmp_path, "marts", "a", "SELECT 2")

    with pytest.raises(ValueError, match="Duplicate model name"):
        build.discover(tmp_path)


# --------------------------------------------------------------------------- #
# The real project's graph
# --------------------------------------------------------------------------- #
def test_project_models_form_a_valid_graph():
    """The shipped models must always resolve — this catches a bad ref in review."""
    models = build.discover()
    order = build.resolve_order(models)

    assert len(order) == len(models)
    for name in order:
        for dependency in models[name].depends_on:
            assert order.index(dependency) < order.index(name)


def test_every_model_documents_itself():
    """A model without a description is a model nobody can use."""
    undocumented = [n for n, m in build.discover().items() if not m.description]
    assert not undocumented, f"models missing a description: {undocumented}"
