"""Seed demo firms, users, workspaces, assignments and fixture uploads.

    python -m scripts.seed_demo --fixtures ../fixtures/UBI_SDE_Dense_Demo_Fixtures [--samples ../samples]

Idempotent: existing users/firms/workspaces are reused and duplicate uploads are skipped by the
normal SHA-256 dedup. Documents are only *queued*; the worker processes them.

Password: taken from DEMO_PASSWORD, otherwise a random one is generated and printed once.
Share it privately (never commit it).
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.models import Firm, FirmMember, User, Workspace, WorkspaceAssignment  # noqa: E402
from app.security import hash_password  # noqa: E402
from app.services.documents import store_upload  # noqa: E402

FIRMS = {
    "Northwind Accounting LLP": {
        "solo": False,
        "workspaces": {
            "Juniper Transit": "01_Juniper_Transit",
            "Meridian Venue Works": "02_Meridian_Venue_Works",
            "Cedar Fulfilment": "03_Cedar_Fulfilment",
            "OCR & Recovery Lab": "04_OCR_And_Recovery",
        },
        "users": [
            ("owner@northwind.demo", "Nadia Owner", "owner", []),
            ("admin@northwind.demo", "Omar Admin", "admin", []),
            ("priya@northwind.demo", "Priya Accountant", "accountant", ["Juniper Transit", "Cedar Fulfilment", "OCR & Recovery Lab"]),
            ("arjun@northwind.demo", "Arjun Accountant", "accountant", ["Meridian Venue Works"]),
            ("unassigned@northwind.demo", "Uma Unassigned", "accountant", []),
            ("client@juniper.demo", "Jules (Juniper client user)", "client", ["Juniper Transit"]),
        ],
    },
    "Harbor Ledger Partners": {
        "solo": False,
        "workspaces": {"Harbor Retail Co": "samples", "Meridian Venue Works (Harbor copy)": None},
        "users": [
            ("owner@harbor.demo", "Hana Harbor Owner", "owner", []),
            ("ben@harbor.demo", "Ben Accountant", "accountant", ["Harbor Retail Co"]),
        ],
    },
    "Mehta Solo Practice": {
        "solo": True,
        "workspaces": {"Lotus Cafe": None},
        "users": [("solo@mehta.demo", "Rohan Mehta", "owner", [])],
    },
}

SKIP = {"corrupted_invoice_expected_failure.pdf"}  # uploaded separately in the recovery demo


def get_or_create_user(db, email, name, password):
    u = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if u is None:
        u = User(email=email, full_name=name, password_hash=hash_password(password))
        db.add(u)
        db.flush()
    return u


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixtures", default=str(Path(__file__).resolve().parents[2] / "fixtures" / "UBI_SDE_Dense_Demo_Fixtures"))
    ap.add_argument("--samples", default=str(Path(__file__).resolve().parents[2] / "samples"))
    ap.add_argument("--no-uploads", action="store_true")
    ap.add_argument("--include-bad-file", action="store_true", help="also upload the damaged PDF (shows a Failed job)")
    args = ap.parse_args()
    password = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(9)

    db = SessionLocal()
    created = []
    try:
        for firm_name, spec in FIRMS.items():
            users = {}
            for email, name, role, _ in spec["users"]:
                users[email] = get_or_create_user(db, email, name, password)
            owner = next(users[e] for e, _, r, _ in spec["users"] if r == "owner")
            firm = db.execute(select(Firm).where(Firm.name == firm_name)).scalar_one_or_none()
            if firm is None:
                firm = Firm(name=firm_name, is_solo=spec["solo"], created_by=owner.id)
                db.add(firm)
                db.flush()
            workspaces = {}
            for ws_name in spec["workspaces"]:
                ws = db.execute(select(Workspace).where(Workspace.firm_id == firm.id, Workspace.name == ws_name)).scalar_one_or_none()
                if ws is None:
                    ws = Workspace(firm_id=firm.id, name=ws_name)
                    db.add(ws)
                    db.flush()
                workspaces[ws_name] = ws
            for email, _, role, assigned in spec["users"]:
                u = users[email]
                if not db.execute(select(FirmMember).where(FirmMember.firm_id == firm.id, FirmMember.user_id == u.id)).first():
                    db.add(FirmMember(firm_id=firm.id, user_id=u.id, role=role))
                for ws_name in assigned:
                    ws = workspaces[ws_name]
                    if not db.execute(select(WorkspaceAssignment).where(WorkspaceAssignment.workspace_id == ws.id, WorkspaceAssignment.user_id == u.id)).first():
                        db.add(WorkspaceAssignment(firm_id=firm.id, workspace_id=ws.id, user_id=u.id))
                created.append((firm_name, email, role, ", ".join(assigned) or ("all workspaces" if role in ("owner", "admin") else "none")))
            db.commit()

            if args.no_uploads:
                continue
            for ws_name, folder in spec["workspaces"].items():
                if folder is None:
                    continue
                src = Path(args.samples) if folder == "samples" else Path(args.fixtures) / folder
                if not src.is_dir():
                    print(f"  ! skipping {ws_name}: {src} not found")
                    continue
                uploader = owner
                for f in sorted(src.iterdir()):
                    if f.suffix.lower() not in (".pdf", ".png", ".jpg", ".jpeg"):
                        continue
                    if f.name in SKIP and not args.include_bad_file:
                        continue
                    r = store_upload(db, firm_id=firm.id, workspace_id=workspaces[ws_name].id, user_id=uploader.id,
                                     filename=f.name, data=f.read_bytes())
                    print(f"  {firm_name} / {ws_name}: {f.name} -> {r.status}")
    finally:
        db.close()

    print("\nDemo accounts (all share one password):")
    for firm_name, email, role, ws in created:
        print(f"  {email:30s} {role:10s} {firm_name:28s} workspaces: {ws}")
    if not os.environ.get("DEMO_PASSWORD"):
        print(f"\nGenerated password (shown once, share privately): {password}")


if __name__ == "__main__":
    main()
