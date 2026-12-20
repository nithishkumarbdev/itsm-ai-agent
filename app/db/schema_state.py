"""Tell the operator, loudly, when the database is not at the latest migration.

Migrations are explicit (`alembic upgrade head`; Docker Compose runs them as a one-shot service before the
backend starts). The application never changes the schema itself, so a stale schema would otherwise show up
only as confusing errors later. This only logs: an unreachable database must not stop the application from
starting (the existing behaviour: /health then reports 503).
"""

import logging
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.engine import Engine

logger = logging.getLogger(__name__)
ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def expected_revision() -> str | None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()


def schema_problem(engine: Engine) -> str | None:
    """None when the database is at the latest migration, else a sentence saying what is wrong."""
    try:
        expected = expected_revision()
        with engine.connect() as connection:
            current = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception as exc:  # unreachable database, no alembic_version table, missing files
        return f"cannot confirm the database schema is up to date ({type(exc).__name__}); has `alembic upgrade head` been run?"
    if current != expected:
        return f"the database schema is at revision {current} but this code expects {expected}; run `alembic upgrade head`"
    return None


def require_current_schema(engine: Engine) -> None:
    """For command-line scripts: stop with a clear message instead of creating or changing tables themselves.
    Only migrations change the schema."""
    problem = schema_problem(engine)
    if problem:
        raise SystemExit(f"Error: {problem}")


def check_schema_is_current(engine: Engine) -> None:
    try:
        expected = expected_revision()
        with engine.connect() as connection:
            current = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception as exc:  # unreachable database, no alembic_version table, missing files: all reported, none fatal
        logger.error(
            "cannot confirm the database schema is up to date (%s). "
            "If this database has not been migrated yet, run: alembic upgrade head",
            type(exc).__name__,
        )
        return
    if current != expected:
        logger.error("database schema is at revision %s but the application expects %s: run `alembic upgrade head`", current, expected)
    else:
        logger.info("database schema is at revision %s", current)
