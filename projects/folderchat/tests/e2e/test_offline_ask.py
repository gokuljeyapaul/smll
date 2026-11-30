"""S3 (A16/UC11): after sync, asking works with the network denied.

The socket guard (tests/conftest.py `offline`) refuses ANY socket creation
in-process: whatever runs under it must work with no network. The index is
built first (the "sync"), then both shipped answer paths — the measured
default (passages) and the SLM opt-in — answer entirely under the guard:
local SQLite (FTS5 + vectors), the local pinned embedding model, local
llama.cpp inference. Nothing in the ask path may consult the Hub, and the
embedder now pins the Hub offline flags by default so a hub ping is
impossible even where library code might attempt one.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys

import pytest

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[2]


@pytest.mark.fast
def test_a16_offline_env_posture_by_default():
    """A16: a FRESH process importing the embedder must carry the Hub offline
    flags (setdefault — an explicit operator override still wins). The ask
    path's offline posture is a deliberate guarantee, not an accident of
    what happens to be cached."""
    code = ("import os; import folderchat.embedder; "
            "print(os.environ.get('HF_HUB_OFFLINE'), os.environ.get('TRANSFORMERS_OFFLINE'))")
    r = subprocess.run([sys.executable, "-c", code], cwd=str(PROJECT_ROOT),
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    assert r.stdout.strip() == "1 1", (
        f"the embedder must pin HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE by default; got: {r.stdout!r}"
    )


@pytest.mark.fast
def test_a16_offline_env_posture_respects_explicit_override():
    """A16: the offline default is a setdefault — an operator who explicitly
    configures hub behaviour keeps their configuration."""
    code = ("import os; os.environ['HF_HUB_OFFLINE'] = '0'; import folderchat.embedder; "
            "print(os.environ.get('HF_HUB_OFFLINE'))")
    r = subprocess.run([sys.executable, "-c", code], cwd=str(PROJECT_ROOT),
                       capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "0", r.stdout


def test_a16_ask_passages_mode_offline_after_sync(cli, data_dir, corpus_path, offline, capsys):
    """A16: index the fixture folder first (the sync; network allowed), then the
    SHIPPED DEFAULT ask runs entirely in-process under the socket guard:
    hybrid retrieval, query embedding from the local pinned model, passage
    rendering — no socket may be created anywhere on the path."""
    r = cli(["add", str(corpus_path)], timeout=900)
    assert r.returncode == 0, r.stderr
    from folderchat.cli import main

    rc = main(["ask", "What is the travel reimbursement limit?"])
    out = capsys.readouterr().out
    assert rc == 0, f"the offline ask failed (rc={rc}):\n{out}"
    assert "Key passages:" in out, out
    assert "[1]" in out, out
    assert "(passage mode" in out, out


def test_a16_ask_slm_mode_offline_after_sync(cli, data_dir, corpus_path, offline, capsys, monkeypatch):
    """A16: the SLM opt-in path also answers under the socket guard (local
    llama.cpp inference). Generous accuracy-first budget (the measured-budget
    pattern): the FULL cited answer must land — offline is not a degraded
    mode; it is the only mode the product has. Every inference the app
    performs runs locally on CPU with the pinned weights."""
    r = cli(["add", str(corpus_path)], timeout=900)
    assert r.returncode == 0, r.stderr
    limits_path = data_dir / "limits-a16.yaml"
    limits_path.write_text("answer_timeout_s: 1800\n", encoding="utf-8")
    monkeypatch.setenv("FOLDERCHAT_LIMITS", str(limits_path))
    from folderchat.cli import main

    rc = main(["ask", "--mode", "slm", "What is the travel reimbursement limit?"])
    out = capsys.readouterr().out
    assert rc == 0, f"the offline SLM ask failed (rc={rc}):\n{out}"
    assert "$500" in out, f"the full cited answer is missing under the offline guard:\n{out}"
    assert "[1]" in out, out
