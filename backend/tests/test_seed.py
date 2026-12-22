from app.database import SessionLocal
from app.seed import run_seeds


def _run():
    with SessionLocal() as db:
        run_seeds(db)


def test_dummy_application_is_created_once(client):
    _run()
    _run()
    apps = client.get("/api/applications").json()
    assert [a["company"] for a in apps] == ["Dummy Corp"]
    docs = client.get("/api/documents").json()
    assert len(docs) == 1
    assert docs[0]["application_id"] == apps[0]["id"]
    assert client.get(f"/api/documents/{docs[0]['id']}/resume.pdf").content.startswith(b"%PDF")


def test_deleted_seed_is_not_recreated(client):
    _run()
    app_id = client.get("/api/applications").json()[0]["id"]
    assert client.delete(f"/api/applications/{app_id}").status_code == 204
    _run()
    assert client.get("/api/applications").json() == []
