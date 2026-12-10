"""Render a research memo as PDF: its Word file converted by LibreOffice.

The PDF is the Word memo of the same mode (``report.build_research_docx``)
converted by ``soffice --headless --convert-to pdf`` (« The note and the full
dossier » in docs/legal-research.md). Each conversion runs in a fresh
temporary directory with its own LibreOffice profile, so conversions never
share state or wait on each other's profile lock, and nothing of the memo
stays on disk afterwards. A conversion is stopped after
``CONVERSION_TIMEOUT_S`` seconds, with every process LibreOffice started.

Log lines carry the exit code, the time taken and the sizes, never the
memo: its text is client data (« Confidentiality » in
docs/legal-research.md), and ``PdfConversionError`` has fixed messages.
"""

from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess  # nosec B404 - runs LibreOffice, no shell, fixed arguments
import tempfile
import time

from datetime import datetime
from pathlib import Path
from typing import Any

from literev.libs.research.report import build_research_docx

logger = logging.getLogger(__name__)

# The LibreOffice launcher, looked up on PATH.
SOFFICE = "soffice"
# Longest a conversion may take before it is stopped (seconds).
CONVERSION_TIMEOUT_S = 60


class PdfConversionError(RuntimeError):
    """The PDF converter is missing, failed or took too long."""


def _stop(process: subprocess.Popen[bytes]) -> None:
    """Kill the converter and every process it started (its session)."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def docx_to_pdf(
    content: bytes, timeout: float = CONVERSION_TIMEOUT_S
) -> bytes:
    """Convert a Word file to PDF with LibreOffice.

    Parameters
    ----------
    content
        The ``.docx`` file.
    timeout
        Seconds the conversion may take.

    Returns
    -------
    bytes
        The PDF file.

    Raises
    ------
    PdfConversionError
        When ``soffice`` is not installed, exits with an error or without a
        PDF, or takes longer than ``timeout``.
    """
    binary = shutil.which(SOFFICE)
    if binary is None:
        raise PdfConversionError(
            "The PDF converter (LibreOffice) is not installed."
        )
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="literev-pdf-") as tmp:
        folder = Path(tmp)
        source = folder / "memo.docx"
        source.write_bytes(content)
        command = [
            binary,
            "--headless",
            "--norestore",
            "--nologo",
            f"-env:UserInstallation={(folder / 'profile').as_uri()}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(folder),
            str(source),
        ]
        # Its own session, so a timeout stops the processes it starts too.
        process = subprocess.Popen(  # nosec B603 - fixed arguments, no shell
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            _stop(process)
            logger.warning("PDF conversion stopped after %ss", timeout)
            raise PdfConversionError(
                "The PDF conversion took too long."
            ) from error
        target = folder / "memo.pdf"
        if code != 0 or not target.is_file():
            logger.warning("PDF conversion failed with exit code %s", code)
            raise PdfConversionError("The PDF conversion failed.")
        pdf = target.read_bytes()
    logger.info(
        "PDF conversion: %d bytes of Word, %d bytes of PDF in %.1fs",
        len(content),
        len(pdf),
        time.monotonic() - started,
    )
    return pdf


def build_research_pdf(
    memo: dict[str, Any],
    *,
    question: str = "",
    created_at: datetime | None = None,
    mode: str = "note",
) -> bytes:
    """Render ``memo`` as PDF: its Word file of the same mode, converted.

    Parameters
    ----------
    memo
        The memo JSON (``LegalResearch.result``).
    question
        The lawyer's question, shown under the title.
    created_at
        When the research was run, shown under the title.
    mode
        ``note`` (the default) or ``full`` (``build_research_docx``).

    Returns
    -------
    bytes
        The PDF file.

    Raises
    ------
    PdfConversionError
        When the conversion is impossible (``docx_to_pdf``).
    """
    content = build_research_docx(
        memo, question=question, created_at=created_at, mode=mode
    )
    return docx_to_pdf(content)
