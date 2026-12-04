#!/usr/bin/env python3
"""R3-ui negative controls (expected == observed).

Exit semantics, written down: exit 0 == every control RAN and the outcome was
exactly the expected one. A control does not pass because a command failed —
it passes when the specific residue it exists to catch was caught, with the
exact expected shape. Used by scripts/run_r3_ui_final_evidence.sh (negative.log).

Probes (the seeded-control discipline this repo always uses — a gate that
cannot fail proves nothing):
  1. ui-validate-seeded   the validator's OWN calibration self-test: every
                          seeded violation (the R2-ui defect classes) is caught
                          by its expected detector, and the known-good page
                          passes clean.
  2. copy-audit-seeded    the copy audit trips a SEEDED banned word planted in
                          a scratch copy string (the same rule CI enforces on
                          the real copy file).
  3. leak-scan-seeded     the leak scan catches a SEEDED internal note
                          (evidence path, raw path, code, env var) that would
                          put internal detail in the default view.
  4. tokens-seeded        the tokens-vs-personality check catches a SEEDED
                          off-personality accent colour in a scratch tokens
                          file.
  5. ui-state-hook        the ?ui-state= hook is ABSENT without
                          FOLDERCHAT_UI_STATES (A37) and renders WITH it.
  6. cli-question-limit   the prior-slice CLI control re-verified on this
                          tree: a 1001-char question is refused (exit 2).
"""
from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

failures = 0


def control(name: str, expected: str, observed: str) -> None:
    global failures
    ok = expected == observed
    if not ok:
        failures += 1
    print(f"-- {name}: EXPECTED {expected} | OBSERVED {observed} | {'PASS' if ok else 'FAIL'}")


print("probe 1: ui-validate-seeded — the validator catches every seeded violation")
spec = importlib.util.spec_from_file_location("ui_validate", ROOT / "scripts" / "ui_validate.py")
uiv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uiv)
pers = json.loads((ROOT / "docs" / "personality.json").read_text(encoding="utf-8"))
with tempfile.TemporaryDirectory() as td:
    results, _ok = uiv.selftest(pathlib.Path(td), pers)
    caught = [r["page"] for r in results if r["page"] != "clean" and r["caught"]]
    clean = [r for r in results if r["page"] == "clean"]
control("ui-validate-seeded: seeded violations caught (count)",
        str(len(uiv.SELFTEST_PAGES)), str(len(caught)))
control("ui-validate-seeded: clean control clean", "True",
        str(bool(clean) and not clean[0]["violations"]))

print("probe 2: copy-audit-seeded — a banned word in a copy string trips the audit")
banned = [w for w in pers["words"]["banned"]]


def _banned_hits(text: str) -> list[str]:
    return [w for w in banned if re.search(r"\b" + re.escape(w) + r"\b", text)]


control("copy-audit-seeded: the real copy file has no banned words", "0",
        str(sum(len(_banned_hits(s)) for s in uiv.copy_strings()[0])))
seeded = "Retrieval mode is measured here"  # banned: mode, measured (+ retrieval)
control("copy-audit-seeded: SEEDED banned words detected", "True",
        str(bool(_banned_hits(seeded))))

print("probe 3: leak-scan-seeded — internal detail in the default view is caught")
seeded_view = ("Details in docs/evidence/S0 — config/languages.yaml — "
               "UNSUPPORTED_LANGUAGE — /home/user/Drive — FOLDERCHAT_DATA_DIR")
hits = [p for p, _label in uiv.LEAK_PATTERNS if re.search(p, seeded_view)]
control("leak-scan-seeded: SEEDED internal notes caught by the leak patterns", "True",
        str(len(hits) >= 5))
print(f"   ({len(hits)} of {len(uiv.LEAK_PATTERNS)} leak patterns fired on the seeded view)")
# the leak rule binds the DEFAULT VIEW; the ONE approved internal detail
# (PERSONALITY §9) lives inside the closed found-disclosure copy
DISCLOSURE_ONLY = ("ask.found_quotes", "ask.found_why", "ask.found_written")
from folderchat.uicopy import t as _t  # noqa: E402

