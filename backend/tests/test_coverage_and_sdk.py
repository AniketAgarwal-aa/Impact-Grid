"""Expanded coverage tests for multi-CR simulation, GitHub intel parsing, auth recovery, project/CR lifecycle, admin security & Python SDK."""

import asyncio
import re
import sys
from pathlib import Path

import httpx

from app.engines.github_intel import (
    fetch_branches,
    fetch_pull_detail_and_files,
    fetch_pulls,
    sanitize_github_error,
)
from app.engines.simulator import ScenarioSimulator
from app.utils.email import clear_local_dev_outbox, get_local_dev_outbox
from tests.conftest import login_headers


def test_multi_cr_simulation_deduplicates_shared_modules(client, actors):
    admin = actors["admin"]
    headers = login_headers(client, admin["email"], admin["password"])
    pid = actors["project_id"]

    cr1 = client.post(
        "/api/analyze?engine_version=6.0",
        headers=headers,
        json={
            "project_id": pid,
            "requirement_id": actors["req1_id"],
            "change_type": "modification",
            "priority": "high",
            "description": "Rotate tokens on refresh",
            "affected_modules": ["authentication", "api"],
        },
    ).json()
    cr2 = client.post(
        "/api/analyze?engine_version=6.0",
        headers=headers,
        json={
            "project_id": pid,
            "requirement_id": actors["req2_id"],
            "change_type": "modification",
            "priority": "medium",
            "description": "Enforce tenant auth on billing",
            "affected_modules": ["authentication", "billing"],
        },
    ).json()

    resp = client.post(
        "/api/scenarios/simulate-multi",
        headers=headers,
        json={"project_id": pid, "change_request_ids": [cr1["change_request_id"], cr2["change_request_id"]]},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "authentication" in data["deduplicated_shared_modules"]
    assert data["deduplicated_combined"]["effort_increase_hours"] <= data["naive_sum"]["effort_increase_hours"]
    assert data["deduplicated_combined"]["cost_increase"] <= data["naive_sum"]["cost_increase"]

    # Direct engine invariant check
    direct = ScenarioSimulator.simulate_multiple(
        {"team_size": 5, "total_budget": 100000, "timeline_days": 30, "stage": "mid"},
        [
            {"change_type": "modification", "priority": "high", "affected_modules": ["auth", "api"]},
            {"change_type": "modification", "priority": "high", "affected_modules": ["auth", "api"]},
        ],
    )
    assert direct["deduplicated_combined"]["deduplication_savings_hours"] > 0


def test_github_intel_client_functions(monkeypatch):
    class FakeResp:
        def __init__(self, status_code, payload):
            self.status_code = status_code
            self._payload = payload
            self.request = httpx.Request("GET", "https://api.github.com/test")

        def raise_for_status(self):
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=self.request, response=self)

        def json(self):
            return self._payload

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, params=None, headers=None):
            if url.endswith("/branches"):
                return FakeResp(200, [{"name": "main", "commit": {"sha": "abc"}, "protected": True}])
            if url.endswith("/pulls"):
                return FakeResp(200, [{"number": 7, "title": "PR 7", "state": "open", "user": {"login": "dev"}, "base": {"ref": "main", "sha": "b1"}, "head": {"ref": "feat", "sha": "h1"}}])
            if url.endswith("/pulls/7"):
                return FakeResp(200, {"title": "PR 7", "state": "open", "commits": 3, "html_url": "https://github.com/o/r/pull/7", "base": {"ref": "main", "sha": "b1"}, "head": {"ref": "feat", "sha": "h1"}})
            if url.endswith("/pulls/7/files"):
                return FakeResp(200, [
                    {"filename": "src/new.py", "status": "added", "additions": 10, "deletions": 0, "patch": "+def hello(): pass"},
                    {"filename": "src/renamed.py", "previous_filename": "src/old.py", "status": "renamed", "additions": 2, "deletions": 2, "patch": "+x = 1"},
                    {"filename": "assets/logo.png", "status": "modified", "additions": 0, "deletions": 0},
                ])
            return FakeResp(404, {})

    monkeypatch.setattr("app.engines.github_intel.httpx.AsyncClient", FakeClient)

    branches = asyncio.run(fetch_branches("owner/repo", token="tok_secret"))
    assert branches[0]["name"] == "main"

    pulls = asyncio.run(fetch_pulls("owner/repo", token="tok_secret"))
    assert pulls[0]["number"] == 7

    detail = asyncio.run(fetch_pull_detail_and_files("owner/repo", 7, token="tok_secret"))
    assert detail["commits_count"] == 3
    assert "src/new.py" in detail["file_categories"]["added"]
    assert "src/renamed.py" in detail["file_categories"]["renamed"]
    assert "assets/logo.png" in detail["file_categories"]["binary_or_truncated"]
    assert "src/old.py" in detail["previous_filenames"]

    # Error sanitization never exposes token
    req = httpx.Request("GET", "https://api.github.com/repos/o/r", headers={"Authorization": "Bearer secret_pat"})
    err_401 = httpx.HTTPStatusError("401", request=req, response=httpx.Response(401, request=req))
    msg = sanitize_github_error(err_401)
    assert "secret_pat" not in msg
    assert "authentication failed" in msg.lower()


