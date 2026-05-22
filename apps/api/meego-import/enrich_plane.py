"""Enrich the migrated MeegoSync workspace with Module / Cycle / IssueRelation.

Run inside the api container:
    docker cp meego-raw/enrich_plane.py api:/tmp/
    docker cp -r meego-raw/parent_links api:/tmp/
    docker exec api sh -c 'python /code/manage.py shell < /tmp/enrich_plane.py'

Phases:
  1. Bake external_id (Meego work_item_id) onto every PRP* Issue by parsing the
     description for the "Meego work_item_id:" line.
  2. For PRPPL Issues: create Modules grouped by Customer, by Plant, and by
     SOP_Pangeo quarter. Assign each Issue to its respective modules.
     Also create Cycles by SOP_Pangeo quarter (with start/end dates) and
     assign each Issue.
  3. For each non-story type (Open Issue / Sample Delivery / Product Picture /
     Project Cost / sub_task): read the parent-link JSON map, find the child
     Issue + parent PRPPL Issue, create IssueRelation(relation_type="relates_to").
  4. Print summary.
"""
import json
import re
import uuid
from datetime import date
from pathlib import Path

from plane.db.models import (
    Cycle,
    CycleIssue,
    Issue,
    IssueRelation,
    Module,
    ModuleIssue,
    Project,
    User,
    Workspace,
)

CONSOLIDATED = Path("/tmp/consolidated")
PARENT_LINKS = Path("/tmp/parent_links")
WORKSPACE_SLUG = "meegosync"

# --- helpers ---------------------------------------------------------------

WID_RE = re.compile(r"Meego work_item_id:\s*</strong>\s*(\d+)")


def quarter(date_str: str) -> str | None:
    """YYYY-MM-DD → 'YYYY-Q{1..4}' (or None on bad input)."""
    if not date_str:
        return None
    try:
        y, m, _ = date_str[:10].split("-")
        return f"{y}-Q{(int(m) - 1) // 3 + 1}"
    except Exception:
        return None


def quarter_dates(q: str) -> tuple[date, date] | None:
    """ '2026-Q2' → (2026-04-01, 2026-06-30) """
    try:
        y, qn = q.split("-Q")
        y = int(y); qn = int(qn)
        starts = {1: (1, 1), 2: (4, 1), 3: (7, 1), 4: (10, 1)}
        ends = {1: (3, 31), 2: (6, 30), 3: (9, 30), 4: (12, 31)}
        sm, sd = starts[qn]
        em, ed = ends[qn]
        return date(y, sm, sd), date(y, em, ed)
    except Exception:
        return None


# --- setup -----------------------------------------------------------------

ws = Workspace.objects.get(slug=WORKSPACE_SLUG)
print(f"workspace: {ws.id} {ws.name}")

projects = {p.identifier: p for p in Project.objects.filter(workspace=ws, identifier__startswith="PRP", deleted_at__isnull=True)}
print(f"projects loaded: {list(projects.keys())}")

bot = User.objects.filter(email__startswith="meego-migration-bot@").first()
if not bot:
    raise SystemExit("migration bot user not found — run migrate_to_plane.py first")
print(f"bot: {bot.email}")


# --- Phase 1: bake external_id ---------------------------------------------

print("\n=== PHASE 1: bake external_id ===")
wid_to_issue: dict[int, Issue] = {}
for proj in projects.values():
    issues = Issue.objects.filter(project=proj, deleted_at__isnull=True).iterator()
    n_baked = 0
    n_unmatched = 0
    to_update = []
    for issue in issues:
        m = WID_RE.search(issue.description_html or "")
        if not m:
            n_unmatched += 1
            continue
        wid = int(m.group(1))
        issue.external_id = str(wid)
        issue.external_source = "meego_pangeo_prp"
        to_update.append(issue)
        wid_to_issue[wid] = issue
        n_baked += 1
    Issue.objects.bulk_update(to_update, ["external_id", "external_source"], batch_size=500)
    print(f"  {proj.identifier:6s}  baked={n_baked:4d}  unmatched={n_unmatched}")
print(f"total external_id baked: {len(wid_to_issue)}")


# --- Phase 2: PRPPL Modules + Cycles ---------------------------------------

print("\n=== PHASE 2: PRPPL Modules + Cycles ===")
prppl = projects["PRPPL"]

story = json.loads((CONSOLIDATED / "story.json").read_text(encoding="utf-8"))
print(f"story records: {len(story)}")

# Build the buckets
customers: dict[str, set[int]] = {}
plants: dict[str, set[int]] = {}
quarters: dict[str, set[int]] = {}
for rec in story:
    wid = rec.get("work_item_id")
    if not wid:
        continue
    cust = rec.get("field_2e5263")
    plant = rec.get("field_293bcf")
    sop = rec.get("field_6e83a6")
    q = quarter(sop)
    if cust:
        customers.setdefault(cust, set()).add(wid)
    if plant:
        plants.setdefault(plant, set()).add(wid)
    if q:
        quarters.setdefault(q, set()).add(wid)

print(f"  customers: {len(customers)}, plants: {len(plants)}, sop quarters: {len(quarters)}")


def create_module(project, name, sort_order, description=""):
    return Module.objects.create(
        workspace=ws, project=project,
        name=name, description=description, sort_order=sort_order,
        status="in-progress", created_by_id=bot.id,
    )


