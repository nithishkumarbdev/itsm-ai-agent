"""The documentation must not drift from the code: settings, routes, model columns, event types and links.

Reads source files with `ast` (no application import), so it needs no database."""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

if not DOCS.exists():
    pytest.skip("docs/ is not part of the test image; run these checks on the host", allow_module_level=True)

MARKDOWN = [ROOT / n for n in ("README.md", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md")] + sorted(DOCS.glob("*.md"))
STATUSES = {"COMPLETE", "PARTIALLY COMPLETE", "BROKEN", "NOT IMPLEMENTED", "DEFERRED", "NOT APPLICABLE"}


def _class(path: str, name: str) -> ast.ClassDef:
    tree = ast.parse((ROOT / path).read_text())
    return next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name)


def test_every_setting_is_documented():
    settings = [n.target.id.upper() for n in _class("app/core/config.py", "Settings").body if isinstance(n, ast.AnnAssign)]
    text = (DOCS / "configuration.md").read_text()
    missing = [name for name in settings if f"`{name}`" not in text]
    assert not missing, f"undocumented settings: {missing}"


def _routes() -> set[str]:
    found = set()
    for path in (ROOT / "app" / "api" / "routes").glob("*.py"):
        tree = ast.parse(path.read_text())
        prefix = ""
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") == "APIRouter":
                for kw in node.value.keywords:
                    if kw.arg == "prefix":
                        prefix = ast.literal_eval(kw.value)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for deco in node.decorator_list:
                    if (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)
                            and deco.func.attr in ("get", "post", "patch", "put", "delete")
                            and getattr(deco.func.value, "id", "") == "router"):
                        found.add(f"{deco.func.attr.upper()} {prefix}{ast.literal_eval(deco.args[0]) if deco.args else ''}")
    return found


def test_every_route_is_documented():
    routes = _routes()
    assert len(routes) >= 15, "route discovery found suspiciously few routes"
    text = (DOCS / "api-reference.md").read_text()
    missing = sorted(r for r in routes if f"`{r}`" not in text)
    assert not missing, f"undocumented routes: {missing}"


def test_the_database_page_describes_every_migration_and_the_commands_that_run_them():
    text = (DOCS / "database-and-migrations.md").read_text()
    revisions = sorted(p.name.split("_")[0] for p in (ROOT / "migrations" / "versions").glob("0*.py"))
    assert revisions, "no migrations found"
    for revision in revisions:
        assert f"`{revision}`" in text, f"migration {revision} is not described"
    for command in ("alembic upgrade head", "python -m scripts.check_schema", "scripts.manage_users", "ALEMBIC_DATABASE_URL"):
        assert command in text, f"the database page never mentions: {command}"
    for table in ("tickets", "audit_events", "knowledge_documents", "knowledge_chunks", "users", "user_sessions"):
        assert f"`{table}`" in text, f"table {table} is not documented"


def test_every_audit_event_type_is_explained():
    values = re.findall(r'= "([a-z_]+)"', ast.get_source_segment(
        (ROOT / "app/models/audit_event.py").read_text(), _class("app/models/audit_event.py", "AuditEventType")))
    assert "processing_failed" in values
    text = (DOCS / "operations-and-troubleshooting.md").read_text()
    missing = [v for v in values if v not in text]
    assert not missing, f"event types not explained in the operations page: {missing}"


@pytest.mark.parametrize("path", MARKDOWN, ids=lambda p: str(p.relative_to(ROOT)))
def test_relative_links_resolve(path):
    text = re.sub(r"```.*?```", "", path.read_text(), flags=re.DOTALL)
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        file_part = target.split("#", 1)[0]
        assert (path.parent / file_part).resolve().exists(), f"{path.name}: broken link {target}"


def test_the_readme_links_to_every_documentation_page():
    readme = (ROOT / "README.md").read_text()
    missing = [p.name for p in DOCS.glob("*.md") if f"docs/{p.name}" not in readme]
    assert not missing, f"README does not link to: {missing}"


def test_nothing_points_at_readme_sections_that_moved():
    for path in MARKDOWN + [ROOT / "n8n" / "README.md", ROOT / "evaluation" / "baselines" / "README.md"]:
        text = path.read_text()
        assert "the main README" not in text, path
        assert "the README's" not in text, path


def test_phase_status_covers_all_fifteen_phases_with_controlled_statuses():
    text = (DOCS / "phase-implementation-status.md").read_text()
    rows = re.findall(r"^\| (\d+) \| .*? \| ([A-Z ]+) \| .*\|$", text, flags=re.MULTILINE)
    assert [int(n) for n, _ in rows] == list(range(1, 16))
    assert all(status.strip() in STATUSES for _, status in rows), rows


def test_a_phase_is_only_complete_when_the_page_says_it_was_executed():
    text = (DOCS / "phase-implementation-status.md").read_text()
    rows = re.findall(r"^\| (\d+) \| .*? \| ([A-Z ]+) \| .*\|$", text, flags=re.MULTILINE)
    complete = [n for n, status in rows if status.strip() == "COMPLETE"]
    assert not complete, f"phases {complete} are marked COMPLETE: that needs executed evidence recorded in the page"
