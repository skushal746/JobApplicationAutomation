from types import SimpleNamespace

import httpx
import pytest

from app import generator
from app.generator import ensure_keywords_in_text
from app.job_fetch import JobFetchError, html_to_text
from app.llm import LLMConfigError, LLMError

FAKE_BUNDLE = {
    "company": "Acme AI",
    "job_title": "Senior ML Engineer",
    "keywords": ["Kubernetes", "vector search", "RAG", "Terraform"],
    "skill_additions": {
        "Cloud & DevOps": ["Kubernetes", "Terraform"],
        "AI & Agentic Systems": ["vector search", "RAG"],
    },
    "cover_letter_paragraphs": [
        "I am excited to apply for the Senior ML Engineer role at Acme AI.",
        "My background in RAG pipelines and vector search maps directly to your platform.",
    ],
}


def test_ensure_keywords_in_text_appends_missing_only():
    text = ensure_keywords_in_text("I built RAG systems.", ["RAG", "Terraform"])
    assert "Terraform" in text
    assert text.count("RAG") == 1


def test_html_to_text_skips_scripts_and_keeps_text():
    html = "<html><script>var x=1;</script><body><h1>Backend Engineer</h1><p>Build APIs.</p></body></html>"
    text = html_to_text(html)
    assert "var x" not in text
    assert "Backend Engineer" in text and "Build APIs." in text


