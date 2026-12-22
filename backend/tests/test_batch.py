from app import generation
from app.database import SessionLocal
from app.generation import fail_interrupted
from app.job_fetch import JobFetchError
from app.models import GeneratedDocument
from app.generator import resume_template_path

BUNDLE = {
    "company": "Acme AI",
    "job_title": "ML Engineer",
    "keywords": ["RAG"],
    "skill_additions": {"AI & Agentic Systems": ["RAG"]},
    "cover_letter_paragraphs": ["Hello."],
}
JD = "A long enough job description. " * 10


def test_batch_finishes_good_urls_and_marks_failed_ones(client, monkeypatch):
    used = []

    def fake_build(job_text, job_url, resume_key="resume"):
        used.append(resume_key)
        from app.generator import build_documents as real  # noqa: F401  (signature check only)
        return _fake_docs()

    def fetch(url):
        if "bad" in url:
            raise JobFetchError("The job page returned HTTP 404 (the page was not found; check the URL).")
        return JD

    monkeypatch.setattr(generation, "build_documents", fake_build)
    monkeypatch.setattr(generation, "fetch_job_description", fetch)

    response = client.post(
        "/api/documents/batch",
        json={"items": [
            {"job_url": "https://example.com/jobs/good-1", "resume": "resume1"},
            {"job_url": "https://example.com/jobs/bad-2"},
        ]},
    )
    assert response.status_code == 202
    assert [row["status"] for row in response.json()] == ["IN_PROGRESS", "IN_PROGRESS"]

    # The background task runs before the test client returns, so both rows are settled now.
    docs = {d["job_url"]: d for d in client.get("/api/documents").json()}
    good = docs["https://example.com/jobs/good-1"]
    bad = docs["https://example.com/jobs/bad-2"]
    assert good["status"] == "FINISHED" and good["company"] == "Acme AI" and good["error"] is None
    assert good["resume_template"] == "resume1"
    assert used == ["resume1"]  # the failed URL never reaches generation
    assert bad["status"] == "FAILED" and "HTTP 404" in bad["error"]
    assert bad["resume_template"] == "resume"
    assert client.get(f"/api/documents/{good['id']}/resume.pdf").status_code == 200
    assert client.get(f"/api/documents/{bad['id']}/resume.pdf").status_code == 409


def test_unknown_resume_choice_is_rejected(client):
    response = client.post(
        "/api/documents/batch",
        json={"items": [{"job_url": "https://a.com/1", "resume": "resume9"}]},
    )
    assert response.status_code == 422
    assert client.get("/api/documents").json() == []


def test_invalid_url_rejects_the_whole_batch(client):
    response = client.post(
        "/api/documents/batch",
        json={"items": [{"job_url": "https://a.com/1"}, {"job_url": "ftp://b.com/2"}]},
    )
    assert response.status_code == 422
    assert "ftp://b.com/2" in response.json()["detail"]
    assert client.get("/api/documents").json() == []


def test_empty_batch_is_rejected(client):
    assert client.post("/api/documents/batch", json={"items": []}).status_code == 422


def test_both_resume_templates_exist():
    assert resume_template_path("resume").exists()
    assert resume_template_path("resume1").exists()


def test_restart_marks_unfinished_rows_failed(client):
    with SessionLocal() as db:
        db.add(GeneratedDocument(job_url="https://a.com/1", company="a", job_title="x", keywords="[]",
                                 cover_letter_text="", status="IN_PROGRESS"))
        db.commit()
        assert fail_interrupted(db) == 1
        row = db.query(GeneratedDocument).one()
        assert row.status == "FAILED" and "restarted" in row.error


def _fake_docs():
    from app.generator import GeneratedDocs

    return GeneratedDocs(
        company="Acme AI",
        job_title="ML Engineer",
        keywords=["RAG"],
        cover_letter_text="Hello.",
        resume_pdf=b"%PDF-1.4 stub",
        cover_letter_pdf=b"%PDF-1.4 stub",
        skill_report={},
        llm_output={},
        llm_meta={},
    )


def test_failed_row_is_generated_from_a_typed_description(client, monkeypatch):
    fetched = []

    def fetch(url):
        fetched.append(url)
        raise JobFetchError("The job page returned HTTP 403 (the site blocks automated access or needs a login).")

    monkeypatch.setattr(generation, "fetch_job_description", fetch)
    monkeypatch.setattr(generation, "build_documents", lambda *a, **k: _fake_docs())
    row = client.post("/api/documents/batch", json={"items": [{"job_url": "https://example.com/jobs/rippling-1"}]}).json()[0]
    failed = client.get("/api/documents").json()[0]
    assert failed["status"] == "FAILED"

    typed = "A long job description typed in by hand. " * 8
    response = client.post(f"/api/documents/{row['id']}/generate", json={"job_description": typed})
    assert response.status_code == 202
    done = next(d for d in client.get("/api/documents").json() if d["id"] == row["id"])
    assert done["status"] == "FINISHED"
    assert done["job_description"] == typed.strip()
    assert len(fetched) == 1  # only the first attempt fetched the page


def test_generate_again_reuses_the_stored_description(client, monkeypatch):
    seen = []
    monkeypatch.setattr(generation, "fetch_job_description", lambda url: (_ for _ in ()).throw(JobFetchError("nope")))
    monkeypatch.setattr(generation, "build_documents", lambda job_text, *a, **k: seen.append(job_text) or _fake_docs())
    row = client.post("/api/documents/batch", json={"items": [{"job_url": "https://example.com/jobs/x"}]}).json()[0]
    client.post(f"/api/documents/{row['id']}/generate", json={"job_description": "Stored text. " * 20})
    client.post(f"/api/documents/{row['id']}/generate", json={})
    expected = ("Stored text. " * 20).strip()
    assert seen == [expected, expected]


def test_row_already_generating_is_refused(client):
    with SessionLocal() as db:
        db.add(GeneratedDocument(job_url="https://a.com/1", company="a", job_title="x", keywords="[]",
                                 cover_letter_text="", status="IN_PROGRESS"))
        db.commit()
        row_id = db.query(GeneratedDocument).one().id
    response = client.post(f"/api/documents/{row_id}/generate", json={})
    assert response.status_code == 409
