import os
import tempfile

# Must be set before the app is imported: config reads it at import time.
_db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_db_file.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_db_file.name}"
os.environ["RUN_SEEDS"] = "0"  # seed tests call run_seeds directly
# Model keys come from the developer shell; tests must not call real APIs.
os.environ["GOOGLE_API_KEY"] = ""
os.environ["GROQ_API_KEY"] = ""
os.environ["OLLAMA_MODEL"] = ""  # the local Ollama model must not be called from tests

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import Base, engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def stub_pdf_conversion(monkeypatch):
    # Unit tests run without LibreOffice. The real conversion is exercised in the Docker image.
    monkeypatch.setattr("app.generator.docx_to_pdf", lambda data: b"%PDF-1.4 stub")


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with TestClient(app) as test_client:
        yield test_client
