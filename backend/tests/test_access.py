"""Multi-tenant isolation and role checks on the server. Evaluation checks E16, E17."""
from __future__ import annotations

import pytest

from .conftest import add_member, drain, fixture_path, make_firm, make_workspace, register, upload


@pytest.fixture(scope="module")
def world(client):
    # Firm A with two client workspaces; Firm B independent
    a_owner = register(client)
    firm_a = make_firm(client, a_owner, "Firm A")
    ws_juniper = make_workspace(client, a_owner, firm_a, "Juniper")
    ws_meridian = make_workspace(client, a_owner, firm_a, "Meridian")
    assigned = add_member(client, a_owner, firm_a, "accountant", ws_juniper)
    unassigned = add_member(client, a_owner, firm_a, "accountant")
    client_user = add_member(client, a_owner, firm_a, "client", ws_juniper)
    b_owner = register(client)
    firm_b = make_firm(client, b_owner, "Firm B")
    ws_b = make_workspace(client, b_owner, firm_b, "Harbor")
    doc_j = upload(client, a_owner, ws_juniper, fixture_path("01_Juniper_Transit", "01_steel_tax_invoice.pdf"))["document_id"]
    doc_m = upload(client, a_owner, ws_meridian, fixture_path("02_Meridian_Venue_Works", "01_steel_distributor_invoice.pdf"))["document_id"]
    drain()
    session_j = client.post(f"/api/workspaces/{ws_juniper}/chats", json={}, headers=assigned["h"]).json()["id"]
    return locals()


def doc_urls(ws, doc):
    base = f"/api/workspaces/{ws}/documents/{doc}"
    return [base, f"{base}/extraction", f"{base}/file", f"{base}/pages/1/image"]


def test_signup_grants_no_firm_access(client, world):
    newcomer = register(client)
    assert client.get("/api/auth/me", headers=newcomer["h"]).json()["firms"] == []
    assert client.get(f"/api/firms/{world['firm_a']}", headers=newcomer["h"]).status_code == 403
    assert client.get(f"/api/workspaces/{world['ws_juniper']}/documents", headers=newcomer["h"]).status_code == 403


def test_unauthenticated_requests_are_rejected(client, world):
    for url in doc_urls(world["ws_juniper"], world["doc_j"]):
        assert client.get(url).status_code == 401
    assert client.get(url, headers={"Authorization": "Bearer forged-token"}).status_code == 401


def test_e16_other_firm_is_denied_everywhere(client, world):
    h = world["b_owner"]["h"]
    ws, doc = world["ws_juniper"], world["doc_j"]
    for url in doc_urls(ws, doc) + [f"/api/workspaces/{ws}", f"/api/workspaces/{ws}/documents", f"/api/workspaces/{ws}/chats"]:
        assert client.get(url, headers=h).status_code == 403, url
    assert client.post(f"/api/workspaces/{ws}/search", json={"question": "steel"}, headers=h).status_code == 403
    assert client.post(f"/api/workspaces/{ws}/chats/{world['session_j']}/messages", json={"question": "steel"}, headers=h).status_code == 403
    assert client.get(f"/api/firms/{world['firm_a']}/members", headers=h).status_code == 403
    # tampering: Firm A's document id through Firm B's own (authorised) workspace URL
    for url in doc_urls(world["ws_b"], doc):
        assert client.get(url, headers=h).status_code == 404, url
    assert client.post(f"/api/workspaces/{world['ws_b']}/search", json={"question": "steel", "document_id": doc}, headers=h).status_code == 404


def test_e17_unassigned_accountant_in_same_firm_is_denied(client, world):
    h = world["unassigned"]["h"]
    assert client.get(f"/api/firms/{world['firm_a']}/workspaces", headers=h).json() == []
    for url in doc_urls(world["ws_juniper"], world["doc_j"]):
        assert client.get(url, headers=h).status_code == 403, url
    assert client.post(f"/api/workspaces/{world['ws_juniper']}/search", json={"question": "steel"}, headers=h).status_code == 403


