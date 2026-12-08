"""Accuracy eval against hand-labelled public specimen policies.

  python eval/run_eval.py            offline: does each hand label literally appear in the text the extractor would receive?
  python eval/run_eval.py --live     calls the real extractor (needs GEMINI_API_KEY or ANTHROPIC_API_KEY) and scores its output against the labels
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))

from app.compare import compare_amount, match_items, normalize_name, parse_date  # noqa: E402
from app.extract import build_content, get_extractor  # noqa: E402
from app.models import clean_policy  # noqa: E402

SCALARS = ["named_insured", "policy_number", "carrier", "effective_date", "expiry_date", "premium"]
EVAL_MATCH = 0.6


def plain(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def scalar_ok(field, expected, got):
    if field in ("effective_date", "expiry_date"):
        return parse_date(expected) is not None and parse_date(expected) == parse_date(got)
    if field == "premium":
        return compare_amount(expected, got, True) is None
    return plain(expected) == plain(got)


def ratio(hit, total):
    return hit / total if total else None


def score_live(label, got):
    out = {}
    out["scalars"] = [(f, scalar_ok(f, label[f], got[f])) for f in SCALARS if label[f] is not None]
    pairs, missed, extra = match_items(label["coverages"], got["coverages"], key=lambda c: c["name"], threshold=EVAL_MATCH)
    out["cov_found"], out["cov_total"], out["cov_returned"] = len(pairs), len(label["coverages"]), len(got["coverages"])
    out["limit_ok"] = sum(compare_amount(o["limit"], n["limit"], True) is None for o, n, _ in pairs)
    out["deductible_ok"] = sum(compare_amount(o["deductible"], n["deductible"], True) is None for o, n, _ in pairs)
    for key in ("endorsements", "exclusions"):
        if label[key] is not None:
            p, _, _ = match_items(label[key], got[key], threshold=EVAL_MATCH)
            out[key] = (len(p), len(label[key]), len(got[key]))
    return out


def score_offline(label, text):
    haystack = plain(text)
    found = lambda value: plain(value) in haystack  # noqa: E731
    out = {"scalars": [(f, found(label[f])) for f in SCALARS if label[f] is not None]}
    out["cov_found"] = sum(found(c["name"]) for c in label["coverages"])
    out["cov_total"] = len(label["coverages"])
    values = [v for c in label["coverages"] for v in (c["limit"], c["deductible"]) if v]
    out["values_found"], out["values_total"] = sum(found(v) for v in values), len(values)
    for key in ("endorsements", "exclusions"):
        if label[key] is not None:
            out[key] = (sum(found(t) for t in label[key]), len(label[key]))
    return out


def main(live):
    extractor = get_extractor() if live else None
    if live and extractor is None:
        sys.exit("Set GEMINI_API_KEY (or ANTHROPIC_API_KEY) first.")
    results = {}
    for path in sorted((ROOT / "labels").glob("*.json")):
        meta = json.loads(path.read_text())
        label = clean_policy_keep_none(meta["policy"])
        data = (ROOT / "specimens" / meta["file"]).read_bytes()
        if live:
            results[path.stem] = score_live(label, extractor.extract(data)[0])
        else:
            content = build_content(data)
            if content[0]["type"] != "text":
                results[path.stem] = {"skipped": "scanned PDF: sent to the model as images, so there is no text layer to check"}
            else:
                results[path.stem] = score_offline(label, content[0]["text"]) | {"chars_sent": len(content[0]["text"])}
    out = ROOT / "results" / ("live.json" if live else "offline.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, indent=1))
    report(results, live)


def clean_policy_keep_none(policy):
    label = {f: policy[f] for f in SCALARS}
    label["coverages"] = clean_policy(policy)["coverages"]
    for key in ("endorsements", "exclusions"):
        label[key] = policy[key]
    return label


def report(results, live):
    totals = {}

    def add(name, hit, total):
        h, t = totals.get(name, (0, 0))
        totals[name] = (h + hit, t + total)

    for doc, r in results.items():
        if "skipped" in r:
            print(f"{doc}: {r['skipped']}")
            continue
        ok = sum(v for _, v in r["scalars"])
        print(f"{doc}: fields {ok}/{len(r['scalars'])}", end="")
        add("fields", ok, len(r["scalars"]))
        add("coverages", r["cov_found"], r["cov_total"])
        print(f", coverages {r['cov_found']}/{r['cov_total']}", end="")
        if live:
            add("coverage limits (of matched)", r["limit_ok"], r["cov_found"])
            add("coverage deductibles (of matched)", r["deductible_ok"], r["cov_found"])
            add("coverage precision", r["cov_found"], r["cov_returned"])
        else:
            add("limit/deductible values", r["values_found"], r["values_total"])
        for key in ("endorsements", "exclusions"):
            if key in r:
                hit, total = r[key][:2]
                add(key, hit, total)
                if live:
                    add(f"{key} precision", hit, r[key][2])
                print(f", {key} {hit}/{total}", end="")
        print()
    print("\nTOTAL (" + ("live extractor" if live else "offline: label appears in text layer") + ")")
    for name, (hit, total) in totals.items():
        print(f"  {name}: {hit}/{total} = {hit / total:.0%}" if total else f"  {name}: n/a")


if __name__ == "__main__":
    main("--live" in sys.argv)
