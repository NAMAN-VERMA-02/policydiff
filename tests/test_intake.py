import re
from email.message import EmailMessage

from fastapi.testclient import TestClient

from app import intake, main
from app.main import app

from .pdfs import FILLER, text_pdf


def eml(*attachments, nested=None):
    message = EmailMessage()
    message["Subject"] = "Your renewal"
    message.set_content("Documents attached.")
    for name, data in attachments:
        message.add_attachment(data, maintype="application", subtype="pdf" if name.endswith(".pdf") else "octet-stream", filename=name)
    if nested:
        message.add_attachment(nested)
    return message.as_bytes()


def test_pdf_attachments_in_order_ignoring_other_files():
    first, second = text_pdf(["one"]), text_pdf(["two"])
    raw = eml(("a.pdf", first), ("notes.txt", b"hello"), ("b.pdf", second))
    assert intake.pdf_attachments(raw) == [first, second]
    assert intake.pdf_attachments(eml()) == []


def test_pdf_inside_a_forwarded_email_is_found():
    inner = EmailMessage()
    inner.set_content("original")
    pdf = text_pdf(["inside"])
    inner.add_attachment(pdf, maintype="application", subtype="pdf", filename="policy.pdf")
    assert intake.pdf_attachments(eml(nested=inner)) == [pdf]


class DatedByContent:
    def extract(self, data):
        year = "2026" if b"NEWER" in data else "2025"
        policy = main.clean_policy({"named_insured": "Maple", "effective_date": f"01/01/{year}", "coverages": [{"name": "GL", "limit": "1M"}]})
        return policy, []


def start(monkeypatch, extractor=DatedByContent()):
    monkeypatch.setenv("POLICYDIFF_EXTRACTOR", "fake")
    monkeypatch.setattr(main, "get_extractor", lambda: extractor)
    client = TestClient(app)
    return client, re.search(r'name="s" value="([\w-]+)"', client.get("/").text).group(1)


def test_email_with_two_pdfs_fills_old_and_new_by_date_and_opens_the_form(monkeypatch):
    client, sid = start(monkeypatch)
    newer, older = text_pdf(["NEWER " + FILLER]), text_pdf([FILLER])
    page = client.post("/email", data={"s": sid}, files={"file": ("renewal.eml", eml(("new.pdf", newer), ("old.pdf", older)))})
    assert "We read this from your file" in page.text and 'value="01/01/2025"' in page.text and "Old policy" in page.text
    assert 'value="01/01/2026"' in client.get(f"/slot/new/edit?s={sid}").text


def test_email_without_a_pdf_says_so(monkeypatch):
    client, sid = start(monkeypatch)
    page = client.post("/email", data={"s": sid}, files={"file": ("x.eml", eml())})
    assert "We found no PDF in that email" in page.text


def test_email_with_one_pdf_fills_the_first_empty_slot(monkeypatch):
    client, sid = start(monkeypatch)
    client.post("/email", data={"s": sid}, files={"file": ("x.eml", eml(("a.pdf", text_pdf([FILLER]))))})
    assert "Check or edit" in client.get("/", params={"s": sid}).text
    page = client.post("/email", data={"s": sid}, files={"file": ("y.eml", eml(("b.pdf", text_pdf(["NEWER " + FILLER]))))})
    assert 'value="01/01/2026"' in page.text and "New policy" in page.text


def test_one_unreadable_attachment_does_not_lose_the_other(monkeypatch):
    class OneBreaks(DatedByContent):
        def extract(self, data):
            if b"BROKEN" in data:
                raise RuntimeError("read failed")
            return super().extract(data)

    client, sid = start(monkeypatch, OneBreaks())
    raw = eml(("a.pdf", text_pdf(["BROKEN " + FILLER])), ("b.pdf", text_pdf([FILLER])))
    page = client.post("/email", data={"s": sid}, files={"file": ("x.eml", raw)})
    assert 'value="01/01/2025"' in page.text
