from app import generator
from app.database import SessionLocal, engine
from app.migrations import backfill_application_links
from app.models import Application, GeneratedDocument
from app.urls import normalize_job_url

BUNDLE = {
    "company": "Acme AI",
    "job_title": "Senior ML Engineer",
    "keywords": ["RAG"],
    "skill_additions": {"AI & Agentic Systems": ["RAG"]},
    "cover_letter_paragraphs": ["I am excited to apply for this role with my RAG experience."],
}


def _generate(client, monkeypatch, url, **extra):
    monkeypatch.setattr(generator, "generate_bundle", lambda *args, **kwargs: BUNDLE)
    response = client.post(
        "/api/documents",
        json={"job_url": url, "job_description": "x" * 300, **extra},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_app(client, url, status="Applied"):
    response = client.post(
        "/api/applications",
        json={"company": "Acme", "role_title": "Dev", "job_url": url, "status": status},
    )
    assert response.status_code == 201
    return response.json()


def test_normalize_job_url_ignores_noise():
    a = normalize_job_url("HTTPS://www.Example.com/jobs/1/?utm_source=x&ref=y#apply")
    b = normalize_job_url("https://example.com/jobs/1?ref=y")
    assert a == b
    assert normalize_job_url("https://example.com/jobs/1") != normalize_job_url("https://example.com/jobs/2")


def test_generation_creates_and_links_new_wishlist_application(client, monkeypatch):
    doc = _generate(client, monkeypatch, "https://example.com/jobs/9")
    apps = client.get("/api/applications").json()
    assert len(apps) == 1
    assert doc["application_id"] == apps[0]["id"]
    assert apps[0]["status"] == "Wishlist"
    assert apps[0]["company"] == "Acme AI"
    assert doc["application_status"] == "Wishlist"


def test_second_generation_reuses_matching_application(client, monkeypatch):
    first = _generate(client, monkeypatch, "https://example.com/jobs/9")
    second = _generate(client, monkeypatch, "https://EXAMPLE.com/jobs/9/?utm_source=linkedin")
    assert second["application_id"] == first["application_id"]
    assert len(client.get("/api/applications").json()) == 1


def test_generation_matches_existing_tracker_entry_by_url(client, monkeypatch):
    app = _create_app(client, "https://example.com/jobs/5", status="Interview")
    doc = _generate(client, monkeypatch, "https://example.com/jobs/5/")
    assert doc["application_id"] == app["id"]
    assert doc["application_status"] == "Interview"
    assert len(client.get("/api/applications").json()) == 1


def test_explicit_application_id_overrides_url_match(client, monkeypatch):
    _create_app(client, "https://example.com/jobs/5")
    other = _create_app(client, "https://other.example.org/role")
    doc = _generate(client, monkeypatch, "https://example.com/jobs/5", application_id=other["id"])
    assert doc["application_id"] == other["id"]


def test_unknown_application_id_is_404_before_generation(client, monkeypatch):
    monkeypatch.setattr(generator, "generate_bundle", lambda *args, **kwargs: BUNDLE)
    response = client.post(
        "/api/documents",
        json={"job_url": "https://example.com/x", "job_description": "x" * 300, "application_id": 999},
    )
    assert response.status_code == 404
    assert client.get("/api/applications").json() == []


def test_application_link_cannot_be_changed(client, monkeypatch):
    doc = _generate(client, monkeypatch, "https://example.com/jobs/3")
    other = _create_app(client, "https://other.example.org/role")
    assert client.put(f"/api/documents/{doc['id']}/application", json={"application_id": other["id"]}).status_code in (404, 405)
    assert client.get("/api/documents").json()[0]["application_id"] == doc["application_id"]


def test_deleting_application_deletes_its_documents(client, monkeypatch):
    doc = _generate(client, monkeypatch, "https://example.com/jobs/4")
    other = _generate(client, monkeypatch, "https://example.com/jobs/5")
    assert client.delete(f"/api/applications/{doc['application_id']}").status_code == 204
    remaining = {d["id"] for d in client.get("/api/documents").json()}
    assert doc["id"] not in remaining  # its files are gone
    assert other["id"] in remaining  # other applications' files are untouched
    assert client.get(f"/api/documents/{doc['id']}/resume.pdf").status_code == 404


def test_backfill_links_by_normalised_url(client):
    with SessionLocal() as db:
        app = Application(
            company="Acme", role_title="Dev", job_url="https://example.com/jobs/7/", status="Applied"
        )
        db.add(app)
        db.flush()
        app_id = app.id
        doc = GeneratedDocument(
            job_url="https://EXAMPLE.com/jobs/7?utm_medium=x",
            company="Acme",
            job_title="Dev",
            keywords="[]",
            cover_letter_text="x",
            resume_pdf=b"%PDF",
            cover_letter_pdf=b"%PDF",
            application_id=None,
        )
        db.add(doc)
        db.commit()
        doc_id = doc.id

    assert backfill_application_links(engine) == 1
    with SessionLocal() as db:
        assert db.get(GeneratedDocument, doc_id).application_id == app_id


def test_details_are_locked_once_documents_exist_but_status_can_change(client, monkeypatch):
    doc = _generate(client, monkeypatch, "https://example.com/jobs/locked")
    app_id = doc["application_id"]
    response = client.put(f"/api/applications/{app_id}", json={"role_title": "Changed"})
    assert response.status_code == 409
    assert client.put(f"/api/applications/{app_id}", json={"status": "Interview"}).status_code == 200


def test_details_stay_editable_without_documents(client):
    app = client.post("/api/applications", json={"company": "Free Co", "role_title": "Dev"}).json()
    assert client.put(f"/api/applications/{app['id']}", json={"role_title": "Changed"}).status_code == 200
