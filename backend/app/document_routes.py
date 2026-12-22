import logging
import json
from datetime import date

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .generation import (
    FINISHED,
    IN_PROGRESS,
    MAX_URLS_PER_BATCH,
    create_pending,
    find_application_by_url,
    generate_batch,
    invalid_urls,
)
from .generator import build_documents
from .job_fetch import JobFetchError, fetch_job_description
from .errors import DocumentError
from .models import Application, GeneratedDocument
from .urls import normalize_job_url

router = APIRouter(prefix="/api/documents", tags=["documents"])
logger = logging.getLogger(__name__)


NEW_APPLICATION_STATUS = "Wishlist"


class DocumentCreate(BaseModel):
    job_url: str = Field(min_length=1, max_length=1000)
    # Optional fallback for postings that cannot be fetched (e.g. JavaScript-rendered pages).
    job_description: str | None = Field(default=None, max_length=30_000)
    # Link to this application. If omitted, the application with the same URL is used, or a new one is created.
    application_id: int | None = None


class BatchItem(BaseModel):
    job_url: str = Field(min_length=1, max_length=1000)
    resume: Literal["resume", "resume1"] = "resume"


class BatchCreate(BaseModel):
    items: list[BatchItem] = Field(min_length=1)


class DocumentGenerate(BaseModel):
    # Text to use instead of the job page. Omit it to reuse the stored text, or fetch the page again.
    job_description: str | None = Field(default=None, max_length=30_000)


class DocumentDetails(BaseModel):
    id: int
    job_url: str
    company: str
    job_title: str
    keywords: list[str]
    cover_letter_text: str
    created_at: str
    application_id: int | None
    application_status: str | None
    skill_report: dict | None  # placed / additional / skipped / skills_after
    llm_meta: dict | None  # provider, model, attempts
    llm_output: dict | None  # what the model returned, before it was applied


def _provider_label(raw: str | None) -> str | None:
    """Short description of the model that wrote a document set, e.g. 'groq (openai/gpt-oss-120b), after Gemini failed'."""
    if not raw:
        return None
    meta = json.loads(raw)
    provider = meta.get("provider")
    if not provider:
        return None
    label = f"{provider} ({meta.get('model', '')})"
    if any(line.startswith("gemini") for line in meta.get("attempts", [])) and provider != "gemini":
        label += ", after Gemini failed"
    elif meta.get("attempts"):
        label += ", after retries"
    return label


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_url: str
    company: str
    job_title: str
    keywords: list[str]
    cover_letter_text: str
    created_at: str
    application_id: int | None
    application_status: str | None
    llm_provider: str | None
    status: str  # IN_PROGRESS, FINISHED or FAILED
    error: str | None
    resume_template: str
    job_description: str | None

    @classmethod
    def from_row(cls, row: GeneratedDocument, application_status: str | None) -> "DocumentOut":
        return cls(
            id=row.id,
            job_url=row.job_url,
            company=row.company,
            job_title=row.job_title,
            keywords=json.loads(row.keywords),
            cover_letter_text=row.cover_letter_text,
            created_at=row.created_at.isoformat(timespec="seconds"),
            application_id=row.application_id,
            application_status=application_status,
            llm_provider=_provider_label(row.llm_meta),
            status=row.status,
            error=row.error,
            resume_template=row.resume_template,
            job_description=row.job_description,
        )


def _get_or_404(db: Session, doc_id: int) -> GeneratedDocument:
    row = db.get(GeneratedDocument, doc_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Document set not found")
    return row


def _application_or_404(db: Session, application_id: int) -> Application:
    application = db.get(Application, application_id)
    if application is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return application


def _status_by_application(db: Session) -> dict[int, str]:
    return dict(db.execute(select(Application.id, Application.status)).all())


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)):
    rows = db.scalars(select(GeneratedDocument).order_by(GeneratedDocument.id.desc())).all()
    statuses = _status_by_application(db)
    return [DocumentOut.from_row(row, statuses.get(row.application_id)) for row in rows]