def test_assigned_accountant_sees_only_assigned_workspace(client, world):
    h = world["assigned"]["h"]
    names = [w["name"] for w in client.get(f"/api/firms/{world['firm_a']}/workspaces", headers=h).json()]
    assert names == ["Juniper"]
    for url in doc_urls(world["ws_juniper"], world["doc_j"]):
        assert client.get(url, headers=h).status_code == 200, url
    for url in doc_urls(world["ws_meridian"], world["doc_m"]):
        assert client.get(url, headers=h).status_code == 403, url
    # Meridian document requested through the Juniper URL (citation-link tampering)
    for url in doc_urls(world["ws_juniper"], world["doc_m"]):
        assert client.get(url, headers=h).status_code == 404, url
    # cannot manage the firm
    assert client.post(f"/api/firms/{world['firm_a']}/workspaces", json={"name": "X client"}, headers=h).status_code == 403
    assert client.post(f"/api/firms/{world['firm_a']}/invitations", json={"email": "x@tests.example.org", "role": "accountant"}, headers=h).status_code == 403


def test_client_user_restricted_to_own_workspace_but_can_upload_and_chat(client, world):
    h = world["client_user"]["h"]
    ws = world["ws_juniper"]
    assert client.get(f"/api/workspaces/{world['ws_meridian']}/documents", headers=h).status_code == 403
    r = client.post(f"/api/workspaces/{ws}/documents", files=[("files", ("bad.txt", b"x"))], headers=h)
    assert r.status_code == 202                                   # upload endpoint allowed (file itself rejected)
    sid = client.post(f"/api/workspaces/{ws}/chats", json={}, headers=h).json()["id"]
    assert client.post(f"/api/workspaces/{ws}/chats/{sid}/messages", json={"question": "Who supplied the steel?"}, headers=h).status_code == 200
    assert client.get(f"/api/workspaces/{ws}/assignments", headers=h).status_code == 403


def test_chat_history_is_private_and_workspace_bound(client, world):
    sid = world["session_j"]
    # same firm owner (manager) cannot read another user's chat session
    assert client.get(f"/api/workspaces/{world['ws_juniper']}/chats/{sid}/messages", headers=world["a_owner"]["h"]).status_code == 404
    # the owner of the session cannot read it through another workspace id
    assert client.get(f"/api/workspaces/{world['ws_meridian']}/chats/{sid}/messages", headers=world["a_owner"]["h"]).status_code == 404


def test_invitation_code_is_bound_to_email(client, world):
    r = client.post(f"/api/firms/{world['firm_a']}/invitations", json={"email": "someone.else@tests.example.org", "role": "accountant"}, headers=world["a_owner"]["h"])
    attacker = register(client)
    assert client.post("/api/invitations/accept", json={"code": r.json()["code"]}, headers=attacker["h"]).status_code == 403
    assert client.get("/api/auth/me", headers=attacker["h"]).json()["firms"] == []


def test_logout_revokes_session(client):
    u = register(client)
    assert client.get("/api/auth/me", headers=u["h"]).status_code == 200
    assert client.post("/api/auth/logout", headers=u["h"]).status_code == 200
    assert client.get("/api/auth/me", headers=u["h"]).status_code == 401


def test_steel_question_differs_between_juniper_and_meridian(client, world):
    def ask(user, ws):
        sid = client.post(f"/api/workspaces/{ws}/chats", json={}, headers=user["h"]).json()["id"]
        return client.post(f"/api/workspaces/{ws}/chats/{sid}/messages", json={"question": "Who supplied our steel?"}, headers=user["h"]).json()

    juniper = ask(world["assigned"], world["ws_juniper"])
    meridian = ask(world["a_owner"], world["ws_meridian"])
    assert "Northforge Steelworks" in juniper["content"] and "Rivetlane" not in juniper["content"]
    assert "Rivetlane Metals Distribution" in meridian["content"] and "Northforge" not in meridian["content"]
    assert all(c["document_id"] == world["doc_j"] for c in juniper["payload"]["citations"])
    assert all(c["document_id"] == world["doc_m"] for c in meridian["payload"]["citations"])
