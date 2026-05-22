"""Migrate consolidated Meego data into the Plane MeegoSync workspace.

Run inside the api container:
    docker cp meego-raw/migrate_to_plane.py api:/tmp/
    docker cp -r meego-raw/consolidated api:/tmp/
    docker exec api sh -c 'python /code/manage.py shell < /tmp/migrate_to_plane.py'

Creates 6 Plane projects (one per Meego work-item type), each with 5 states,
relevant labels (Plant / Customer / Class / Classification for story; Status for
others), and one Plane Issue per Meego record. Each Issue's description_html
contains a rich field summary of the source Meego record.

Idempotent: deletes prior "PangeoPRP-*" projects in the workspace before
re-importing.
"""
import json
import re
import uuid
from datetime import datetime
from pathlib import Path

from django.contrib.auth.hashers import make_password
from plane.db.models import (
    Issue,
    IssueLabel,
    Label,
    Project,
    ProjectMember,
    ProjectUserProperty,
    State,
    User,
    Workspace,
    WorkspaceMember,
)

CONSOLIDATED = Path("/tmp/consolidated")
WORKSPACE_SLUG = "meegosync"

# Plane projects to create — keyed by source Meego type slug
PROJECTS = [
    {
        "type": "story",
        "name": "Pangeo PRP — Project List",
        "identifier": "PRPPL",
        "description": "Customer product line projects (Project List) imported from Lark Meego space Pangeo_PRP.",
        "emoji": "1f697",
    },
    {
        "type": "sub_task",
        "name": "Pangeo PRP — Engineering Tasks",
        "identifier": "PRPET",
        "description": "Engineering improvement sub-tasks under the Pangeo_PRP space.",
        "emoji": "1f527",
    },
    {
        "type": "open_issue",
        "name": "Pangeo PRP — Open Issues",
        "identifier": "PRPOI",
        "description": "Open issue tracker entries from the Pangeo_PRP space.",
        "emoji": "26a0-fe0f",
    },
    {
        "type": "sample_delivery",
        "name": "Pangeo PRP — Sample Delivery",
        "identifier": "PRPSD",
        "description": "Sample delivery records from the Pangeo_PRP space. (Partial: 50 of 368 records.)",
        "emoji": "1f4e6",
    },
    {
        "type": "product_picture",
        "name": "Pangeo PRP — Product Pictures",
        "identifier": "PRPPP",
        "description": "Product picture references from the Pangeo_PRP space.",
        "emoji": "1f5bc-fe0f",
    },
    {
        "type": "project_cost",
        "name": "Pangeo PRP — Project Cost",
        "identifier": "PRPPC",
        "description": "Project cost records from the Pangeo_PRP space.",
        "emoji": "1f4b0",
    },
]

# Map Meego status keys → Plane StateGroup (any unrecognised falls back to 'unstarted')
STATUS_GROUP = {
    # story workflow
    "to_be_started": "unstarted",
    "started": "started",
    "doing": "started",
    "end": "completed",
    "closed": "cancelled",
    "s2z55qh2j": "started",  # 已延期
    # sub_task
    "unfinished": "started",
    "done": "completed",
    # open_issue stateflow (variable in custom types; default)
    "OPEN": "unstarted",
    "Open": "unstarted",
    "IN PROGRESS": "started",
    "RESOLVED": "completed",
    "REOPENED": "started",
    "CLOSED": "cancelled",
    "systemEnded": "cancelled",
}

PLANE_STATES = [
    ("Backlog", "#A3A3A3", "backlog", True),
    ("Todo", "#3A3A3A", "unstarted", False),
    ("In Progress", "#F59E0B", "started", False),
    ("Completed", "#16A34A", "completed", False),
    ("Cancelled", "#EF4444", "cancelled", False),
]


