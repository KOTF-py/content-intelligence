"""Tests for upload extraction helpers."""

import pytest
from fastapi import HTTPException

from api import routes_ingest


def test_image_only_pdf_rejects_when_ocr_disabled(monkeypatch):
    monkeypatch.setattr(routes_ingest, "_extract_pdf_text_with_pypdf", lambda _content: "")
    monkeypatch.setattr(routes_ingest.settings, "pdf_ocr_enabled", False)

    with pytest.raises(HTTPException) as exc:
        routes_ingest._extract_upload("scan.pdf", b"%PDF-1.7", "application/pdf")

    assert exc.value.status_code == 422
    assert "CSIP_PDF_OCR_ENABLED=true" in exc.value.detail


def test_image_only_pdf_uses_ocr_when_enabled(monkeypatch):
    monkeypatch.setattr(routes_ingest, "_extract_pdf_text_with_pypdf", lambda _content: "")
    monkeypatch.setattr(routes_ingest, "_extract_pdf_text_with_ocr", lambda _content: "Scanned invoice text")
    monkeypatch.setattr(routes_ingest.settings, "pdf_ocr_language", "eng")

    extracted = routes_ingest._extract_upload("scan.pdf", b"%PDF-1.7", "application/pdf")

    assert extracted.parsed.content == "Scanned invoice text"
    assert extracted.parsed.word_count == 3
    assert extracted.extraction_method == "ocr:tesseract:eng"
