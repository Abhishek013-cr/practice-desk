"""Authentication + authorisation dependencies. EVERY tenant endpoint goes through these.

Rules (LLD/03_access_control.md):
* A user sees a firm only through a firm_members row. Signing up creates no membership.
* owner / admin: every client workspace in their firm; can manage members and workspaces.
* accountant / client: only workspaces they are explicitly assigned to.
* A document / chunk / chat session is reachable only through its workspace, and the
  workspace check always runs first. Objects of other workspaces answer 404 (no existence leak).
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Document, Firm, FirmMember, User, Workspace, WorkspaceAssignment
from .security import user_for_token

MANAGER_ROLES = {"owner", "admin"}
ROLES = {"owner", "admin", "accountant", "client"}


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    return authorization.split(" ", 1)[1].strip()


def current_token(authorization: str | None = Header(default=None)) -> str:
    return _bearer(authorization)


def current_user(token: str = Depends(current_token), db: Session = Depends(get_db)) -> User:
    user = user_for_token(db, token)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired or invalid", headers={"WWW-Authenticate": "Bearer"})
    return user


def membership(db: Session, user_id: uuid.UUID, firm_id: uuid.UUID) -> FirmMember | None:
    return db.execute(
        select(FirmMember).where(FirmMember.firm_id == firm_id, FirmMember.user_id == user_id)
    ).scalar_one_or_none()


@dataclass
class FirmContext:
    user: User
    firm: Firm
    role: str

    @property
    def is_manager(self) -> bool:
        return self.role in MANAGER_ROLES


@dataclass
class WorkspaceContext:
    user: User
    firm: Firm
    role: str
    workspace: Workspace


def firm_context(firm_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> FirmContext:
    member = membership(db, user.id, firm_id)
    if member is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You are not a member of this firm")
    return FirmContext(user, db.get(Firm, firm_id), member.role)


def manager_context(ctx: FirmContext = Depends(firm_context)) -> FirmContext:
    if not ctx.is_manager:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the firm owner or an admin can do this")
    return ctx


def can_access_workspace(db: Session, user: User, workspace: Workspace) -> str | None:
    """Return the user's firm role if they may open this workspace, else None."""
    member = membership(db, user.id, workspace.firm_id)
    if member is None:
        return None
    if member.role in MANAGER_ROLES:
        return member.role
    assigned = db.execute(
        select(WorkspaceAssignment.id).where(
            WorkspaceAssignment.workspace_id == workspace.id, WorkspaceAssignment.user_id == user.id
        )
    ).first()
    return member.role if assigned else None


def workspace_context(workspace_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)) -> WorkspaceContext:
    ws = db.get(Workspace, workspace_id)
    role = can_access_workspace(db, user, ws) if ws else None
    if ws is None or role is None:
        # same answer for "does not exist" and "not yours": no cross-tenant existence oracle
        raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have access to this client workspace")
    return WorkspaceContext(user, db.get(Firm, ws.firm_id), role, ws)


def document_in_workspace(db: Session, ctx: WorkspaceContext, document_id: uuid.UUID) -> Document:
    doc = db.get(Document, document_id)
    if doc is None or doc.workspace_id != ctx.workspace.id or doc.firm_id != ctx.firm.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found in this workspace")
    return doc


def accessible_workspaces(db: Session, user: User, firm_id: uuid.UUID) -> list[Workspace]:
    member = membership(db, user.id, firm_id)
    if member is None:
        return []
    q = select(Workspace).where(Workspace.firm_id == firm_id).order_by(Workspace.name)
    if member.role not in MANAGER_ROLES:
        q = q.join(WorkspaceAssignment, WorkspaceAssignment.workspace_id == Workspace.id).where(WorkspaceAssignment.user_id == user.id)
    return list(db.execute(q).scalars())
