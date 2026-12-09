"""
Impact Grid v6.0.0 Python SDK
Lightweight, typed API client wrapping the standard OpenAPI REST contract.
Uses normal authentication and authorization without duplicating core business logic.
"""

from __future__ import annotations

from typing import Any

import httpx


class ImpactGridClient:
    """Typed Python SDK for the Impact Grid v6.0.0 REST API."""

    def __init__(self, base_url: str = "http://127.0.0.1:5000", token: str | None = None, timeout: float = 20.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.refresh_token: str | None = None
        self._client = httpx.Client(base_url=self.base_url, timeout=timeout)

    def __enter__(self) -> ImpactGridClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", "X-Requested-With": "XMLHttpRequest"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _request(self, method: str, path: str, json_body: dict[str, Any] | None = None) -> Any:
        resp = self._client.request(method, path, json=json_body, headers=self._headers())
        resp.raise_for_status()
        return resp.json() if resp.content else {}

    def login(self, email: str, password: str) -> dict[str, Any]:
        data = self._request("POST", "/api/auth/login", {"email": email, "password": password})
        self.token = data.get("access_token")
        self.refresh_token = data.get("refresh_token")
        return data

    def refresh(self) -> dict[str, Any]:
        data = self._request("POST", "/api/auth/refresh", {"refresh_token": self.refresh_token})
        self.token = data.get("access_token")
        self.refresh_token = data.get("refresh_token")
        return data

    def logout(self) -> dict[str, Any]:
        res = self._request("POST", "/api/auth/logout")
        self.token = None
        self.refresh_token = None
        return res

    def list_projects(self) -> list[dict[str, Any]]:
        return self._request("GET", "/api/projects")

    def get_project_graph(self, project_id: int) -> dict[str, Any]:
        return self._request("GET", f"/api/graph/project/{project_id}")

    def simulate(self, project_id: int, seed: int = 42, n_iterations: int = 1000) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/scenarios/simulate",
            {"project_id": project_id, "seed": seed, "n_iterations": n_iterations},
        )

    def simulate_multiple(self, project_id: int, change_request_ids: list[int]) -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/scenarios/simulate-multi",
            {"project_id": project_id, "change_request_ids": change_request_ids},
        )

    def list_snapshots(self, project_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/api/twin/projects/{project_id}/snapshots")

    def create_snapshot(self, project_id: int, label: str) -> dict[str, Any]:
        return self._request("POST", f"/api/twin/projects/{project_id}/snapshots", {"label": label})

    def analyze_pr(self, project_id: int, changed_files: list[str], pr_title: str = "") -> dict[str, Any]:
        return self._request(
            "POST",
            "/api/repo-intel/analyze-pr",
            {"project_id": project_id, "pr_title": pr_title, "changed_files": changed_files},
        )

    def query_assistant(self, project_id: int, question: str) -> dict[str, Any]:
        return self._request("POST", "/api/assistant/query", {"project_id": project_id, "question": question})

    def get_ml_models(self) -> dict[str, Any]:
        return self._request("GET", "/api/ml/models")
