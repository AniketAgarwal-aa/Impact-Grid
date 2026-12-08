#!/usr/bin/env python3
"""
Impact Grid v6.0.0 Developer CLI
Lightweight programmatic client using standard backend authorization.
Usage:
  python scripts/impact_grid_cli.py --base-url http://127.0.0.1:5000 projects --token <JWT>
"""

import argparse
import json
import sys
import urllib.error
import urllib.request


def _request(base_url: str, path: str, method: str = "GET", token: str | None = None, body: dict | None = None) -> dict:
    url = f"{base_url.rstrip('/')}{path}"
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")
        print(json.dumps({"error": True, "status": exc.code, "detail": err_body}), file=sys.stderr)
        sys.exit(2)
    except Exception as exc:
        print(json.dumps({"error": True, "detail": str(exc)}), file=sys.stderr)
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Impact Grid v6.0.0 CLI")
    parser.add_argument("--base-url", default="http://127.0.0.1:5000", help="Backend API base URL")
    parser.add_argument("--token", default="", help="Bearer access token")
    sub = parser.add_subparsers(dest="command", required=True)

    p_login = sub.add_parser("login", help="Authenticate and print tokens JSON")
    p_login.add_argument("--email", required=True)
    p_login.add_argument("--password", required=True)

    sub.add_parser("projects", help="List accessible projects")
    sub.add_parser("models", help="Inspect ML model registry")
    sub.add_parser("portfolio", help="Portfolio intelligence summary")

    p_graph = sub.add_parser("graph", help="Fetch dependency graph for a project")
    p_graph.add_argument("--project-id", type=int, required=True)

    p_sim = sub.add_parser("simulate", help="Run Monte Carlo scenario simulation")
    p_sim.add_argument("--project-id", type=int, default=None)
    p_sim.add_argument("--seed", type=int, default=42)
    p_sim.add_argument("--iterations", type=int, default=500)

    p_ask = sub.add_parser("ask", help="Query read-only evidence assistant")
    p_ask.add_argument("--project-id", type=int, required=True)
    p_ask.add_argument("--question", required=True)

    args = parser.parse_args()

    if args.command == "login":
        res = _request(args.base_url, "/api/auth/login", method="POST", body={"email": args.email, "password": args.password})
    elif args.command == "projects":
        res = _request(args.base_url, "/api/projects", token=args.token)
    elif args.command == "models":
        res = _request(args.base_url, "/api/ml/models", token=args.token)
    elif args.command == "portfolio":
        res = _request(args.base_url, "/api/analytics/portfolio", token=args.token)
    elif args.command == "graph":
        res = _request(args.base_url, f"/api/graph/project/{args.project_id}", token=args.token)
    elif args.command == "simulate":
        res = _request(
            args.base_url,
            "/api/scenarios/simulate",
            method="POST",
            token=args.token,
            body={"project_id": args.project_id, "seed": args.seed, "n_iterations": args.iterations},
        )
    elif args.command == "ask":
        res = _request(
            args.base_url,
            "/api/assistant/query",
            method="POST",
            token=args.token,
            body={"project_id": args.project_id, "question": args.question},
        )
    else:
        parser.print_help()
        sys.exit(1)

    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
