"""The migration history and the SQLAlchemy models must describe the same database.

Both are read as SOURCE CODE (no SQLAlchemy, no database needed), so this runs anywhere and fails the moment a model is
changed without a migration, or a migration drifts from the models. The database-backed check
(`alembic upgrade head`, then `python -m scripts.check_schema`) is in tests/test_migrations_database.py.
"""

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODEL_FILES = ["ticket.py", "audit_event.py", "knowledge_document.py", "knowledge_chunk.py", "user.py"]
VERSIONS = ROOT / "migrations" / "versions"


# ------------------------------------------------------------------ normalisation
def norm_type(node: ast.AST) -> str:
    """sa.String(20) -> String(20); Uuid -> Uuid(); postgresql.ARRAY(sa.Float()) -> ARRAY(Float())"""
    if isinstance(node, ast.Name):
        return f"{node.id}()"
    if isinstance(node, ast.Attribute):
        return f"{node.attr}()"
    if isinstance(node, ast.Call):
        name = node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
        args = [norm_type(a) if isinstance(a, (ast.Call, ast.Name, ast.Attribute)) else repr(ast.literal_eval(a)) for a in node.args]
        args += [f"{k.arg}={ast.literal_eval(k.value)}" for k in node.keywords]
        return f"{name}({', '.join(args)})"
    raise AssertionError(ast.dump(node))


def _kw(call: ast.Call, name: str, default=None):
    for k in call.keywords:
        if k.arg == name:
            return ast.literal_eval(k.value)
    return default


def _const_list(node: ast.AST) -> list:
    return [ast.literal_eval(e) for e in node.elts]


# ------------------------------------------------------------------ the models
def model_tables() -> dict[str, dict]:
    tables = {}
    for filename in MODEL_FILES:
        tree = ast.parse((ROOT / "app" / "models" / filename).read_text())
        for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            table = next((ast.literal_eval(b.value) for b in cls.body if isinstance(b, ast.Assign) and b.targets[0].id == "__tablename__"), None)
            if not table:
                continue
            spec = {"columns": {}, "indexes": set(), "uniques": {}, "fks": {}, "checks": set(), "pk": f"{table}_pkey"}
            for b in cls.body:
                if isinstance(b, ast.AnnAssign) and isinstance(b.value, ast.Call):
                    call, annotation = b.value, ast.unparse(b.annotation)
                    positional = list(call.args)
                    db_name = b.target.id
                    if positional and isinstance(positional[0], ast.Constant) and isinstance(positional[0].value, str):
                        db_name = positional.pop(0).value
                    fks = [a for a in positional if isinstance(a, ast.Call) and getattr(a.func, "id", "") == "ForeignKey"]
                    types = [a for a in positional if a not in fks]
                    if types:
                        col_type = norm_type(types[0])
                    else:  # taken from the annotation: Mapped[int]
                        col_type = {"Mapped[int]": "Integer()"}[annotation]
                    nullable = "None" in annotation if _kw(call, "nullable") is None else _kw(call, "nullable")
                    if _kw(call, "primary_key"):
                        nullable = False
                    spec["columns"][db_name] = (col_type, nullable)
                    if _kw(call, "index"):
                        spec["indexes"].add(f"ix_{table}_{db_name}")
                    if _kw(call, "unique"):
                        spec["uniques"][f"{table}_{db_name}_key"] = [db_name]
                    for fk in fks:
                        ref_table, ref_col = ast.literal_eval(fk.args[0]).split(".")
                        spec["fks"][f"{table}_{db_name}_fkey"] = ([db_name], ref_table, [ref_col], _kw(fk, "ondelete"))
                elif isinstance(b, ast.Assign) and b.targets[0].id == "__table_args__":
                    for item in b.value.elts:
                        kind = item.func.id
                        cols = [ast.literal_eval(a) for a in item.args]
                        if kind == "UniqueConstraint":
                            spec["uniques"][_kw(item, "name") or f"{table}_{'_'.join(cols)}_key"] = cols
                        elif kind == "CheckConstraint":
                            spec["checks"].add(_kw(item, "name"))
            tables[table] = spec
    return tables


