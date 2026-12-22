"""Model calls that write the resume keywords and cover letter.

Providers are tried in this order: Gemini, with retries for temporary errors such as 503 "high demand";
then Groq; then Ollama, a local model, as the last fallback.

The result records which model answered and what happened on every attempt, so the frontend can show it.
"""

import copy
import json
import logging
import time
from functools import partial

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from .config import settings
from .errors import DocumentError
logger = logging.getLogger(__name__)



MAX_ATTEMPTS = 3
RETRYABLE_STATUS = {429, 500, 502, 503, 504}
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"


class LLMError(DocumentError):
    """Every configured model failed, or returned unusable output."""

    status_code = 502


class LLMConfigError(LLMError):
    """The backend is missing configuration, such as the API keys."""

    status_code = 503


class ProviderError(Exception):
    """One call to one model failed. `retryable` says whether trying the same model again may help."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "company": {"type": "string", "description": "Hiring company name."},
        "job_title": {"type": "string", "description": "Job title as written in the posting."},
        "keywords": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Important skills, technologies, tools, methods and domain terms from the job "
                "description. Use the posting's own wording. 12 to 30 items."
            ),
        },
        "skill_additions": {
            "type": "array",
            "description": "Keywords to add to the resume's skills categories. Every keyword goes in exactly one category.",
            "items": {
                "type": "object",
                "properties": {
                    "category": {"type": "string"},  # enum is added per call from resume.docx
                    "keywords": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["category", "keywords"],
            },
        },
        "cover_letter_paragraphs": {
            "type": "array",
            "items": {"type": "string"},
            "description": (
                "Body paragraphs of the cover letter in the first person, without the greeting or sign-off. "
                "When a reference letter is given, return its body revised for this job."
            ),
        },
    },
    "required": ["company", "job_title", "keywords", "skill_additions", "cover_letter_paragraphs"],
}

SYSTEM_PROMPT = """You prepare job application documents for one candidate.

Rules:
- Extract the keywords a recruiter would look for in the job description. Include every
  keyword in the keywords list and in exactly one skills category.
- Use only the skills categories listed in the schema. Do not invent new category names.
- When a reference cover letter is given, start from it. Keep its voice, structure, paragraph
  count where possible, and the candidate's real facts. Replace references to the previous
  company or role with this job's company and title, and work the keywords in where they fit.
  Do not add a greeting, sign-off or signature.
- Without a reference letter, write the cover letter so it works every keyword into natural sentences, and pairs the
  keywords with the candidate's real experience.
- Only describe experience, employers, titles, degrees and dates that appear in the candidate's
  resume or about-me text. Never invent years of experience, certifications or projects.
