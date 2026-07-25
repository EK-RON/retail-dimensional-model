"""A minimal transformation runner — the useful 5% of dbt, in one file.

Why not just use dbt? Because writing this makes the mechanics explicit, and
the mechanics are what an interview asks about:

* a model is a `SELECT`, and the runner owns the `CREATE TABLE` around it;
* models declare dependencies by *referring* to each other, not by being
  numbered `01_`, `02_`, `03_`;
* the execution order is derived from that graph, so inserting a model in the
  middle of the DAG requires no renaming;
* a cycle is a build error, not a runtime surprise.

Model files support two macros and two config comments:

    -- materialized: table | view          (default: table)
    -- description: one line, used in docs
    SELECT * FROM {{ source('raw') }}
    JOIN {{ ref('stg_transactions') }} USING (invoice_no)
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from src import config

logger = logging.getLogger(__name__)

REF_PATTERN = re.compile(r"\{\{\s*ref\(\s*['\"]([\w]+)['\"]\s*\)\s*\}\}")
SOURCE_PATTERN = re.compile(r"\{\{\s*source\(\s*['\"]([\w]+)['\"]\s*\)\s*\}\}")
CONFIG_PATTERN = re.compile(r"^--\s*(materialized|description)\s*:\s*(.+)$", re.MULTILINE)

SOURCES = {"raw": config.RAW_TABLE}


@dataclass
class Model:
    """One `.sql` file: its SQL, its declared config and its dependencies."""

    name: str
    path: Path
    layer: str
    sql: str
    materialized: str = "table"
    description: str = ""
    depends_on: set = field(default_factory=set)

    @classmethod
    def from_file(cls, path: Path) -> "Model":
        sql = path.read_text(encoding="utf-8")
        settings = {key: value.strip() for key, value in CONFIG_PATTERN.findall(sql)}
        return cls(
            name=path.stem,
            path=path,
            layer=path.parent.name,
            sql=sql,
            materialized=settings.get("materialized", "table"),
            description=settings.get("description", ""),
            depends_on=set(REF_PATTERN.findall(sql)),
        )

    def compile(self) -> str:
        """Replace the macros with real relation names."""
        sql = REF_PATTERN.sub(lambda m: m.group(1), self.sql)

        def resolve_source(match: re.Match) -> str:
            key = match.group(1)
            if key not in SOURCES:
                raise KeyError(f"{self.name}: unknown source '{key}'")
            return SOURCES[key]

        return SOURCE_PATTERN.sub(resolve_source, sql)


# --------------------------------------------------------------------------- #
def discover(models_dir: Path | None = None) -> dict:
    models_dir = models_dir or config.MODELS_DIR
    models = {}
    for path in sorted(models_dir.rglob("*.sql")):
        model = Model.from_file(path)
        if model.name in models:
            raise ValueError(f"Duplicate model name: {model.name}")
        models[model.name] = model
    return models


def resolve_order(models: dict) -> list:
    """Topological sort — Kahn's algorithm, with layer order as the tie-break.

    The tie-break is cosmetic (it keeps staging models grouped in the log) but
    the graph is what actually decides correctness.
    """
    for model in models.values():
        unknown = model.depends_on - models.keys()
        if unknown:
            raise KeyError(f"{model.name} references unknown model(s): {sorted(unknown)}")

    layer_rank = {layer: i for i, layer in enumerate(config.LAYERS)}
    pending = {name: set(m.depends_on) for name, m in models.items()}
    ordered = []

    while pending:
        ready = [name for name, deps in pending.items() if not deps]
        if not ready:
            raise ValueError(
                "Dependency cycle between models: " + ", ".join(sorted(pending))
            )
        ready.sort(key=lambda n: (layer_rank.get(models[n].layer, 99), n))
        for name in ready:
            ordered.append(name)
            pending.pop(name)
        for deps in pending.values():
            deps.difference_update(ready)
    return ordered


def build(con: duckdb.DuckDBPyConnection, models: dict | None = None) -> list:
    """Materialise every model in dependency order, returning a run summary."""
    models = models or discover()
    order = resolve_order(models)
    results = []

    for name in order:
        model = models[name]
        keyword = "VIEW" if model.materialized == "view" else "TABLE"
        started = time.perf_counter()
        con.execute(f"CREATE OR REPLACE {keyword} {name} AS\n{model.compile()}")
        rows = con.sql(f"SELECT count(*) FROM {name}").fetchone()[0]
        elapsed = time.perf_counter() - started

        results.append(
            {"model": name, "layer": model.layer, "materialized": model.materialized,
             "rows": rows, "seconds": round(elapsed, 3)}
        )
        logger.info("%-28s %-9s %10s rows  %5.2fs",
                    name, model.materialized, f"{rows:,}", elapsed)
    return results


def lineage(models: dict | None = None) -> str:
    """Render the DAG as Mermaid, so the README diagram cannot drift."""
    models = models or discover()
    lines = ["```mermaid", "graph LR"]
    for name, model in models.items():
        if not model.depends_on:
            lines.append(f"    source[({config.RAW_TABLE})] --> {name}")
        for dep in sorted(model.depends_on):
            lines.append(f"    {dep} --> {name}")
    lines.append("```")
    return "\n".join(lines)
