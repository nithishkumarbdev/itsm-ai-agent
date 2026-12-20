"""Alembic against a REAL PostgreSQL: a fresh database, adoption of one created earlier, drift, rollback rules.

Each test works in its own throw-away SCHEMA of the test database (search_path), so it never touches the tables the
rest of the suite uses and needs no second database. Needs TEST_DATABASE_URL like the rest of the suite."""

import io
import os
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from scripts.check_schema import differences

ROOT_INI = os.path.join(os.path.dirname(__file__), "..", "alembic.ini")
TABLES = {"tickets", "audit_events", "knowledge_documents", "knowledge_chunks", "users", "user_sessions"}


@pytest.fixture()
def scratch(monkeypatch):
    """(schema name, URL whose search_path is that empty schema). Dropped afterwards."""
    base = os.environ["TEST_DATABASE_URL"]
    name = f"migtest_{uuid.uuid4().hex[:10]}"
    admin = create_engine(base)
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{name}"'))
    url = base + ("&" if "?" in base else "?") + f"options=-csearch_path%3D{name}"
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", url)
    yield name, url
    with admin.begin() as connection:
        connection.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
    admin.dispose()


def alembic_config() -> Config:
    config = Config(ROOT_INI)
    config.set_main_option("script_location", os.path.join(os.path.dirname(ROOT_INI), "migrations"))
    return config


def upgrade(target="head"):
    command.upgrade(alembic_config(), target)


def run_sql(url, *statements):
    engine = create_engine(url)
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
    engine.dispose()


def scalar(url, statement):
    engine = create_engine(url)
    with engine.connect() as connection:
        value = connection.execute(text(statement)).scalar()
    engine.dispose()
    return value


def table_names(url):
    engine = create_engine(url)
    names = set(inspect(engine).get_table_names())
    engine.dispose()
    return names


def columns(url, table):
    engine = create_engine(url)
    names = {c["name"] for c in inspect(engine).get_columns(table)}
    engine.dispose()
    return names


# A database as an EARLY phase left it: only the original ticket columns, one row each, no later tables.
LEGACY_TICKET_ID = "11111111-1111-1111-1111-111111111111"
LEGACY = [
    """CREATE TABLE tickets (
        id UUID PRIMARY KEY, source VARCHAR(20) NOT NULL, requester VARCHAR(320) NOT NULL, title VARCHAR(200) NOT NULL,
        description TEXT NOT NULL, status VARCHAR(30) NOT NULL, created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL)""",
    "CREATE INDEX ix_tickets_status ON tickets (status)",
    f"""INSERT INTO tickets VALUES ('{LEGACY_TICKET_ID}', 'web', 'old@example.com', 'Printer jams', 'It jams.', 'new', now(), now())""",
    """CREATE TABLE audit_events (
        id SERIAL PRIMARY KEY, ticket_id UUID NOT NULL REFERENCES tickets (id), event_type VARCHAR(50) NOT NULL,
        message TEXT NOT NULL, details JSON, created_at TIMESTAMPTZ NOT NULL)""",
    "CREATE INDEX ix_audit_events_ticket_id ON audit_events (ticket_id)",
    f"""INSERT INTO audit_events (ticket_id, event_type, message, created_at) VALUES ('{LEGACY_TICKET_ID}', 'ticket_created', 'Ticket created', now())""",
]


# ------------------------------------------------------------------ fresh database
def test_a_fresh_database_gets_the_complete_schema_and_it_matches_the_models(scratch):
    _, url = scratch

    upgrade()

    assert table_names(url) == TABLES | {"alembic_version"}
    assert scalar(url, "SELECT version_num FROM alembic_version") == "0002"
    assert differences(url) == [], "the migrated database differs from the models"


def test_upgrading_twice_changes_nothing(scratch):
    _, url = scratch
    upgrade()
    run_sql(url, "INSERT INTO users (id, username, password_hash, role, is_active, failed_attempts, created_at, updated_at) "
                 "VALUES (gen_random_uuid(), 'kept', 'x', 'operator', true, 0, now(), now())")

    upgrade()

    assert scalar(url, "SELECT count(*) FROM users") == 1


