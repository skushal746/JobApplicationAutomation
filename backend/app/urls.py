"""Normalise job URLs so the same posting matches even when its link differs slightly."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def normalize_job_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parts.path.rstrip("/")
    query = urlencode(
        [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith("utm_")]
    )
    return urlunsplit((parts.scheme.lower(), host, path, query, ""))