def test_create_with_pasted_description_produces_pdfs(client, monkeypatch):
    captured = {}

    def fake_bundle(job_description, job_url, **kwargs):
        captured["jd"] = job_description
        captured["categories"] = kwargs["categories"]
        return FAKE_BUNDLE

    monkeypatch.setattr(generator, "generate_bundle", fake_bundle)

    response = client.post(
        "/api/documents",
        json={"job_url": "https://example.com/jobs/1", "job_description": "We need RAG and Kubernetes. " * 10},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["company"] == "Acme AI"
    assert body["keywords"] == ["Kubernetes", "vector search", "RAG", "Terraform"]
    assert "Terraform" in body["cover_letter_text"]
    assert captured["jd"].startswith("We need RAG")
    assert "Languages" in captured["categories"]  # categories come from the resume template

    resume = client.get(f"/api/documents/{body['id']}/resume.pdf")
    cover = client.get(f"/api/documents/{body['id']}/cover-letter.pdf")
    assert resume.status_code == 200 and resume.content.startswith(b"%PDF")
    assert cover.status_code == 200 and cover.content.startswith(b"%PDF")
    assert "attachment" in resume.headers["content-disposition"]

    assert [d["id"] for d in client.get("/api/documents").json()] == [body["id"]]
    assert client.delete(f"/api/documents/{body['id']}").status_code == 204
    assert client.get(f"/api/documents/{body['id']}/resume.pdf").status_code == 404


def test_create_fetches_url_when_no_description(client, monkeypatch):
    monkeypatch.setattr(generator, "generate_bundle", lambda *a, **k: FAKE_BUNDLE)
    monkeypatch.setattr("app.document_routes.fetch_job_description", lambda url: "Job text " * 40)
    response = client.post("/api/documents", json={"job_url": "https://example.com/jobs/2"})
    assert response.status_code == 201


def test_fetch_failure_returns_422(client, monkeypatch):
    def boom(url):
        raise JobFetchError("The page did not contain a readable job description.")

    monkeypatch.setattr("app.document_routes.fetch_job_description", boom)
    response = client.post("/api/documents", json={"job_url": "https://example.com/x"})
    assert response.status_code == 422
    assert "readable" in response.json()["detail"]


def test_missing_api_key_returns_503(client, monkeypatch):
    def no_key(*args, **kwargs):
        raise LLMConfigError("GOOGLE_API_KEY is not set on the backend.")

    monkeypatch.setattr(generator, "generate_bundle", no_key)
    response = client.post(
        "/api/documents", json={"job_url": "https://example.com/y", "job_description": "x" * 300}
    )
    assert response.status_code == 503


def test_invalid_url_scheme_is_rejected(client):
    response = client.post("/api/documents", json={"job_url": "ftp://example.com/job"})
    assert response.status_code == 422


def test_generate_bundle_parses_gemini_json(monkeypatch):
    import json
    from dataclasses import replace
    from types import SimpleNamespace

    from app import llm

    calls = {}
    raw = {
        "company": "Acme AI",
        "job_title": "Senior ML Engineer",
        "keywords": ["Kubernetes", "RAG"],
        "skill_additions": [
            {"category": "Cloud & DevOps", "keywords": ["Kubernetes"]},
            {"category": "AI & Agentic Systems", "keywords": ["RAG"]},
        ],
        "cover_letter_paragraphs": ["I am excited to apply."],
    }

    class FakeModels:
        def generate_content(self, **kwargs):
            calls.update(kwargs)
            return SimpleNamespace(text=json.dumps(raw))

    class FakeClient:
        def __init__(self, api_key):
            calls["api_key"] = api_key
            self.models = FakeModels()

    monkeypatch.setattr(llm, "_make_client", lambda key: FakeClient(key))
    monkeypatch.setattr(llm, "settings", replace(llm.settings, google_api_key="test-key", gemini_model="gemini-test"))

    bundle = llm.generate_bundle(
        "A job description",
        "https://example.com/job",
        resume_text="resume",
        categories=["Cloud & DevOps", "AI & Agentic Systems"],
        about_me="about",
    )
    assert bundle["skill_additions"] == {"Cloud & DevOps": ["Kubernetes"], "AI & Agentic Systems": ["RAG"]}
    assert bundle["_llm"]["provider"] == "gemini"
    assert calls["model"] == "gemini-test"
    assert calls["api_key"] == "test-key"
    assert calls["config"].response_mime_type == "application/json"
    enum = calls["config"].response_json_schema["properties"]["skill_additions"]["items"]["properties"]["category"]["enum"]
    assert enum == ["Cloud & DevOps", "AI & Agentic Systems"]


def test_generate_bundle_rejects_incomplete_output(monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace

    from app import llm

    class FakeClient:
        def __init__(self, api_key):
            self.models = SimpleNamespace(generate_content=lambda **kw: SimpleNamespace(text='{"company": "Acme"}'))

    monkeypatch.setattr(llm, "_make_client", lambda key: FakeClient(key))
    monkeypatch.setattr(llm, "settings", replace(llm.settings, google_api_key="test-key"))
    with pytest.raises(LLMError, match="missing fields"):
        llm.generate_bundle("jd", "https://example.com/job", resume_text="r", categories=["Languages"], about_me="a")


def test_details_record_how_keywords_were_added(client, monkeypatch):
    monkeypatch.setattr(generator, "generate_bundle", lambda *a, **k: FAKE_BUNDLE)
    doc = client.post(
        "/api/documents", json={"job_url": "https://example.com/jobs/8", "job_description": "x" * 300}
    ).json()

    details = client.get(f"/api/documents/{doc['id']}/details").json()
    assert details["keywords"] == FAKE_BUNDLE["keywords"]
    assert details["llm_output"]["skill_additions"] == FAKE_BUNDLE["skill_additions"]
    report = details["skill_report"]
    assert "Kubernetes" in report["skipped"]  # already in the resume's Cloud & DevOps line
    assert "Terraform" in report["placed"]["Cloud & DevOps"]
    assert "Terraform" in report["skills_after"]["Cloud & DevOps"]
    assert client.get("/api/documents/999/details").status_code == 404


def _call_generate(llm):
    return llm.generate_bundle(
        "A job description",
        "https://example.com/job",
        resume_text="resume",
        categories=["Languages"],
        about_me="about",
    )


def test_groq_answers_when_gemini_keeps_failing(monkeypatch):
    from dataclasses import replace

    from app import llm

    monkeypatch.setattr(llm, "time", SimpleNamespace(sleep=lambda s: None))
    monkeypatch.setattr(llm, "settings", replace(llm.settings, google_api_key="g", groq_api_key="q"))

    def gemini_busy(user_content, categories):
        raise llm.ProviderError("HTTP 503: high demand", retryable=True)

    groq_answer = {
        "company": "Acme",
        "job_title": "Dev",
        "keywords": ["Python"],
        "skill_additions": [{"category": "Languages", "keywords": ["Python"]}],
        "cover_letter_paragraphs": ["Hello."],
    }
    monkeypatch.setattr(llm, "_gemini_once", gemini_busy)
    monkeypatch.setattr(llm, "_groq_once", lambda user_content, categories: groq_answer)

    bundle = _call_generate(llm)
    assert bundle["_llm"]["provider"] == "groq"
    attempts = bundle["_llm"]["attempts"]
    assert len(attempts) == llm.MAX_ATTEMPTS
    assert all("503" in a for a in attempts)


def test_non_retryable_gemini_error_goes_straight_to_groq(monkeypatch):
    from dataclasses import replace

    from app import llm

    monkeypatch.setattr(llm, "settings", replace(llm.settings, google_api_key="g", groq_api_key="q"))

    def gemini_bad_key(user_content, categories):
        raise llm.ProviderError("HTTP 400: API key not valid", retryable=False)

    answer = {
        "company": "Acme",
        "job_title": "Dev",
        "keywords": [],
        "skill_additions": [],
        "cover_letter_paragraphs": ["Hi."],
    }
    monkeypatch.setattr(llm, "_gemini_once", gemini_bad_key)
    monkeypatch.setattr(llm, "_groq_once", lambda user_content, categories: answer)
    assert _call_generate(llm)["_llm"]["provider"] == "groq"


def test_error_lists_every_failed_model(monkeypatch):
    from dataclasses import replace

    from app import llm

    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(llm, "settings", replace(llm.settings, google_api_key="g", groq_api_key="q"))

    def busy(user_content, categories):
        raise llm.ProviderError("HTTP 503: high demand", retryable=True)

    def rate_limited(user_content, categories):
        raise llm.ProviderError("HTTP 429: rate limit", retryable=True)

    monkeypatch.setattr(llm, "_gemini_once", busy)
    monkeypatch.setattr(llm, "_groq_once", rate_limited)
    with pytest.raises(LLMError) as info:
        _call_generate(llm)
    message = str(info.value)
    assert "gemini" in message and "503" in message
    assert "groq" in message and "429" in message


def test_http_error_status_is_reported_with_code(monkeypatch):
    from app import job_fetch

    def forbidden(url, **kwargs):
        return httpx.Response(403, request=httpx.Request("GET", url))

    monkeypatch.setattr(job_fetch.httpx, "get", forbidden)
    with pytest.raises(JobFetchError, match="HTTP 403"):
        job_fetch.fetch_job_description("https://example.com/jobs/1")


def test_reference_letter_is_sent_to_the_model(monkeypatch):
    captured = {}

    def fake_bundle(*args, **kwargs):
        captured.update(kwargs)
        return FAKE_BUNDLE

    monkeypatch.setattr(generator, "generate_bundle", fake_bundle)
    generator.build_documents("A job description " * 20, "https://example.com/job")
    assert captured["reference_letter"].strip()
