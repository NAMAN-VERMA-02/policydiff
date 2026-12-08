import json
import re
import time
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import store
from app.main import app

POLICY = {
    "named_insured": "Maple Street Bakery LLC", "premium": "$4,000", "effective_date": "01/01/2025", "expiry_date": "01/01/2026",
    "coverages": [{"name": "General Liability", "limit": "$1,000,000", "deductible": "$500"}],
    "endorsements": ["Water Backup"], "exclusions": [],
}


@pytest.fixture(autouse=True)
def database(monkeypatch, tmp_path):
    monkeypatch.setenv("POLICYDIFF_DB", str(tmp_path / "test.sqlite3"))


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("POLICYDIFF_EXTRACTOR", "fake")
    return TestClient(app)


def sid_of(response):
    return re.search(r"s=([\w-]+)", str(response.url)).group(1)


def test_home_page_has_both_slots_and_both_ways_in(client):
    html = client.get("/").text
    assert "Old policy" in html and "New policy" in html
    assert html.count("Enter manually") == 2 and html.count("Upload photo or PDF") == 2


def test_upload_lands_in_editable_form_then_compare(client):
    home = client.get("/")
    sid = sid_of(home) if "s=" in str(home.url) else re.search(r'name="s" value="([\w-]+)"', home.text).group(1)
    upload = client.post("/slot/old/upload", data={"s": sid}, files={"file": ("old.json", json.dumps(POLICY))})
    assert "We read this from your file" in upload.text
    assert 'value="Maple Street Bakery LLC"' in upload.text

    changed = dict(POLICY, premium="$5,000")
    client.post("/slot/new/save", data={
        "s": sid, "named_insured": changed["named_insured"], "premium": changed["premium"],
        "effective_date": "01/01/2026", "expiry_date": "01/01/2027",
        "cov_name": ["General Liability", ""], "cov_limit": ["$500,000", ""], "cov_deductible": ["$500", ""],
        "endorsements": "", "exclusions": "Mold",
    })
    client.post("/slot/old/save", data={
        "s": sid, "named_insured": POLICY["named_insured"], "premium": POLICY["premium"],
        "effective_date": "01/01/2025", "expiry_date": "01/01/2026",
        "cov_name": ["General Liability"], "cov_limit": ["$1,000,000"], "cov_deductible": ["$500"],
        "endorsements": "Water Backup", "exclusions": "",
    })
    result = client.get(f"/result?s={sid}").text
    assert "need your attention" in result
    assert "Lower limit: General Liability" in result
    assert "Endorsement removed: Water Backup" in result
    assert "New exclusion: Mold" in result


def test_upload_without_extractor_explains_manual_entry(monkeypatch):
    monkeypatch.delenv("POLICYDIFF_EXTRACTOR", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    page = TestClient(app).post("/slot/old/upload", data={"s": store.create()}, files={"file": ("a.pdf", b"%PDF-")})
    assert "Enter manually" in page.text and "isn't switched on" in page.text


def test_result_without_both_policies_goes_home(client):
    page = client.get("/result?s=nothing-here")
    assert "Compare two policies" in page.text


def test_unknown_slot_is_404_not_a_crash(client):
    assert client.get("/slot/nope/edit", params={"s": "x"}).status_code == 404


def test_comparison_survives_a_restart_and_unknown_ids_are_refused(client):
    sid = re.search(r'name="s" value="([\w-]+)"', client.get("/").text).group(1)
    assert len(sid) >= 22
    client.post("/slot/old/upload", data={"s": sid}, files={"file": ("old.json", json.dumps(POLICY))})
    assert "Maple Street Bakery LLC" in TestClient(app).get("/", params={"s": sid}).text
    assert str(client.get("/slot/old/edit", params={"s": "guess"}).url).endswith("/")


def test_old_comparisons_are_deleted_after_24_hours():
    sid = store.create()
    store.save(sid, {"old": {"policy": POLICY}})
    assert store.cleanup(now=time.time() + 23 * 3600) == 0 and store.load(sid)
    assert store.cleanup(now=time.time() + 25 * 3600) == 1 and store.load(sid) is None


def test_cut_off_read_shows_a_yellow_warning_on_the_result(client, monkeypatch):
    from app import main

    class Cut:
        def extract(self, data):
            return main.clean_policy(POLICY), ["Only the first 20 of 31 pages were read."]

    monkeypatch.setattr(main, "get_extractor", lambda: Cut())
    sid = re.search(r'name="s" value="([\w-]+)"', client.get("/").text).group(1)
    client.post("/slot/old/upload", data={"s": sid}, files={"file": ("old.pdf", b"%PDF-")})
    client.post("/slot/new/save", data={"s": sid, "named_insured": "X", "cov_name": ["GL"], "cov_limit": ["1M"], "cov_deductible": [""]})
    result = client.get(f"/result?s={sid}").text
    assert "This check may be incomplete" in result and "Old policy: Only the first 20 of 31 pages were read." in result


def test_report_page_has_date_identifiers_every_change_and_the_note(client):
    sid = re.search(r'name="s" value="([\w-]+)"', client.get("/").text).group(1)
    for which, premium, limit in (("old", "$4,000", "$1,000,000"), ("new", "$5,000", "$500,000")):
        client.post(f"/slot/{which}/save", data={
            "s": sid, "named_insured": "Maple Street Bakery LLC", "policy_number": f"P-{which}", "premium": premium,
            "cov_name": ["General Liability"], "cov_limit": [limit], "cov_deductible": [""], "exclusions": "Mold"})
    html = client.get(f"/report?s={sid}").text
    assert "Created " in html and str(date.today().year) in html
    assert "P-old" in html and "P-new" in html and "Maple Street Bakery LLC" in html
    assert "RED: needs attention</strong> &mdash; Lower limit: General Liability" in html
    assert "RED: needs attention</strong> &mdash; Premium is higher" in html
    assert "check against the original documents" in html
    assert "window.print()" not in html.split("</div>", 1)[1] and "window.print();" in client.get(f"/report?s={sid}&print=1").text


def test_home_page_names_the_ai_provider_and_only_claims_what_the_code_does(monkeypatch):
    monkeypatch.delenv("POLICYDIFF_EXTRACTOR", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    gemini = TestClient(app).get("/").text
    assert "sent to Google (Gemini) under its API terms" in gemini and "24 hours" in gemini and "free Google key" in gemini
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    claude = TestClient(app).get("/").text
    assert "sent to Anthropic (Claude) under its API terms" in claude and "free Google key" not in claude
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert "under its API terms" not in TestClient(app).get("/").text
