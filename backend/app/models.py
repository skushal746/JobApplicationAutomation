from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, LargeBinary, String, Text, func
from sqlalchemy.dialects.mysql import LONGBLOB
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    company: Mapped[str] = mapped_column(String(200))
    role_title: Mapped[str] = mapped_column(String(200))
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    job_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Stored as the enum's string value (see schemas.Status).
    status: Mapped[str] = mapped_column(String(20), default="Applied", index=True)
    applied_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (Index("ix_applications_company", "company"),)


class GeneratedDocument(Base):
    """A resume and cover letter generated for one job posting."""

    __tablename__ = "generated_documents"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    application_id: Mapped[int | None] = mapped_column(
        ForeignKey("applications.id", ondelete="SET NULL"), nullable=True, index=True
    )
    job_url: Mapped[str] = mapped_column(String(1000))
    company: Mapped[str] = mapped_column(String(200))
    job_title: Mapped[str] = mapped_column(String(200))
    keywords: Mapped[str] = mapped_column(Text)  # JSON list of strings
    cover_letter_text: Mapped[str] = mapped_column(Text)
    # IN_PROGRESS, FINISHED or FAILED. Rows are FINISHED unless a batch is generating them.
    status: Mapped[str] = mapped_column(String(20), default="FINISHED", server_default="FINISHED", index=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)  # why generation failed
    # Job description entered by hand. Used instead of fetching the URL when it is set.
    job_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Which resume template was used: "resume" or "resume1".
    resume_template: Mapped[str] = mapped_column(
        String(20), default="resume", server_default="resume"
    )
    # Empty until the documents are finished.
    resume_pdf: Mapped[bytes | None] = mapped_column(
        LargeBinary().with_variant(LONGBLOB(), "mysql"), nullable=True
    )
    cover_letter_pdf: Mapped[bytes | None] = mapped_column(
        LargeBinary().with_variant(LONGBLOB(), "mysql"), nullable=True
    )
    skill_report: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON: placed / skipped / additional
    llm_output: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON: the model's raw answer
    llm_meta: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON: provider, model, attempts
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())



class SeedRecord(Base):
    """One row per seed that has run. A seed is never run again, even if the rows it created are deleted."""

    __tablename__ = "seed_records"

    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    applied_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
