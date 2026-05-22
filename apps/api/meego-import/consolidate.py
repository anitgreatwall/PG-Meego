"""Consolidate the per-page MCP raw responses into flat per-type record lists.

Reads `<raw-dir>/prp_<type>_pageN.json` files (formats: either
`[{"type":"text","text":"<inner JSON>"}]` from auto-saved tool-results, or the
inner JSON directly). Emits `<raw-dir>/consolidated/<type>.json` with a flat
list of records, each a {field_key: value} dict.

Usage:
    python consolidate.py [raw-dir]

Default raw-dir is `./meego-raw` (relative to CWD).
"""
import json
import sys
from pathlib import Path

RAW = Path(sys.argv[1] if len(sys.argv) > 1 else "meego-raw").resolve()
OUT = RAW / "consolidated"
OUT.mkdir(exist_ok=True)


def load_inner(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    parsed = json.loads(raw)
    if isinstance(parsed, list) and parsed and "text" in parsed[0]:
        return json.loads(parsed[0]["text"])
    return parsed


def flatten_record(moql_field_list: list) -> dict:
    """Convert a Meego moql_field_list[] into a flat {key: value} dict.

    For key_label_value we keep both key and label as suffixed entries.
    For user_value we keep the user dict but also pull out name_cn for quick access.
    """
    out = {}
    for f in moql_field_list:
        k = f["key"]
        vt = f.get("value_type") or ""
        val = f.get("value") or {}
        if vt == "string_value":
            out[k] = (val or {}).get("string_value")
        elif vt == "long_value":
            out[k] = (val or {}).get("long_value")
        elif vt == "double_value":
            out[k] = (val or {}).get("double_value")
        elif vt == "bool":
            out[k] = (val or {}).get("bool_value")
        elif vt == "key_label_value":
            kl = (val or {}).get("key_label_value") or {}
            out[k] = kl.get("label")
            out[k + "__key"] = kl.get("key")
        elif vt == "key_label_value_list":
            items = ((val or {}).get("key_label_value_list") or [])
            out[k] = [i.get("label") for i in items]
            out[k + "__keys"] = [i.get("key") for i in items]
        elif vt == "user_value":
            u = (val or {}).get("user_value") or {}
            out[k] = u
            out[k + "__name"] = u.get("name_cn") or u.get("name_en")
            out[k + "__email"] = u.get("email")
        elif vt == "user_value_list":
            users = ((val or {}).get("user_value_list") or [])
            out[k] = users
            out[k + "__names"] = [u.get("name_cn") or u.get("name_en") for u in users]
            out[k + "__emails"] = [u.get("email") for u in users]
        else:
            out[k] = val
    return out


def consolidate_type(type_slug: str, page_glob: str) -> int:
    pages = sorted(RAW.glob(page_glob))
    flat = []
    for p in pages:
        try:
            inner = load_inner(p)
        except Exception as e:
            print(f"  SKIP {p.name}: {e}")
            continue
        recs = (inner.get("data") or {}).get("1") or []
        for r in recs:
            flat.append(flatten_record(r.get("moql_field_list", [])))
    out_path = OUT / f"{type_slug}.json"
    out_path.write_text(json.dumps(flat, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{type_slug:18s} from {len(pages)} pages -> {len(flat):4d} records -> {out_path.name}")
    return len(flat)


totals = {
    "story": consolidate_type("story", "prp_story_page[1-3].json"),
    "sub_task": consolidate_type("sub_task", "prp_sub_task_page*.json"),
    "open_issue": consolidate_type("open_issue", "prp_open_issue_page*.json"),
    "sample_delivery": consolidate_type("sample_delivery", "prp_sample_delivery_page*.json"),
    "product_picture": consolidate_type("product_picture", "prp_product_picture_page*.json"),
    "project_cost": consolidate_type("project_cost", "prp_project_cost_page*.json"),
}
print()
print(f"TOTAL: {sum(totals.values())} records consolidated across {len(totals)} types")
for t, n in totals.items():
    print(f"  {t}: {n}")
