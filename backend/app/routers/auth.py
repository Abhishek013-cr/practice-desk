"""Registration, login, logout, current user."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..access import current_token, current_user
from ..db import get_db
from ..models import Firm, FirmMember, User
from ..security import create_session, hash_password, revoke_token, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


def user_out(u: User) -> dict:
    return {"id": str(u.id), "email": u.email, "full_name": u.full_name}


def firms_for(db: Session, user: User) -> list[dict]:
    rows = db.execute(
        select(Firm, FirmMember.role).join(FirmMember, FirmMember.firm_id == Firm.id).where(FirmMember.user_id == user.id).order_by(Firm.name)
    ).all()
    return [{"id": str(f.id), "name": f.name, "role": role, "is_solo": f.is_solo} for f, role in rows]


@router.post("/register", status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.execute(select(User).where(User.email == email)).scalar_one_or_none():
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    user = User(email=email, full_name=body.full_name.strip(), password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    # NOTE: registration grants no firm membership. The user must create a firm or accept an invite.
    return {"token": create_session(db, user), "user": user_out(user), "firms": []}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.execute(select(User).where(User.email == body.email.lower())).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    return {"token": create_session(db, user), "user": user_out(user), "firms": firms_for(db, user)}


@router.post("/logout")
def logout(token: str = Depends(current_token), db: Session = Depends(get_db)):
    revoke_token(db, token)
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"user": user_out(user), "firms": firms_for(db, user)}
