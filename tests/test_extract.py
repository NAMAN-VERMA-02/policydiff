import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from app.extract import ClaudeExtractor, ExtractionError, MODEL, build_content

SPECIMEN = Path(__file__).parent.parent / "eval" / "specimens" / "wake_gl.pdf"


def test_photo_becomes_one_jpeg_block():
    buf = io.BytesIO()
    Image.new("RGB", (3000, 2000), "white").save(buf, "PNG")
    [block] = build_content(buf.getvalue())
    assert block["type"] == "image" and block["source"]["media_type"] == "image/jpeg"


def test_text_pdf_is_sent_as_text():
    [block] = build_content(SPECIMEN.read_bytes())
    assert block["type"] == "text" and "GLE4056889" in block["text"]


def test_garbage_file_is_rejected():
    with pytest.raises(ExtractionError):
        build_content(b"not an image")


def test_claude_extractor_forces_the_tool_and_cleans_the_result():
    calls = []
    reply = SimpleNamespace(content=[SimpleNamespace(type="tool_use", input={
        "named_insured": " Acme ", "coverages": [{"name": "GL", "limit": "1M", "deductible": None}, {"name": ""}]})])
    extractor = ClaudeExtractor.__new__(ClaudeExtractor)
    extractor.client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: calls.append(kw) or reply))
    policy = extractor.extract(SPECIMEN.read_bytes())
    assert calls[0]["model"] == MODEL and calls[0]["tool_choice"]["name"] == "record_policy"
    assert policy["named_insured"] == "Acme"
    assert policy["coverages"] == [{"name": "GL", "limit": "1M", "deductible": ""}]


def test_gemini_extractor_sends_key_in_header_and_parses_json(monkeypatch):
    from app import extract

    seen = {}

    class Reply:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"candidates": [{"content": {"parts": [{"text": '{"named_insured": "Acme", "coverages": []}'}]}}]}

    def fake_post(url, json, headers, timeout):
        seen.update(url=url, headers=headers, body=json)
        return Reply()

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(extract.httpx, "post", fake_post)
    policy = extract.GeminiExtractor().extract(SPECIMEN.read_bytes())
    assert policy["named_insured"] == "Acme"
    assert "test-key" not in seen["url"] and seen["headers"]["x-goog-api-key"] == "test-key"
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"


def test_gemini_empty_answer_is_a_friendly_error(monkeypatch):
    from app import extract

    class Reply:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"promptFeedback": {"blockReason": "OTHER"}}

    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(extract.httpx, "post", lambda *a, **k: Reply())
    with pytest.raises(ExtractionError):
        extract.GeminiExtractor().extract(SPECIMEN.read_bytes())