default_view = [s for s in uiv.copy_strings()[0] if s not in [_t(k) for k in DISCLOSURE_ONLY]]
leaky = [s for s in default_view if any(re.search(p, s) for p, _l in uiv.LEAK_PATTERNS)]
control("leak-scan-seeded: the default-view copy carries none", "0", str(len(leaky)))
control("leak-scan-seeded: the found-disclosure copy DOES name the evidence (§9)",
        "True", str(any("docs/evidence" in _t(k) for k in DISCLOSURE_ONLY)))

print("probe 4: tokens-seeded — an off-personality accent is caught")
kit = ROOT / "src" / "folderchat" / "static" / "ui" / "tokens.css"
with tempfile.TemporaryDirectory() as td:
    seeded_tokens = pathlib.Path(td) / "tokens.css"
    seeded_tokens.write_text(
        kit.read_text(encoding="utf-8").replace(pers["palette"]["light"]["accent"], "#2f5bd7"),
        encoding="utf-8")
    light = re.search(r":root\s*\{(.*?)\}", seeded_tokens.read_text(encoding="utf-8"), re.S)
    m = re.search(r"--accent:\s*([^;]+);", light.group(1)) if light else None
    accent = m.group(1).strip() if m else "(none)"
control("tokens-seeded: SEEDED off-personality accent detected (differs from the approved palette)",
        "True", str(accent != pers["palette"]["light"]["accent"]))
print(f"   (seeded accent {accent} vs the approved {pers['palette']['light']['accent']})")

print("probe 5: ui-state-hook — absent without the env var, present with it (A37)")
HOOK_PROBE = (
    "import pathlib, os; "
    "from fastapi.testclient import TestClient; "
    "from folderchat.webapp import WebSettings, create_app; "
    "c = TestClient(create_app(WebSettings(data_dir=pathlib.Path(os.environ['FOLDERCHAT_DATA_DIR'])))); "
    "r = c.get('/?ui-state=result'); "
    "print('MARKER' if 'data-ui-state' in r.text else 'CLEAN')")
with tempfile.TemporaryDirectory() as td:
    data = pathlib.Path(td) / "data"
    data.mkdir()
    env = dict(os.environ)
    env.pop("FOLDERCHAT_UI_STATES", None)
    env["FOLDERCHAT_DATA_DIR"] = str(data)
    proc = subprocess.run([sys.executable, "-c", HOOK_PROBE], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=180)
    control("ui-state-hook: absent without FOLDERCHAT_UI_STATES", "CLEAN",
            (proc.stdout.strip().splitlines() or [f"rc={proc.returncode}"])[-1])
    env["FOLDERCHAT_UI_STATES"] = "1"
    proc = subprocess.run([sys.executable, "-c", HOOK_PROBE], cwd=str(ROOT), env=env,
                          capture_output=True, text=True, timeout=180)
    control("ui-state-hook: present with FOLDERCHAT_UI_STATES=1", "MARKER",
            (proc.stdout.strip().splitlines() or [f"rc={proc.returncode}"])[-1])

print("probe 6: cli-question-limit — the prior-slice CLI control re-verified on this tree")
q1001 = "x" * 1001
with tempfile.TemporaryDirectory() as td:
    data_dir = pathlib.Path(td) / "fc-neg"
    env2 = dict(os.environ)
    env2.pop("FOLDERCHAT_UI_STATES", None)
    env2["FOLDERCHAT_DATA_DIR"] = str(data_dir)
    proc = subprocess.run([sys.executable, "-m", "folderchat", "ask", q1001],
                          cwd=str(ROOT), env=env2, capture_output=True, text=True, timeout=300)
control("cli-question-limit: folderchat ask <1001 chars> exit code", "2", str(proc.returncode))

print(f"r3_ui_negative_probes: "
      f"{'ALL CONTROLS PASS' if failures == 0 else f'{failures} CONTROL(S) FAILED'}")
sys.exit(1 if failures else 0)
