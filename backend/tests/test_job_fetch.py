import json

import httpx
import pytest

from app import job_fetch
from app.job_fetch import JobFetchError, fetch_job_description

LONG = "Build backend services in Python and FastAPI. " * 8  # comfortably above the minimum length


def _route(monkeypatch, routes):
    """Answer httpx.get from a dict of url -> (status, body). Unknown URLs get a 404."""

    def fake_get(url, **kwargs):
        status, body = routes.get(url, (404, ""))
        if isinstance(body, (dict, list)):
            return httpx.Response(status, json=body, request=httpx.Request("GET", url))
        return httpx.Response(status, text=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(job_fetch.httpx, "get", fake_get)


def _js_shell(json_ld=None):
    scripts = ""
    if json_ld is not None:
        scripts = f'<script type="application/ld+json">{json.dumps(json_ld)}</script>'
    return f"<html><head>{scripts}</head><body><div id='root'></div><script src='/app.js'></script></body></html>"


def test_html_text_is_used_when_the_page_has_it(monkeypatch):
    _route(monkeypatch, {"https://example.com/job": (200, f"<html><body><p>{LONG}</p></body></html>")})
    assert "FastAPI" in fetch_job_description("https://example.com/job")


def test_json_ld_job_posting_is_used_for_javascript_pages(monkeypatch):
    posting = {
        "@context": "https://schema.org",
        "@graph": [{"@type": "WebSite", "name": "x"}, {"@type": "JobPosting", "title": "Backend Engineer", "description": f"<p>{LONG}</p>"}],
    }
    _route(monkeypatch, {"https://careers.example.com/job/1": (200, _js_shell(posting))})
    text = fetch_job_description("https://careers.example.com/job/1")
    assert text.startswith("Backend Engineer")
    assert "FastAPI" in text


def test_greenhouse_api_is_used_when_the_page_is_empty(monkeypatch):
    api = "https://boards-api.greenhouse.io/v1/boards/acme/jobs/4242"
    _route(monkeypatch, {
        "https://boards.greenhouse.io/acme/jobs/4242": (200, _js_shell()),
        api: (200, {"title": "Platform Engineer", "content": "&lt;p&gt;" + LONG + "&lt;/p&gt;"}),
    })
    text = fetch_job_description("https://boards.greenhouse.io/acme/jobs/4242")
    assert text.startswith("Platform Engineer")
    assert "FastAPI" in text


def test_lever_api_is_used_when_the_page_is_empty(monkeypatch):
    api = "https://api.lever.co/v0/postings/globex/abc-123?mode=json"
    _route(monkeypatch, {
        "https://jobs.lever.co/globex/abc-123": (200, _js_shell()),
        api: (200, {"text": "Data Engineer", "descriptionPlain": LONG, "lists": [], "additionalPlain": ""}),
    })
    text = fetch_job_description("https://jobs.lever.co/globex/abc-123")
    assert text.startswith("Data Engineer")


def test_ashby_api_is_used_when_the_page_is_empty(monkeypatch):
    api = "https://api.ashbyhq.com/posting-api/job-board/initech"
    _route(monkeypatch, {
        "https://jobs.ashbyhq.com/initech/job-9": (200, _js_shell()),
        api: (200, {"jobs": [{"id": "other", "title": "Other", "descriptionPlain": LONG},
                             {"id": "job-9", "title": "ML Engineer", "descriptionPlain": LONG}]}),
    })
    text = fetch_job_description("https://jobs.ashbyhq.com/initech/job-9")
    assert text.startswith("ML Engineer")


def test_original_error_is_kept_when_no_fallback_works(monkeypatch):
    _route(monkeypatch, {"https://example.com/forbidden": (403, "")})
    with pytest.raises(JobFetchError, match="HTTP 403"):
        fetch_job_description("https://example.com/forbidden")


def test_empty_page_with_no_fallback_asks_for_paste(monkeypatch):
    _route(monkeypatch, {"https://example.com/shell": (200, _js_shell())})
    with pytest.raises(JobFetchError, match="Paste the job description"):
        fetch_job_description("https://example.com/shell")


def test_unsafe_path_segments_are_not_sent_to_the_api(monkeypatch):
    called = []
    monkeypatch.setattr(job_fetch, "_get_json", lambda url: called.append(url))
    _route(monkeypatch, {"https://boards.greenhouse.io/a/../jobs/1": (200, _js_shell())})
    with pytest.raises(JobFetchError):
        fetch_job_description("https://boards.greenhouse.io/a/../jobs/1")
    assert called == []