@router.post("/batch", response_model=list[DocumentOut], status_code=202)
def create_batch(payload: BatchCreate, background: BackgroundTasks, db: Session = Depends(get_db)):
    """Queue one generation per item. The rows come back as IN_PROGRESS and turn FINISHED or FAILED later."""
    items = [(item.job_url.strip(), item.resume) for item in payload.items]
    if len(items) > MAX_URLS_PER_BATCH:
        raise HTTPException(status_code=422, detail=f"Enter at most {MAX_URLS_PER_BATCH} URLs at a time.")
    bad = invalid_urls([url for url, _ in items])
    if bad:
        raise HTTPException(status_code=422, detail=f"Not a valid http or https URL: {', '.join(bad)}")

    rows = create_pending(db, items)
    db.commit()
    for row in rows:
        db.refresh(row)
    logger.info(
        "Batch queued: %d URL(s) %s",
        len(items),
        ", ".join(f"{url} (resume={resume})" for url, resume in items),
    )
    background.add_task(generate_batch, [row.id for row in rows])
    return [DocumentOut.from_row(row, None) for row in rows]


@router.post("/{doc_id}/generate", response_model=DocumentOut, status_code=202)
def generate_again(
    doc_id: int, payload: DocumentGenerate, background: BackgroundTasks, db: Session = Depends(get_db)
):
    """Generate this document set again, optionally with a job description typed in by hand."""
    row = _get_or_404(db, doc_id)
    if row.status == IN_PROGRESS:
        raise HTTPException(status_code=409, detail="This document set is already being generated.")
    text = (payload.job_description or "").strip()
    if text:
        row.job_description = text
    row.status = IN_PROGRESS
    row.error = None
    db.commit()
    db.refresh(row)
    logger.info("Document set %d queued again (%s)", row.id, "with new text" if text else "same source")
    background.add_task(generate_batch, [row.id])
    return DocumentOut.from_row(row, None)


@router.post("", response_model=DocumentOut, status_code=201)
def create_documents(payload: DocumentCreate, db: Session = Depends(get_db)):
    job_url = payload.job_url.strip()
    chosen = None
    if payload.application_id is not None:
        chosen = _application_or_404(db, payload.application_id)

    job_text = (payload.job_description or "").strip()
    if not job_text:
        try:
            job_text = fetch_job_description(job_url)
        except JobFetchError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    try:
        docs = build_documents(job_text, job_url)
    except DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    # Only create tracker entries once generation has succeeded.
    application = chosen or find_application_by_url(db, job_url)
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

    row = GeneratedDocument(
        job_url=job_url,
        company=docs.company,
        job_title=docs.job_title,
        keywords=json.dumps(docs.keywords),
        cover_letter_text=docs.cover_letter_text,
        resume_pdf=docs.resume_pdf,
        cover_letter_pdf=docs.cover_letter_pdf,
        application_id=application.id,
        skill_report=json.dumps(docs.skill_report),
        llm_output=json.dumps(docs.llm_output),
        llm_meta=json.dumps(docs.llm_meta),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return DocumentOut.from_row(row, application.status)


@router.get("/{doc_id}/details", response_model=DocumentDetails)
def document_details(doc_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, doc_id)
    application = db.get(Application, row.application_id) if row.application_id else None
    return DocumentDetails(
        id=row.id,
        job_url=row.job_url,
        company=row.company,
        job_title=row.job_title,
        keywords=json.loads(row.keywords),
        cover_letter_text=row.cover_letter_text,
        created_at=row.created_at.isoformat(timespec="seconds"),
        application_id=row.application_id,
        application_status=application.status if application else None,
        skill_report=json.loads(row.skill_report) if row.skill_report else None,
        llm_output=json.loads(row.llm_output) if row.llm_output else None,
        llm_meta=json.loads(row.llm_meta) if row.llm_meta else None,
    )


def _pdf_response(content: bytes | None, filename: str, row: GeneratedDocument) -> Response:
    if row.status != FINISHED or content is None:
        raise HTTPException(status_code=409, detail=f"Documents are not ready (status {row.status}).")
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{doc_id}/resume.pdf")
def download_resume(doc_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, doc_id)
    return _pdf_response(row.resume_pdf, f"Resume-{row.company}-{row.id}.pdf", row)


@router.get("/{doc_id}/cover-letter.pdf")
def download_cover_letter(doc_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, doc_id)
    return _pdf_response(row.cover_letter_pdf, f"Cover-Letter-{row.company}-{row.id}.pdf", row)


@router.delete("/{doc_id}", status_code=204)
def delete_documents(doc_id: int, db: Session = Depends(get_db)):
    row = _get_or_404(db, doc_id)
    db.delete(row)
    db.commit()
    return Response(status_code=204)
