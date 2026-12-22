"""Edit the Word templates in backend/assets.

resume.docx: the lines under the SKILLS heading ("Label: items") get job keywords appended.
cover_letter.docx: placeholders such as {{COMPANY}} are replaced, and {{BODY}} becomes the letter paragraphs.
"""

import copy
import io
import re
from pathlib import Path

from docx import Document
from docx.shared import Pt
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from .errors import DocumentError

ADDITIONAL_LABEL = "Additional Keywords"
SKILLS_HEADING = re.compile(r"^\s*skills\s*$", re.IGNORECASE)
SECTION_HEADING = re.compile(r"^[A-Z][A-Z &/]+$")  # all-caps line such as WORK EXPERIENCE or PROJECTS
PARENTHETICAL = re.compile(r"\s*\(.*?\)")


class TemplateError(DocumentError):
    status_code = 500


def load_docx(path: Path) -> Document:
    if not path.is_file():
        raise TemplateError(f"Template not found: backend/assets/{path.name}")
    return Document(str(path))


def save_docx(doc: Document) -> bytes:
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def docx_text(doc: Document) -> str:
    return "\n".join(p.text for p in doc.paragraphs if p.text.strip())


def _skills_block(doc: Document) -> list[Paragraph]:
    paragraphs = doc.paragraphs
    start = next((i for i, p in enumerate(paragraphs) if SKILLS_HEADING.match(p.text)), None)
    if start is None:
        return []
    end = len(paragraphs)
    for i in range(start + 1, len(paragraphs)):
        text = paragraphs[i].text.strip()
        if text and SECTION_HEADING.match(text):
            end = i
            break
    return paragraphs[start + 1 : end]


def _skill_lines(doc: Document) -> list[tuple[str, Paragraph]]:
    lines = []
    for p in _skills_block(doc):
        label, sep, _ = p.text.partition(":")
        if sep and label.strip():
            lines.append((label.strip(), p))
    return lines


def skill_categories(doc: Document) -> list[str]:
    return [label for label, _ in _skill_lines(doc)]


def _names(items_text: str) -> set[str]:
    """Comparable skill names.

    'RAG (Retrieval-Augmented Generation)' gives 'rag (...)', 'rag' and the names inside the brackets,
    so 'PostgreSQL (pgvector)' also counts as 'pgvector'.
    """
    names: set[str] = set()
    for item in items_text.split(","):
        item = item.strip().lower()
        if not item:
            continue
        names.add(item)
        names.add(PARENTHETICAL.sub("", item).strip())
        for inner in re.findall(r"\(([^)]*)\)", item):
            names.update(part.strip() for part in inner.split(",") if part.strip())
    return names


def _set_text(p: Paragraph, text: str) -> None:
    runs = p.runs
    if not runs:
        p.add_run(text)
        return
    runs[0].text = text
    for run in runs[1:]:
        run.text = ""


KEYWORD_FONT = "Carlito"
KEYWORD_SIZE_PT = 10


def _style_keywords(run: Run) -> Run:
    """Keyword text is always Carlito 10 pt, whatever the template line uses."""
    run.font.name = KEYWORD_FONT
    run.font.size = Pt(KEYWORD_SIZE_PT)
    return run


def _append_items(p: Paragraph, items: list[str]) -> None:
    """Add items to the end of a 'Label: items' line, copying the formatting of the item text."""
    runs = p.runs
    if not runs:
        _style_keywords(p.add_run(", " + ", ".join(items) + "."))
        return
    last = runs[-1]
    if last.text.rstrip().endswith("."):
        last.text = last.text.rstrip()[:-1]
    reference = next((r for r in reversed(runs) if r.text.strip() and not r.bold), runs[-1])
    new_element = copy.deepcopy(reference._r)
    last._r.addnext(new_element)
    _style_keywords(Run(new_element, p)).text = ", " + ", ".join(items) + "."


