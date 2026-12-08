#!/usr/bin/env python3
"""Shared monorepo CI: detect changed projects and run their real scripts.

Default mode (the required `verify` check): for every project touched by the
diff (vs the PR base), run in order:
  scripts/setup.sh, scripts/test.sh, scripts/demo.sh, scripts/verify.sh
A missing mandatory script for a touched project is a failure (never PASS).
Never applies `paths` filtering to this single required gate; internal change
detection selects which projects run.

--all mode (issue #148, the `scheduled / full-verify` workflow): a COMPLETE
project can rot silently while `main` stays green, because the default mode
only re-runs what a commit touches. The flags below select projects WITHOUT
change detection:
  --all          verify every project under projects/ from scratch (setup,
                 test, demo, verify). One project's failure does not stop the
                 others - every selected project is attempted and reported.
  --only NAME    verify exactly one named project. The scheduled workflow fans
                 these out as one matrix job per project so one failure cannot
                 hide another (each shard is one cell of the --all run).
  --list-only    print the selected projects as ONE JSON line (sorted) and exit
                 0 without running anything - used to generate the matrix.
The default changed-project mode is unchanged: the required check name
(`verify`), its job name in .github/workflows/monorepo-ci.yml, and this
detection logic must stay stable so the protected-branch requirement never
gets orphaned.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
PROJECTS_DIR = REPO_ROOT / "projects"
REQUIRED_SCRIPTS = ["setup.sh", "test.sh", "demo.sh", "verify.sh"]


def changed_files() -> set[str]:
    env = os.environ
    if env.get("GITHUB_EVENT_NAME") == "pull_request":
        base = env.get("GITHUB_BASE_REF", "main")
        cmd = ["git", "fetch", "--no-tags", "origin", base, "&&", "git", "diff", "--name-only", f"origin/{base}..."]
        # run via shell for the chained fetch+diff
        out = subprocess.run(" ".join(cmd), shell=True, capture_output=True, text=True, cwd=REPO_ROOT)
        if out.returncode != 0:
            print(out.stdout, out.stderr)
            raise SystemExit(f"git diff failed: {out.returncode}")
        return set(out.stdout.split())
    # push event: compare against the previous commit
    out = subprocess.run(
        ["git", "diff", "--name-only", "HEAD^", "HEAD"],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )
    if out.returncode != 0:
        print(out.stdout, out.stderr)
        raise SystemExit(f"git diff failed: {out.returncode}")
    return set(out.stdout.split())


def touched_projects(files: set[str]) -> list[str]:
    projects = []
    if not PROJECTS_DIR.is_dir():
        return projects
    known = {p.name for p in PROJECTS_DIR.iterdir() if p.is_dir()}
    for f in files:
        parts = pathlib.PurePosixPath(f).parts
        if len(parts) >= 2 and parts[0] == "projects" and parts[1] in known:
            if parts[1] not in projects:
                projects.append(parts[1])
    return projects


def all_projects(projects_dir: pathlib.Path | None = None) -> list[str]:
    """Every project directory, sorted (deterministic matrix and report order)."""
    directory = projects_dir if projects_dir is not None else PROJECTS_DIR
    if not directory.is_dir():
        return []
    return sorted(p.name for p in directory.iterdir() if p.is_dir())


def verify_project(project: str, projects_dir: pathlib.Path | None = None) -> list[str]:
    """Run one project's setup/test/demo/verify; [] on PASS, else the failures."""
    directory = projects_dir if projects_dir is not None else PROJECTS_DIR
    project_dir = directory / project
    failures: list[str] = []
    for script in REQUIRED_SCRIPTS:
        path = project_dir / "scripts" / script
        if not path.is_file():
            print(f"FAIL {project}: missing mandatory script scripts/{script}")
            failures.append(f"{project}:missing {script}")
            break
        print(f"RUN {project}: bash scripts/{script}")
        result = subprocess.run(
            ["bash", str(path)], cwd=str(project_dir),
            env={**os.environ, "CI": "1"},
        )
        if result.returncode != 0:
            print(f"FAIL {project}: scripts/{script} exit {result.returncode}")
            failures.append(f"{project}:{script}")
            break
    if not failures:
        print(f"PASS {project}: all mandatory scripts green")
    return failures


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="verify_changed_projects.py",
        description=(
            "Verify the projects a commit touches (default; the required check), "
            "or select projects without change detection (--all / --only)."
        ),
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--all", action="store_true",
        help="verify every project under projects/, regardless of the diff (issue #148)",
    )
    mode.add_argument(
        "--only", metavar="PROJECT",
        help="verify exactly one named project (one matrix shard of the --all run)",
    )
    parser.add_argument(
        "--list-only", action="store_true",
        help="print the selected projects as one JSON line and exit 0 (no scripts run)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, projects_dir: pathlib.Path | None = None) -> int:
    args = parse_args(argv)

    if args.all or args.only:
        if args.only and args.only not in all_projects(projects_dir):
            directory = projects_dir if projects_dir is not None else PROJECTS_DIR
            print(f"error: --only {args.only}: no such project directory under {directory}",
                  file=sys.stderr)
            return 2
        selection = [args.only] if args.only else all_projects(projects_dir)
        label = f"--only {args.only}" if args.only else "--all"
        if args.list_only:
            # matrix generation: one JSON line; nothing executes
            print(json.dumps(selection))
            return 0
        print(f"monorepo verify {label}: verifying {len(selection)} project(s): {selection}")
        failures: list[str] = []
        for project in selection:
            failures.extend(verify_project(project, projects_dir))
        if failures:
            print(f"monorepo verify FAILED: {failures}")
            return 1
        print(f"monorepo verify {label} OK ({len(selection)} project(s))")
        return 0

    if args.list_only:
        print("error: --list-only needs a project selection: use --all or --only",
              file=sys.stderr)
        return 2

    files = changed_files()
    projects = touched_projects(files)
    if not projects:
        print("monorepo verify: no project directories touched; nothing to run.")
        return 0
    print(f"monorepo verify: projects to verify: {projects}")
    failures = []
    for project in projects:
        failures.extend(verify_project(project, projects_dir))
    if failures:
        print(f"monorepo verify FAILED: {failures}")
        return 1
    print("monorepo verify OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
