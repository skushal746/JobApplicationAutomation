import logging
"""Build the tailored resume and cover letter from the Word templates in backend/assets.

1. resume.docx: keywords are added under the matching SKILLS lines. Nothing else changes.
2. cover_letter.docx is the reference letter. The model rewrites its body for the new job, keeping
   the same voice and facts, and the greeting, closing and signature are kept as they are.
3. Both .docx files are converted to PDF with LibreOffice.
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .constants import COVER_LETTER
from .convert import docx_to_pdf
from .docx_template import (
    apply_skills,
    cover_letter_body,
    docx_text,
    load_docx,
    rewrite_cover_letter,
    save_docx,
    skill_categories,
)
from .llm import generate_bundle
logger = logging.getLogger(__name__)


ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
# The resume choices offered in the UI. Keys are stored with each document set.
RESUME_TEMPLATES = {
    "resume": ASSETS_DIR / "resume.docx",
    "resume1": ASSETS_DIR / "resume1.docx",
}
DEFAULT_RESUME = "resume"
RESUME_TEMPLATE = RESUME_TEMPLATES[DEFAULT_RESUME]
COVER_TEMPLATE = ASSETS_DIR / "cover_letter.docx"


def resume_template_path(key: str) -> Path:
    """Return the file for a resume choice. Raises ValueError for anything not in RESUME_TEMPLATES."""
    if key not in RESUME_TEMPLATES:
        raise ValueError(f"Unknown resume template: {key}")
    return RESUME_TEMPLATES[key]


@dataclass
class GeneratedDocs:
    company: str
    job_title: str
    keywords: list[str]
    cover_letter_text: str
    resume_pdf: bytes
    cover_letter_pdf: bytes
    skill_report: dict
    llm_output: dict
    llm_meta: dict


def ensure_keywords_in_text(text: str, keywords: list[str]) -> str:
    """Append a closing sentence for any keyword the cover letter does not mention."""
    lowered = text.lower()
    missing = [k for k in keywords if k.lower() not in lowered]
    if not missing:
        return text
    return text + "\n\nAreas of relevance to this role include " + ", ".join(missing) + "."


def build_sample_documents(company: str, job_title: str) -> GeneratedDocs:
    """Placeholder resume and cover letter for seed data. Nothing is generated and the model is not called."""
    resume_pdf = docx_to_pdf(save_docx(load_docx(RESUME_TEMPLATE)))
    cover = load_docx(COVER_TEMPLATE)
    body = ["This is a placeholder cover letter for testing the document links. It contains no generated content."]
    rewrite_cover_letter(cover, body)
    return GeneratedDocs(
        company=company,
        job_title=job_title,
        keywords=[],
        cover_letter_text="\n\n".join(body),
        resume_pdf=resume_pdf,
        cover_letter_pdf=docx_to_pdf(save_docx(cover)),
        skill_report={},
        llm_output={},
        llm_meta={},
    )


def build_documents(job_description: str, job_url: str, resume_key: str = DEFAULT_RESUME) -> GeneratedDocs:
    resume = load_docx(resume_template_path(resume_key))
    categories = skill_categories(resume)
    logger.info("Resume template '%s' loaded: %d skills categories", resume_key, len(categories))

    reference = load_docx(COVER_TEMPLATE)
    reference_body = "\n\n".join(cover_letter_body(reference))

    bundle = generate_bundle(
        job_description,
        job_url,
        resume_text=docx_text(resume),
        categories=categories,
        about_me="\n".join(COVER_LETTER["about_me"]),
        reference_letter=reference_body,
    )

    llm_meta = bundle.pop("_llm", {})
    company = str(bundle["company"]).strip() or "Hiring Team"
    job_title = str(bundle["job_title"]).strip() or "Role"
    keywords = list(dict.fromkeys(k.strip() for k in bundle["keywords"] if k and k.strip()))

    skill_report = apply_skills(resume, bundle.get("skill_additions", {}), keywords)
    logger.info(
        "Skills for %s: %d placed under categories, %d on Additional Keywords, %d already present",
        job_title,
        sum(len(v) for v in skill_report["placed"].values()),
        len(skill_report["additional"]),
        len(skill_report["skipped"]),
    )
    resume_docx = save_docx(resume)

    paragraphs = [p.strip() for p in bundle["cover_letter_paragraphs"] if p.strip()]
    body = ensure_keywords_in_text("\n\n".join(paragraphs), keywords)
    cover = load_docx(COVER_TEMPLATE)
    rewrite_cover_letter(cover, body.split("\n\n"))
    cover_docx = save_docx(cover)
    logger.info(
        "Cover letter for %s: %d reference paragraphs revised into %d",
        job_title,
        len(cover_letter_body(reference)),
        len(body.split("\n\n")),
    )
    logger.info("Converting resume and cover letter to PDF")

    return GeneratedDocs(
        company=company,
        job_title=job_title,
        keywords=keywords,
        cover_letter_text=body,
        resume_pdf=docx_to_pdf(resume_docx),
        cover_letter_pdf=docx_to_pdf(cover_docx),
        skill_report=skill_report,
        llm_output=bundle,
        llm_meta=llm_meta,
    )