def _add_line(after: Paragraph, label: str, items: list[str]) -> None:
    """Insert a new 'Label: items' line after `after`, using its formatting."""
    new_element = copy.deepcopy(after._p)
    after._p.addnext(new_element)
    new = Paragraph(new_element, after._parent)
    runs = new.runs
    if len(runs) <= 1:
        # Label and keywords share one run: keep the label as it was and put the keywords in their own run.
        if runs:
            runs[0].text = f"{label}: "
        else:
            new.add_run(f"{label}: ")
        _style_keywords(new.add_run(", ".join(items) + "."))
        return
    runs[0].text = f"{label}: "
    rest = runs[1:]
    keep = next((r for r in rest if not r.bold and r.text.strip()), rest[-1])
    for run in rest:
        run.text = ""
    keep.text = ", ".join(items) + "."
    _style_keywords(keep)


def apply_skills(doc: Document, additions: dict[str, list[str]], keywords: list[str]) -> dict:
    """Add keywords to the skills lines and report what happened to each one.

    A keyword goes under the category the model chose, if that category exists in the resume.
    Keywords already listed in the skills section are skipped. Anything left over goes on a new
    "Additional Keywords" line, so every keyword ends up in the document.

    Returns placed (category -> keywords added), additional, skipped (already in the resume)
    and skills_after (each skills line as it reads after editing).
    """
    lines = _skill_lines(doc)
    if not lines:
        raise TemplateError("resume.docx needs a SKILLS section with 'Label: items' lines.")

    by_label = {label.lower(): (label, p) for label, p in lines}
    present: set[str] = set()
    for _, p in lines:
        present |= _names(p.text.partition(":")[2])
    original = set(present)

    placed: dict[str, list[str]] = {}
    extra: list[str] = []
    skipped: list[str] = []

    def take(keyword: str, category: str | None) -> None:
        name = keyword.strip()
        if not name:
            return
        key = name.lower()
        bare = PARENTHETICAL.sub("", key).strip()
        if key in present or bare in present:
            if (key in original or bare in original) and name not in skipped:
                skipped.append(name)
            return
        present.update({key, bare})
        target = by_label.get(category.strip().lower()) if category else None
        if target:
            placed.setdefault(target[0], []).append(name)
        else:
            extra.append(name)

    for category, items in additions.items():
        for item in items:
            take(item, category)
    for keyword in keywords:
        take(keyword, None)

    for label, items in placed.items():
        _append_items(by_label[label.lower()][1], items)
    if extra:
        _add_line(lines[-1][1], ADDITIONAL_LABEL, extra)

    skills_after = {label: p.text.partition(":")[2].strip() for label, p in _skill_lines(doc)}
    return {"placed": placed, "additional": extra, "skipped": skipped, "skills_after": skills_after}


GREETING = re.compile(r"^\s*dear\b", re.IGNORECASE)
CLOSING = re.compile(r"^\s*(regards|sincerely|best regards|best|warm regards|respectfully|thank you)\s*[,.]?\s*$", re.IGNORECASE)


def _letter_bounds(doc: Document) -> tuple[int, int]:
    """Index of the greeting line and of the closing line. The body lies between them.

    With no closing line, the body runs to the end of the document and no sign-off is kept.
    """
    paragraphs = doc.paragraphs
    start = next((i for i, p in enumerate(paragraphs) if GREETING.match(p.text)), None)
    if start is None:
        raise TemplateError("cover_letter.docx needs a greeting line starting with 'Dear'.")
    end = next((i for i in range(start + 1, len(paragraphs)) if CLOSING.match(paragraphs[i].text)), None)
    return start, (len(paragraphs) if end is None else end)


def cover_letter_body(doc: Document) -> list[str]:
    """The body paragraphs of the cover letter, as plain text."""
    start, end = _letter_bounds(doc)
    return [p.text.strip() for p in doc.paragraphs[start + 1 : end] if p.text.strip()]


def rewrite_cover_letter(doc: Document, body: list[str]) -> None:
    """Replace the body with new paragraphs. The greeting, closing and signature are kept as they are."""
    if not body:
        raise TemplateError("The cover letter body is empty.")
    start, end = _letter_bounds(doc)
    paragraphs = doc.paragraphs
    anchor = paragraphs[start]
    style_source = copy.deepcopy((paragraphs[start + 1] if end > start + 1 else paragraphs[start])._p)
    for p in paragraphs[start + 1 : end]:
        p._p.getparent().remove(p._p)

    for text in body:
        new_element = copy.deepcopy(style_source)
        anchor._p.addnext(new_element)
        anchor = Paragraph(new_element, paragraphs[start]._parent)
        _set_text(anchor, text)
