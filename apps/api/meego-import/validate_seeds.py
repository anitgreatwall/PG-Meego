"""Structural validator for the Plane workspace_seed JSON files.

Usage:
    python validate_seeds.py [seed-dir]

Default seed-dir is `apps/api/plane/seeds/data` (relative to CWD, matching the
Plane repo layout). Validates:

- No duplicate `id` within each file
- Every `project_id` reference exists in projects.json
- Every `state_id` / `cycle_id` / `module_ids[]` / `labels[]` reference resolves
- States, labels, cycles, modules belong to the same project_id as the issue
- Each project has exactly one default=true state
- Each issue's priority is one of urgent/high/medium/low/none

Exits non-zero on any failure.
"""
import json
import sys
from pathlib import Path

SEED_DIR = Path(sys.argv[1] if len(sys.argv) > 1 else "apps/api/plane/seeds/data").resolve()
VALID_PRIORITY = {"urgent", "high", "medium", "low", "none"}
VALID_STATE_GROUPS = {"backlog", "unstarted", "started", "completed", "cancelled"}


def load(name):
    return json.loads((SEED_DIR / name).read_text(encoding="utf-8"))


def main() -> int:
    errors: list[str] = []
    projects = load("projects.json")
    states = load("states.json")
    labels = load("labels.json")
    cycles = load("cycles.json")
    modules = load("modules.json")
    issues = load("issues.json")

    def check_unique_ids(records, label):
        ids = [r["id"] for r in records]
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            errors.append(f"{label}: duplicate ids: {dup}")

    for recs, label in [
        (projects, "projects"),
        (states, "states"),
        (labels, "labels"),
        (cycles, "cycles"),
        (modules, "modules"),
        (issues, "issues"),
    ]:
        check_unique_ids(recs, label)

    project_ids = {p["id"] for p in projects}
    state_ids = {s["id"] for s in states}
    label_ids = {l["id"] for l in labels}
    cycle_ids = {c["id"] for c in cycles}
    module_ids = {m["id"] for m in modules}

    state_to_project = {s["id"]: s["project_id"] for s in states}
    label_to_project = {l["id"]: l["project_id"] for l in labels}
    cycle_to_project = {c["id"]: c["project_id"] for c in cycles}
    module_to_project = {m["id"]: m["project_id"] for m in modules}

    # FK existence
    for s in states:
        if s["project_id"] not in project_ids:
            errors.append(f"state id={s['id']}: unknown project_id {s['project_id']}")
        if s.get("group") not in VALID_STATE_GROUPS:
            errors.append(f"state id={s['id']}: invalid group {s.get('group')!r}")
    for l in labels:
        if l["project_id"] not in project_ids:
            errors.append(f"label id={l['id']}: unknown project_id {l['project_id']}")
    for c in cycles:
        if c["project_id"] not in project_ids:
            errors.append(f"cycle id={c['id']}: unknown project_id {c['project_id']}")
    for m in modules:
        if m["project_id"] not in project_ids:
            errors.append(f"module id={m['id']}: unknown project_id {m['project_id']}")

    # Default state per project
    for p in projects:
        defaults = [s for s in states if s["project_id"] == p["id"] and s.get("default") is True]
        if len(defaults) == 0:
            errors.append(f"project id={p['id']}: no default=true state")
        elif len(defaults) > 1:
            errors.append(f"project id={p['id']}: {len(defaults)} default=true states; expected 1")

    # Issue checks
    for i in issues:
        pid = i["project_id"]
        if pid not in project_ids:
            errors.append(f"issue id={i['id']}: unknown project_id {pid}")
            continue

        sid = i["state_id"]
        if sid not in state_ids:
            errors.append(f"issue id={i['id']}: unknown state_id {sid}")
        elif state_to_project[sid] != pid:
            errors.append(f"issue id={i['id']}: state {sid} belongs to project {state_to_project[sid]}, not {pid}")

        for lid in i.get("labels", []):
            if lid not in label_ids:
                errors.append(f"issue id={i['id']}: unknown label {lid}")
            elif label_to_project[lid] != pid:
                errors.append(f"issue id={i['id']}: label {lid} belongs to project {label_to_project[lid]}, not {pid}")

        cid = i.get("cycle_id")
        if cid is not None:
            if cid not in cycle_ids:
                errors.append(f"issue id={i['id']}: unknown cycle_id {cid}")
            elif cycle_to_project[cid] != pid:
                errors.append(f"issue id={i['id']}: cycle {cid} belongs to project {cycle_to_project[cid]}, not {pid}")

        for mid in i.get("module_ids", []) or []:
            if mid not in module_ids:
                errors.append(f"issue id={i['id']}: unknown module {mid}")
            elif module_to_project[mid] != pid:
                errors.append(f"issue id={i['id']}: module {mid} belongs to project {module_to_project[mid]}, not {pid}")

        prio = i.get("priority")
        if prio not in VALID_PRIORITY:
            errors.append(f"issue id={i['id']}: invalid priority {prio!r}")

    # Summary
    if errors:
        print("FAILED — {} structural issue(s):".format(len(errors)))
        for e in errors:
            print("  - " + e)
        return 1

    print("OK — structural validation passed.")
    print(f"  projects: {len(projects)}")
    print(f"  states:   {len(states)}")
    print(f"  labels:   {len(labels)}")
    print(f"  cycles:   {len(cycles)}")
    print(f"  modules:  {len(modules)}")
    print(f"  issues:   {len(issues)}")
    print("  issues per project:")
    for p in projects:
        c = sum(1 for i in issues if i["project_id"] == p["id"])
        print(f"    {p['identifier']:6s} (id={p['id']}): {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