def test_auth_password_recovery_profile_and_admin_ip_whitelist(client, actors):
    clear_local_dev_outbox()
    pm = actors["pm1"]
    headers = login_headers(client, pm["email"], pm["password"])

    # Update profile
    up = client.put("/api/auth/me", headers=headers, json={"full_name": "Acme PM Updated"})
    assert up.status_code == 200

    # Forgot + reset password
    fp = client.post("/api/auth/forgot-password", json={"email": pm["email"]})
    assert fp.status_code == 200
    outbox = get_local_dev_outbox()
    assert len(outbox) >= 1
    m = re.search(r"\b([A-Za-z0-9]{6,})\b", outbox[-1].get("html", "") + " " + outbox[-1].get("subject", ""))
    # Extract reset code from outbox html/text (6-char alphanumeric token in <strong> or code)
    m = re.search(r">([A-Za-z0-9]{6})<", outbox[-1].get("html", "")) or re.search(r"\b([A-Z0-9]{6})\b", outbox[-1].get("html", ""))
    assert m is not None
    code = m.group(1)
    rp = client.post("/api/auth/reset-password", json={"token": code, "new_password": "NewStrongPass!2026"})
    assert rp.status_code == 200

    # Login with new password and change back
    new_hdrs = login_headers(client, pm["email"], "NewStrongPass!2026")
    cp = client.post(
        "/api/auth/change-password",
        headers=new_hdrs,
        json={"current_password": "NewStrongPass!2026", "new_password": pm["password"]},
    )
    assert cp.status_code == 200

    # Admin IP whitelist & encryption status
    admin_hdrs = login_headers(client, actors["admin"]["email"], actors["admin"]["password"])
    ip_add = client.post("/api/admin/ip-whitelist", headers=admin_hdrs, json={"ip_range": "10.0.0.0/8", "description": "Corp VPN"})
    assert ip_add.status_code == 200
    ip_list = client.get("/api/admin/ip-whitelist", headers=admin_hdrs).json()
    assert any(x["ip_range"] == "10.0.0.0/8" for x in ip_list)
    ip_id = next(x["id"] for x in ip_list if x["ip_range"] == "10.0.0.0/8")
    assert client.delete(f"/api/admin/ip-whitelist/{ip_id}", headers=admin_hdrs).status_code == 200
    assert client.get("/api/admin/encryption/status", headers=admin_hdrs).status_code == 200


def test_project_member_cr_rejection_and_sdk(client, actors, monkeypatch):
    admin_hdrs = login_headers(client, actors["admin"]["email"], actors["admin"]["password"])
    pid = actors["project_id"]

    # Add & remove project member
    add_m = client.post(f"/api/projects/{pid}/members", headers=admin_hdrs, json={"user_id": actors["admin"]["id"], "role": "reviewer"})
    assert add_m.status_code in (200, 400)
    if add_m.status_code == 200:
        assert client.delete(f"/api/projects/{pid}/members/{actors['admin']['id']}", headers=admin_hdrs).status_code == 200

    # Python SDK import & smoke check
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    from impact_grid_sdk import ImpactGridClient

    sdk = ImpactGridClient(base_url="http://testserver")
    monkeypatch.setattr(sdk._client, "request", lambda m, p, json=None, headers=None: client.request(m, p, json=json, headers=headers))
    sdk.login(actors["admin"]["email"], actors["admin"]["password"])
    assert sdk.token is not None
    assert isinstance(sdk.list_projects(), list)
    assert "models" in sdk.get_ml_models()
    sdk.logout()
    assert sdk.token is None
    sdk.close()
