"""Search and evidence-backed chat, scoped to one authorised client workspace.

Order of operations for every question (LLD/10_sequences.md):
  1. authorise firm + workspace (dependency), validate the optional document filter;
  2. read the workspace's current index_version;
  3. build the cache key (firm, workspace, normalised query, filter, index_version, config);
  4. HIT -> reuse; MISS -> retrieve + compose + store;
  5. persist the Q/A in the caller's own chat session; return answer + citations + meta.
"""
from __future__ import annotations

import logging
import time
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..access import WorkspaceContext, document_in_workspace, workspace_context
from ..db import get_db
from ..models import ChatMessage, ChatSession, Workspace
from ..services import cache, embeddings
from ..services.answer import answer_question
from ..services.search import retrieve

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["chat"])
log = logging.getLogger("chat")


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    document_id: uuid.UUID | None = None


class SessionIn(BaseModel):
    title: str | None = Field(default=None, max_length=200)


def _session(db: Session, ctx: WorkspaceContext, session_id: uuid.UUID) -> ChatSession:
    s = db.get(ChatSession, session_id)
    # chat history is private to its user AND bound to this workspace: never reused elsewhere
    if s is None or s.workspace_id != ctx.workspace.id or s.user_id != ctx.user.id:
        raise HTTPException(404, "Chat session not found in this workspace")
    return s


def run_query(db: Session, ctx: WorkspaceContext, question: str, document_id: uuid.UUID | None) -> dict:
    if document_id:
        document_in_workspace(db, ctx, document_id)  # authorisation of the filter before any cache use
    started = time.perf_counter()
    version = db.execute(select(Workspace.index_version).where(Workspace.id == ctx.workspace.id)).scalar_one()
    config = embeddings.retrieval_config()
    key = cache.make_key(ctx.firm.id, ctx.workspace.id, question, document_id, version, config)
    hit = cache.get(key)
    if hit is not None:
        result = {k: v for k, v in hit.items() if not k.startswith("_")}
        status = "HIT"
    else:
        result = answer_question(db, ctx.firm.id, ctx.workspace.id, question, document_id)
        cache.put(key, ctx.workspace.id, version, result)
        status = "MISS"
    meta = {"cache": status, "cache_key": key[:16], "index_version": version, "retrieval_config": config,
            "document_filter": str(document_id) if document_id else None, "latency_ms": round((time.perf_counter() - started) * 1000, 1)}
    log.info("query workspace=%s cache=%s version=%s latency_ms=%s", ctx.workspace.id, status, version, meta["latency_ms"])
    return {**result, "meta": meta}


@router.post("/search")
def search(body: AskIn, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    """Raw ranked evidence (useful to inspect retrieval)."""
    if body.document_id:
        document_in_workspace(db, ctx, body.document_id)
    ev = retrieve(db, ctx.firm.id, ctx.workspace.id, body.question, body.document_id, k=10)
    return {"results": [e.to_dict() for e in ev]}


@router.get("/chats")
def list_sessions(ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    rows = db.execute(select(ChatSession).where(ChatSession.workspace_id == ctx.workspace.id, ChatSession.user_id == ctx.user.id)
                      .order_by(ChatSession.created_at.desc())).scalars().all()
    return [{"id": str(s.id), "title": s.title, "created_at": s.created_at.isoformat()} for s in rows]


@router.post("/chats", status_code=201)
def create_session(body: SessionIn, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    s = ChatSession(firm_id=ctx.firm.id, workspace_id=ctx.workspace.id, user_id=ctx.user.id, title=(body.title or "New chat")[:200])
    db.add(s)
    db.commit()
    return {"id": str(s.id), "title": s.title, "created_at": s.created_at.isoformat()}


@router.delete("/chats/{session_id}")
def delete_session(session_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    db.delete(_session(db, ctx, session_id))
    db.commit()
    return {"ok": True}


@router.get("/chats/{session_id}/messages")
def list_messages(session_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    s = _session(db, ctx, session_id)
    msgs = db.execute(select(ChatMessage).where(ChatMessage.session_id == s.id).order_by(ChatMessage.created_at)).scalars().all()
    return [{"id": str(m.id), "role": m.role, "content": m.content, "payload": m.payload, "created_at": m.created_at.isoformat()} for m in msgs]


@router.post("/chats/{session_id}/messages")
def ask(session_id: uuid.UUID, body: AskIn, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    s = _session(db, ctx, session_id)
    result = run_query(db, ctx, body.question, body.document_id)
    if s.title == "New chat":
        s.title = body.question[:80]
    db.add(ChatMessage(session_id=s.id, role="user", content=body.question,
                       payload={"document_id": str(body.document_id) if body.document_id else None}))
    reply = ChatMessage(session_id=s.id, role="assistant", content=result["answer"],
                        payload={"citations": result["citations"], "mode": result["mode"], "found": result["found"], "meta": result["meta"]})
    db.add(reply)
    db.commit()
    return {"id": str(reply.id), "role": "assistant", "content": result["answer"], "payload": reply.payload}
