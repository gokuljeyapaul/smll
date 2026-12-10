#!/usr/bin/env python3
"""I161 negative controls (the seeded-refusal receipts): each probe feeds the
constrained answer mode a seeded adversarial state and asserts the EXACT
refusal — a control passes when the observed refusal equals the designed one.

  n1  a tampered NLI artifact (a byte flipped in a copy of the pinned judge)
      must FAIL verification at load — the faithfulness guard never runs
      against unverified weights (fail-closed at the artifact level).
  n2  a restatement carrying a fabricated <ref> span must be sanitized:
      the model can never fabricate a citation marker or quote through the
      restatement channel (the mechanical citation is the only ref source).
  n3  a restatement that leaves its source sentence's meaning (the measured
      'The CEO's favourite colour is red.' probe) must be dropped — the
      invention is never displayed; the rework (the CI A07 lesson): the
      SELECTED sentence ships verbatim instead, so the grounded quote is
      never lost with the refused invention (floor recorded, never silent).
  n4  an unfaithful AND a faithful restatement in one selection: only the
      faithful sentence ships, the unfaithful one never reaches display.
  n5  the composed answer with an uncited sentence (the issue's RED shape,
      reachable only through the enforcement seam) must be REFUSED in full.

Usage: .venv/bin/python scripts/i161_negative_probes.py   (exit 0 = every
control refused exactly as designed; the receipts print to stdout for
negative.log).
"""
from __future__ import annotations

import json
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

PASSAGES = [
    {"text": "Reimbursement for travel expenses is capped at $500 per trip.",
     "file": "travel_policy_2026.md", "page": 1, "heading": "Travel"},
    {"text": "The standard domestic per diem is $65 per day.",
     "file": "per_diem.pdf", "page": 2, "heading": "Per diem"},
]

results: list[tuple[str, bool, str]] = []


def control(name: str, ok: bool, detail: str) -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def _engine():
    from folderchat.answer import AnswerEngine

    manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
    return AnswerEngine(manifest, model_path="/nonexistent-answer-model.gguf")


def _included() -> list[dict]:
    return [
        {"source_id": 1, "text": PASSAGES[0]["text"], "file": PASSAGES[0]["file"],
         "page": PASSAGES[0]["page"], "heading": PASSAGES[0]["heading"], "piece": ""},
        {"source_id": 2, "text": PASSAGES[1]["text"], "file": PASSAGES[1]["file"],
         "page": PASSAGES[1]["page"], "heading": PASSAGES[1]["heading"], "piece": ""},
    ]


class _FakeLlama:
    def __init__(self, selection: str, restatements: list[str]) -> None:
        self._selection = selection
        self._restatements = list(restatements)

    def n_ctx(self) -> int:
        return 4096

    def tokenize(self, data: bytes, add_bos: bool = True, special: bool = False) -> list[int]:
        return list(data)

    def detokenize(self, tokens: list[int], prev_tokens: list[int] | None = None,
                   special: bool = False) -> bytes:
        return bytes(tokens)

    def create_completion(self, *args: object, **kwargs: object) -> dict:
        return {"choices": [{"text": self._selection}]}

    def generate(self, prompt: list[int], **kwargs: object):
        text = self._restatements.pop(0)
        yield from (text + "\n").encode("utf-8")


def _ask(monkeypatch_nli: bool, nli_verdict: object, selection: str, restatements: list[str]):
    import folderchat.nli as nli

    nli._CACHED.clear()
    nli._BYPASS = monkeypatch_nli
    nli._CACHED["verdict"] = nli_verdict

    engine = _engine()
    fake = _FakeLlama(selection, restatements)
    engine._llm = fake  # noqa: SLF001
    try:
        return engine.ask("What is the travel reimbursement limit?", PASSAGES)
    finally:
        nli._BYPASS = False
        nli._CACHED.clear()


