#!/usr/bin/env python3
"""Scheduled / full-verify: report per-project results; file ONE bug issue per failing project.

Runs in the report job of .github/workflows/scheduled-full-verify.yml (if: always()):
- reads THIS run's jobs from the GitHub Actions REST API (GITHUB_TOKEN,
  `actions: read` — the only WRITE scope the job gets is `issues: write`),
- prints a machine-greppable per-project result table,
- for every project whose `verify <project>` matrix job did not succeed, opens
  or updates exactly ONE open issue labelled `bug` + `<project>`, linking the
  run and the failing job (REST, the workflow's own GITHUB_TOKEN — no other
  credentials, no scopes beyond issues: write).

Exit codes: 0 = reported (and filed, when there were failures); 1 = any REST
call failed — the report job reddens so a broken filer cannot fail silently.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API_BASE_DEFAULT = "https://api.github.com"
SUCCESS_CONCLUSIONS = {"success", "skipped"}  # skipped only appears if the whole strategy is skipped


def api_request(method: str, path: str, token: str | None, api_base: str,
                body: dict | None = None) -> tuple[int, dict | list | str]:
    url = f"{api_base}{path}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, method=method, data=data)
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("X-GitHub-Api-Version", "2022-11-28")
    request.add_header("User-Agent", "scheduled-full-verify-filer")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    if body is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request) as response:
            payload = response.read().decode()
            status = response.status
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode()
        status = exc.code
    try:
        parsed = json.loads(payload) if payload else ""
    except ValueError:
        parsed = payload
    return status, parsed


def project_results(jobs: list[dict], job_prefix: str) -> dict[str, str]:
    """Matrix jobs named '<job_prefix><project>' -> {project: conclusion}.

    A conclusion of None means the job never finished (cancelled run, infra
    loss); reported as 'not_run' — a project that was NOT verified must never
    read as a pass.
    """
    results: dict[str, str] = {}
    for job in jobs:
        name = job.get("name", "")
        if not name.startswith(job_prefix):
            continue
        project = name[len(job_prefix):]
        if not project:
            continue
        conclusion = job.get("conclusion") or "not_run"
        results[project] = conclusion
    return results


def failing_projects(results: dict[str, str]) -> list[str]:
    return [p for p, c in sorted(results.items()) if c not in SUCCESS_CONCLUSIONS]


def issue_title(project: str) -> str:
    return f"scheduled full-verify: {project} fails its from-scratch setup/test/demo/verify"


def issue_body(project: str, conclusion: str, run_url: str, job_url: str) -> str:
    return (
        f"Filed automatically by the `scheduled / full-verify` workflow (issue #148): "
        f"the **{project}** matrix job concluded **{conclusion}** — the from-scratch "
        f"`setup/test/demo/verify` on a clean runner no longer passes while `main`'s "
        f"changed-project gate can stay green.\n\n"
        f"- Run: {run_url}\n"
        f"- Failing job: {job_url}\n\n"
        f"Reproduce locally: `python3 .github/scripts/verify_changed_projects.py --only {project}` "
        f"(from the repo root, after `git checkout main && git pull`).\n\n"
        f"This issue stays open as THE one bug issue for this project's full-verify failure; "
        f"each further failing run adds a comment here."
    )


def comment_body(project: str, conclusion: str, run_url: str, job_url: str) -> str:
    return (
        f"Still failing in `scheduled / full-verify`: **{project}** concluded "
        f"**{conclusion}**. Run: {run_url} · Job: {job_url}"
    )


def ensure_label(label: str, token: str, api_base: str, repo: str) -> None:
    status, _ = api_request("GET", f"/repos/{repo}/labels/{urllib.parse.quote(label)}",
                            token, api_base)
    if status == 200:
        return
    body = {"name": label, "color": "d73a4a" if label == "bug" else "c2e0c6",
            "description": "auto-created by the scheduled full-verify filer" if label != "bug"
            else "something doesn't work"}
    status, payload = api_request("POST", f"/repos/{repo}/labels", token, api_base, body)
    if status not in (200, 201):
        raise RuntimeError(f"label {label!r}: could not ensure (HTTP {status}): {payload!r}")


def find_open_issue(project: str, labels: list[str], token: str, api_base: str,
                    repo: str) -> dict | None:
    query = urllib.parse.urlencode({"labels": ",".join(labels), "state": "open"})
    status, payload = api_request("GET", f"/repos/{repo}/issues?{query}", token, api_base)
    if status != 200:
        raise RuntimeError(f"issue search failed (HTTP {status}): {payload!r}")
    issues = [i for i in payload if isinstance(i, dict) and "pull_request" not in i]
    return issues[0] if issues else None


def main(argv: list[str] | None = None) -> int:
    env = os.environ
    parser = argparse.ArgumentParser(
        prog="file_verify_failures.py",
        description="Report scheduled full-verify per-project results; file one bug issue per failing project.",
    )
    parser.add_argument("--repo", default=env.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--run-id", default=env.get("GITHUB_RUN_ID", ""))
    parser.add_argument("--run-url", default="")
    parser.add_argument("--job-prefix", default="verify ")
    parser.add_argument("--labels", default="bug")
    parser.add_argument("--api-base", default=API_BASE_DEFAULT)
    parser.add_argument("--token", default=env.get("GITHUB_TOKEN") or env.get("GH_TOKEN") or "")
    parser.add_argument("--dry-run", action="store_true",
                        help="report and print the would-be REST actions; write nothing")
    args = parser.parse_args(argv)

    if not args.repo or not args.run_id:
        print("error: --repo and --run-id are required (or GITHUB_REPOSITORY/GITHUB_RUN_ID)",
              file=sys.stderr)
        return 2
    if not args.run_url:
        server = env.get("GITHUB_SERVER_URL", "https://github.com")
        args.run_url = f"{server}/{args.repo}/actions/runs/{args.run_id}"
    labels = [l for l in args.labels.split(",") if l]

    jobs: list[dict] = []
    page = 1
    while True:
        query = urllib.parse.urlencode({"per_page": 100, "page": page})
        status, payload = api_request(
            "GET", f"/repos/{args.repo}/actions/runs/{args.run_id}/jobs?{query}",
            args.token, args.api_base,
        )
        if status != 200:
            print(f"error: could not list run jobs (HTTP {status}): {payload!r}", file=sys.stderr)
            return 1
        batch = payload.get("jobs", []) if isinstance(payload, dict) else []
        jobs.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    results = project_results(jobs, args.job_prefix)
    if not results:
        print(f"error: no matrix jobs with prefix {args.job_prefix!r} found in run {args.run_id}",
              file=sys.stderr)
        return 1
    print("full-verify per-project results:")
    for project, conclusion in sorted(results.items()):
        print(f"RESULT {project}: {conclusion}")
    failed = failing_projects(results)
    if not failed:
        print("full-verify OK: every project's from-scratch setup/test/demo/verify passed; no bug issues to file.")
        return 0

    if args.dry_run:
        for project in failed:
            print(f"DRY-RUN would file/update: labels={labels + [project]} title={issue_title(project)!r}")
        return 0

    if not args.token:
        print("error: GITHUB_TOKEN (issues: write) is required to file issues", file=sys.stderr)
        return 1

    errors = 0
    for project in failed:
        conclusion = results[project]
        job = next((j for j in jobs if j.get("name") == args.job_prefix + project), {})
        job_url = job.get("html_url", f"{args.run_url}")
        wanted = labels + [project]
        try:
            for label in wanted:
                ensure_label(label, args.token, args.api_base, args.repo)
            existing = find_open_issue(project, wanted, args.token, args.api_base, args.repo)
            if existing:
                status, payload = api_request(
                    "POST", f"/repos/{args.repo}/issues/{existing['number']}/comments",
                    args.token, args.api_base,
                    {"body": comment_body(project, conclusion, args.run_url, job_url)},
                )
                action = f"commented on #{existing['number']}"
            else:
                status, payload = api_request(
                    "POST", f"/repos/{args.repo}/issues", args.token, args.api_base,
                    {"title": issue_title(project),
                     "body": issue_body(project, conclusion, args.run_url, job_url),
                     "labels": wanted},
                )
                action = f"opened issue #{payload.get('number')}" if isinstance(payload, dict) else "opened issue"
            if status not in (200, 201):
                print(f"error: filing {project} failed (HTTP {status}): {payload!r}", file=sys.stderr)
                errors += 1
            else:
                print(f"FILED {project}: {action} (labels {wanted}); run {args.run_url}")
        except RuntimeError as exc:
            print(f"error: filing {project}: {exc}", file=sys.stderr)
            errors += 1
    if errors:
        print("full-verify filer FAILED: could not file every failing project's issue", file=sys.stderr)
        return 1
    print("full-verify filer OK: one bug issue per failing project opened or updated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
