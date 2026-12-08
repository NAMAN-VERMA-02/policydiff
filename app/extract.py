import base64
import io
import json
import os
import time

import httpx
import pdfplumber
from PIL import Image

from .models import POLICY_SCHEMA, clean_policy, empty_policy

MODEL = "claude-sonnet-5-5"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
MAX_TEXT_CHARS = 120_000
MAX_SCAN_PAGES = 20
MIN_CHARS_PER_PAGE = 200
MIN_PAGE_TEXT = 20

PROMPT = (
    "Read this insurance policy (declarations, schedules, endorsement lists) and record it with the tool. "
    "Copy values exactly as printed. Use an empty string when something is not shown; never guess. "
    "coverages: one entry per coverage line with its limit and deductible. "
    "endorsements: the title of each endorsement or amendment on the schedule of forms, without the form number when a title is given. "
    "exclusions: forms on that schedule whose title says Exclusion (an endorsement that deletes an exclusion is an endorsement). "
    "Leave out the declarations form, the coverage form, signatures, notices, advisories, disclosures and common conditions."
)
TOOL = {"name": "record_policy", "description": "Record the policy details.", "input_schema": POLICY_SCHEMA}


class ExtractionError(Exception):
    pass


def _register_heif():
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass


def _image_block(image):
    image = image.convert("RGB")
    image.thumbnail((1600, 1600))
    buf = io.BytesIO()
    image.save(buf, "JPEG", quality=85)
    data = base64.standard_b64encode(buf.getvalue()).decode()
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


class Blocks(list):
    """Message content plus warnings about parts of the file that were not read."""

    def __init__(self, items=()):
        super().__init__(items)
        self.warnings = []


def build_content(data):
    """Turn an uploaded file into message content: extracted text for text PDFs, images otherwise."""
    if data[:5] == b"%PDF-":
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            texts = [page.extract_text() or "" for page in pdf.pages]
            text = "\n".join(texts)
            if len(text.strip()) >= MIN_CHARS_PER_PAGE * len(pdf.pages):
                blocks = Blocks([{"type": "text", "text": text[:MAX_TEXT_CHARS]}])
                if len(text) > MAX_TEXT_CHARS:
                    blocks.warnings = [f"Only the first {MAX_TEXT_CHARS:,} characters of this PDF were read; the rest was not."]
                blank = [str(n) for n, page_text in enumerate(texts, 1) if len(page_text.strip()) < MIN_PAGE_TEXT]
                if blank:
                    blocks.warnings += [f"{len(blank)} of {len(texts)} pages had no readable text and were skipped (page {', '.join(blank[:5])}"
                                        f"{'...' if len(blank) > 5 else ''}). They may be scans."]
                return blocks
            blocks = Blocks()
            for number, page in enumerate(pdf.pages[:MAX_SCAN_PAGES], 1):
                try:
                    blocks.append(_image_block(page.to_image(resolution=120).original))
                except Exception:
                    blocks.warnings.append(f"Page {number} could not be opened and was skipped.")
            if not blocks:
                raise ExtractionError("None of the pages in that PDF could be opened.")
            if len(pdf.pages) > MAX_SCAN_PAGES:
                blocks.warnings.append(f"Only the first {MAX_SCAN_PAGES} of {len(pdf.pages)} pages were read.")
            return blocks
    _register_heif()
    try:
        return Blocks([_image_block(Image.open(io.BytesIO(data)))])
    except Exception as exc:
        raise ExtractionError("That file isn't a photo or PDF we can open.") from exc


class ClaudeExtractor:
    provider = "Anthropic (Claude)"

    def __init__(self):
        import anthropic
        self.client = anthropic.Anthropic()

    def extract(self, data):
        blocks = build_content(data)
        content = blocks + [{"type": "text", "text": PROMPT}]
        reply = self.client.messages.create(
            model=MODEL,
            max_tokens=4096,
            tools=[TOOL],
            tool_choice={"type": "tool", "name": TOOL["name"]},
            messages=[{"role": "user", "content": content}],
        )
        for block in reply.content:
            if block.type == "tool_use":
                return clean_policy(block.input), blocks.warnings
        raise ExtractionError("The reader returned nothing. Please try again or enter the policy manually.")


class GeminiExtractor:
    """Same job as ClaudeExtractor through the Gemini REST API (plain httpx, no extra SDK)."""

    provider = "Google (Gemini)"

    def __init__(self):
        self.key = os.environ["GEMINI_API_KEY"]

    def extract(self, data):
        parts = []
        blocks = build_content(data)
        for block in blocks:
            if block["type"] == "text":
                parts.append({"text": block["text"]})
            else:
                parts.append({"inline_data": {"mime_type": "image/jpeg", "data": block["source"]["data"]}})
        body = {
            "contents": [{"parts": parts + [{"text": PROMPT}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": POLICY_SCHEMA},
        }
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
        for attempt in range(4):
            reply = httpx.post(url, json=body, headers={"x-goog-api-key": self.key}, timeout=120)
            if reply.status_code not in (429, 500, 503) or attempt == 3:
                break
            time.sleep(3 * 2 ** attempt)
        reply.raise_for_status()
        try:
            return clean_policy(json.loads(reply.json()["candidates"][0]["content"]["parts"][0]["text"])), blocks.warnings
        except (KeyError, IndexError, ValueError) as exc:
            raise ExtractionError("The reader returned nothing. Please try again or enter the policy manually.") from exc


DEMO = {
    "named_insured": "Sample Bakery LLC", "policy_number": "DEMO-001", "carrier": "Demo Mutual",
    "effective_date": "2025-01-01", "expiry_date": "2026-01-01", "premium": "$4,200",
    "coverages": [{"name": "General Liability", "limit": "$1,000,000", "deductible": "$500"}],
    "endorsements": ["Additional Insured - Landlord"], "exclusions": [],
}


class FakeExtractor:
    """Offline stand-in for tests and demos: a JSON upload is returned as-is, anything else gives a fixed demo policy."""

    def extract(self, data):
        try:
            return clean_policy(json.loads(data)), []
        except ValueError:
            return clean_policy(DEMO), []


def get_extractor():
    if os.environ.get("POLICYDIFF_EXTRACTOR") == "fake":
        return FakeExtractor()
    if os.environ.get("GEMINI_API_KEY"):
        return GeminiExtractor()
    if os.environ.get("ANTHROPIC_API_KEY"):
        return ClaudeExtractor()
    return None


__all__ = ["get_extractor", "ExtractionError", "empty_policy"]
