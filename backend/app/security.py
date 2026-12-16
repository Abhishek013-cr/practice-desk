"""Passwords and session tokens.

* Passwords: bcrypt (salted, slow hash).
* Sessions: random 256-bit opaque bearer tokens. Only the SHA-256 of a token is stored, so a
  database leak does not leak usable tokens. Logout revokes the row server-side.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import AuthSession, User


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8")[:72], bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8")[:72], hashed.encode())
    except ValueError:
        return False


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def create_session(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(AuthSession(
        user_id=user.id,
        token_hash=sha256_hex(token),
        expires_at=datetime.now(timezone.utc) + timedelta(hours=settings.session_ttl_hours),
    ))
    db.commit()
    return token


def user_for_token(db: Session, token: str) -> User | None:
    row = db.execute(select(AuthSession).where(AuthSession.token_hash == sha256_hex(token))).scalar_one_or_none()
    if row is None or row.revoked_at is not None or row.expires_at < datetime.now(timezone.utc):
        return None
    return db.get(User, row.user_id)


def revoke_token(db: Session, token: str) -> None:
    row = db.execute(select(AuthSession).where(AuthSession.token_hash == sha256_hex(token))).scalar_one_or_none()
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
        db.commit()


def new_invite_code() -> str:
    return secrets.token_urlsafe(12)
