"""Every read of metrics, symptoms and reports must go through ``active_records``.

A query that reads one of these tables directly would bring voided records back
into some page or calculation, so it fails here. Fix it by starting the statement
from ``active_records(...)`` or ``active_report_observations()``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from conftest import ROOT

MODELS = {"HealthMetric", "SymptomLog", "HealthReportModel", "HealthReportObservationModel"}
TABLES = {"health_metrics", "symptom_logs", "health_reports", "health_report_observations"}
ACTIVE_STATEMENTS = {"active_records", "active_report_observations"}
INCLUDING_VOIDED = {"voided_records", "records_including_voided", "RECORD_MODELS"}
STATEMENTS = ACTIVE_STATEMENTS | INCLUDING_VOIDED | {"sqlite_insert"}
LOADER_OPTIONS = {"joinedload", "selectinload"}
# Relationships that reach the tables without a visible query.
RELATIONSHIPS = {"symptom_logs", "health_reports"}
SQL_TABLE = re.compile(rf"\b(?:from|join|update|into)\s+\W?(?:{'|'.join(sorted(TABLES))})\b", re.I)

# Void/restore, the voided list and duplicate checks are the only code that may see
# voided records. Add a function here only if voided records must reach it.
MAY_SEE_VOIDED = {
    "RecordVoidRepository.set_voided_at",
    "RecordVoidRepository.list_voided_for_person",
    "HealthMetricRepository.voided_source_fingerprints",
    "HealthReportRepository.find_by_sha256",
    "ReportIntakeRepository.list_for_person",
    "ReportIntakeRepository.list_for_file",
    "confirm_report_intake",
    "_confirmed_meanwhile",
}

SOURCES = sorted(
    path
    for directory in ("apps/api/healthy", "scripts")
    for path in (ROOT / directory).rglob("*.py")
    # Definitions of the tables and of the entry point itself.
    if path.name not in {"models.py", "active_records.py"}
    # Reads the separate legacy PostgreSQL database, not Healthy's own tables.
    and path.name != "legacy_metric_export.py"
)


def _statement(node: ast.AST) -> tuple[str, set[str]] | None:
    """Return the function that starts a call chain, and the models it reads."""
    while True:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "active_report_observations":
                return node.func.id, {"HealthReportModel", "HealthReportObservationModel"}
            return node.func.id, {arg.id for arg in node.args if isinstance(arg, ast.Name)}
        if isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Attribute):
            node = node.value
        else:
            return None


def direct_reads(source: str) -> list[str]:
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    annotations = {
        inner
        for node in ast.walk(tree)
        for annotation in (getattr(node, "annotation", None), getattr(node, "returns", None))
        if isinstance(annotation, ast.AST)
        for inner in ast.walk(annotation)
    }

    def ancestors(node: ast.AST) -> list[ast.AST]:
        found = []
        while node in parents:
            node = parents[node]
            found.append(node)
        return found

    def function_name(node: ast.AST) -> str:
        scopes = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
        return ".".join(
            scope.name for scope in reversed(ancestors(node)) if isinstance(scope, scopes)
        )

    def model_use_is_allowed(node: ast.AST, model: str) -> bool:
        parent = parents[node]
        if node in annotations:
            return True
        if isinstance(parent, ast.Call):
            # Building a new row, or naming the model to one of the entry points.
            return parent.func is node or (
                isinstance(parent.func, ast.Name) and parent.func.id in STATEMENTS
            )
        if not isinstance(parent, ast.Attribute):
            return False
        # A column: allowed only inside a statement that already reads this model.
        for ancestor in ancestors(node):
            if isinstance(ancestor, ast.Call) and (statement := _statement(ancestor)):
                name, models = statement
                if name not in LOADER_OPTIONS:
                    return name in STATEMENTS and model in models
        return False

    problems = []
    for node in ast.walk(tree):
        problem = None
        if isinstance(node, ast.ImportFrom | ast.Import):
            if any(alias.asname and alias.name in MODELS for alias in node.names):
                problem = "renames a model on import"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value in TABLES or SQL_TABLE.search(node.value):
                problem = "names a table in SQL"
        elif isinstance(node, ast.Name | ast.Attribute):
            name = node.id if isinstance(node, ast.Name) else node.attr
            if name in MODELS and not model_use_is_allowed(node, name):
                problem = f"reads {name} without active_records()"
            elif isinstance(node, ast.Attribute) and name in RELATIONSHIPS:
                problem = f"reads the {name} relationship"
            elif function_name(node) not in MAY_SEE_VOIDED and (
                name in INCLUDING_VOIDED
                or (
                    name == "report"
                    and isinstance(node, ast.Attribute)
                    and isinstance(node.value, ast.Name)
                    and node.value.id in {"intake", "ReportIntakeModel"}
                )
            ):
                problem = f"uses {name}, which includes voided records"
        if problem:
            problems.append(f"line {node.lineno}: {problem}")
    return problems


@pytest.mark.parametrize("path", SOURCES, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_application_reads_only_active_records(path: Path) -> None:
    assert direct_reads(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize(
    "query",
    [
        "select(HealthMetric)",
        "select(HealthMetric.weight_kg)",
        "select(func.count()).select_from(SymptomLog)",
        "select(func.count()).where(SymptomLog.person_id == person_id)",
        "select(Person).join(HealthReportModel)",
        "select(Person).where(exists().where(HealthMetric.person_id == Person.id))",
        "active_records(HealthMetric).where(SymptomLog.person_id == person_id)",
        "active_records(HealthMetric).where(HealthMetric.id.in_(select(HealthMetric.id)))",
        "active_records(HealthMetric).join(HealthReportModel)",
        "database_session.get(HealthReportModel, report_id)",
        "database_session.query(models.HealthReportObservationModel)",
        "update(HealthMetric).values(note=None)",
        "text('SELECT * FROM health_metrics')",
        "text(f'SELECT {columns} FROM \"symptom_logs\"')",
        "Base.metadata.tables['health_reports']",
        "person.symptom_logs",
        "intake.report",
        "voided_records(HealthMetric)",
        "records_including_voided(HealthMetric)",
        "select(RECORD_MODELS[collection])",
        "cast(Any, HealthMetric)",
    ],
)
def test_a_new_direct_read_is_reported(query: str) -> None:
    assert direct_reads(f"def new_report(database_session):\n    return {query}\n")


@pytest.mark.parametrize(
    "source",
    [
        "from healthy.infrastructure.models import HealthMetric as Reading",
        "Reading = HealthMetric",
    ],
)
def test_a_renamed_model_is_reported(source: str) -> None:
    assert direct_reads(source)


@pytest.mark.parametrize(
    "source",
    [
        "def f(rows: list[HealthMetric]) -> HealthMetric | None: ...",
        "metric = HealthMetric(person_id=person_id)",
        "active_records(SymptomLog).where(SymptomLog.severity > 3).order_by(SymptomLog.id.desc())",
        "active_records(HealthMetric).with_only_columns(func.max(HealthMetric.recorded_at))",
        "active_report_observations().where(HealthReportModel.status == 'confirmed')",
        "sqlite_insert(HealthMetric).values(note=None).returning(HealthMetric.id)",
    ],
)
def test_reads_through_the_entry_point_are_accepted(source: str) -> None:
    assert direct_reads(source) == []