# ------------------------------------------------------------------ the migrations
def _migration(path: Path) -> ast.Module:
    return ast.parse(path.read_text())


def baseline_tables() -> dict[str, dict]:
    tree = _migration(VERSIONS / "0001_baseline_schema.py")
    tables_node = next(n.value for n in tree.body if isinstance(n, ast.AnnAssign) and n.target.id == "TABLES")
    out = {}
    for key, value in zip(tables_node.keys, tables_node.values):
        fields = {ast.literal_eval(k): v for k, v in zip(value.keys, value.values)}
        spec = {"columns": {}, "indexes": set(), "uniques": {}, "fks": {}, "checks": set()}
        for tup in fields["columns"].elts:
            name, col_type, nullable = tup.elts
            spec["columns"][ast.literal_eval(name)] = (norm_type(col_type), ast.literal_eval(nullable))
        pk_name, pk_cols = fields["primary_key"].elts
        spec["pk"] = ast.literal_eval(pk_name)
        assert _const_list(pk_cols) == ["id"]
        for tup in fields["uniques"].elts:
            spec["uniques"][ast.literal_eval(tup.elts[0])] = _const_list(tup.elts[1])
        for tup in fields["indexes"].elts:
            spec["indexes"].add(ast.literal_eval(tup.elts[0]))
        for tup in fields["foreign_keys"].elts:
            n, cols, ref, ref_cols = tup.elts
            spec["fks"][ast.literal_eval(n)] = (_const_list(cols), ast.literal_eval(ref), _const_list(ref_cols), None)
        out[ast.literal_eval(key)] = spec
    return out


def users_migration_tables() -> dict[str, dict]:
    tree = _migration(VERSIONS / "0002_users_and_sessions.py")
    upgrade = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "upgrade")
    out, indexes = {}, []
    for call in [n.value for n in upgrade.body if isinstance(n, ast.Expr)]:
        op_name = call.func.attr
        if op_name == "create_table":
            table = ast.literal_eval(call.args[0])
            spec = {"columns": {}, "indexes": set(), "uniques": {}, "fks": {}, "checks": set(), "pk": None}
            for arg in call.args[1:]:
                kind = arg.func.attr
                if kind == "Column":
                    spec["columns"][ast.literal_eval(arg.args[0])] = (norm_type(arg.args[1]), _kw(arg, "nullable"))
                elif kind == "PrimaryKeyConstraint":
                    spec["pk"] = _kw(arg, "name")
                elif kind == "UniqueConstraint":
                    spec["uniques"][_kw(arg, "name")] = [ast.literal_eval(a) for a in arg.args]
                elif kind == "CheckConstraint":
                    spec["checks"].add(_kw(arg, "name"))
                elif kind == "ForeignKeyConstraint":
                    cols = _const_list(arg.args[0])
                    ref_table, ref_col = ast.literal_eval(arg.args[1].elts[0]).split(".")
                    spec["fks"][_kw(arg, "name")] = (cols, ref_table, [ref_col], _kw(arg, "ondelete"))
            out[table] = spec
        elif op_name == "create_index":
            indexes.append((ast.literal_eval(call.args[0]), ast.literal_eval(call.args[1])))
    for name, table in indexes:
        out[table]["indexes"].add(name)
    return out


def migrated_tables() -> dict[str, dict]:
    tables = baseline_tables()
    for table, spec in users_migration_tables().items():
        assert table not in tables, f"{table} is created twice"
        tables[table] = spec
    return tables


# ------------------------------------------------------------------ tests
def test_the_migrations_create_exactly_the_tables_the_models_define():
    assert set(migrated_tables()) == set(model_tables())


