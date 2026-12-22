import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from app import llm

CATEGORIES = ["Languages"]
ANSWER = {
    "company": "Acme",
    "job_title": "Dev",
    "keywords": ["Python"],
    "skill_additions": [{"category": "Languages", "keywords": ["Python"]}],
    "cover_letter_paragraphs": ["Hello."],
}


def test_ollama_parses_chat_message(monkeypatch):
    monkeypatch.setattr(llm, "settings", replace(llm.settings, ollama_model="Qwen3-Coder:latest"))
    response = SimpleNamespace(
        status_code=200, json=lambda: {"message": {"role": "assistant", "content": json.dumps(ANSWER)}}, text=""
    )
    monkeypatch.setattr(llm.httpx, "post", lambda url, **kw: response)
    assert llm._ollama_once("job text", CATEGORIES) == ANSWER


def test_ollama_is_the_last_provider(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(
        llm,
        "settings",
        replace(llm.settings, google_api_key="g", groq_api_key="q", ollama_model="Qwen3-Coder:latest"),
    )

    def busy(user_content, categories):
        raise llm.ProviderError("HTTP 503", retryable=False)

    monkeypatch.setattr(llm, "_gemini_once", busy)
    monkeypatch.setattr(llm, "_groq_once", busy)
    monkeypatch.setattr(llm, "_ollama_once", lambda user_content, categories: ANSWER)

    bundle = llm.generate_bundle("jd", "https://example.com/job", resume_text="r", categories=CATEGORIES, about_me="a")
    assert bundle["_llm"]["provider"] == "ollama"
    assert len(bundle["_llm"]["attempts"]) == 2  # gemini and groq each failed once


def test_no_provider_configured_is_a_config_error(monkeypatch):
    monkeypatch.setattr(
        llm, "settings", replace(llm.settings, google_api_key="", groq_api_key="", ollama_model="")
    )
    with pytest.raises(llm.LLMConfigError):
        llm.generate_bundle("jd", "https://example.com/job", resume_text="r", categories=CATEGORIES, about_me="a")
