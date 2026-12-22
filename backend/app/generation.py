"""Generating resumes and cover letters for one or more job URLs.

A batch first saves one row per URL with status IN_PROGRESS and returns straight away. A background
task then works through those rows one at a time and marks each FINISHED or FAILED.
"""

import json
import logging
import time
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import SessionLocal
from .errors import DocumentError
from .generator import DEFAULT_RESUME, build_documents
from .job_fetch import JobFetchError, fetch_job_description
from .models import Application, GeneratedDocument
from .urls import normalize_job_url
logger = logging.getLogger(__name__)



IN_PROGRESS = "IN_PROGRESS"
FINISHED = "FINISHED"
FAILED = "FAILED"
NEW_APPLICATION_STATUS = "Wishlist"
MAX_URLS_PER_BATCH = 20
PENDING_TITLE = "Pending"


def invalid_urls(urls: list[str]) -> list[str]:
    return [
        url
        for url in urls
        if urlparse(url).scheme not in {"http", "https"} or not urlparse(url).netloc
    ]


def find_application_by_url(db: Session, job_url: str) -> Application | None:
    target = normalize_job_url(job_url)
    candidates = db.scalars(
        select(Application).where(Application.job_url.is_not(None)).order_by(Application.id.desc())
    ).all()
    for application in candidates:
        if normalize_job_url(application.job_url) == target:
            return application
    return None


def create_pending(db: Session, items: list[tuple[str, str]]) -> list[GeneratedDocument]:
    """items are (job_url, resume_template) pairs."""
    rows = []
    for url, resume_key in items:
        row = GeneratedDocument(
            job_url=url,
            company=(urlparse(url).netloc or PENDING_TITLE)[:200],
            job_title=PENDING_TITLE,
            keywords="[]",
            cover_letter_text="",
            status=IN_PROGRESS,
            error=None,
            resume_template=resume_key,
        )
        db.add(row)
        rows.append(row)
    db.flush()
    return rows


def _mark_failed(doc_id: int, message: str) -> None:
    logger.warning("Document set %d FAILED: %s", doc_id, message)
    with SessionLocal() as db:
        row = db.get(GeneratedDocument, doc_id)
        if row is None:
            return  # deleted while it was waiting
        row.status = FAILED
        row.error = message[:2000]
        db.commit()


def generate_for_row(doc_id: int) -> None:
    """Generate the documents for one row and store the result, or the reason it failed."""
    with SessionLocal() as db:
        row = db.get(GeneratedDocument, doc_id)
        if row is None:
            return
        job_url = row.job_url
        resume_key = row.resume_template or DEFAULT_RESUME
        started = time.monotonic()
        logger.info("Document set %d started: %s (resume=%s)", doc_id, job_url, resume_key)
        try:
            stored = (row.job_description or "").strip()
            job_text = stored or fetch_job_description(job_url)
            source = "stored text" if stored else "job page"
            logger.info("Document set %d: job description from %s (%d characters)", doc_id, source, len(job_text))
            docs = build_documents(job_text, job_url, resume_key)

            # Only create tracker entries once generation has succeeded.
            application = find_application_by_url(db, job_url)
            if application is None:
                application = Application(
                    company=docs.company,
                    role_title=docs.job_title,
                    job_url=job_url,
                    status=NEW_APPLICATION_STATUS,
                    applied_on=None,
                )
                db.add(application)
                db.flush()
                logger.info("Document set %d: new application %d created (Wishlist)", doc_id, application.id)
            else:
                logger.info("Document set %d: linked to existing application %d", doc_id, application.id)

            row.company = docs.company
            row.job_title = docs.job_title
            row.keywords = json.dumps(docs.keywords)
            row.cover_letter_text = docs.cover_letter_text
            row.resume_pdf = docs.resume_pdf
            row.cover_letter_pdf = docs.cover_letter_pdf
            row.application_id = application.id
            row.skill_report = json.dumps(docs.skill_report)
            row.llm_output = json.dumps(docs.llm_output)
            row.llm_meta = json.dumps(docs.llm_meta)
            row.status = FINISHED
            row.error = None
            db.commit()
            logger.info(
                "Document set %d FINISHED in %.1fs: %s - %s",
                doc_id,
                time.monotonic() - started,
                docs.company,
                docs.job_title,
            )
            return
        except JobFetchError as exc:
            message = str(exc)
        except DocumentError as exc:
            message = str(exc)
        except Exception as exc:  # keep the batch going whatever goes wrong with one URL
            logger.exception("Generation failed for %s", job_url)
            message = f"Unexpected error: {exc}"
        db.rollback()

    _mark_failed(doc_id, message)


def generate_batch(doc_ids: list[int]) -> None:
    logger.info("Batch started: %d document set(s) to generate", len(doc_ids))
    started = time.monotonic()
    for doc_id in doc_ids:
        generate_for_row(doc_id)
    logger.info("Batch finished in %.1fs", time.monotonic() - started)


def fail_interrupted(db: Session) -> int:
    """Rows still IN_PROGRESS at startup were cut off by a restart. Mark them so they can be generated again."""
    rows = db.scalars(select(GeneratedDocument).where(GeneratedDocument.status == IN_PROGRESS)).all()
    for row in rows:
        row.status = FAILED
        row.error = "Interrupted when the backend restarted. Generate it again."
    db.commit()
    return len(rows)
