"""A30 real-model controls (the A24 precedent: prompt-budget assertions with
the pinned model's own tokenizer): the SLM conversation window is BOUNDED —
the assembled conversational prompt fits the context with the answer budget
reserved, carries at most the last N turns, drops oldest-first when over
budget, and caps each turn's text; the measured window is recorded.

Real model inference path (loads the pinned weights); no stubs.
"""
from __future__ import annotations


def _history(n: int, chars: int) -> list[dict[str, str]]:
    return [{"role": "user" if i % 2 == 0 else "assistant",
             "text": f"turn {i} " + "y" * chars} for i in range(n)]


def test_a30_conversational_prompt_fits_the_measured_budget(load_engine, corpus_path):
    engine = load_engine()
    from folderchat.config import load_limits

    limits = load_limits()
    passages = [
        {"chunk_id": 1, "file": "travel_policy_2026.md", "page": 1, "heading": "",
         "text": "Reimbursement for travel expenses is capped at $500 per trip. " * 40},
    ] * limits.prompt_source_count
    history = _history(24, 4000)  # far more than the window allows
    assembled = engine.assemble_prompt("What is the travel reimbursement limit?",
                                        passages, history=history)
    budget = engine.token_count(assembled["prompt"]) + engine.reserved_answer_tokens
    assert budget <= engine.context_length, \
        f"the conversational prompt {budget} exceeds the model context {engine.context_length}"
    # the window itself is bounded to the configured N turns
    assert 0 < assembled["history_turns_used"] <= limits.conv_window_turns, \
        f"window must carry at most N={limits.conv_window_turns} turns, " \
        f"got {assembled['history_turns_used']}"
    assert assembled["history_tokens"] > 0, "the window must actually be present and measured"
    # and every included turn is capped
    for line in assembled["history_lines"]:
        assert len(line) <= limits.conv_turn_max_chars, \
            f"a windowed turn exceeds the per-turn cap: {len(line)} chars"


def test_a30_window_drops_oldest_turns_first_and_keeps_the_question(load_engine):
    """A tiny context forces the window to shrink: the current question always
    survives and turns are dropped oldest-first (never mid-turn)."""
    engine = load_engine(reserved_answer_tokens=64, n_ctx=256)
    history = _history(30, 120)
    assembled = engine.assemble_prompt("What is the travel reimbursement limit?",
                                       [{"chunk_id": 1, "file": "a.md", "page": 1,
                                         "heading": "", "text": "x " * 50}],
                                       history=history)
    assert "What is the travel reimbursement limit?" in assembled["prompt"], \
        "the current question must never be dropped from the prompt"
    assert 1 <= assembled["history_turns_used"] < len(history), \
        "the tiny budget must force the window to drop turns"
    joined = "\n".join(assembled["history_lines"])
    assert "turn 29" in joined, "the NEWEST turn must survive the drop"
    assert "turn 0 " not in joined, "the OLDEST turn must be dropped first"
