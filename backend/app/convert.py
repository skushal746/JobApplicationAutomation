import logging
"""Convert a .docx file to PDF with LibreOffice (soffice), which is installed in the backend image."""

import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from .errors import DocumentError
logger = logging.getLogger(__name__)


TIMEOUT_SECONDS = 120


class ConversionError(DocumentError):
    status_code = 500


def docx_to_pdf(data: bytes) -> bytes:
    binary = shutil.which("soffice") or shutil.which("libreoffice")
    if binary is None:
        raise ConversionError("LibreOffice (soffice) is not installed, so PDFs cannot be made.")

    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="docx2pdf-") as tmp:
        folder = Path(tmp)
        source = folder / "document.docx"
        source.write_bytes(data)
        result = subprocess.run(
            [
                binary,
                f"-env:UserInstallation=file://{folder / 'profile'}",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                str(folder),
                str(source),
            ],
            capture_output=True,
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
        output = folder / "document.pdf"
        if result.returncode != 0 or not output.exists():
            detail = result.stderr.decode(errors="replace")[:300]
            raise ConversionError(f"PDF conversion failed: {detail}")
        pdf = output.read_bytes()
        logger.info("PDF made in %.1fs (%d bytes)", time.monotonic() - started, len(pdf))
        return pdf
