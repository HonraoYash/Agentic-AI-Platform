"""Normalize PATH for binaries GUI-launched Python often misses (e.g. Homebrew Tesseract on macOS)."""
from __future__ import annotations

import os
import shutil


def _tessdata_dirs_for_tesseract(tesseract_exe: str) -> list[str]:
    bindir = os.path.dirname(os.path.abspath(tesseract_exe))
    prefix = os.path.dirname(bindir)
    return [
        os.path.join(prefix, "share", "tessdata"),
        "/usr/share/tesseract-ocr/5/tessdata",
        "/usr/share/tesseract-ocr/4.00/tessdata",
        "/usr/share/tessdata",
    ]


def _ensure_tessdata_prefix(tesseract_exe: str) -> str | None:
    """Set TESSDATA_PREFIX if unset and a directory with eng.traineddata exists."""
    if os.environ.get("TESSDATA_PREFIX"):
        return os.environ["TESSDATA_PREFIX"]
    for td in _tessdata_dirs_for_tesseract(tesseract_exe):
        eng = os.path.join(td, "eng.traineddata")
        if os.path.isfile(eng):
            os.environ["TESSDATA_PREFIX"] = td
            return td
    return None


def ensure_tesseract_on_path() -> str | None:
    """
    If ``tesseract`` is not on PATH, prepend common install dirs (Homebrew Apple/Intel, Linux).
    Call once at process startup (e.g. from ``main.py``) so PyMuPDF OCR can spawn Tesseract.
    """
    found = shutil.which("tesseract")
    if found:
        _ensure_tessdata_prefix(found)
        return found
    for bindir in (
        "/opt/homebrew/bin",  # Homebrew on Apple Silicon
        "/usr/local/bin",  # Homebrew Intel / manual installs
        "/usr/bin",
    ):
        candidate = os.path.join(bindir, "tesseract")
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            os.environ["PATH"] = bindir + os.pathsep + os.environ.get("PATH", "")
            _ensure_tessdata_prefix(candidate)
            return candidate
    return None
