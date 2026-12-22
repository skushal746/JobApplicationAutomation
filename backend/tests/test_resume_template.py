import pytest
from docx import Document

from app.docx_template import (
    TemplateError,
    apply_skills,
    cover_letter_body,
    docx_text,
    load_docx,
    rewrite_cover_letter,
    skill_categories,
)
from app.generator import COVER_TEMPLATE, RESUME_TEMPLATE


def make_resume(path):
    doc = Document()
    doc.add_paragraph("WORK EXPERIENCE")
    doc.add_paragraph("Built things with Python.")
    doc.add_paragraph("SKILLS")
    p = doc.add_paragraph()
    p.add_run("Languages: ").bold = True
    p.add_run("Python, SQL.")
    p = doc.add_paragraph()
    p.add_run("Cloud & DevOps: ").bold = True
    p.add_run("Docker, Git")  # no trailing period
    p = doc.add_paragraph()
    p.add_run("Frameworks: ").bold = True
    p.add_run("FastAPI")
    p = doc.add_paragraph()
    p.add_run("Databases & Search: ").bold = True
    p.add_run("PostgreSQL (pgvector), MySQL.")
    doc.add_paragraph("EDUCATION")
    doc.add_paragraph("University of Somewhere")
    doc.save(path)
    return path


@pytest.fixture()
def resume(tmp_path):
    return load_docx(make_resume(tmp_path / "resume.docx"))


def skill_line(doc, label):
    return next(p.text for p in doc.paragraphs if p.text.startswith(label + ":"))


def test_skill_categories_are_read_from_the_skills_section(resume):
    assert skill_categories(resume) == ["Languages", "Cloud & DevOps", "Frameworks", "Databases & Search"]


def test_keywords_go_under_the_matching_category(resume):
    result = apply_skills(resume, {"cloud & devops": ["Terraform"], "Frameworks": ["Kafka"]}, [])
    assert result["placed"] == {"Cloud & DevOps": ["Terraform"], "Frameworks": ["Kafka"]}
    assert skill_line(resume, "Cloud & DevOps") == "Cloud & DevOps: Docker, Git, Terraform."
    assert skill_line(resume, "Frameworks") == "Frameworks: FastAPI, Kafka."


def test_existing_skills_and_names_inside_brackets_are_not_duplicated(resume):
    result = apply_skills(resume, {"Languages": ["python"]}, ["pgvector", "Git", "Docker"])
    assert result["placed"] == {}
    assert result["additional"] == []
    assert result["skipped"] == ["python", "pgvector", "Git", "Docker"]


def test_report_shows_skills_lines_after_editing(resume):
    result = apply_skills(resume, {"Frameworks": ["Kafka"]}, ["Rust"])
    assert result["skills_after"]["Frameworks"] == "FastAPI, Kafka."
    assert result["skills_after"]["Additional Keywords"] == "Rust."


def test_unplaced_keywords_go_on_an_additional_line(resume):
    apply_skills(resume, {"Not A Category": ["Rust"]}, ["Rust", "Terraform"])
    assert "Additional Keywords: Rust, Terraform." in docx_text(resume)


def test_added_text_keeps_the_item_formatting_not_the_label(resume):
    apply_skills(resume, {"Languages": ["Go"]}, [])
    line = next(p for p in resume.paragraphs if p.text.startswith("Languages:"))
    appended = line.runs[-1]
    assert "Go" in appended.text
    assert not appended.bold


def test_resume_without_skills_section_is_rejected(tmp_path):
    doc = Document()
    doc.add_paragraph("WORK EXPERIENCE")
    doc.save(tmp_path / "bad.docx")
    with pytest.raises(TemplateError):
        apply_skills(load_docx(tmp_path / "bad.docx"), {}, ["Rust"])


def _letter(tmp_path, paragraphs):
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    doc.save(tmp_path / "letter.docx")
    return load_docx(tmp_path / "letter.docx")


def test_cover_letter_body_is_read_between_greeting_and_closing(tmp_path):
    letter = _letter(tmp_path, ["Dear Hiring Team,", "First paragraph.", "Second paragraph.", "Regards,", "Jane Doe"])
    assert cover_letter_body(letter) == ["First paragraph.", "Second paragraph."]


def test_rewrite_keeps_greeting_closing_and_signature(tmp_path):
    letter = _letter(tmp_path, ["Dear Hiring Team,", "Old one.", "Old two.", "Regards,", "Jane Doe"])
    rewrite_cover_letter(letter, ["New one.", "New two.", "New three."])
    assert docx_text(letter).splitlines() == [
        "Dear Hiring Team,",
        "New one.",
        "New two.",
        "New three.",
        "Regards,",
        "Jane Doe",
    ]


def test_cover_letter_without_greeting_is_rejected(tmp_path):
    with pytest.raises(TemplateError, match="Dear"):
        cover_letter_body(_letter(tmp_path, ["No greeting", "Regards,"]))


def test_cover_letter_without_closing_runs_to_the_end(tmp_path):
    letter = _letter(tmp_path, ["Dear Hiring Team,", "Body."])
    assert cover_letter_body(letter) == ["Body."]


def test_real_cover_letter_has_a_body_to_revise():
    body = cover_letter_body(load_docx(COVER_TEMPLATE))
    assert len(body) >= 3


def test_added_keywords_use_carlito_10pt(resume):
    from docx.shared import Pt

    apply_skills(resume, {"Languages": ["Go"], "Frameworks": ["Kafka"]}, ["Rust"])
    lines = {p.text.split(":")[0]: p for p in resume.paragraphs if ":" in p.text}

    # Keywords added to existing lines and to the new Additional Keywords line.
    for label in ("Languages", "Frameworks", "Additional Keywords"):
        keyword_runs = [r for r in lines[label].runs if r.text and "Go" in r.text or "Kafka" in r.text or "Rust" in r.text]
        assert keyword_runs, label
        for run in keyword_runs:
            assert run.font.name == "Carlito"
            assert run.font.size == Pt(10)

    # The label keeps its own formatting: it is still bold and not forced to 10 pt.
    label_run = lines["Languages"].runs[0]
    assert label_run.bold
    assert label_run.font.size != Pt(10)