- Use the job posting's own wording for keywords where possible.
"""


def _response_schema(categories: list[str]) -> dict:
    schema = copy.deepcopy(RESPONSE_SCHEMA)
    schema["properties"]["skill_additions"]["items"]["properties"]["category"]["enum"] = categories
    return schema


def _make_client(api_key: str) -> genai.Client:
    return genai.Client(api_key=api_key)


def _validate(data: object) -> dict:
    if not isinstance(data, dict):
        raise ProviderError("output is not a JSON object")
    missing = [key for key in RESPONSE_SCHEMA["required"] if key not in data]
    if missing:
        raise ProviderError(f"output is missing fields: {', '.join(missing)}")
    return data


def _parse_json(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):  # some models wrap JSON in a code fence
        cleaned = cleaned.strip("`").removeprefix("json").strip()
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ProviderError("output is not valid JSON") from exc
    return _validate(data)


def _gemini_once(user_content: str, categories: list[str]) -> dict:
    client = _make_client(settings.google_api_key)
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        response_json_schema=_response_schema(categories),
        temperature=0.4,
        max_output_tokens=8192,
    )
    try:
        response = client.models.generate_content(
            model=settings.gemini_model, contents=user_content, config=config
        )
    except genai_errors.APIError as exc:
        raise ProviderError(f"HTTP {exc.code}: {exc.message}", retryable=exc.code in RETRYABLE_STATUS) from exc
    except Exception as exc:  # network failures and similar
        raise ProviderError(f"{exc.__class__.__name__}: {exc}", retryable=True) from exc
    if not response.text:
        raise ProviderError("empty response (the request may have been blocked)")
    return _parse_json(response.text)


def _groq_once(user_content: str, categories: list[str]) -> dict:
    system = SYSTEM_PROMPT + "\nAnswer with one JSON object that follows this JSON schema:\n" + json.dumps(
        _response_schema(categories)
    )
    body = {
        "model": settings.groq_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.4,
        "max_tokens": 8192,
    }
    try:
        response = httpx.post(
            GROQ_URL,
            json=body,
            headers={"Authorization": f"Bearer {settings.groq_api_key}"},
            timeout=120,
        )
    except httpx.HTTPError as exc:
        raise ProviderError(f"{exc.__class__.__name__}: {exc}", retryable=True) from exc
    if response.status_code != 200:
        raise ProviderError(
            f"HTTP {response.status_code}: {response.text[:200]}",
            retryable=response.status_code in RETRYABLE_STATUS,
        )
    try:
        content = response.json()["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, ValueError) as exc:
        raise ProviderError("unexpected response format") from exc
    return _parse_json(content)


def _ollama_once(user_content: str, categories: list[str]) -> dict:
    body = {
        "model": settings.ollama_model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_content},
        ],
        "format": _response_schema(categories),  # Ollama constrains the output to this JSON schema
        "stream": False,
        "options": {"temperature": 0.4, "num_ctx": 16384},
    }
    try:
        response = httpx.post(f"{settings.ollama_url}/api/chat", json=body, timeout=600)
    except httpx.HTTPError as exc:
        raise ProviderError(f"Ollama is not reachable at {settings.ollama_url}: {exc}", retryable=True) from exc
    if response.status_code != 200:
        raise ProviderError(
            f"HTTP {response.status_code}: {response.text[:200]}",
            retryable=response.status_code in RETRYABLE_STATUS,
        )
    try:
        content = response.json()["message"]["content"] or ""
    except (KeyError, ValueError) as exc:
        raise ProviderError("unexpected response format") from exc
    return _parse_json(content)


def _with_retries(label: str, call, attempts: list[str]) -> dict:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return call()
        except ProviderError as exc:
            attempts.append(f"{label} attempt {attempt}: {exc}")
            logger.warning("%s failed (attempt %d/%d): %s", label, attempt, MAX_ATTEMPTS, exc)
            if not exc.retryable or attempt == MAX_ATTEMPTS:
                raise
            time.sleep(2**attempt)
    raise AssertionError("unreachable")


def _normalise(raw: dict) -> dict:
    """Turn the schema's list of category objects into the dict the generator expects."""
    additions: dict[str, list[str]] = {}
    for entry in raw.get("skill_additions", []):
        additions.setdefault(entry["category"], []).extend(entry["keywords"])
    raw["skill_additions"] = additions
    return raw


def generate_bundle(
    job_description: str,
    job_url: str,
    *,
    resume_text: str,
    categories: list[str],
    about_me: str,
    reference_letter: str = "",
) -> dict:
    """Return the model's answer. The record of which model answered is under the "_llm" key."""
    if not categories:
        raise LLMError("The resume template has no skills categories to add keywords to.")

    providers = []
    if settings.google_api_key:
        providers.append(("gemini", settings.gemini_model, _gemini_once))
    if settings.groq_api_key:
        providers.append(("groq", settings.groq_model, _groq_once))
    if settings.ollama_model:  # last fallback: a local model, no quota
        providers.append(("ollama", settings.ollama_model, _ollama_once))
    if not providers:
        raise LLMConfigError(
            "No model is configured. Set GOOGLE_API_KEY, GROQ_API_KEY or OLLAMA_MODEL on the backend."
        )

    reference = (
        f"Reference cover letter body (revise it for this job):\n{reference_letter}\n\n"
        if reference_letter.strip()
        else ""
    )
    user_content = (
        f"Candidate resume (plain text):\n{resume_text}\n\n"
        f"Candidate about me:\n{about_me}\n\n"
        f"{reference}"
        f"Job URL: {job_url}\n\nJob description:\n{job_description}"
    )
    attempts: list[str] = []
    logger.info("Model providers in order: %s", ", ".join(f"{p} ({m})" for p, m, _ in providers))
    for provider, model, once in providers:
        label = f"{provider} ({model})"
        logger.info("Asking %s for keywords and cover letter", label)
        try:
            data = _with_retries(label, partial(once, user_content, categories), attempts)
        except ProviderError:
            logger.warning("%s gave no usable answer; trying the next provider", label)
            continue  # the failure is already in attempts; try the next provider
        data = _normalise(data)
        data["_llm"] = {"provider": provider, "model": model, "attempts": attempts}
        logger.info("%s answered after %d failed attempt(s)", label, len(attempts))
        return data

    raise LLMError("Every model failed. " + " | ".join(attempts))
