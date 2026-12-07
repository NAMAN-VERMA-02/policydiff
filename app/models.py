FIELDS = ["named_insured", "policy_number", "carrier", "effective_date", "expiry_date", "premium"]


def empty_policy():
    return {f: "" for f in FIELDS} | {"coverages": [], "endorsements": [], "exclusions": []}


def _text(value):
    return "" if value is None else str(value).strip()


def clean_policy(raw):
    """Force any dict (model output, form data, JSON file) into the one shape the app uses."""
    policy = empty_policy()
    for field in FIELDS:
        policy[field] = _text(raw.get(field))
    for cov in raw.get("coverages") or []:
        item = {k: _text(cov.get(k)) for k in ("name", "limit", "deductible")}
        if item["name"]:
            policy["coverages"].append(item)
    for key in ("endorsements", "exclusions"):
        policy[key] = [t for t in (_text(x) for x in raw.get(key) or []) if t]
    return policy


POLICY_SCHEMA = {
    "type": "object",
    "properties": {
        "named_insured": {"type": "string"},
        "policy_number": {"type": "string"},
        "carrier": {"type": "string"},
        "effective_date": {"type": "string", "description": "As printed, e.g. 01/15/2025"},
        "expiry_date": {"type": "string"},
        "premium": {"type": "string", "description": "Total policy premium as printed"},
        "coverages": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "limit": {"type": "string"},
                    "deductible": {"type": "string"},
                },
                "required": ["name", "limit", "deductible"],
            },
        },
        "endorsements": {"type": "array", "items": {"type": "string"}},
        "exclusions": {"type": "array", "items": {"type": "string"}},
    },
    "required": FIELDS + ["coverages", "endorsements", "exclusions"],
}
