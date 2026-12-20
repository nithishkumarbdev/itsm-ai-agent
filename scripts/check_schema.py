"""Compare the database with the models and fail on any difference.

    python -m scripts.check_schema

Run it after `alembic upgrade head`. It uses Alembic's own comparison, so anything a future
`alembic revision --autogenerate` would want to change is reported. Exit code: 0 same, 1 different.
Read-only: it never changes the database.
"""

import sys

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine

import app.models  # noqa: F401  (registers every table)
from app.core.config import settings
from app.db.database import Base


def differences(database_url: str) -> list:
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(connection, opts={"compare_type": True})
            return compare_metadata(context, Base.metadata)
    finally:
        engine.dispose()


def main() -> int:
    found = differences(settings.database_url)
    if not found:
        print("The database matches the models.")
        return 0
    print(f"The database differs from the models ({len(found)} difference(s)):")
    for item in found:
        print(f"  {item}")
    print("Create a migration (alembic revision --autogenerate) or fix the database; see docs/database-and-migrations.md.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
