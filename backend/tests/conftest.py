"""Test setup: a separate PostgreSQL database (practicedesk_test), migrated with Alembic.

Run:  cd backend && pytest -q
Requires PostgreSQL with pgvector (docker compose up db) and, for fixture-based tests, the
assignment ZIP extracted to ../fixtures/UBI_SDE_Dense_Demo_Fixtures (those tests skip otherwise).
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest

BASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql+psycopg://practicedesk:practicedesk@localhost:5433/practicedesk_test")
os.environ["DATABASE_URL"] = BASE_URL
os.environ.setdefault("JOB_BACKOFF_SECONDS", "0")       # retries become eligible immediately
os.environ.setdefault("ENABLE_FAULT_INJECTION", "true")
os.environ.setdefault("JOB_LEASE_SECONDS", "90")

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures" / "UBI_SDE_Dense_Demo_Fixtures"
SAMPLES = ROOT / "samples"


def _ensure_database():
    import psycopg

    url = BASE_URL.replace("postgresql+psycopg://", "postgresql://")
    admin = url.rsplit("/", 1)[0] + "/postgres"
    name = url.rsplit("/", 1)[1]
    with psycopg.connect(admin, autocommit=True) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            conn.execute(f'CREATE DATABASE "{name}"')


@pytest.fixture(scope="session", autouse=True)
def database():
    _ensure_database()
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    command.upgrade(cfg, "head")
    yield


TABLES = ["chat_messages", "chat_sessions", "job_events", "jobs", "chunks", "extractions", "document_files", "documents",
          "invitations", "workspace_assignments", "workspaces", "firm_members", "firms", "auth_sessions", "users"]


@pytest.fixture(scope="module")
def clean_db(database):
    from sqlalchemy import text

    from app.db import engine
    from app.services import cache

    with engine.begin() as conn:
        conn.execute(text("TRUNCATE " + ", ".join(TABLES) + " CASCADE"))
    cache.clear()
    yield


@pytest.fixture(scope="module")
def client(clean_db):
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def fixture_path(*parts) -> Path:
    p = FIXTURES.joinpath(*parts)
    if not p.exists():
        pytest.skip(f"fixture not available: {p}")
    return p


# ----------------------------------------------------------------------------- API helpers

def register(client, email=None, password="Passw0rd!x", name="Test User"):
    email = email or f"u{uuid.uuid4().hex[:8]}@tests.example.org"
    r = client.post("/api/auth/register", json={"email": email, "password": password, "full_name": name})
    assert r.status_code == 201, r.text
    return {"email": email, "token": r.json()["token"], "id": r.json()["user"]["id"], "h": {"Authorization": f"Bearer {r.json()['token']}"}}


def make_firm(client, owner, name="Firm"):
    r = client.post("/api/firms", json={"name": name}, headers=owner["h"])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def make_workspace(client, owner, firm_id, name="Client"):
    r = client.post(f"/api/firms/{firm_id}/workspaces", json={"name": name}, headers=owner["h"])
    assert r.status_code == 201, r.text
    return r.json()["id"]


def add_member(client, owner, firm_id, role="accountant", workspace_id=None):
    """Invite + accept through the public API (the real onboarding path)."""
    user = register(client)
    r = client.post(f"/api/firms/{firm_id}/invitations", json={"email": user["email"], "role": role, "workspace_id": workspace_id}, headers=owner["h"])
    assert r.status_code == 201, r.text
    r = client.post("/api/invitations/accept", json={"code": r.json()["code"]}, headers=user["h"])
    assert r.status_code == 200, r.text
    return user


def upload(client, user, workspace_id, path: Path, name=None, simulate=None):
    data = {"simulate": simulate} if simulate else {}
    with open(path, "rb") as f:
        r = client.post(f"/api/workspaces/{workspace_id}/documents", files=[("files", (name or path.name, f.read()))], data=data, headers=user["h"])
    assert r.status_code == 202, r.text
    return r.json()["results"][0]


def drain():
    from app.worker import drain as _drain

    return _drain("pytest-worker")
