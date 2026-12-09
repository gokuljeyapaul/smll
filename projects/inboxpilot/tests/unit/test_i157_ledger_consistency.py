"""I157 — the ledger-vs-GitHub consistency gate (issue #157).

inboxpilot is delivered — S0–S8 and the 2026-12-08 review's security batch
are all merged, and the root README already lists the project as Built — but
the machine-readable ledger still said the opposite: S8 `READY_FOR_MERGE`
(merged as 540e8fe via PR #143), the phase `BUILDING`, stale I-entry status
columns. Ledgers are what agents resume from; a stale one invites duplicate
work. This gate reads milestone-status.json and docs/status.md and asserts
they agree with what actually happened on GitHub:

  * every delivered slice S0–S8 is MERGED with a full 40-hex merge_sha;
  * the phase is a terminal delivery phase (DELIVERED_PENDING_OWNER or
    COMPLETE) — never a build phase once every slice is merged;
  * every closed-out entry (all but the in-flight current slice) is MERGED,
    its recorded merge_sha IS the PR's actual merge commit read from the
    GitHub API (never from memory), and it is an ancestor of main;
  * docs/status.md carries the same merge SHAs as the JSON ledger.

The current slice is exempt from the merge checks (root AGENTS.md merge
bookkeeping: a PR cannot contain its own future merge SHA); it must still
be tracked in the ledger with its PR URL.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]  # tests/unit/<file> -> projects/inboxpilot
SLICE_IDS = [f"S{i}" for i in range(9)]
SHA_RE = re.compile(r"[0-9a-f]{40}")
# https://github.com/<owner>/<repo>/pull/<number>
PR_RE = re.compile(r"github\.com/([^/]+)/([^/]+)/pull/(\d+)$")
# a delivered project's ledger is never in a build phase; the owner flips
# DELIVERED_PENDING_OWNER to COMPLETE per their explicit message (issue #157)
TERMINAL_PHASES = {"DELIVERED_PENDING_OWNER", "COMPLETE"}
API_BASE = "https://api.github.com"


def _repo_root() -> pathlib.Path:
    for cand in PROJECT_ROOT.parents:
        if (cand / ".git").exists():
            return cand
    pytest.fail(f"no git repository root above {PROJECT_ROOT} (needed for the merge-base checks)")


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=_repo_root(), capture_output=True, text=True, timeout=60)


def _main_ref() -> str:
    for ref in ("origin/main", "main"):
        if _git("rev-parse", "--verify", ref).returncode == 0:
            return ref
    pytest.fail("neither origin/main nor main exists — the ancestor checks need the integration branch")


def _is_ancestor(sha: str, ref: str) -> bool:
    done = _git("merge-base", "--is-ancestor", sha, ref)
    if done.returncode == 0:
        return True
    if done.returncode == 1:
        return False
    pytest.fail(f"git merge-base --is-ancestor {sha} {ref} failed: {done.stderr.strip()}")


def _load_ledger() -> dict:
    return json.loads((PROJECT_ROOT / "milestone-status.json").read_text(encoding="utf-8"))


def _status_md() -> str:
    return (PROJECT_ROOT / "docs" / "status.md").read_text(encoding="utf-8")


def _api_token() -> str | None:
    for var in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(var):
            return os.environ[var]
    if shutil.which("gh"):
        done = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=30)
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout.strip()
    return None


def _github_get_json(path: str) -> dict:
    """GET <API_BASE><path> (3 attempts for transient transport errors)."""
    token = _api_token()
    last: Exception | None = None
    for attempt in range(3):
        req = urllib.request.Request(API_BASE + path, headers={"Accept": "application/vnd.github+json"})
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", "replace")[:500]
            if err.code in (403, 429) and "rate limit" in body.lower():
                pytest.fail(
                    f"GitHub API rate limit hit for {path} — the SHA-vs-PR check reads the API as the "
                    f"authoritative source and will not be skipped; export GITHUB_TOKEN (or run while "
                    f"gh is authenticated) and re-run. Body: {body}"
                )
            pytest.fail(f"GitHub API HTTP {err.code} for {path}: {body}")
        except (urllib.error.URLError, TimeoutError) as err:  # transient transport blips only
            last = err
            time.sleep(2 * (attempt + 1))
    pytest.fail(f"GitHub API unreachable after 3 attempts for {path}: {last}")


@pytest.mark.fast
def test_every_delivered_slice_is_merged_with_a_full_merge_sha() -> None:
    ledger = _load_ledger()
    problems = []
    for sid in SLICE_IDS:
        entry = ledger["slices"].get(sid)
        if entry is None:
            problems.append(f"{sid}: missing from milestone-status.json slices")
            continue
        if entry.get("status") != "MERGED":
            problems.append(
                f"{sid}: status {entry.get('status')!r} — inboxpilot is delivered (S0–S8 merged); "
                "the resume ledger must record every slice as MERGED"
            )
        if not SHA_RE.fullmatch(entry.get("merge_sha", "")):
            problems.append(f"{sid}: no full 40-hex merge_sha recorded")
    assert not problems, "the ledger disagrees with the delivery:\n" + "\n".join(problems)


@pytest.mark.fast
def test_the_phase_is_a_terminal_delivery_phase() -> None:
    phase = _load_ledger().get("phase")
    assert phase in TERMINAL_PHASES, (
        f"phase {phase!r} is a build-phase record, but every slice is merged — the delivered ledger "
        "carries DELIVERED_PENDING_OWNER until the owner confirms the O rows (issue #157's "
        "unless-branch) and the owner flips it to COMPLETE"
    )


@pytest.mark.fast
def test_every_closed_out_slice_matches_its_github_pr_and_lands_on_main() -> None:
    ledger = _load_ledger()
    slices: dict = ledger["slices"]
    current = ledger["current_slice"]
    problems: list[str] = []
    if current not in slices:
        pytest.fail(f"current_slice {current!r} has no entry in milestone-status.json slices")
    if "pr" not in slices[current]:
        problems.append(f"{current} (the current slice): no pr URL recorded")

    # local checks first (git history; no API cost), then the authoritative
    # GitHub read for every entry that passes them
    api_checked: list[tuple[str, str, str, str]] = []
    for sid, entry in slices.items():
        if sid == current:
            continue
        status = entry.get("status")
        if status != "MERGED":
            problems.append(
                f"{sid}: status {status!r} — every closed-out slice must be MERGED (only the current "
                f"in-flight slice may be {ledger['slices'][current].get('status')!r})"
            )
            continue
        match = PR_RE.search(entry.get("pr", ""))
        if not match:
            problems.append(f"{sid}: MERGED but no pull-request URL recorded")
            continue
        sha = entry.get("merge_sha", "")
        if not SHA_RE.fullmatch(sha):
            problems.append(f"{sid}: MERGED but no full 40-hex merge_sha recorded")
            continue
        if not _is_ancestor(sha, _main_ref()):
            problems.append(f"{sid}: merge_sha {sha} is not an ancestor of {_main_ref()}")
            continue
        api_checked.append((sid, f"{match.group(1)}/{match.group(2)}/pulls/{match.group(3)}", sha, match.group(3)))

    for sid, api_path, sha, pr_number in api_checked:
        data = _github_get_json(f"/repos/{api_path}")
        if data.get("state") != "closed" or not data.get("merged"):
            problems.append(f"{sid}: PR #{pr_number} is not merged on GitHub (state={data.get('state')!r})")
        elif data.get("merge_commit_sha") != sha:
            problems.append(
                f"{sid}: recorded merge_sha {sha} != GitHub's merge commit "
                f"{data.get('merge_commit_sha')} for PR #{pr_number}"
            )
    assert not problems, "the ledger disagrees with git/GitHub:\n" + "\n".join(problems)


@pytest.mark.fast
def test_status_md_agrees_with_the_ledger() -> None:
    ledger = _load_ledger()
    slices: dict = ledger["slices"]
    current = ledger["current_slice"]
    text = _status_md()
    problems: list[str] = []

    for sid in SLICE_IDS:
        sha = slices.get(sid, {}).get("merge_sha", "")
        row = re.search(rf"(?m)^\| {re.escape(sid)} \|.*$", text)
        if not row:
            problems.append(f"status.md: no slice-table row for {sid}")
            continue
        if "MERGED" not in row.group(0):
            problems.append(f"status.md: the {sid} slice-table row does not say MERGED")
        if sha and sha not in row.group(0):
            problems.append(f"status.md: the {sid} slice-table row does not carry the ledger merge_sha {sha}")

    for sid, entry in slices.items():
        if sid == current or not sid.startswith("I"):
            continue
        section = re.search(rf"(?ms)^### {re.escape(sid)}\b.*?(?=^### |\Z)", text)
        if not section:
            problems.append(f"status.md: no section for {sid}")
            continue
        status = re.search(r"(?m)^- \*\*Status:\*\* `([^`]+)`", section.group(0))
        if not status:
            problems.append(f"status.md: the {sid} section has no Status line")
            continue
        if status.group(1) != "MERGED":
            problems.append(f"status.md: the {sid} section says {status.group(1)!r}, the ledger says MERGED")
        sha = entry.get("merge_sha", "")
        if sha and sha not in section.group(0):
            problems.append(f"status.md: the {sid} section does not carry the merge_sha {sha}")

    assert not problems, "docs/status.md disagrees with the ledger:\n" + "\n".join(problems)