def test_no_account_exists_after_migrating(scratch):
    _, url = scratch
    upgrade()

    assert scalar(url, "SELECT count(*) FROM users") == 0  # there is no default administrator


def test_the_check_constraint_refuses_an_unknown_role(scratch):
    _, url = scratch
    upgrade()

    with pytest.raises(Exception, match="ck_users_role"):
        run_sql(url, "INSERT INTO users (id, username, password_hash, role, is_active, failed_attempts, created_at, updated_at) "
                     "VALUES (gen_random_uuid(), 'x', 'x', 'root', true, 0, now(), now())")


# ------------------------------------------------------------------ adopting an existing database
def test_a_database_made_earlier_is_adopted_and_its_data_is_kept(scratch):
    _, url = scratch
    run_sql(url, *LEGACY)
    assert "guardrail_status" not in columns(url, "tickets")

    upgrade()

    assert scalar(url, f"SELECT title FROM tickets WHERE id = '{LEGACY_TICKET_ID}'") == "Printer jams"  # the row survived
    assert scalar(url, "SELECT count(*) FROM audit_events") == 1
    assert {"guardrail_status", "suggested_resolution", "external_event_id", "retrieved_documents"} <= columns(url, "tickets")
    assert scalar(url, f"SELECT guardrail_status FROM tickets WHERE id = '{LEGACY_TICKET_ID}'") is None  # new columns start empty
    assert TABLES <= table_names(url)  # the tables that did not exist were created
    assert differences(url) == [], "after adoption the database must match the models"


def test_adoption_adds_the_ticket_uniqueness_rule(scratch):
    _, url = scratch
    run_sql(url, *LEGACY)
    upgrade()

    run_sql(url, "UPDATE tickets SET external_event_id = 'evt-1'")
    with pytest.raises(Exception, match="uq_tickets_source_external_event"):
        run_sql(url, f"INSERT INTO tickets (id, source, requester, title, description, status, external_event_id, created_at, updated_at) "
                     f"VALUES (gen_random_uuid(), 'web', 'a@b.c', 't', 'd', 'new', 'evt-1', now(), now())")


def test_a_drifted_database_stops_with_an_explanation_and_is_left_untouched(scratch):
    _, url = scratch
    run_sql(url, "CREATE TABLE tickets (id UUID PRIMARY KEY, source VARCHAR(20) NOT NULL)")  # no title: a NOT NULL column is missing

    with pytest.raises(Exception, match="no NOT NULL column 'title'"):
        upgrade()

    assert columns(url, "tickets") == {"id", "source"}  # nothing was changed
    assert "alembic_version" not in table_names(url)  # and it was not marked as migrated
    assert "users" not in table_names(url)


# ------------------------------------------------------------------ rolling back
def test_the_users_migration_can_be_undone_without_touching_tickets(scratch):
    _, url = scratch
    run_sql(url, *LEGACY)
    upgrade()

    command.downgrade(alembic_config(), "0001")

    assert "users" not in table_names(url) and "user_sessions" not in table_names(url)
    assert scalar(url, "SELECT count(*) FROM tickets") == 1


def test_the_baseline_can_never_be_downgraded_because_that_would_drop_the_data(scratch):
    _, url = scratch
    run_sql(url, *LEGACY)
    upgrade()

    with pytest.raises(NotImplementedError):
        command.downgrade(alembic_config(), "base")

    assert scalar(url, "SELECT count(*) FROM tickets") == 1 and scalar(url, "SELECT version_num FROM alembic_version") == "0001"


def test_the_migrations_can_be_rendered_as_sql_without_a_database(monkeypatch):
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", "postgresql+psycopg://x:x@localhost/none")
    config = alembic_config()
    config.output_buffer = io.StringIO()

    command.upgrade(config, "head", sql=True)

    sql = config.output_buffer.getvalue()
    assert "CREATE TABLE tickets" in sql and "CREATE TABLE users" in sql and "DROP TABLE" not in sql