@pytest.mark.parametrize("table", sorted(model_tables()))
def test_each_table_matches_its_model_column_for_column(table):
    models, migrated = model_tables()[table], migrated_tables()[table]
    assert migrated["columns"] == models["columns"], f"{table}: columns, types or nullability differ"


@pytest.mark.parametrize("table", sorted(model_tables()))
def test_each_table_has_the_same_indexes_constraints_and_keys_as_its_model(table):
    models, migrated = model_tables()[table], migrated_tables()[table]
    assert migrated["indexes"] == models["indexes"], f"{table}: indexes differ"
    assert migrated["uniques"] == models["uniques"], f"{table}: unique constraints differ"
    assert migrated["fks"] == models["fks"], f"{table}: foreign keys differ"
    assert migrated["checks"] == models["checks"], f"{table}: check constraints differ"
    assert migrated["pk"] == models["pk"], f"{table}: primary key name differs"


def test_revisions_form_one_linear_chain_starting_at_the_baseline():
    revisions = {}
    for path in sorted(VERSIONS.glob("*.py")):
        tree = _migration(path)
        values = {t.id: ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) for t in n.targets
                  if isinstance(t, ast.Name) and t.id in ("revision", "down_revision")}
        assert path.name.startswith(values["revision"] + "_"), f"{path.name}: file name must start with its revision id"
        revisions[values["revision"]] = values["down_revision"]
    assert revisions == {"0001": None, "0002": "0001"}
    assert len([r for r, d in revisions.items() if d is None]) == 1  # one root
    heads = set(revisions) - set(revisions.values())
    assert heads == {"0002"}, f"expected exactly one head, found {heads}"


def test_the_baseline_is_never_downgraded_and_never_deletes_data():
    text = (VERSIONS / "0001_baseline_schema.py").read_text()
    downgrade = text[text.index("def downgrade"):]
    assert "NotImplementedError" in downgrade and "drop_" not in downgrade
    upgrade = text[text.index("def upgrade"):text.index("def downgrade")]
    for forbidden in ("drop_table", "drop_column", "DELETE", "TRUNCATE", "DROP "):
        assert forbidden not in text.split("def downgrade")[0], f"the baseline must never contain {forbidden}"
    assert "is_offline_mode" in upgrade  # offline SQL generation must not try to inspect a database


def test_adding_the_user_tables_touches_no_existing_data_and_creates_no_default_account():
    text = (VERSIONS / "0002_users_and_sessions.py").read_text()
    upgrade = text[text.index("def upgrade"):text.index("def downgrade")]
    for forbidden in ("insert", "bulk_insert", "drop_", "alter_column", "execute(", "password"):
        assert forbidden not in upgrade.lower().replace("password_hash", ""), forbidden


def test_no_credential_is_written_in_the_alembic_files():
    ini = (ROOT / "alembic.ini").read_text()
    assert not re.search(r"^sqlalchemy\.url\s*=\s*\S", ini, re.MULTILINE)
    env = (ROOT / "migrations" / "env.py").read_text()
    assert "settings.database_url" in env and not re.search(r"postgres(?:ql)?(?:\+\w+)?://", env)


def test_only_migrations_create_or_change_tables():
    """Not the application, and not the command-line scripts either: a second path that created tables would
    leave a database with no alembic_version and defeat the single, controlled way the schema changes."""
    for folder in ("app", "scripts"):
        for path in (ROOT / folder).rglob("*.py"):
            assert "create_all" not in path.read_text(), f"{path} must not create tables: migrations do"


def test_scripts_that_use_the_database_refuse_to_run_on_an_unmigrated_one():
    for name in ("seed_knowledge.py", "index_knowledge.py", "run_evaluation.py"):
        assert "require_current_schema(engine)" in (ROOT / "scripts" / name).read_text(), name


def test_a_migration_run_cannot_overlap_another():
    env = (ROOT / "migrations" / "env.py").read_text()
    assert "pg_advisory_lock" in env and "pg_advisory_unlock" in env
