import logging
"""Fetch a job posting URL and reduce it to readable text.

The page's HTML is tried first. If it has too little text, which happens when a site loads the job
description with JavaScript, two fallbacks run in turn:

1. A JobPosting block in the page's JSON-LD structured data, which many job pages include.
2. The public job-board API for Greenhouse, Lever and Ashby, when the URL is one of theirs.
"""

import html as html_lib
import json
import re
from html.parser import HTMLParser
from urllib.parse import urlparse

import httpx
logger = logging.getLogger(__name__)


MIN_USEFUL_CHARS = 200
MAX_CHARS = 30_000
USER_AGENT = "Mozilla/5.0 (compatible; ApplicationManager/1.0)"


class JobFetchError(Exception):
    """The posting could not be read. The caller should ask for pasted text instead."""


class _TextExtractor(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP_TAGS:
            self._skip_depth += 1
        elif tag in {"p", "li", "br", "div", "h1", "h2", "h3", "h4", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS and self._skip_depth:
            self._skip_depth -= 1

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return "\n".join(line for line in lines if line)


def _status_hint(code: int) -> str:
    if code in (401, 403):
        return "the site blocks automated access or needs a login"
    if code == 404:
        return "the page was not found; check the URL"
    if code == 410:
        return "the posting has been removed"
    if code == 429:
        return "the site is rate limiting requests"
    if code >= 500:
        return "the site is having problems"
    return "unexpected response"


class _JsonLdCollector(HTMLParser):
    """Collects the contents of <script type="application/ld+json"> blocks."""

    def __init__(self) -> None:
        super().__init__()
        self._in_block = False
        self._buffer: list[str] = []
        self.blocks: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "script" and dict(attrs).get("type", "").lower() == "application/ld+json":
            self._in_block = True
            self._buffer = []

    def handle_endtag(self, tag):
        if tag == "script" and self._in_block:
            self._in_block = False
            self.blocks.append("".join(self._buffer))

    def handle_data(self, data):
        if self._in_block:
            self._buffer.append(data)


def _is_job_posting(node: dict) -> bool:
    kind = node.get("@type")
    return kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind)


def _find_job_postings(data):
    if isinstance(data, list):
        for item in data:
            yield from _find_job_postings(item)
    elif isinstance(data, dict):
        if _is_job_posting(data):
            yield data
        for value in data.values():
            if isinstance(value, (dict, list)):
                yield from _find_job_postings(value)


def _json_ld_job_posting(html: str) -> str | None:
    """Title and description from a JobPosting in the page's structured data, if there is one."""
    collector = _JsonLdCollector()
    collector.feed(html)
    for block in collector.blocks:
        try:
            data = json.loads(block, strict=False)
        except ValueError:
            continue
        for posting in _find_job_postings(data):
            description = html_to_text(str(posting.get("description", "")))
            if not description:
                continue
            title = str(posting.get("title", "")).strip()
            return f"{title}\n\n{description}".strip()
    return None


SLUG = re.compile(r"^[A-Za-z0-9._-]+$")
ID = re.compile(r"^[A-Za-z0-9-]+$")


def _get_json(url: str) -> dict | None:
    try:
        response = httpx.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}, timeout=15)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        return None


def _greenhouse(parts: list[str]) -> str | None:
    # boards.greenhouse.io/{company}/jobs/{id}
    if len(parts) < 3 or parts[1] != "jobs" or not (SLUG.match(parts[0]) and ID.match(parts[2])):
        return None
    data = _get_json(f"https://boards-api.greenhouse.io/v1/boards/{parts[0]}/jobs/{parts[2]}")
    if not data:
        return None
    body = html_to_text(html_lib.unescape(data.get("content", "")))
    return f"{data.get('title', '')}\n\n{body}".strip() if body else None


def _lever(parts: list[str]) -> str | None:
    # jobs.lever.co/{company}/{posting-id}
    if len(parts) < 2 or not (SLUG.match(parts[0]) and ID.match(parts[1])):
        return None
    data = _get_json(f"https://api.lever.co/v0/postings/{parts[0]}/{parts[1]}?mode=json")
    if not data:
        return None
    sections = [data.get("descriptionPlain", "")]
    for item in data.get("lists", []):
        sections.append(item.get("text", ""))
        sections.append(html_to_text(item.get("content", "")))
    sections.append(data.get("additionalPlain", ""))
    body = "\n".join(s.strip() for s in sections if s and s.strip())
    return f"{data.get('text', '')}\n\n{body}".strip() if body else None


def _ashby(parts: list[str]) -> str | None:
    # jobs.ashbyhq.com/{company}/{job-id}
    if len(parts) < 2 or not (SLUG.match(parts[0]) and ID.match(parts[1])):
        return None
    data = _get_json(f"https://api.ashbyhq.com/posting-api/job-board/{parts[0]}")
    if not data:
        return None
    job = next((j for j in data.get("jobs", []) if j.get("id") == parts[1]), None)
    if not job:
        return None
    body = job.get("descriptionPlain") or html_to_text(job.get("descriptionHtml", ""))
    return f"{job.get('title', '')}\n\n{body}".strip() if body else None


ATS_READERS = {
    "boards.greenhouse.io": _greenhouse,
    "job-boards.greenhouse.io": _greenhouse,
    "jobs.lever.co": _lever,
    "jobs.ashbyhq.com": _ashby,
}


def _ats_description(url: str) -> str | None:
    parsed = urlparse(url)
    reader = ATS_READERS.get(parsed.netloc.lower())
    if reader is None:
        return None
    parts = [p for p in parsed.path.split("/") if p]
    return reader(parts)


def _page_html(url: str) -> str:
    """The page's HTML. Raises JobFetchError with the reason if it cannot be read."""
    try:
        response = httpx.get(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
            timeout=15,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        raise JobFetchError(
            f"The job page returned HTTP {code} ({_status_hint(code)}). Paste the job description instead."
        ) from exc
    except httpx.HTTPError as exc:
        raise JobFetchError(
            f"Could not open the job page ({exc.__class__.__name__}: {exc}). Paste the job description instead."
        ) from exc
    return response.text


def fetch_job_description(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise JobFetchError("The job URL must start with http:// or https://.")

    page_error: JobFetchError | None = None
    try:
        page = _page_html(url)
    except JobFetchError as exc:
        page = None
        page_error = exc

    if page is not None:
        text = html_to_text(page)
        if len(text) >= MIN_USEFUL_CHARS:
            logger.info("Job page read directly (%d characters)", len(text))
            return text[:MAX_CHARS]
        logger.info("Job page has only %d characters of text; trying structured data", len(text))
        structured = _json_ld_job_posting(page)
        if structured and len(structured) >= MIN_USEFUL_CHARS:
            logger.info("Job description taken from structured data (%d characters)", len(structured))
            return structured[:MAX_CHARS]

    from_api = _ats_description(url)
    if from_api and len(from_api) >= MIN_USEFUL_CHARS:
        logger.info("Job description taken from %s API (%d characters)", urlparse(url).netloc, len(from_api))
        return from_api[:MAX_CHARS]
    if page_error is not None:
        logger.warning("Job page could not be read: %s", page_error)

    if page_error is not None:
        raise page_error
    raise JobFetchError(
        "The page did not contain a readable job description (many job boards load it with "
        "JavaScript). Paste the job description instead."
    )
