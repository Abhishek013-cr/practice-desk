"""Firms (tenants), members, invitations, client workspaces and assignments."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..access import (
    MANAGER_ROLES,
    FirmContext,
    WorkspaceContext,
    accessible_workspaces,
    current_user,
    firm_context,
    manager_context,
    membership,
    workspace_context,
)
from ..db import get_db
from ..models import Document, Firm, FirmMember, Invitation, User, Workspace, WorkspaceAssignment
from ..security import new_invite_code, sha256_hex
from ..services import cache
from ..services.jobs import queue_stats

router = APIRouter(prefix="/api", tags=["firms"])


class FirmIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    solo: bool = False


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=2, max_length=200)


class InviteIn(BaseModel):
    email: EmailStr
    role: str = Field(pattern="^(admin|accountant|client)$")
    workspace_id: uuid.UUID | None = None


class AcceptIn(BaseModel):
    code: str = Field(min_length=6, max_length=100)


class AssignIn(BaseModel):
    user_id: uuid.UUID


class RoleIn(BaseModel):
    role: str = Field(pattern="^(admin|accountant|client)$")


def ws_out(db: Session, w: Workspace) -> dict:
    counts = dict(db.execute(select(Document.status, func.count()).where(Document.workspace_id == w.id).group_by(Document.status)).all())
    return {"id": str(w.id), "firm_id": str(w.firm_id), "name": w.name, "index_version": w.index_version, "document_counts": counts}


# ----------------------------------------------------------------------------- firms

@router.post("/firms", status_code=201)
def create_firm(body: FirmIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    firm = Firm(name=body.name.strip(), is_solo=body.solo, created_by=user.id)
    db.add(firm)
    db.flush()
    db.add(FirmMember(firm_id=firm.id, user_id=user.id, role="owner"))
    db.commit()
    return {"id": str(firm.id), "name": firm.name, "role": "owner", "is_solo": firm.is_solo}


@router.get("/firms/{firm_id}")
def get_firm(ctx: FirmContext = Depends(firm_context), db: Session = Depends(get_db)):
    return {"id": str(ctx.firm.id), "name": ctx.firm.name, "is_solo": ctx.firm.is_solo, "role": ctx.role,
            "workspaces": [ws_out(db, w) for w in accessible_workspaces(db, ctx.user, ctx.firm.id)]}


@router.get("/firms/{firm_id}/workspaces")
def list_workspaces(ctx: FirmContext = Depends(firm_context), db: Session = Depends(get_db)):
    return [ws_out(db, w) for w in accessible_workspaces(db, ctx.user, ctx.firm.id)]


@router.post("/firms/{firm_id}/workspaces", status_code=201)
def create_workspace(body: WorkspaceIn, ctx: FirmContext = Depends(manager_context), db: Session = Depends(get_db)):
    ws = Workspace(firm_id=ctx.firm.id, name=body.name.strip())
    db.add(ws)
    db.commit()
    return ws_out(db, ws)


@router.get("/firms/{firm_id}/members")
def list_members(ctx: FirmContext = Depends(manager_context), db: Session = Depends(get_db)):
    members = db.execute(select(FirmMember).where(FirmMember.firm_id == ctx.firm.id)).scalars().all()
    assignments = db.execute(
        select(WorkspaceAssignment.user_id, Workspace.id, Workspace.name).join(Workspace, Workspace.id == WorkspaceAssignment.workspace_id)
        .where(WorkspaceAssignment.firm_id == ctx.firm.id)
    ).all()
    by_user: dict = {}
    for uid, wid, wname in assignments:
        by_user.setdefault(uid, []).append({"id": str(wid), "name": wname})
    return [{"user_id": str(m.user_id), "email": m.user.email, "full_name": m.user.full_name, "role": m.role,
             "workspaces": "all" if m.role in MANAGER_ROLES else by_user.get(m.user_id, [])} for m in members]


@router.patch("/firms/{firm_id}/members/{user_id}")
def change_role(user_id: uuid.UUID, body: RoleIn, ctx: FirmContext = Depends(manager_context), db: Session = Depends(get_db)):
    m = membership(db, user_id, ctx.firm.id)
    if m is None:
        raise HTTPException(404, "Member not found")
    if m.role == "owner":
        raise HTTPException(400, "The owner's role cannot be changed")
    if body.role == "admin" and ctx.role != "owner":
        raise HTTPException(403, "Only the owner can grant admin")
    m.role = body.role
    db.commit()
    return {"ok": True}


@router.delete("/firms/{firm_id}/members/{user_id}")
def remove_member(user_id: uuid.UUID, ctx: FirmContext = Depends(manager_context), db: Session = Depends(get_db)):
    m = membership(db, user_id, ctx.firm.id)
    if m is None:
        raise HTTPException(404, "Member not found")
    if m.role == "owner":
        raise HTTPException(400, "The owner cannot be removed")
    db.execute(delete(WorkspaceAssignment).where(WorkspaceAssignment.firm_id == ctx.firm.id, WorkspaceAssignment.user_id == user_id))
    db.delete(m)
    db.commit()
    return {"ok": True}


# ----------------------------------------------------------------------------- invitations

@router.post("/firms/{firm_id}/invitations", status_code=201)
def invite(body: InviteIn, ctx: FirmContext = Depends(manager_context), db: Session = Depends(get_db)):
    if body.role == "admin" and ctx.role != "owner":
        raise HTTPException(403, "Only the owner can invite admins")
    if body.workspace_id:
        ws = db.get(Workspace, body.workspace_id)
        if ws is None or ws.firm_id != ctx.firm.id:
            raise HTTPException(404, "Workspace not found in this firm")
    if body.role == "client" and not body.workspace_id:
        raise HTTPException(400, "A client user must be invited to a specific client workspace")
    code = new_invite_code()
    inv = Invitation(firm_id=ctx.firm.id, email=body.email.lower(), role=body.role, workspace_id=body.workspace_id,
                     code_hash=sha256_hex(code), created_by=ctx.user.id, expires_at=datetime.now(timezone.utc) + timedelta(days=7))
    db.add(inv)
    db.commit()
    # the code is shown once to the inviter, who shares it out-of-band (no email service in the demo)
    return {"id": str(inv.id), "email": inv.email, "role": inv.role, "code": code, "expires_at": inv.expires_at.isoformat()}


@router.get("/firms/{firm_id}/invitations")
def list_invites(ctx: FirmContext = Depends(manager_context), db: Session = Depends(get_db)):
    rows = db.execute(select(Invitation).where(Invitation.firm_id == ctx.firm.id).order_by(Invitation.created_at.desc())).scalars().all()
    return [{"id": str(i.id), "email": i.email, "role": i.role, "workspace_id": str(i.workspace_id) if i.workspace_id else None,
             "accepted": i.accepted_at is not None, "expires_at": i.expires_at.isoformat()} for i in rows]


@router.post("/invitations/accept")
def accept_invite(body: AcceptIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inv = db.execute(select(Invitation).where(Invitation.code_hash == sha256_hex(body.code.strip()))).scalar_one_or_none()
    if inv is None or inv.accepted_at is not None or inv.expires_at < datetime.now(timezone.utc):
        raise HTTPException(404, "Invitation code is invalid, used or expired")
    if inv.email != user.email:
        # a code alone is not enough: it is bound to the invited email address
        raise HTTPException(403, "This invitation was issued to a different email address")
    if membership(db, user.id, inv.firm_id) is None:
        db.add(FirmMember(firm_id=inv.firm_id, user_id=user.id, role=inv.role))
    if inv.workspace_id and not db.execute(select(WorkspaceAssignment).where(
            WorkspaceAssignment.workspace_id == inv.workspace_id, WorkspaceAssignment.user_id == user.id)).first():
        db.add(WorkspaceAssignment(firm_id=inv.firm_id, workspace_id=inv.workspace_id, user_id=user.id))
    inv.accepted_at = datetime.now(timezone.utc)
    inv.accepted_by = user.id
    db.commit()
    firm = db.get(Firm, inv.firm_id)
    return {"firm": {"id": str(firm.id), "name": firm.name, "role": inv.role}}


# ----------------------------------------------------------------------------- workspaces

@router.get("/workspaces/{workspace_id}")
def get_workspace(ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    return {**ws_out(db, ctx.workspace), "firm_name": ctx.firm.name, "role": ctx.role}


def _manager_for_ws(ctx: WorkspaceContext):
    if ctx.role not in MANAGER_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the firm owner or an admin can manage assignments")


@router.get("/workspaces/{workspace_id}/assignments")
def list_assignments(ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    _manager_for_ws(ctx)
    rows = db.execute(select(WorkspaceAssignment, User).join(User, User.id == WorkspaceAssignment.user_id)
                      .where(WorkspaceAssignment.workspace_id == ctx.workspace.id)).all()
    return [{"user_id": str(u.id), "email": u.email, "full_name": u.full_name} for _, u in rows]


@router.post("/workspaces/{workspace_id}/assignments", status_code=201)
def assign(body: AssignIn, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    _manager_for_ws(ctx)
    m = membership(db, body.user_id, ctx.firm.id)
    if m is None:
        raise HTTPException(400, "User is not a member of this firm")
    exists = db.execute(select(WorkspaceAssignment).where(WorkspaceAssignment.workspace_id == ctx.workspace.id,
                                                          WorkspaceAssignment.user_id == body.user_id)).first()
    if not exists:
        db.add(WorkspaceAssignment(firm_id=ctx.firm.id, workspace_id=ctx.workspace.id, user_id=body.user_id))
        db.commit()
    return {"ok": True}


@router.delete("/workspaces/{workspace_id}/assignments/{user_id}")
def unassign(user_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    _manager_for_ws(ctx)
    db.execute(delete(WorkspaceAssignment).where(WorkspaceAssignment.workspace_id == ctx.workspace.id, WorkspaceAssignment.user_id == user_id))
    db.commit()
    return {"ok": True}


@router.get("/firms/{firm_id}/ops")
def ops(ctx: FirmContext = Depends(manager_context), db: Session = Depends(get_db)):
    """Operational signals for the firm's managers: this firm's backlog + process cache stats."""
    firm_counts = dict(db.execute(select(Document.status, func.count()).where(Document.firm_id == ctx.firm.id).group_by(Document.status)).all())
    return {"firm_documents": firm_counts, "queue": queue_stats(db, ctx.firm.id), "cache": cache.info()}
