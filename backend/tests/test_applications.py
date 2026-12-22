def _create(client, **overrides):
    payload = {"company": "Acme", "role_title": "ML Engineer", "status": "Applied"}
    payload.update(overrides)
    response = client.post("/api/applications", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_create_trims_and_blank_optionals_become_null(client):
    body = _create(client, company="  Acme  ", location="   ", job_url="https://example.com/job/1")
    assert body["company"] == "Acme"
    assert body["location"] is None
    assert body["job_url"] == "https://example.com/job/1"
    assert body["status"] == "Applied"


def test_create_rejects_missing_company(client):
    response = client.post("/api/applications", json={"company": "  ", "role_title": "Dev"})
    assert response.status_code == 422


def test_create_rejects_unknown_status(client):
    response = client.post(
        "/api/applications", json={"company": "Acme", "role_title": "Dev", "status": "Ghosted"}
    )
    assert response.status_code == 422


def test_list_filters_by_status_and_search(client):
    _create(client, company="Google", role_title="Backend Engineer", status="Interview")
    _create(client, company="Meta", role_title="Data Scientist", status="Applied")
    _create(client, company="Google", role_title="Data Engineer", status="Applied")

    assert len(client.get("/api/applications").json()) == 3
    assert len(client.get("/api/applications", params={"status": "Applied"}).json()) == 2
    assert len(client.get("/api/applications", params={"q": "google"}).json()) == 2
    assert len(client.get("/api/applications", params={"q": "data"}).json()) == 2
    results = client.get(
        "/api/applications", params={"status": "Applied", "q": "google"}
    ).json()
    assert [r["role_title"] for r in results] == ["Data Engineer"]


def test_update_is_partial(client):
    app = _create(client, company="Acme", role_title="Dev", notes="first")
    response = client.put(f"/api/applications/{app['id']}", json={"status": "Offer"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "Offer"
    assert body["company"] == "Acme"
    assert body["notes"] == "first"


def test_update_cannot_null_required_fields(client):
    app = _create(client)
    response = client.put(f"/api/applications/{app['id']}", json={"company": None})
    assert response.status_code == 422


def test_get_update_delete_missing_returns_404(client):
    assert client.get("/api/applications/999").status_code == 404
    assert client.put("/api/applications/999", json={"status": "Offer"}).status_code == 404
    assert client.delete("/api/applications/999").status_code == 404


def test_delete(client):
    app = _create(client)
    assert client.delete(f"/api/applications/{app['id']}").status_code == 204
    assert client.get(f"/api/applications/{app['id']}").status_code == 404


def test_stats_include_zero_counts(client):
    _create(client, status="Applied")
    _create(client, status="Applied")
    _create(client, status="Offer")

    stats = client.get("/api/applications/stats").json()
    assert stats["total"] == 3
    assert stats["by_status"]["Applied"] == 2
    assert stats["by_status"]["Offer"] == 1
    assert stats["by_status"]["Rejected"] == 0
    assert set(stats["by_status"]) == {
        "Wishlist",
        "Applied",
        "Interview",
        "Offer",
        "Rejected",
        "Withdrawn",
    }
