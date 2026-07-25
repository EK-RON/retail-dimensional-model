"""Data quality tests, declared in YAML and compiled to SQL.

Unit tests check that the code does what it says. These check that the *data*
does what the model promises — which is the failure mode that actually reaches
a dashboard. A join that silently drops a quarter of the revenue does not
raise an exception; it produces a smaller number, and somebody presents it.

Every test compiles down to the same shape: a query that returns the failing
rows. Zero rows is a pass. That uniformity is what makes the whole engine
about a hundred lines.

Supported test types:

    not_null            column has no NULLs
    unique              column has no duplicates
    accepted_values     column only contains values from a given list
    relationships       every value exists in a parent model (referential integrity)
    positive            column has no values <= 0
    assertion           arbitrary SQL that must return zero rows
    reconciliation      two scalar queries must agree within a tolerance
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import duckdb
import yaml

from src import config

logger = logging.getLogger(__name__)


@dataclass
class TestCase:
    """One declared expectation, compiled to a query returning failing rows."""

    model: str
    name: str
    kind: str
    sql: str
    severity: str = "error"

    @property
    def id(self) -> str:
        return f"{self.model}.{self.name}"


@dataclass
class TestResult:
    case: TestCase
    failing_rows: int
    detail: str = ""

    @property
    def passed(self) -> bool:
        return self.failing_rows == 0


# --------------------------------------------------------------------------- #
# Compilation
# --------------------------------------------------------------------------- #
def _column_tests(model: str, column: str, spec) -> list:
    """Turn one column's test list into concrete TestCases."""
    cases = []
    for entry in spec:
        if isinstance(entry, str):
            kind, argument = entry, None
        else:
            kind, argument = next(iter(entry.items()))

        if kind == "not_null":
            sql = f"SELECT * FROM {model} WHERE {column} IS NULL"
        elif kind == "unique":
            sql = (f"SELECT {column} FROM {model} WHERE {column} IS NOT NULL "
                   f"GROUP BY {column} HAVING count(*) > 1")
        elif kind == "positive":
            sql = f"SELECT * FROM {model} WHERE {column} <= 0"
        elif kind == "accepted_values":
            allowed = ", ".join(f"'{v}'" for v in argument)
            sql = (f"SELECT DISTINCT {column} FROM {model} "
                   f"WHERE {column} IS NOT NULL AND {column} NOT IN ({allowed})")
        elif kind == "relationships":
            parent, field = argument["to"], argument["field"]
            sql = (f"SELECT c.{column} FROM {model} c "
                   f"LEFT JOIN {parent} p ON p.{field} = c.{column} "
                   f"WHERE c.{column} IS NOT NULL AND p.{field} IS NULL")
        else:
            raise ValueError(f"{model}.{column}: unknown test type '{kind}'")

        cases.append(TestCase(model=model, name=f"{column}__{kind}", kind=kind, sql=sql))
    return cases


def load_cases(path=None) -> list:
    """Read the YAML spec and compile every declared expectation."""
    path = path or config.SCHEMA_TESTS
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    cases = []

    for model_spec in spec.get("models", []):
        model = model_spec["name"]
        for column_spec in model_spec.get("columns", []):
            cases += _column_tests(model, column_spec["name"], column_spec.get("tests", []))
        for assertion in model_spec.get("assertions", []):
            cases.append(
                TestCase(model=model, name=assertion["name"], kind="assertion",
                         sql=assertion["sql"], severity=assertion.get("severity", "error"))
            )

    for recon in spec.get("reconciliations", []):
        cases.append(
            TestCase(model=recon.get("model", "warehouse"), name=recon["name"],
                     kind="reconciliation", sql=yaml.dump(recon))
        )
    return cases


# --------------------------------------------------------------------------- #
# Execution
# --------------------------------------------------------------------------- #
def _run_reconciliation(con: duckdb.DuckDBPyConnection, case: TestCase) -> TestResult:
    """Compare two scalar queries that must agree within a tolerance."""
    spec = yaml.safe_load(case.sql)
    left = con.sql(spec["left"]).fetchone()[0]
    right = con.sql(spec["right"]).fetchone()[0]
    tolerance = float(spec.get("tolerance", 0))
    difference = abs(float(left) - float(right))
    failing = 0 if difference <= tolerance else 1
    return TestResult(
        case=case,
        failing_rows=failing,
        detail=f"left={left:,.2f} right={right:,.2f} diff={difference:,.2f} tol={tolerance}",
    )


def run_case(con: duckdb.DuckDBPyConnection, case: TestCase) -> TestResult:
    if case.kind == "reconciliation":
        return _run_reconciliation(con, case)

    failing = con.sql(f"SELECT count(*) FROM ({case.sql})").fetchone()[0]
    detail = ""
    if failing:
        sample = con.sql(f"SELECT * FROM ({case.sql}) LIMIT 5").df()
        detail = sample.to_string(index=False)
    return TestResult(case=case, failing_rows=failing, detail=detail)


def run_all(con: duckdb.DuckDBPyConnection, cases: list | None = None) -> list:
    cases = cases or load_cases()
    results = []
    for case in cases:
        result = run_case(con, case)
        results.append(result)
        logger.log(
            logging.INFO if result.passed else logging.ERROR,
            "%-6s %s%s",
            "PASS" if result.passed else "FAIL",
            case.id,
            "" if result.passed else f"  ({result.failing_rows:,} failing rows)",
        )
    return results


def to_markdown(results: list) -> str:
    """Render the run as a report committed alongside the models."""
    passed = sum(r.passed for r in results)
    lines = [
        "# Data Quality Test Results",
        "",
        "> Generated by `src/quality.py`. Do not edit by hand.",
        "",
        f"**{passed}/{len(results)} tests passed.**",
        "",
        "| model | test | type | failing rows | status |",
        "|---|---|---|---:|---|",
    ]
    for r in results:
        status = "pass" if r.passed else "**FAIL**"
        lines.append(
            f"| `{r.case.model}` | {r.case.name} | {r.case.kind} | {r.failing_rows} | {status} |"
        )
    failures = [r for r in results if not r.passed]
    if failures:
        lines += ["", "## Failures", ""]
        for r in failures:
            lines += [f"### {r.case.id}", "", "```", r.detail or r.case.sql, "```", ""]
    return "\n".join(lines)
