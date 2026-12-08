from datetime import date
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import store
from .compare import compare_policies
from .extract import ExtractionError, get_extractor
from .models import clean_policy, empty_policy

HERE = Path(__file__).parent
MAX_UPLOAD = 15 * 1024 * 1024
SLOTS = {"old": "Old policy", "new": "New policy"}

app = FastAPI(title="policydiff")
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")


class UnknownSession(Exception):
    pass


@app.exception_handler(UnknownSession)
def _unknown_session(request, exc):
    return RedirectResponse("/", status_code=303)


def _session(sid):
    session = store.load(sid)
    if session is None:
        raise UnknownSession
    return session


def _slot(which):
    if which not in SLOTS:
        raise HTTPException(404)
    return which


def _home(sid, notice=""):
    target = f"/?s={sid}"
    return RedirectResponse(target + (f"&notice={notice}" if notice else ""), status_code=303)


@app.get("/")
def home(request: Request, s: str = "", notice: str = ""):
    store.cleanup()
    session = store.load(s)
    if session is None:
        s, session = store.create(), {}
    return templates.TemplateResponse(request, "home.html", {
        "sid": s, "slots": SLOTS, "policies": session, "notice": notice,
        "can_read_files": get_extractor() is not None,
    })


@app.post("/slot/{which}/upload")
async def upload(which: str, s: str = Form(...), file: UploadFile = File(...)):
    _slot(which)
    session = _session(s)
    extractor = get_extractor()
    data = await file.read(MAX_UPLOAD + 1)
    if extractor is None:
        return _home(s, "no_key")
    if not data or len(data) > MAX_UPLOAD:
        return _home(s, "bad_file")
    try:
        policy, warnings = extractor.extract(data)
    except ExtractionError:
        return _home(s, "bad_file")
    except Exception:
        return _home(s, "read_failed")
    if not policy["coverages"]:
        warnings = warnings + ["Nothing that looks like a coverage was read from this file."]
    session[which] = {"policy": policy, "auto": True, "warnings": warnings}
    store.save(s, session)
    return RedirectResponse(f"/slot/{which}/edit?s={s}", status_code=303)


@app.get("/slot/{which}/edit")
def edit(request: Request, which: str, s: str):
    _slot(which)
    entry = _session(s).get(which) or {"policy": empty_policy(), "auto": False}
    return templates.TemplateResponse(request, "form.html", {
        "sid": s, "which": which, "title": SLOTS[which], "policy": entry["policy"], "auto": entry["auto"],
        "warnings": entry.get("warnings", []),
    })


@app.post("/slot/{which}/save")
async def save(request: Request, which: str):
    _slot(which)
    form = await request.form()
    sid = form["s"]
    session = _session(sid)
    names, limits, deducts = (form.getlist(k) for k in ("cov_name", "cov_limit", "cov_deductible"))
    raw = {k: form.get(k, "") for k in ("named_insured", "policy_number", "carrier", "effective_date", "expiry_date", "premium")}
    raw["coverages"] = [{"name": n, "limit": l, "deductible": d} for n, l, d in zip(names, limits, deducts)]
    for key in ("endorsements", "exclusions"):
        raw[key] = form.get(key, "").splitlines()
    kept = session.get(which, {}).get("warnings", [])
    session[which] = {"policy": clean_policy(raw), "auto": False, "warnings": kept}
    store.save(sid, session)
    return _home(sid)


@app.get("/result")
def result(request: Request, s: str):
    session = _session(s)
    if "old" not in session or "new" not in session:
        return _home(s)
    return _comparison(request, s, session, "result.html")


@app.get("/report")
def report(request: Request, s: str, print: int = 0):
    session = _session(s)
    if "old" not in session or "new" not in session:
        return _home(s)
    return _comparison(request, s, session, "report.html", today=date.today().strftime("%B %d, %Y").replace(" 0", " "), autoprint=bool(print))


def _comparison(request, sid, session, template, **extra):
    warnings = [f"{SLOTS[k]}: {w}" for k in SLOTS for w in session[k].get("warnings", [])]
    return templates.TemplateResponse(request, template, {
        "sid": sid, "report": compare_policies(session["old"]["policy"], session["new"]["policy"]),
        "old": session["old"]["policy"], "new": session["new"]["policy"], "warnings": warnings, **extra,
    })