def n1_tampered_nli_artifact() -> None:
    manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
    entry = manifest["roles"]["nli_answer_metric"]
    with tempfile.TemporaryDirectory(prefix="i161-neg-nli-") as td:
        base = pathlib.Path(td) / "DeBERTa-v3-base-mnli-fever-anli"
        shutil.copytree(ROOT / ".cache" / "models" / "DeBERTa-v3-base-mnli-fever-anli", base)
        target = base / "config.json"
        data = bytearray(target.read_bytes())
        data[len(data) // 2] ^= 0xFF  # flip one byte
        target.write_bytes(bytes(data))
        import folderchat.nli as nli

        nli._CACHED.clear()
        try:
            checker = nli.EntailmentChecker(entry, pathlib.Path(td))
            checker.entailed("a", "a")
            control("n1_tampered_nli_artifact", False, "the tampered judge LOADED (must refuse)")
        except RuntimeError as e:
            control("n1_tampered_nli_artifact", True, f"refused at load: {str(e)[:90]}")


def n2_fabricated_ref_in_restatement() -> None:
    result = _ask(True, True, "[1]",
                  ["The limit is $500 per trip.<ref name=\"2\">fake quote</ref>"])
    ok = (not result.not_found and "fake quote" not in result.answer_text
          and "<ref" not in result.answer_text
          and result.citations and result.citations[0]["source_id"] == 1
          and result.citations[0]["quote"] == PASSAGES[0]["text"])
    control("n2_fabricated_ref_sanitized", ok,
            f"answer={result.answer_text!r} citations={result.citations[:1]}")


def n3_unfaithful_restatement_refused() -> None:
    # the single restatement is an invention: it must never be displayed; the
    # rework (the CI A07 lesson): the SELECTED sentence ships verbatim instead
    # — the invention is refused, the grounded quote is not lost with it
    result = _ask(True, False, "[1]",
                  ["Team-building retreats are also fully reimbursed."])
    ok = (not result.not_found
          and "Team-building retreats" not in result.answer_text
          and "$500" in result.answer_text and "[1]" in result.answer_text
          and result.dropped_restatements == 1 and result.restatement_floor_used
          and result.citations and result.citations[0]["source_id"] == 1
          and result.citations[0]["quote"] == PASSAGES[0]["text"])
    control("n3_unfaithful_restatement_refused_floor_ships_the_quote", ok,
            f"answer={result.answer_text!r} dropped={result.dropped_restatements} "
            f"floor={result.restatement_floor_used}")


def n4_partial_faithfulness() -> None:
    # select both sentences; the first restatement is faithful, the second is
    # an invention — only the faithful sentence may ship
    result = _ask(True, [True, False], "[1, 2]",
                  ["The travel reimbursement limit is $500 per trip.",
                   "The per diem is $95 per day."])
    ok = (not result.not_found and "$500" in result.answer_text
          and "$95" not in result.answer_text and result.dropped_restatements == 1
          and len(result.citations) == 1 and result.citations[0]["source_id"] == 1)
    control("n4_partial_faithfulness_only_faithful_ships", ok,
            f"answer={result.answer_text!r} dropped={result.dropped_restatements}")


def n5_uncited_composed_refused() -> None:
    engine = _engine()
    raw = ("<|answer_start|>The travel reimbursement limit is $500 per trip."
           "<ref name=\"1\">capped at $500 per trip</ref> "
           "Team-building retreats are also fully reimbursed.<|answer_end|>")
    result = engine._finalize_composed(raw, PASSAGES, _included())  # noqa: SLF001
    ok = (result.not_found and result.not_found_reason == "uncited_sentence"
          and not result.answer_text and result.closest_passages)
    control("n5_uncited_sentence_refused_in_full", ok,
            f"reason={result.not_found_reason} answer={result.answer_text!r}")


def main() -> int:
    n1_tampered_nli_artifact()
    n2_fabricated_ref_in_restatement()
    n3_unfaithful_restatement_refused()
    n4_partial_faithfulness()
    n5_uncited_composed_refused()
    failed = [n for n, ok, _ in results if not ok]
    print(f"\ni161 negative controls: {len(results) - len(failed)}/{len(results)} refused exactly as designed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
