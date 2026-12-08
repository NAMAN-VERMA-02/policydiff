import re
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher

from .money import format_amounts, is_blank, parse_amounts

RED, GREEN, GREY = "red", "green", "grey"
_NOISE = {"coverage", "coverages", "cov", "limit", "the", "of", "and", "a"}
_DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%m-%d-%Y", "%m-%d-%y")
_SIMILAR = 0.8
# Different names for the same coverage; the first name is the one the others are read as.
# "bi" means bodily injury here: business income is always written out in full.
_SAME = [
    ("personal property", "contents", "business personal property", "bpp"),
    ("general liability", "gl", "cgl", "commercial general liability"),
    ("bodily injury", "bi"),
    ("property damage", "pd"),
    ("medical payments", "med pay", "medpay", "medical expense", "medical expenses", "med exp"),
    ("workers compensation", "workers comp", "wc", "workmens compensation"),
]
_CANONICAL = {name: group[0] for group in _SAME for name in group}


@dataclass
class Change:
    level: str
    title: str
    detail: str = ""


def normalize_name(name):
    text = re.sub(r"[^a-z0-9% ]", " ", (name or "").lower().replace("&", " and "))
    text = " ".join(w for w in text.split() if w not in _NOISE)
    return _CANONICAL.get(text, text)