def assign_module(mod, wids):
    pairs = []
    for wid in wids:
        issue = wid_to_issue.get(wid)
        if not issue or issue.project_id != mod.project_id:
            continue
        pairs.append(ModuleIssue(
            workspace_id=ws.id, project_id=mod.project_id,
            module=mod, issue=issue, created_by_id=bot.id,
        ))
    ModuleIssue.objects.bulk_create(pairs, ignore_conflicts=True)
    return len(pairs)


# Customer modules
order = 1
attached_total = 0
for cust, wids in sorted(customers.items(), key=lambda x: -len(x[1])):
    m = create_module(prppl, f"Customer: {cust}", order, f"PRP customer programs for {cust}")
    n = assign_module(m, wids)
    attached_total += n
    order += 1
print(f"  Customer modules: {len(customers)} created, {attached_total} issue-attachments")

# Plant modules
order = 100
attached_total = 0
for plant, wids in sorted(plants.items(), key=lambda x: -len(x[1])):
    m = create_module(prppl, f"Plant: {plant}", order, f"PRP programs at plant {plant}")
    n = assign_module(m, wids)
    attached_total += n
    order += 1
print(f"  Plant modules:    {len(plants)} created, {attached_total} issue-attachments")

# SOP-Quarter modules
order = 200
attached_total = 0
for q, wids in sorted(quarters.items()):
    qd = quarter_dates(q)
    desc = f"PRP programs with SOP_Pangeo in {q}"
    m = Module.objects.create(
        workspace=ws, project=prppl,
        name=f"SOP_Pangeo: {q}", description=desc, sort_order=order,
        status="planned",
        start_date=qd[0] if qd else None,
        target_date=qd[1] if qd else None,
        created_by_id=bot.id,
    )
    n = assign_module(m, wids)
    attached_total += n
    order += 1
print(f"  SOP modules:      {len(quarters)} created, {attached_total} issue-attachments")

# Cycles by SOP quarter
order = 1
cycle_attached = 0
today = date.today()
for q, wids in sorted(quarters.items()):
    qd = quarter_dates(q)
    if not qd:
        continue
    start, end = qd
    c = Cycle(
        workspace=ws, project=prppl,
        name=f"SOP_Pangeo {q}",
        description=f"Programs scheduled to SOP_Pangeo during {q}.",
        start_date=start, end_date=end,
        owned_by_id=bot.id,
        sort_order=order, timezone="UTC",
        created_by_id=bot.id,
    )
    c.save(created_by_id=bot.id, disable_auto_set_user=True)
    pairs = []
    for wid in wids:
        issue = wid_to_issue.get(wid)
        if not issue or issue.project_id != prppl.id:
            continue
        pairs.append(CycleIssue(
            workspace_id=ws.id, project_id=prppl.id,
            cycle=c, issue=issue, created_by_id=bot.id,
        ))
    CycleIssue.objects.bulk_create(pairs, ignore_conflicts=True)
    cycle_attached += len(pairs)
    order += 1
print(f"  Cycles:           {len(quarters)} created, {cycle_attached} issue-attachments")


# --- Phase 3: IssueRelation child → parent (PRPPL) -------------------------

print("\n=== PHASE 3: IssueRelation child → PRPPL ===")
type_to_project = {
    "open_issue":     projects["PRPOI"],
    "sample_delivery":projects["PRPSD"],
    "product_picture":projects["PRPPP"],
    "project_cost":   projects["PRPPC"],
    "sub_task":       projects["PRPET"],
}

for slug, proj in type_to_project.items():
    path = PARENT_LINKS / f"{slug}.json"
    if not path.exists():
        print(f"  SKIP {slug}: no file {path}")
        continue
    links = json.loads(path.read_text(encoding="utf-8"))
    relations_to_create = []
    missing_child = missing_parent = 0
    same_issue_skip = 0
    for entry in links:
        child_wid = entry.get("child")
        parents = entry.get("parents") or []
        if not parents:
            continue
        child_issue = wid_to_issue.get(child_wid)
        if not child_issue:
            missing_child += 1
            continue
        for parent_wid in parents:
            parent_issue = wid_to_issue.get(parent_wid)
            if not parent_issue:
                missing_parent += 1
                continue
            if parent_issue.id == child_issue.id:
                same_issue_skip += 1
                continue
            relations_to_create.append(IssueRelation(
                workspace_id=ws.id,
                # IssueRelation.project: store the child's project (the side that initiated the link)
                project_id=child_issue.project_id,
                issue=child_issue,
                related_issue=parent_issue,
                relation_type="relates_to",
                created_by_id=bot.id,
            ))
    IssueRelation.objects.bulk_create(relations_to_create, ignore_conflicts=True)
    print(f"  {slug:18s} created={len(relations_to_create):4d}  missing_child={missing_child}  missing_parent={missing_parent}  self_skip={same_issue_skip}")


# --- Phase 4: summary ------------------------------------------------------

print("\n=== SUMMARY ===")
print(f"workspace: {ws.slug}")
print(f"projects: {len(projects)}")
print(f"issues with external_id: {Issue.objects.filter(workspace=ws, external_id__isnull=False).count()}")
print(f"modules (PRPPL):  {Module.objects.filter(project=prppl).count()}")
print(f"cycles (PRPPL):   {Cycle.objects.filter(project=prppl).count()}")
print(f"module-issue M2M: {ModuleIssue.objects.filter(workspace=ws).count()}")
print(f"cycle-issue M2M:  {CycleIssue.objects.filter(workspace=ws).count()}")
print(f"issue relations:  {IssueRelation.objects.filter(workspace=ws).count()}")