def html_escape(s):
    if s is None:
        return ""
    return (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def fmt_num(n):
    if n is None:
        return ""
    if isinstance(n, float) and n.is_integer():
        return f"{int(n):,}"
    if isinstance(n, (int, float)):
        return f"{n:,}"
    return str(n)


def color_for(name: str) -> str:
    """Deterministic color from a string label."""
    palette = [
        "#0693e3", "#8ED1FC", "#9900ef", "#F78DA7", "#FCB900",
        "#7BDCB5", "#00D084", "#EB144C", "#F97316", "#A855F7",
        "#0EA5E9", "#8B5CF6", "#10B981", "#EF4444", "#6366F1",
        "#06B6D4", "#F59E0B", "#DC2626",
    ]
    if not name:
        return palette[0]
    return palette[abs(hash(name)) % len(palette)]


def get_or_create_label(workspace, project, name, sort_order, bot_user):
    if not name:
        return None
    label, created = Label.objects.get_or_create(
        workspace=workspace,
        project=project,
        name=name,
        deleted_at=None,
        defaults={
            "color": color_for(name),
            "sort_order": sort_order,
            "created_by_id": bot_user.id,
        },
    )
    return label


def build_story_description(rec):
    fields = [
        ("Project Name", rec.get("field_c075ee")),
        ("Plant", rec.get("field_293bcf")),
        ("Customer", rec.get("field_2e5263")),
        ("Part No.", rec.get("field_67013e")),
        ("Lifetime (years)", fmt_num(rec.get("field_e1ebc4"))),
        ("Annual Vol.", fmt_num(rec.get("field_62da99"))),
        ("Annual Sales", fmt_num(rec.get("field_b1a63a"))),
        ("Class.", rec.get("field_efc0e8")),
        ("Classification", rec.get("field_132f4c")),
        ("PM", f"{rec.get('field_16e197__name') or ''} <{rec.get('field_16e197__email') or ''}>".strip(" <>")),
        ("Manager", f"{rec.get('field_afae3a__name') or ''} <{rec.get('field_afae3a__email') or ''}>".strip(" <>")),
        ("Kick-Off", rec.get("field_f422e9")),
        ("DV", rec.get("field_38ae29")),
        ("PV", rec.get("field_3bc584")),
        ("PPAP", rec.get("field_7bb518")),
        ("SOP_Pangeo", rec.get("field_6e83a6")),
        ("SOP_Cust.", rec.get("field_621b35")),
        ("EOP", rec.get("field_b5eda2")),
        ("P1-Act", rec.get("field_a99117")),
        ("P2-Act", rec.get("field_fd0b7e")),
        ("P3-Act", rec.get("field_cd6eac")),
        ("P4-Act", rec.get("field_43f543")),
        ("P5-Act", rec.get("field_50dfa9")),
        ("Comm.", rec.get("field_bd5b5e")),
        ("Special Considerations", rec.get("field_f0c3d5")),
        ("Status", (rec.get("work_item_status") or [None])[0] if isinstance(rec.get("work_item_status"), list) else rec.get("work_item_status")),
        ("Meego work_item_id", rec.get("work_item_id")),
        ("Meego Updated", rec.get("updated_at")),
    ]
    rows = []
    for label, val in fields:
        if val in (None, "", []):
            continue
        rows.append(f'<p class="editor-paragraph-block"><strong>{html_escape(label)}:</strong> {html_escape(val)}</p>')
    return "\n".join(rows)


def build_simple_description(rec, extra_label_map=None):
    """Description for sub_task / open_issue / sample_delivery / product_picture / project_cost."""
    extra_label_map = extra_label_map or {}
    fields = []
    fields.append(("Status", (rec.get("work_item_status") or [None])[0] if isinstance(rec.get("work_item_status"), list) else rec.get("work_item_status")))
    fields.append(("Owner / Reporter", f"{rec.get('owner__name') or ''} <{rec.get('owner__email') or ''}>".strip(" <>")))
    fields.append(("Current Operator", ", ".join((rec.get("current_status_operator__names") or [])) or None))
    fields.append(("Reported", rec.get("start_time")))
    if rec.get("finish_time"):
        fields.append(("Finished", rec.get("finish_time")))
    if rec.get("points") is not None:
        fields.append(("Estimate (points)", fmt_num(rec.get("points"))))
    if rec.get("actual_work_time") is not None:
        fields.append(("Actual Work Time (h)", fmt_num(rec.get("actual_work_time"))))
    if rec.get("note"):
        fields.append(("Note", rec.get("note")))
    for label, val in extra_label_map.items():
        if val not in (None, "", []):
            fields.append((label, val))
    fields.append(("Meego work_item_id", rec.get("work_item_id")))
    if rec.get("updated_at"):
        fields.append(("Meego Updated", rec.get("updated_at")))
    rows = []
    for label, val in fields:
        if val in (None, "", []):
            continue
        rows.append(f'<p class="editor-paragraph-block"><strong>{html_escape(label)}:</strong> {html_escape(val)}</p>')
    return "\n".join(rows)


def status_to_state_id(rec, state_by_group):
    status_keys = rec.get("work_item_status__keys") or []
    key = status_keys[0] if status_keys else None
    group = STATUS_GROUP.get(key, "backlog" if not key else "started")
    return state_by_group[group]


# ----- main -----
ws = Workspace.objects.filter(slug=WORKSPACE_SLUG).first()
if not ws:
    raise SystemExit(f"workspace slug={WORKSPACE_SLUG} not found")
print(f"workspace: {ws.id} {ws.name} slug={ws.slug}")

# Get/create migration bot
bot_email = f"meego-migration-bot@{ws.slug}.local.test"
bot = User.objects.filter(email=bot_email).first()
if not bot:
    bot = User.objects.create(
        username=f"meego-bot-{uuid.uuid4().hex[:8]}",
        email=bot_email,
        first_name="Meego",
        last_name="Migration",
        password=make_password("not-used"),
        is_bot=True,
    )
    print(f"created bot {bot.id}")
WorkspaceMember.objects.get_or_create(
    workspace=ws, member=bot,
    defaults={"role": 20, "company_role": "Migration bot"},
)

# Clean prior runs — delete projects whose identifier starts with PRP
prior = Project.objects.filter(workspace=ws, identifier__startswith="PRP", deleted_at__isnull=True)
for p in prior:
    print(f"deleting prior project {p.identifier} {p.name}")
    p.delete()

# Workspace owner — they'll be added as project member
owner = ws.owner

# Iterate types
for spec in PROJECTS:
    path = CONSOLIDATED / f"{spec['type']}.json"
    if not path.exists():
        print(f"SKIP {spec['type']} — no data at {path}")
        continue
    records = json.loads(path.read_text(encoding="utf-8"))
    print(f"\n=== {spec['identifier']} {spec['name']} — {len(records)} records ===")

    # 1) Create project
    project = Project(
        workspace=ws,
        name=spec["name"],
        identifier=spec["identifier"],
        description=spec["description"],
        network=2,
        cover_image="https://images.unsplash.com/photo-1581091226825-a6a2a5aee158?auto=format&fit=crop&q=80&w=1200",
        logo_props={"emoji": {"value": spec["emoji"], "url": f"https://cdn.jsdelivr.net/npm/emoji-datasource-apple/img/apple/64/{spec['emoji']}.png"}, "in_use": "emoji"},
        cycle_view=True,
        module_view=True,
        issue_views_view=True,
        created_by_id=bot.id,
    )
    project.save(created_by_id=bot.id, disable_auto_set_user=True)

    # 2) Memberships (owner + bot)
    for m, role in [(owner, 20), (bot, 20)]:
        ProjectMember.objects.get_or_create(
            project=project, member=m,
            defaults={"role": role, "workspace_id": ws.id, "created_by_id": bot.id},
        )
        ProjectUserProperty.objects.get_or_create(
            project=project, user=m,
            defaults={
                "workspace_id": ws.id,
                "created_by_id": bot.id,
                "display_filters": {"layout": "list", "group_by": "state", "order_by": "sort_order"},
                "display_properties": {"key": True, "state": True, "assignee": True, "priority": True, "labels": True},
            },
        )

    # 3) States
    state_by_group = {}
    for i, (name, color, group, is_default) in enumerate(PLANE_STATES, start=1):
        s = State(
            workspace=ws, project=project,
            name=name, color=color, sequence=15000 * i,
            group=group, default=is_default,
            created_by_id=bot.id,
        )
        s.save(created_by_id=bot.id, disable_auto_set_user=True)
        state_by_group[group] = s.id

    # 4) Labels (per-type strategy)
    label_cache: dict[str, Label] = {}
    def L(name):
        if not name:
            return None
        if name not in label_cache:
            lbl = Label(
                workspace=ws, project=project,
                name=name, color=color_for(name),
                sort_order=(len(label_cache) + 1) * 10000,
                created_by_id=bot.id,
            )
            lbl.save(created_by_id=bot.id, disable_auto_set_user=True)
            label_cache[name] = lbl
        return label_cache[name]

    # 5) Issues
    created = 0
    for rec in records:
        # Name
        if spec["type"] == "story":
            proj_no = rec.get("name") or ""
            proj_name = rec.get("field_c075ee") or ""
            issue_name = f"{proj_no} — {proj_name}" if proj_no and proj_name else (proj_no or proj_name or "(untitled)")
        else:
            issue_name = rec.get("name") or "(untitled)"
        issue_name = issue_name[:255]

        # Description
        if spec["type"] == "story":
            html = build_story_description(rec)
        else:
            html = build_simple_description(rec)

        # State
        state_id = status_to_state_id(rec, state_by_group)

        # Start date (Kick-Off for story, start_time for others)
        start_date = None
        date_src = rec.get("field_f422e9") if spec["type"] == "story" else rec.get("start_time")
        if date_src:
            try:
                start_date = datetime.fromisoformat(date_src[:10]).date()
            except Exception:
                pass

        issue = Issue(
            workspace=ws, project=project,
            name=issue_name,
            description_html=html,
            description_stripped=re.sub(r"<[^>]+>", "", html)[:5000],
            state_id=state_id,
            priority="medium",
            start_date=start_date,
            created_by_id=bot.id,
        )
        issue.save(created_by_id=bot.id, disable_auto_set_user=True)

        # Labels for story
        labels_to_attach = []
        if spec["type"] == "story":
            for lname in [
                rec.get("field_293bcf"),    # Plant
                rec.get("field_2e5263"),    # Customer
                rec.get("field_efc0e8"),    # Class.
                rec.get("field_132f4c"),    # Classification
            ]:
                lbl = L(lname)
                if lbl:
                    labels_to_attach.append(lbl)
        else:
            status_label = (rec.get("work_item_status") or [None])[0] if isinstance(rec.get("work_item_status"), list) else rec.get("work_item_status")
            lbl = L(status_label)
            if lbl:
                labels_to_attach.append(lbl)
        for lbl in labels_to_attach:
            IssueLabel.objects.create(
                workspace=ws, project=project,
                issue=issue, label=lbl,
                created_by_id=bot.id,
            )

        created += 1

    print(f"  -> {created} issues, {len(label_cache)} labels")

# Final tally
total_projects = Project.objects.filter(workspace=ws, identifier__startswith="PRP", deleted_at__isnull=True).count()
total_issues = Issue.objects.filter(workspace=ws, project__identifier__startswith="PRP").count()
print(f"\nFINAL: {total_projects} Pangeo PRP projects, {total_issues} issues in workspace {ws.slug}")
