"""Small schema migrations for tables that already exist.

create_all() only creates missing tables, so columns added later need an explicit step here.
Each step is skipped when its work is already done, so running them on every start is safe.
"""

import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from .urls import normalize_job_url

logger = logging.getLogger(__name__)

TEXT_COLUMNS = ("skill_report", "llm_output", "llm_meta")


def run_migrations(engine: Engine) -> None:
    inspector = inspect(engine)
    if "generated_documents" not in inspector.get_table_names():
        return  # create_all builds it with the current columns

    columns = {c["name"] for c in inspector.get_columns("generated_documents")}
    if engine.dialect.name != "mysql":
        if columns >= {"application_id", "status", "error", "resume_template", "job_description", *TEXT_COLUMNS}:
            return
        logger.warning("Skipping generated_documents migration for dialect %s", engine.dialect.name)
        return

    if "job_description" not in columns:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE generated_documents ADD COLUMN job_description TEXT NULL"))
        logger.info("Added generated_documents.job_description")

    if "resume_template" not in columns:
        with engine.begin() as conn:
            conn.execute(
                text("ALTER TABLE generated_documents ADD COLUMN resume_template VARCHAR(20) NOT NULL DEFAULT 'resume'")
            )
        logger.info("Added generated_documents.resume_template")

    if "status" not in columns:
        # Existing rows are finished documents, so they get FINISHED. The PDF columns become nullable
        # so that a batch can create a row before its documents exist.
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE generated_documents ADD COLUMN status VARCHAR(20) NOT NULL DEFAULT 'FINISHED'"))
            conn.execute(text("CREATE INDEX ix_generated_documents_status ON generated_documents (status)"))
            conn.execute(text("ALTER TABLE generated_documents ADD COLUMN error TEXT NULL"))
            conn.execute(text("ALTER TABLE generated_documents MODIFY resume_pdf LONGBLOB NULL"))
            conn.execute(text("ALTER TABLE generated_documents MODIFY cover_letter_pdf LONGBLOB NULL"))
        logger.info("Added generated_documents.status, error and nullable PDF columns")

    linked_now = False
    with engine.begin() as conn:
        if "application_id" not in columns:
            conn.execute(text("ALTER TABLE generated_documents ADD COLUMN application_id INT NULL"))
            conn.execute(
                text("CREATE INDEX ix_generated_documents_application_id ON generated_documents (application_id)")
            )
            conn.execute(
                text(
                    "ALTER TABLE generated_documents ADD CONSTRAINT fk_generated_documents_application "
                    "FOREIGN KEY (application_id) REFERENCES applications (id) ON DELETE SET NULL"
                )
            )
            linked_now = True
            logger.info("Added generated_documents.application_id")
        for column in TEXT_COLUMNS:
            if column not in columns:
                conn.execute(text(f"ALTER TABLE generated_documents ADD COLUMN {column} TEXT NULL"))
                logger.info("Added generated_documents.%s", column)

    if linked_now:
        linked = backfill_application_links(engine)
        logger.info("Linked %d existing document sets to applications by URL", linked)


def backfill_application_links(engine: Engine) -> int:
    """Link unlinked document sets to the application whose URL matches. Newest application wins."""
    with engine.begin() as conn:
        apps = conn.execute(
            text("SELECT id, job_url FROM applications WHERE job_url IS NOT NULL ORDER BY id DESC")
        ).all()
        targets: dict[str, int] = {}
        for app_id, url in apps:
            targets.setdefault(normalize_job_url(url), app_id)

        docs = conn.execute(
            text("SELECT id, job_url FROM generated_documents WHERE application_id IS NULL")
        ).all()
        linked = 0
        for doc_id, url in docs:
            app_id = targets.get(normalize_job_url(url))
            if app_id is not None:
                conn.execute(
                    text("UPDATE generated_documents SET application_id = :app WHERE id = :doc"),
                    {"app": app_id, "doc": doc_id},
                )
                linked += 1
        return linked
