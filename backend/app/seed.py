"""One-time seed data.

Each seed has a name. When it runs successfully, the name is stored in seed_records and the seed is
never run again, even if the rows it created are deleted later. A seed that fails is not recorded, so
it is retried on the next start.
"""

import logging

from sqlalchemy.orm import Session

from .generator import build_sample_documents
from .models import Application, GeneratedDocument, SeedRecord

logger = logging.getLogger(__name__)

DUMMY_COMPANY = "Dummy Corp"
DUMMY_ROLE = "Dummy Role (test)"
DUMMY_JOB_URL = "https://example.com/jobs/dummy-role"


def seed_dummy_application(db: Session) -> None:
    application = Application(
        company=DUMMY_COMPANY,
        role_title=DUMMY_ROLE,
        job_url=DUMMY_JOB_URL,
        status="Applied",
        notes="Test application created on first start. Safe to delete.",
    )
    db.add(application)
    db.flush()

    sample = build_sample_documents(DUMMY_COMPANY, DUMMY_ROLE)
    db.add(
        GeneratedDocument(
            job_url=DUMMY_JOB_URL,
            company=sample.company,
            job_title=sample.job_title,
            keywords="[]",
            cover_letter_text=sample.cover_letter_text,
            resume_pdf=sample.resume_pdf,
            cover_letter_pdf=sample.cover_letter_pdf,
            application_id=application.id,
            skill_report=None,
            llm_output=None,
        )
    )


SEEDS = [
    ("dummy-application-v1", seed_dummy_application),
]


def run_seeds(db: Session) -> None:
    for name, seed in SEEDS:
        if db.get(SeedRecord, name) is not None:
            logger.debug("Seed %s already applied", name)
            continue
        try:
            seed(db)
            db.add(SeedRecord(name=name))
            db.commit()
            logger.info("Applied seed %s", name)
        except Exception:
            db.rollback()
            logger.exception("Seed %s failed; it will be retried on the next start", name)
