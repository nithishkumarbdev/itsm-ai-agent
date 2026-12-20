"""Baseline schema: the complete database as it stood when Alembic was introduced.

* **Fresh database:** creates every table, index and constraint.
* **Database created earlier by `Base.metadata.create_all` (any phase):** *bridges* it. Each table is
  inspected; missing nullable columns, indexes and the ticket uniqueness rule are added; missing tables
  are created. Nothing is dropped or rewritten, so existing tickets, audit events and knowledge-base
  data are kept. If a column the application needs and cannot default (a NOT NULL column) is missing,
  the migration stops with an explanation instead of guessing: that database has drifted and needs a
  person's decision. This is why the baseline is a real migration and not a blind `alembic stamp head`.

This file is frozen history: never edit it to follow later model changes. Add a new migration.
Take a backup before running it on a database that holds data.
"""

import logging

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

# (name, type, nullable). Types are written out here, not imported from the models.
TABLES: dict[str, dict] = {
    "tickets": {
        "columns": [
            ("id", sa.Uuid(), False),
            ("source", sa.String(20), False),
            ("requester", sa.String(320), False),
            ("title", sa.String(200), False),
            ("description", sa.Text(), False),
            ("status", sa.String(30), False),
            ("external_event_id", sa.String(200), True),
            ("category", sa.String(50), True),
            ("priority", sa.String(10), True),
            ("urgency", sa.String(20), True),
            ("impact", sa.String(20), True),
            ("assigned_team", sa.String(100), True),
            ("classification_confidence", sa.Float(), True),
            ("classification_reason", sa.Text(), True),
            ("retrieved_documents", sa.JSON(), True),
            ("suggested_resolution", sa.Text(), True),
            ("resolution_confidence", sa.Float(), True),
            ("resolution_sources", sa.JSON(), True),
            ("auto_resolution_eligible", sa.Boolean(), True),
            ("guardrail_status", sa.String(30), True),
            ("created_at", sa.DateTime(timezone=True), False),
            ("updated_at", sa.DateTime(timezone=True), False),
        ],
        "primary_key": ("tickets_pkey", ["id"]),
        "uniques": [("uq_tickets_source_external_event", ["source", "external_event_id"])],
        "indexes": [("ix_tickets_status", ["status"])],
        "foreign_keys": [],
    },
    "audit_events": {
        "columns": [
            ("id", sa.Integer(), False),
            ("ticket_id", sa.Uuid(), False),
            ("event_type", sa.String(50), False),
            ("message", sa.Text(), False),
            ("details", sa.JSON(), True),
            ("created_at", sa.DateTime(timezone=True), False),
        ],
        "primary_key": ("audit_events_pkey", ["id"]),
        "uniques": [],
        "indexes": [("ix_audit_events_ticket_id", ["ticket_id"])],
        "foreign_keys": [("audit_events_ticket_id_fkey", ["ticket_id"], "tickets", ["id"])],
        "autoincrement": "id",
    },
    "knowledge_documents": {
        "columns": [
            ("id", sa.Uuid(), False),
            ("title", sa.String(200), False),
            ("category", sa.String(50), False),
            ("content", sa.Text(), False),
            ("version", sa.Integer(), False),
            ("is_active", sa.Boolean(), False),
            ("metadata", sa.JSON(), False),
            ("created_at", sa.DateTime(timezone=True), False),
            ("updated_at", sa.DateTime(timezone=True), False),
        ],
        "primary_key": ("knowledge_documents_pkey", ["id"]),
        "uniques": [("knowledge_documents_title_key", ["title"])],
        "indexes": [("ix_knowledge_documents_category", ["category"]), ("ix_knowledge_documents_is_active", ["is_active"])],
        "foreign_keys": [],
    },
    "knowledge_chunks": {
        "columns": [
            ("id", sa.Uuid(), False),
            ("document_id", sa.Uuid(), False),
            ("chunk_index", sa.Integer(), False),
            ("section", sa.Text(), False),
            ("content", sa.Text(), False),
            ("document_version", sa.Integer(), False),
            ("embedding_model", sa.String(100), False),
            ("embedding", postgresql.ARRAY(sa.Float()), False),
            ("created_at", sa.DateTime(timezone=True), False),
            ("updated_at", sa.DateTime(timezone=True), False),
        ],
        "primary_key": ("knowledge_chunks_pkey", ["id"]),
        "uniques": [("knowledge_chunks_document_id_chunk_index_key", ["document_id", "chunk_index"])],
        "indexes": [("ix_knowledge_chunks_document_id", ["document_id"])],
        "foreign_keys": [("knowledge_chunks_document_id_fkey", ["document_id"], "knowledge_documents", ["id"])],
    },
}
ORDER = ["tickets", "audit_events", "knowledge_documents", "knowledge_chunks"]  # parents before children


