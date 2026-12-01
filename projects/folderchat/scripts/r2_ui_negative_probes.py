#!/usr/bin/env python3
"""R2-ui negative controls (expected == observed).

Exit semantics, written down: exit 0 == every control RAN and the outcome was
exactly the expected one. A control does not pass because a command failed —
it passes when the specific residue it exists to catch was caught, with the
exact expected shape. Used by scripts/run_r2_ui_final_evidence.sh (negative.log).

Probes:
  1. static-zero-remote   the UI static layer (app.css/app.js) references no
                          remote origin (the A18 posture) — and the SEEDED
                          control (a scratch asset with a CDN reference)
                          trips the same detector, so the probe can fail.
  2. empty-state-server   the designed empty state renders on a fresh
                          conversation and is OMITTED server-side when a
                          thread restores with turns (a restored thread never
                          shows it).
  3. theme-tokens         the dark token block genuinely differs from light
                          (the two themes are separate systems, not a filter).
  4. cli-question-limit   the prior-slice CLI control re-verified on this
                          tree: a 1001-char question is refused (exit 2).
"""
from __future__ import annotations

import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

failures = 0
REMOTE_RE = re.compile(r"https?://")


def control(name: str, expected: str, observed: str) -> None:
    global failures
    ok = expected == observed
    if not ok:
        failures += 1
    print(f"-- {name}: EXPECTED {expected} | OBSERVED {observed} | {'PASS' if ok else 'FAIL'}")


print("probe 1: static-zero-remote — the UI static layer loads no remote resource;"
      " the detector trips a seeded CDN reference")
static = ROOT / "src" / "folderchat" / "static"
hits = {p.name: REMOTE_RE.findall(p.read_text(encoding="utf-8"))
        for p in (static / "app.css", static / "app.js")}
control("static-zero-remote: remote references in app.css", "[]", str(hits["app.css"]))
control("static-zero-remote: remote references in app.js", "[]", str(hits["app.js"]))
with tempfile.TemporaryDirectory() as td:
    seeded = pathlib.Path(td) / "seeded.css"
    seeded.write_text("body { background: url(https://cdn.example.net/bg.png); }\n",
                     encoding="utf-8")
    control("static-zero-remote: SEEDED CDN reference caught by the same detector",
            "True", str(bool(REMOTE_RE.findall(seeded.read_text(encoding="utf-8")))))

print("probe 2: empty-state-server — fresh shows it, restored omits it")
from folderchat import webapp  # noqa: E402

fresh = webapp._conv_root_html()
control("empty-state-server: fresh conversation carries #thread-empty",
        "True", str('id="thread-empty"' in fresh))
from folderchat.conversation import Conversation, Turn  # noqa: E402

conv = Conversation(session_id="negprobe")
conv.turns.append(Turn(role="user", text="q1", resolved="q1"))
restored_html = webapp._conv_root_html(restored=webapp._restored_thread(conv))
control("empty-state-server: restored thread omits #thread-empty",
        "False", str('id="thread-empty"' in restored_html))
control("empty-state-server: restored thread still renders the turn",
        "True", str("q1" in restored_html))

print("probe 3: theme-tokens — light and dark are genuinely different systems")
css = (static / "app.css").read_text(encoding="utf-8")
light = re.search(r":root\s*\{(.*?)\}", css, re.S)
dark = re.search(r':root\[data-theme="dark"\]\s*\{(.*?)\}', css, re.S)


def token(block: re.Match[str] | None, var: str) -> str:
    if block is None:
        return ""
    m = re.search(var + r":\s*([^;]+);", block.group(1))
    return m.group(1).strip() if m else ""


control("theme-tokens: both blocks exist", "True", str(bool(light and dark)))
control("theme-tokens: --bg differs", "True",
        str(token(light, "--bg") != token(dark, "--bg")))
control("theme-tokens: --ink differs", "True",
        str(token(light, "--ink") != token(dark, "--ink")))

print("probe 4: cli-question-limit — the prior-slice CLI control re-verified on this tree")
q1001 = "x" * 1001
with tempfile.TemporaryDirectory() as td:
    data_dir = pathlib.Path(td) / "fc-neg"
    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data_dir)
    proc = subprocess.run([sys.executable, "-m", "folderchat", "ask", q1001],
                          cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=300)
control("cli-question-limit: folderchat ask <1001 chars> exit code", "2", str(proc.returncode))

print(f"r2_ui_negative_probes: {'ALL CONTROLS PASS' if failures == 0 else f'{failures} CONTROL(S) FAILED'}")
sys.exit(1 if failures else 0)