def _plain(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def match_items(old, new, key=lambda x: x, threshold=_SIMILAR):
    """Pair items by normalized name, then pair near-identical leftovers as renamed.
    Returns (pairs, removed, added); each pair is (old_item, new_item, renamed)."""
    old_left, new_left, pairs = list(old), list(new), []
    for o in list(old_left):
        for n in new_left:
            if normalize_name(key(o)) == normalize_name(key(n)):
                pairs.append((o, n, _plain(key(o)) != _plain(key(n))))
                old_left.remove(o)
                new_left.remove(n)
                break
    scored = sorted(
        ((SequenceMatcher(None, normalize_name(key(o)), normalize_name(key(n))).ratio(), i, j)
         for i, o in enumerate(old_left) for j, n in enumerate(new_left)),
        reverse=True,
    )
    used_o, used_n = set(), set()
    for score, i, j in scored:
        if score >= threshold and i not in used_o and j not in used_n:
            pairs.append((old_left[i], new_left[j], True))
            used_o.add(i)
            used_n.add(j)
    removed = [o for i, o in enumerate(old_left) if i not in used_o]
    added = [n for j, n in enumerate(new_left) if j not in used_n]
    return pairs, removed, added


def compare_amount(old_text, new_text, higher_is_better):
    """Returns None if equal, else (RED|GREEN, 'was X, now Y')."""
    if is_blank(old_text) and is_blank(new_text):
        return None
    if " ".join(old_text.lower().split()) == " ".join(new_text.lower().split()):
        return None
    old, new = parse_amounts(old_text), parse_amounts(new_text)
    shown_old = format_amounts(old) if old else (old_text.strip() or "not shown")
    shown_new = format_amounts(new) if new else (new_text.strip() or "not shown")
    detail = f"was {shown_old}, now {shown_new}"
    if is_blank(old_text) or is_blank(new_text):
        went_up = is_blank(old_text)
        return (GREEN if went_up == higher_is_better else RED), detail
    if old == new and old:
        return None
    if not old or not new or len(old) != len(new) or any(o.percent != n.percent for o, n in zip(old, new)):
        return RED, detail + " (couldn't compare the numbers, please check)"
    ups = sum(n.value > o.value for o, n in zip(old, new))
    downs = sum(n.value < o.value for o, n in zip(old, new))
    if ups and downs:
        return RED, detail + " (some amounts went up, some down)"
    return (GREEN if (ups > 0) == higher_is_better else RED), detail


def parse_date(text):
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    return None


def _premium_detail(old, new, detail):
    o, n = parse_amounts(old), parse_amounts(new)
    if len(o) == 1 and len(n) == 1 and o[0].value and not o[0].percent and not n[0].percent:
        return f"{detail} ({(n[0].value - o[0].value) / o[0].value:+.1%})"
    return detail


def compare_policies(old, new):
    changes = []

    def add(level, title, detail=""):
        changes.append(Change(level, title, detail))

    for field, label in (("named_insured", "Named insured"), ("carrier", "Insurance company")):
        if normalize_name(old[field]) != normalize_name(new[field]) and (old[field] or new[field]):
            level = RED if normalize_name(old[field]) and normalize_name(new[field]) and \
                SequenceMatcher(None, normalize_name(old[field]), normalize_name(new[field])).ratio() < _SIMILAR else GREY
            add(level, f"{label} is different", f"was {old[field] or 'not shown'}, now {new[field] or 'not shown'}")
    if old["policy_number"].strip() != new["policy_number"].strip() and (old["policy_number"] or new["policy_number"]):
        add(GREY, "Policy number is different", f"was {old['policy_number'] or 'not shown'}, now {new['policy_number'] or 'not shown'}")

    old_end, new_start = parse_date(old["expiry_date"]), parse_date(new["effective_date"])
    if old_end and new_start and new_start > old_end:
        days = (new_start - old_end).days
        add(RED, "There is a gap between the two policies",
            f"The old policy ends {old['expiry_date']} but the new one starts {new['effective_date']} ({days} days uncovered)")

    result = compare_amount(old["premium"], new["premium"], higher_is_better=False)
    if result:
        level, detail = result
        add(level, "Premium is higher" if level == RED else "Premium is lower", _premium_detail(old["premium"], new["premium"], detail))

    for side, policy in (("old", old), ("new", new)):
        if not policy["coverages"]:
            add(RED, f"No coverages were found on the {side} policy", "Nothing can be compared until they are filled in")

    pairs, removed, added = match_items(old["coverages"], new["coverages"], key=lambda c: c["name"])
    unchanged = 0
    for o, n, renamed in pairs:
        before = len(changes)
        if renamed:
            add(GREY, "Matched as the same coverage", f"\"{o['name']}\" on the old policy, matched as \"{n['name']}\" on the new one")
        for key, label, higher_better in (("limit", "limit", True), ("deductible", "deductible", False)):
            result = compare_amount(o[key], n[key], higher_better)
            if result:
                level, detail = result
                direction = ("Lower" if level == RED else "Higher") if key == "limit" else ("Higher" if level == RED else "Lower")
                add(level, f"{direction} {label}: {n['name']}", detail)
        unchanged += len(changes) == before
    for c in removed:
        add(RED, f"Coverage dropped: {c['name']}", f"It was there before (limit {c['limit'] or 'not shown'}) and is not on the new policy")
    for c in added:
        add(GREEN, f"New coverage: {c['name']}", f"Limit {c['limit'] or 'not shown'}")

    for key, noun, lost, gained, reworded in (
        ("endorsements", "endorsement", RED, GREEN, GREY),
        ("exclusions", "exclusion", GREEN, RED, RED),
    ):
        pairs, removed, added = match_items(old[key], new[key])
        for o, n, renamed in pairs:
            if renamed:
                add(reworded, f"Wording changed on {'an' if noun[0] in 'aeiou' else 'a'} {noun}", f"\"{o}\" is now \"{n}\"" + (" (please check)" if reworded == RED else ""))
        for item in removed:
            add(lost, f"{noun.capitalize()} removed: {item}")
        for item in added:
            add(gained, f"New {noun}: {item}")

    order = {RED: 0, GREEN: 1, GREY: 2}
    changes.sort(key=lambda c: (order[c.level], c.title.startswith("Premium")))
    return {"changes": changes, "summary": summarize(changes), "unchanged_coverages": unchanged}


def _count(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def summarize(changes):
    red = [c for c in changes if c.level == RED]
    green = [c for c in changes if c.level == GREEN]
    grey = [c for c in changes if c.level == GREY]
    if red:
        first = f"{_count(len(red), 'change')} need{'s' if len(red) == 1 else ''} your attention."
        second = "Most important: " + red[0].title.lower() + (f" ({red[0].detail})." if red[0].detail else ".")
    else:
        first = "We found nothing to flag."
        second = "Nothing we could compare looks worse, but we only see what was read from the files."
    third = f"{_count(len(green), 'change')} in the client's favour, {_count(len(grey), 'small wording change')}."
    return [first, second, third]
