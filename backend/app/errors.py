class DocumentError(Exception):
    """A generation step failed. status_code is the HTTP status the API returns for it."""

    status_code = 500
