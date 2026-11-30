#!/usr/bin/env python3
"""S4 negative controls (expected == observed).

Every probe drives the REAL product surface and asserts the language gate and
its config validation bite. Exit semantics, written down: exit 0 == every
control RAN, TRIPPED exactly as expected, and the app caught it. A control does
not pass because a command failed — it passes when the failure it exists to
catch was caught, with the exact expected shape. Used by
scripts/run_s4_final_evidence.sh (negative.log).

Probes:
  1. enabled-without-pass    a languages.yaml claiming enabled: true for a
                             language whose recorded verdict is 'fail' is
                             REFUSED at startup (ConfigError, exit 2) — a
                             language the pinned components have not passed
                             their eval for is never silently attempted.
  2. enabled-no-evidence    enabled: true with a verdict 'pass' whose evidence
                             file does not exist is refused (exit 2).
  3. bad-schema             a language with no detection data is refused
                             (exit 2) — config is validated by a schema.
  4. unsupported-ask        a CLI ask in a configured-but-failing language gets
                             the UNSUPPORTED_LANGUAGE notice + keyword results,
                             exit 0 (the app never goes silent).
  5. unsupported-slm-ask    the same ask with --mode slm is still refused to
                             the notice + passages (no SLM attempt, no SLM
                             load time — the model is never run for it).
  6. enabled-ask-no-notice a CLI ask in an enabled language carries no
                             UNSUPPORTED_LANGUAGE notice (the gate does not
                             over-refuse).
"""
from __future__ import annotations

import json
import pathlib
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


def _run_cli(data_dir: pathlib.Path, args: list[str], env_extra: dict[str, str] | None = None,
             timeout: int = 420) -> subprocess.CompletedProcess:
    import os

    env = dict(os.environ)
    env["FOLDERCHAT_DATA_DIR"] = str(data_dir)
    if env_extra:
        env.update(env_extra)
    return subprocess.run([sys.executable, "-m", "folderchat", *args], cwd=str(ROOT),
                           env=env, capture_output=True, text=True, timeout=timeout)


def _first_answerable(path: pathlib.Path) -> dict:
    for line in path.read_text(encoding="utf-8").splitlines():
        doc = json.loads(line)
        if doc["type"] == "answerable":
            return doc
    raise AssertionError(path)


def main() -> int:
    from folderchat.config import load_languages

    langs = load_languages()
    failing = [c for c, e in langs.languages.items()
               if not e["enabled"] and e["eval"]["verdict"] == "fail"]
    enabled = [c for c, e in langs.languages.items() if e["enabled"]]
    if not failing or not enabled:
        print("PRECONDITION FAILED: the config must carry a measured-failing language "
              "and at least one enabled language")
        return 1
    fail_code = failing[0]
    ok_code = enabled[0]
    qa_by_code = {"es": ROOT / "fixtures" / "qa_es.jsonl",
                  "ja": ROOT / "fixtures" / "qa_ja.jsonl",
                  "en": ROOT / "fixtures" / "qa.jsonl"}
    fail_q = _first_answerable(qa_by_code[fail_code])
    ok_q = _first_answerable(qa_by_code[ok_code])

    # ---- 1/2/3: the config schema refuses dishonest enablement at startup ----
    with tempfile.TemporaryDirectory(prefix="s4-neg-") as td:
        tmp = pathlib.Path(td)
        good_eval = ("set: fixtures/qa.jsonl, corpus: fixtures/corpus, "
                     "verdict: fail, evidence: docs/evidence/S4/eval/ja.json")
        cases = {
            "enabled-without-pass": (
                f"default: en\nlanguages:\n  xx:\n    name: Test\n    enabled: true\n"
                f"    eval: {{{good_eval}}}\n    detection: {{script: latin, stopwords: [the]}}\n"),
            "enabled-no-evidence": (
                "default: en\nlanguages:\n  xx:\n    name: Test\n    enabled: true\n"
                "    eval: {set: fixtures/qa.jsonl, corpus: fixtures/corpus, verdict: pass,"
                " evidence: docs/evidence/S4/eval/missing.json}\n"
                "    detection: {script: latin, stopwords: [the]}\n"),
            "bad-schema": (
                "default: en\nlanguages:\n  xx:\n    name: Test\n    enabled: false\n"
                "    eval: {set: fixtures/qa.jsonl, corpus: fixtures/corpus, verdict: fail,"
                " evidence: docs/evidence/S4/eval/ja.json}\n    detection: {script: latin}\n"),
        }
        for name, body in cases.items():
            yml = tmp / f"{name}.yaml"
            yml.write_text(body, encoding="utf-8")
            data_dir = tmp / f"data-{name}"
            data_dir.mkdir()
            r = _run_cli(data_dir, ["languages"], {"FOLDERCHAT_LANGUAGES": str(yml)}, timeout=120)
            control(name, "exit=2", f"exit={r.returncode}")

    # ---- 4/5: the gate refuses unsupported asks with notice + keyword results
    with tempfile.TemporaryDirectory(prefix="s4-neg-ask-") as td:
        data_dir = pathlib.Path(td) / "data"
        corpus = str(langs.languages[fail_code]["eval"]["corpus"])
        r = _run_cli(data_dir, ["add", corpus])
        assert r.returncode == 0, r.stderr
        r = _run_cli(data_dir, ["ask", fail_q["question"]])
        observed = (f"exit={r.returncode} notice={'UNSUPPORTED_LANGUAGE' in r.stdout} "
                    f"keywords={'Key passages' in r.stdout or 'Closest passages' in r.stdout}")
        control("unsupported-ask", "exit=0 notice=True keywords=True", observed)
        r = _run_cli(data_dir, ["ask", fail_q["question"], "--mode", "slm"])
        observed = (f"exit={r.returncode} notice={'UNSUPPORTED_LANGUAGE' in r.stdout} "
                    f"forced={'no generated answer was attempted' in r.stdout}")
        control("unsupported-slm-ask", "exit=0 notice=True forced=True", observed)

    # ---- 6: an enabled language is answered without the refusal notice -------
    with tempfile.TemporaryDirectory(prefix="s4-neg-ok-") as td:
        data_dir = pathlib.Path(td) / "data"
        corpus = str(langs.languages[ok_code]["eval"]["corpus"])
        r = _run_cli(data_dir, ["add", corpus])
        assert r.returncode == 0, r.stderr
        r = _run_cli(data_dir, ["ask", ok_q["question"]])
        observed = f"exit={r.returncode} notice={'UNSUPPORTED_LANGUAGE' in r.stdout}"
        control("enabled-ask-no-notice", "exit=0 notice=False", observed)

    print(f"negative controls: {failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