class SchemaDrift(RuntimeError):
    """An existing table is missing something the migration cannot safely invent."""


def _create_table(name: str) -> None:
    spec = TABLES[name]
    columns = []
    for col_name, col_type, nullable in spec["columns"]:
        kwargs = {"nullable": nullable}
        if spec.get("autoincrement") == col_name:
            kwargs["autoincrement"] = True
        columns.append(sa.Column(col_name, col_type, **kwargs))
    constraints = [sa.PrimaryKeyConstraint(*spec["primary_key"][1], name=spec["primary_key"][0])]
    constraints += [sa.UniqueConstraint(*cols, name=n) for n, cols in spec["uniques"]]
    constraints += [sa.ForeignKeyConstraint(cols, [f"{ref}.{c}" for c in ref_cols], name=n) for n, cols, ref, ref_cols in spec["foreign_keys"]]
    op.create_table(name, *columns, *constraints)
    for index_name, cols in spec["indexes"]:
        op.create_index(index_name, name, cols)


def _bridge_table(insp: sa.Inspector, name: str) -> None:
    spec = TABLES[name]
    existing = {c["name"]: c for c in insp.get_columns(name)}
    for col_name, col_type, nullable in spec["columns"]:
        if col_name not in existing:
            if not nullable:
                raise SchemaDrift(
                    f"Table '{name}' exists but has no NOT NULL column '{col_name}', and a value for existing rows cannot be invented. "
                    "Back up the database, add the column by hand with a value that is correct for your data, then run the migration again."
                )
            log.info("bridge: adding column %s.%s", name, col_name)
            op.add_column(name, sa.Column(col_name, col_type, nullable=True))
        elif not nullable and existing[col_name]["nullable"]:
            log.warning("bridge: %s.%s is nullable in the database but NOT NULL in the models; left unchanged (check with scripts/check_schema.py)", name, col_name)
    have_indexes = {i["name"] for i in insp.get_indexes(name)}
    for index_name, cols in spec["indexes"]:
        if index_name not in have_indexes:
            log.info("bridge: creating index %s", index_name)
            op.create_index(index_name, name, cols)
    have_uniques = {tuple(u["column_names"]) for u in insp.get_unique_constraints(name)} | {
        tuple(i["column_names"]) for i in insp.get_indexes(name) if i.get("unique")
    }
    for unique_name, cols in spec["uniques"]:
        if tuple(cols) not in have_uniques:
            log.info("bridge: creating unique constraint %s", unique_name)
            op.create_unique_constraint(unique_name, name, cols)


def upgrade() -> None:
    if context.is_offline_mode():  # `alembic upgrade --sql`: no database to inspect, so assume an empty one
        for name in ORDER:
            _create_table(name)
        return
    insp = sa.inspect(op.get_bind())
    present = set(insp.get_table_names())
    for name in ORDER:
        if name in present:
            _bridge_table(insp, name)
        else:
            log.info("creating table %s", name)
            _create_table(name)


def downgrade() -> None:
    raise NotImplementedError(
        "The baseline migration is never reversed: that would drop every ticket, audit event and knowledge-base document. "
        "Restore from a backup instead."
    )
