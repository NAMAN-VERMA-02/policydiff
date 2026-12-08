"""Download the public specimen PDFs named in eval/labels/*.json into eval/specimens/."""
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).parent
(ROOT / "specimens").mkdir(exist_ok=True)
for label in sorted((ROOT / "labels").glob("*.json")):
    meta = json.loads(label.read_text(encoding="utf-8"))
    target = ROOT / "specimens" / meta["file"]
    if target.exists():
        continue
    try:
        reply = httpx.get(meta["source"], follow_redirects=True, timeout=60)
        reply.raise_for_status()
    except httpx.HTTPError as error:
        print("could not download", target.name, "-", error)
        continue
    target.write_bytes(reply.content)
    print("downloaded", target.name)
