"""
Authenticated GitHub Repository & Pull Request Intelligence (v6.0)
Uses least-privilege GitHub REST API v3 calls over HTTPS (api.github.com only).
Never executes imported code, never writes to remote repositories, and never leaks tokens.
"""

import re
from typing import Any

import httpx

GITHUB_API_BASE = "https://api.github.com"
_REPO_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def validate_repo_full_name(repo_full_name: str) -> str:
    cleaned = (repo_full_name or "").strip().strip("/")
    if not _REPO_NAME_RE.match(cleaned) or ".." in cleaned:
        raise ValueError("Repository must be in 'owner/repo' format")
    return cleaned


def _github_headers(token: str | None) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ImpactGrid-RepoIntel/6.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def sanitize_github_error(exc: Exception) -> str:
    """Return a safe error string without exposing credentials or Authorization headers."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 401:
            return "GitHub API authentication failed (invalid or revoked token)"
        if code == 403:
            return "GitHub API access forbidden or rate limit exceeded"
        if code == 404:
            return "GitHub repository or pull request not found or inaccessible"
        return f"GitHub API returned HTTP {code}"
    return "GitHub API request failed"


async def fetch_branches(repo_full_name: str, token: str | None = None) -> list[dict[str, Any]]:
    repo = validate_repo_full_name(repo_full_name)
    url = f"{GITHUB_API_BASE}/repos/{repo}/branches"
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
        resp = await client.get(url, params={"per_page": 50}, headers=_github_headers(token))
        resp.raise_for_status()
        data = resp.json()
    return [
        {
            "name": b.get("name"),
            "commit_sha": (b.get("commit") or {}).get("sha"),
            "protected": bool(b.get("protected", False)),
        }
        for b in (data if isinstance(data, list) else [])
    ]


async def fetch_pulls(
    repo_full_name: str,
    state: str = "open",
    token: str | None = None,
) -> list[dict[str, Any]]:
    repo = validate_repo_full_name(repo_full_name)
    st = state if state in ("open", "closed", "all") else "open"
    url = f"{GITHUB_API_BASE}/repos/{repo}/pulls"
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
        resp = await client.get(
            url,
            params={"state": st, "per_page": 30, "sort": "updated", "direction": "desc"},
            headers=_github_headers(token),
        )
        resp.raise_for_status()
        data = resp.json()
    return [
        {
            "number": pr.get("number"),
            "title": pr.get("title"),
            "state": pr.get("state"),
            "author": (pr.get("user") or {}).get("login"),
            "base_ref": (pr.get("base") or {}).get("ref"),
            "base_sha": (pr.get("base") or {}).get("sha"),
            "head_ref": (pr.get("head") or {}).get("ref"),
            "head_sha": (pr.get("head") or {}).get("sha"),
            "html_url": pr.get("html_url"),
            "updated_at": pr.get("updated_at"),
        }
        for pr in (data if isinstance(data, list) else [])
    ]


async def fetch_pull_detail_and_files(
    repo_full_name: str,
    pr_number: int,
    token: str | None = None,
    max_pages: int = 3,
) -> dict[str, Any]:
    repo = validate_repo_full_name(repo_full_name)
    if pr_number <= 0:
        raise ValueError("pr_number must be positive")
    headers = _github_headers(token)
    files_data: list[dict[str, Any]] = []
    truncated_pages = False
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
        pr_resp = await client.get(f"{GITHUB_API_BASE}/repos/{repo}/pulls/{pr_number}", headers=headers)
        pr_resp.raise_for_status()
        pr_data = pr_resp.json()

        for page in range(1, max_pages + 1):
            files_resp = await client.get(
                f"{GITHUB_API_BASE}/repos/{repo}/pulls/{pr_number}/files",
                params={"per_page": 100, "page": page},
                headers=headers,
            )
            files_resp.raise_for_status()
            batch = files_resp.json()
            if not isinstance(batch, list) or not batch:
                break
            files_data.extend(batch)
            if len(batch) < 100:
                break
            if page == max_pages:
                truncated_pages = True

    changed_files: list[str] = []
    patches: list[str] = []
    file_stats: list[dict[str, Any]] = []
    file_categories: dict[str, list[str]] = {
        "added": [],
        "modified": [],
        "removed": [],
        "renamed": [],
        "binary_or_truncated": [],
    }
    previous_filenames: list[str] = []

    for f in files_data:
        fname = f.get("filename") or ""
        if not fname:
            continue
        status = str(f.get("status") or "modified")
        prev_name = f.get("previous_filename")
        changed_files.append(fname)
        if status in file_categories:
            file_categories[status].append(fname)
        if prev_name:
            previous_filenames.append(str(prev_name))

        patch = f.get("patch") or ""
        if patch:
            patches.append(f"+++ b/{fname}\n{patch[:16000]}")
        else:
            file_categories["binary_or_truncated"].append(fname)

        file_stats.append({
            "filename": fname,
            "previous_filename": prev_name,
            "status": status,
            "additions": int(f.get("additions") or 0),
            "deletions": int(f.get("deletions") or 0),
        })

    return {
        "pr_number": pr_number,
        "pr_title": pr_data.get("title") or f"PR #{pr_number}",
        "state": pr_data.get("state"),
        "commits_count": int(pr_data.get("commits") or 0),
        "html_url": pr_data.get("html_url"),
        "base_ref": (pr_data.get("base") or {}).get("ref"),
        "base_sha": (pr_data.get("base") or {}).get("sha"),
        "head_ref": (pr_data.get("head") or {}).get("ref"),
        "head_sha": (pr_data.get("head") or {}).get("sha"),
        "changed_files": changed_files,
        "previous_filenames": previous_filenames,
        "file_categories": file_categories,
        "truncated_pages": truncated_pages,
        "file_stats": file_stats,
        "diff_text": "\n".join(patches)[:150_000],
    }
