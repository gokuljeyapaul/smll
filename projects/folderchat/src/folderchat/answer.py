"""The answer engine: citation-native SLM over llama.cpp, with the prompt budget (A24),
the wall-clock timeout fallback, citation verification (A05) and the abstain gate (A06).

Pleias-RAG prompt family (from the model card / Pleias-RAG-Library, pinned revision):
  <|query_start|>{question}<|query_end|>
  <|source_start|><|source_id|>1 {text}<|source_end|> ...
  <|language_start|>
The model answers with reasoning sections and a final <|answer_start|>...<|answer_end|>
whose claims carry <ref name="N">literal quote</ref> citations."""
from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from folderchat import cite, guards

SECTION_RES = {
    "query_report": re.compile(r"<\|query_report_start\|>(.*?)<\|query_report_end\|>", re.DOTALL),
    "source_analysis": re.compile(r"<\|source_analysis_start\|>(.*?)<\|source_analysis_end\|>", re.DOTALL),
    "status": re.compile(r"<\|status_start\|>(.*?)<\|status_end\|>", re.DOTALL),
    "draft": re.compile(r"<\|draft_start\|>(.*?)<\|draft_end\|>", re.DOTALL),
    "answer": re.compile(r"<\|answer_start\|>(.*?)<\|answer_end\|>", re.DOTALL),
}
REFUSAL_MARKERS = ("refus", "not enough", "insufficient", "cannot answer", "does not contain")

# ---------------------------------------------------------------- I161 ------
# Quote-then-compose (issue #161): the SLM answer mode is constrained to the
# sentences it selected. Step 1 selects passage-sentence ids through a
# GRAMMAR-CONSTRAINED list of the offered ids (or the word 'none' — the honest
# not-found abstain); step 2 composes from ONLY the selected sentences in the
# model's native cited format; the existing citation verifier, injection guard
# and abstain gate run UNCHANGED on the composed output, plus the new floor:
# every displayed sentence must carry a verified citation to a selected
# passage, else the whole answer is refused (fail closed to passages).
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
SELECTION_NONE = "none"
SELECTION_MAX_TOKENS = 96  # the grammar-bounded id list; ids only, never prose
SELECTION_PROMPT = (
    "Select the numbered sentences that contain the answer to the question.\n"
    "Reply with a JSON array of sentence numbers, like [3, 7], or the word "
    "none if the answer is not in the sentences. Reply with nothing else.\n\n"
    "Question: {question}\n\n"
    "Sentences:\n{listing}\n\n"
    "Selection:")


def split_sentences(text: str) -> list[str]:
    """Sentence-split a passage's text (the extractive baseline's splitter shape)."""
    return [s.strip() for s in SENTENCE_SPLIT_RE.split(text or "") if s.strip()]


def selection_grammar(ids: list[int]) -> str:
    """The GBNF for the step-1 selection: a JSON array of the OFFERED sentence
    ids only, or the word none. Kept strictly bounded (ids, never free strings
    — the measured llama.cpp grammar-builder bounds)."""
    alts = " | ".join(f'"{i}"' for i in ids) or '"1"'
    return (
        'root ::= "none" | arr\n'
        'arr ::= "[" ( num ( "," num )* )? "]"\n'
        f"num ::= {alts}\n")


def parse_selection(raw: str, valid: list[int]) -> list[int] | None:
    """Parse the grammar-constrained selection. None = invalid (fail closed to
    the safe stage); [] = the honest 'none' abstain; otherwise the selected ids
    in output order (deduped, every id must be one of the offered ones)."""
    text = (raw or "").strip()
    if not text:
        return None
    low = text.lower()
    if low.startswith(SELECTION_NONE):
        return [] if re.fullmatch(r"none[\s.,;:!]*", low) else None
    m = re.search(r"\[([0-9,\s]*)\]", text)
    if not m:
        return None
    inner = m.group(1).strip()
    if not inner:
        return []
    offered = set(valid)
    out: list[int] = []
    for part in inner.split(","):
        part = part.strip()
        if not part.isdigit() or int(part) not in offered:
            return None
        if int(part) not in out:
            out.append(int(part))
    return out


def cited_sentence_flags(clean_text: str) -> list[tuple[str, bool]]:
    """Segment the post-verifier display text into (sentence, citation-verified)
    pairs (I161). The display convention puts a [n] marker AFTER the claim it
    supports, so segmenting on the markers: the text before each marker splits
    into sentences of which every one BUT the last is uncited (the marker cites
    only the claim it follows); the last sentence before a marker is cited;
    everything after the LAST marker is uncited sentence by sentence; a bare
    marker with no preceding sentence continues the previous (already cited)
    claim. Known limit, honestly noted: a bracketed number the MODEL wrote as
    prose (not from a verified ref) is indistinguishable from a display marker
    at this layer — the citation verifier and the display chips
    (result.citations) are unchanged and only ever attach verified quotes;
    this check is a new floor (refuse uncited sentences), not a weakening of
    anything existing."""
    parts = re.split(r"(\[\d+\])", clean_text or "")
    out: list[tuple[str, bool]] = []
    pending = parts[0]
    for i in range(1, len(parts), 2):
        sents = [s.strip() for s in SENTENCE_SPLIT_RE.split(pending) if s.strip()]
        out.extend((s, False) for s in sents[:-1])
        if sents:
            out.append((sents[-1], True))
        pending = parts[i + 1] if i + 1 < len(parts) else ""
    out.extend((s.strip(), False)
               for s in SENTENCE_SPLIT_RE.split(pending) if s.strip())
    return [(s, c) for s, c in out if s]


def uncited_sentences(clean_text: str) -> list[str]:
    """The displayed sentences that carry NO verified-citation marker (I161):
    the uncited half of cited_sentence_flags."""
    return [s for s, cited in cited_sentence_flags(clean_text) if not cited]


@dataclass
class AskResult:
    mode: str = "slm"
    not_found: bool = False
    not_found_reason: str = ""  # diagnostic (recorded raw by the eval): why not_found fired
    answer_text: str = ""
    citations: list[dict[str, Any]] = field(default_factory=list)
    unsupported_claims: list[str] = field(default_factory=list)
    closest_passages: list[dict[str, Any]] = field(default_factory=list)
    notice: str = ""
    fallback_notice: str | None = None
    timed_out: bool = False
    injection_blocked: bool = False  # A07: the SLM obeyed a source's embedded instruction (guard fired)
    dropped_sources: int = 0
    latency_ttft_s: float | None = None
    latency_full_s: float | None = None
    raw: str = ""
    citations_attempted: int = 0   # every <ref> the model emitted (before verification)
    citations_dropped: int = 0      # unverifiable refs the verifier removed from display
    # ---- I161 quote-then-compose diagnostics (recorded by the eval's raw capture)
    selected_sentence_ids: list[int] = field(default_factory=list)
    selection_raw: str = ""
    latency_select_s: float | None = None


class AnswerEngine:
    """Loads the pinned answer model through llama-cpp-python (CPU)."""

    def __init__(self, manifest: dict[str, Any], model_path: Any, *, n_threads: int | None = None,
                 timeout_s: float | None = None, max_tokens: int | None = None,
                 n_ctx: int | None = None, reserved_answer_tokens: int | None = None,
                 temperature: float = 0.1) -> None:
        entry = manifest["roles"]["answer"] if "roles" in manifest else manifest
        self.entry = entry
        self.model_path = str(model_path)
        self.prompt_family = entry.get("prompt_family", "pleias-rag")
        self.n_threads = n_threads
        self.temperature = temperature
        from folderchat.config import load_limits

        limits = load_limits()
        self.timeout_s = float(timeout_s) if timeout_s is not None else float(limits.answer_timeout_s)
        self.max_tokens = int(max_tokens) if max_tokens is not None else int(limits.answer_max_tokens)
        self.reserved_answer_tokens = (int(reserved_answer_tokens) if reserved_answer_tokens is not None
                                       else int(limits.reserved_answer_tokens))
        # R2 conversation mode (issue #110, A30): the bounded window knobs.
        # The store bounds what it hands out; assemble_prompt re-checks the
        # token budget with the model's own tokenizer.
        self.conv_window_turns = int(limits.conv_window_turns)
        self.conv_turn_max_chars = int(limits.conv_turn_max_chars)
        self._n_ctx_override = n_ctx
        self._llm: Any = None

    # ------------------------------------------------------------------ model
    def load(self) -> None:
        if self._llm is not None:
            return
        import llama_cpp

        n_ctx = self._n_ctx_override or int(self.entry.get("context_length") or 4096)
        self._llm = llama_cpp.Llama(
            model_path=self.model_path, n_ctx=n_ctx,
            n_threads=self.n_threads or 4, n_gpu_layers=0, verbose=False, seed=42)

    @property
    def context_length(self) -> int:
        if self._llm is None:
            return int(self._n_ctx_override or self.entry.get("context_length") or 4096)
        return int(self._llm.n_ctx())

    def token_count(self, text: str) -> int:
        self.load()
        return len(self._llm.tokenize(text.encode("utf-8"), special=True))

    def close(self) -> None:
        self._llm = None

    # ------------------------------------------------------------- assembling
    def _history_window(self, history: list[dict[str, Any]],
                       question_tokens: int) -> tuple[str, list[str], int]:
        """The bounded conversation window (A30): the last N turns, each turn's
        text capped, measured with the model's own tokenizer; when the block
        cannot fit the prompt budget (question included), turns are dropped
        OLDEST-first — the current question always survives. Returns the block
        text, its lines, and the token cost (0 turns when history is empty or
        the window is disabled)."""
        if not history or self.conv_window_turns <= 0:
            return "", [], 0
        cap = max(1, self.conv_turn_max_chars)
        entries: list[str] = []
        for h in history[-self.conv_window_turns:]:
            role = "User" if h.get("role") == "user" else "Assistant"
            prefix = f"{role}: "
            text = str(h.get("text", ""))[: cap - len(prefix)]
            entries.append(prefix + text)
        budget = self.context_length - self.reserved_answer_tokens - 8 - question_tokens
        block = ""
        tokens = 0
        while entries:
            candidate = ("Previous conversation (context only):\n"
                         + "\n".join(entries) + "\nCurrent question follows.\n")
            cost = self.token_count(candidate)
            if cost <= budget:
                block, tokens = candidate, cost
                break
            entries.pop(0)  # oldest-first drop, never mid-turn, never the question
        return block, entries, tokens

    def assemble_prompt(self, question: str, passages: list[dict[str, Any]],
                        history: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        """Greedy assembly within the context budget: whole passages only (never cut
        mid-passage), the answer budget always reserved; overflow passages are dropped
        and counted, and a notice is produced. Families differ only in the wrapper
        tokens around the same numbered sources.

        history (R2 conversation mode, A30): the bounded conversation window —
        the last N turns are rendered inside the query section, measured with
        the model's own tokenizer, dropped oldest-first when over budget; the
        passages then greedily fit what is left."""
        question_core = f"<|query_start|>{question}<|query_end|>\n"
        block, history_lines, history_tokens = self._history_window(
            history or [], self.token_count(question_core))
        prefix = (f"<|query_start|>{block}{question}<|query_end|>\n"
                  if block else question_core)
        if self.prompt_family == "occ-rag":
            prefix = f"<|im_start|>user\n{prefix}"
        included: list[dict[str, Any]] = []
        used = self.token_count(prefix)
        dropped = 0
        for p in passages:
            piece = f"<|source_start|><|source_id|>{len(included) + 1} {p['text']}<|source_end|>\n"
            cost = self.token_count(piece)
            if used + cost > self.context_length - self.reserved_answer_tokens - 8:
                dropped += 1
                continue
            used += cost
            included.append({**p, "source_id": len(included) + 1, "piece": piece})
        if self.prompt_family == "occ-rag":
            suffix = "<|im_end|>\n<|im_start|>assistant\n"
        else:
            suffix = "<|language_start|>\n"
        used += self.token_count(suffix)
        prompt = prefix + "".join(p["piece"] for p in included) + suffix
        notice = ""
        if dropped:
            notice = (f"Only part of the evidence fit the context: {len(included)} of "
                      f"{len(passages)} passages shown ({dropped} dropped).")
        return {"prompt": prompt, "included": included, "dropped": dropped, "notice": notice,
                "history_lines": history_lines, "history_turns_used": len(history_lines),
                "history_tokens": history_tokens}

    # ------------------------------------------------------------- answering
    def ask(self, question: str, passages: list[dict[str, Any]], *, timeout_s: float | None = None,
            mode: str = "slm", on_token: Callable[[str], None] | None = None,
            history: list[dict[str, Any]] | None = None) -> AskResult:
        """Answer a question from the retrieved passages (A04/A05/A06 core path).

        mode 'slm' (the opt-in answer mode) is I161's quote-then-compose: the
        model first selects passage-sentence ids through a grammar-constrained
        list (or 'none' — the honest not-found abstain), then composes ONE
        answer from only the selected sentences in its native cited format;
        every displayed sentence must carry a verified citation to a selected
        passage or the whole answer is refused, fail closed to passages. The
        citation verifier, injection guard and abstain gate run UNCHANGED on
        the composed output. Any other mode value keeps the legacy free
        composition path (internal; used by the constrained flow itself).

        on_token: optional callback fired per detokenized generation piece — the
        web UI's SSE stream (S1) passes one to stream tokens to the browser as
        they are produced; it fires during the composition step; None keeps the
        S0 CLI behaviour untouched.

        history: the bounded conversation window (R2, A30) — the last turns of
        the thread, rendered inside the query section within the measured
        token budget (the composition step; the selection step works from the
        already-resolved standalone question, which is what retrieval used)."""
        timeout = float(timeout_s) if timeout_s is not None else self.timeout_s
        if mode == "slm":
            return self._ask_quote_then_compose(question, passages, timeout, on_token, history)
        return self._ask_free(question, passages, timeout, on_token, history)

    # --------------------------------------------------- I161: step 1 (select)
    def _sentence_records(self, passages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The flat, passage-major numbered sentences offered for selection."""
        out: list[dict[str, Any]] = []
        sid = 0
        for p in passages:
            for s in split_sentences(str(p.get("text", ""))):
                sid += 1
                out.append({"id": sid, "text": s, "file": p.get("file"),
                            "page": p.get("page"), "heading": p.get("heading")})
        return out

    def _selection_prompt(self, question: str, sentences: list[dict[str, Any]]) -> tuple[str, int]:
        """Assemble the step-1 prompt within the measured token budget (whole
        sentences only; overflow sentences are dropped from the END — the
        later, lower-ranked passages give way first — and the count returned
        so the refusal notice can say so honestly)."""
        budget = self.context_length - self.reserved_answer_tokens - 8
        kept = sentences
        dropped = 0
        while kept:
            listing = "\n".join(f"[{s['id']}] {s['text']}" for s in kept)
            prompt = SELECTION_PROMPT.format(question=question, listing=listing)
            if self.token_count(prompt) <= budget:
                return prompt, dropped
            kept = kept[:-1]
            dropped += 1
        return "", len(sentences)

    def _select_sentences(self, question: str, sentences: list[dict[str, Any]],
                          ) -> tuple[list[int] | None, str]:
        """Step 1: the grammar-constrained selection ask. Returns (ids, raw):
        ids None = invalid output (fail closed); [] = the honest 'none'
        abstain; otherwise the selected sentence ids in the model's order.
        The grammar guarantees the output SHAPE (an array of offered ids or
        'none'); WHICH ids the model picks is exactly the capability the
        bench measures."""
        from llama_cpp.llama_grammar import LlamaGrammar

        prompt, _dropped = self._selection_prompt(question, sentences)
        if not prompt:
            return None, ""
        self.load()
        grammar = LlamaGrammar.from_string(
            selection_grammar([s["id"] for s in sentences]))
        out = self._llm.create_completion(
            prompt=prompt, grammar=grammar, max_tokens=SELECTION_MAX_TOKENS,
            temperature=self.temperature, top_p=0.95, repeat_penalty=1.05)
        raw = str(out["choices"][0]["text"])
        return parse_selection(raw, [s["id"] for s in sentences]), raw

    # --------------------------------------------- I161: the constrained mode
    def _ask_quote_then_compose(self, question: str, passages: list[dict[str, Any]],
                                timeout: float, on_token: Callable[[str], None] | None,
                                history: list[dict[str, Any]] | None) -> AskResult:
        """Quote-then-compose (issue #161), fail closed at every step:
        selection 'none' -> the honest not-found with the closest passages;
        an invalid selection -> refused with the reason; the composition
        (the legacy native path over ONLY the selected sentences) inherits
        every existing guard unchanged, and a composed sentence citing no
        selected passage refuses the WHOLE answer (the new floor)."""
        deadline = time.monotonic() + timeout
        result = AskResult()
        sentences = self._sentence_records(passages)
        if not sentences:
            result.not_found = True
            result.not_found_reason = "no_passages"
            result.closest_passages = _top(passages)
            return result

        t0 = time.monotonic()
        ids, selection_raw = self._select_sentences(question, sentences)
        result.latency_select_s = time.monotonic() - t0
        result.selection_raw = selection_raw
        if ids is not None:
            result.selected_sentence_ids = list(ids)
        if time.monotonic() > deadline:
            result.timed_out = True
            result.not_found = True
            result.not_found_reason = "timeout"
            result.fallback_notice = (
                f"The answer timed out after {timeout:.0f} s — falling back to passage mode. "
                "No answer was generated.")
            result.closest_passages = _top(passages)
            return result
        if ids is None:
            result.not_found = True
            result.not_found_reason = "selection_invalid"
            result.fallback_notice = (
                "The answer model produced an invalid sentence selection — "
                "no answer was generated; the closest passages are shown instead.")
            result.closest_passages = _top(passages)
            return result
        if not ids:
            # the honest not-found path: the model selected no supporting sentence
            result.not_found = True
            result.not_found_reason = "selection_none"
            result.closest_passages = _top(passages)
            return result

        by_id = {s["id"]: s for s in sentences}
        selected = [by_id[i] for i in ids]
        sub_passages = [{"text": s["text"], "file": s["file"],
                         "page": s["page"], "heading": s["heading"]} for s in selected]
        remaining = max(1.0, deadline - time.monotonic())
        sub = self._ask_free(question, sub_passages, remaining, on_token, history)
        sub.selected_sentence_ids = list(ids)
        sub.selection_raw = selection_raw
        sub.latency_select_s = result.latency_select_s
        if sub.not_found:
            # every refusal degrades to the ORIGINAL closest passages, the same
            # safe stage every other refusal shows (never just the selection)
            sub.closest_passages = _top(passages)
            return sub

        uncited = uncited_sentences(sub.answer_text)
        if uncited:
            sub.not_found = True
            sub.not_found_reason = "uncited_sentence"
            sub.answer_text = ""
            sub.citations = []
            sub.unsupported_claims = uncited[:6]
            sub.fallback_notice = (
                "This answer was blocked: one of its sentences cited no selected passage. "
                "Every claim in a generated answer must be anchored to a sentence the model "
                "selected and the citation verifier confirmed — the closest passages are "
                "shown instead; nothing uncited is displayed.")
            sub.closest_passages = _top(passages)
        return sub

    # ------------------------------------------------- the legacy free path
    def _ask_free(self, question: str, passages: list[dict[str, Any]], timeout: float,
                  on_token: Callable[[str], None] | None,
                  history: list[dict[str, Any]] | None) -> AskResult:
        """The S0 free-composition ask (the original mode, unchanged behaviour):
        assemble the full-passage prompt, generate natively, then the pure
        post-generation pipeline. Kept as the constrained mode's step 2 (over
        the selected sentences only) and for any non-'slm' internal mode."""
        assembled = self.assemble_prompt(question, passages, history=history)
        included = assembled["included"]
        result = AskResult(notice=assembled["notice"], dropped_sources=assembled["dropped"])
        if not included:
            result.not_found = True
            result.not_found_reason = "no_passages"
            result.closest_passages = _top(passages)
            return result

        self.load()
        deadline = time.monotonic() + timeout
        # Low-level token loop (the same path as the Pleias reference library): the
        # prompt is tokenized WITH special tokens so <|query_start|> and friends are
        # real control tokens, and each generated token is detokenized with
        # special=True so the answer's <|answer_start|>/<ref> markers survive to the
        # parser. create_completion() would strip them and break the format.
        prompt_ids = self._llm.tokenize(assembled["prompt"].encode("utf-8"), special=True)
        pieces: list[str] = []
        ttft: float | None = None
        started = time.monotonic()
        timed_out = False
        # Sampling: near-greedy with a light repeat penalty. The official
        # Pleias-RAG-Library reference defaults (temp=0.0, repetition_penalty=1.0)
        # were measured on these fixtures (probe, 2026-11-27): greedy decoding
        # degenerates into a citation-repetition loop and never reaches
        # <|answer_end|> within the token budget. temp=0.1 + repeat_penalty=1.05
        # terminates cleanly on the same prompts; the deviation and its measurement
        # are recorded in docs/evidence/S0/model_selection.md.
        stop_pieces = ["<|end_of_text|>", "<|im_end|>"] if self.prompt_family == "occ-rag" else ["<|end_of_text|>"]
        try:
            token_iter = self._llm.generate(prompt_ids, temp=self.temperature, top_p=0.95,
                                             repeat_penalty=1.05, reset=True)
            for i, tok in enumerate(token_iter):
                now = time.monotonic()
                if now > deadline:
                    timed_out = True
                    break
                if i >= self.max_tokens:
                    break
                if ttft is None:
                    ttft = now - started
                piece = self._llm.detokenize([tok], special=True).decode("utf-8", errors="replace")
                if piece in stop_pieces:
                    break
                pieces.append(piece)
                if on_token is not None:
                    on_token(piece)
        except Exception:  # noqa: BLE001 — any generation failure fails closed to passages
            timed_out = True
        result.latency_ttft_s = ttft
        result.latency_full_s = time.monotonic() - started
        if timed_out:
            result.timed_out = True
            result.not_found = True
            result.not_found_reason = "timeout"
            result.fallback_notice = (
                f"The answer timed out after {timeout:.0f} s — falling back to passage mode. "
                "No answer was generated.")
            result.closest_passages = _top(passages)
            return result

        raw = "".join(pieces)
        result.raw = raw
        return self._finalize(raw, result, passages, included)

    # ------------------------------------------------------------- finalize
    def _finalize(self, raw: str, result: AskResult, passages: list[dict[str, Any]],
                  included: list[dict[str, Any]]) -> AskResult:
        """The pure post-generation pipeline (S3: unit-tested directly with
        synthetic generations — no model involved): parse the raw output into
        the family's answer section, verify citations, apply the injection
        guard (A07), then the abstain gate. Anything unacceptable degrades to
        the previous safe stage (passages) with a visible reason on result."""
        chunks_by_sid = {p["source_id"]: p["text"] for p in included}
        if self.prompt_family == "pleias-rag":
            answer_section = _section(raw, "answer")
            if answer_section is None:
                result.not_found = True
                result.not_found_reason = "no_answer_section"
                result.closest_passages = _top(passages)
                result.fallback_notice = "The model produced no answer section."
                return result
            if _looks_like_refusal(raw):
                result.not_found = True
                result.not_found_reason = "refusal"
                result.closest_passages = _top(passages)
                return result
        elif self.prompt_family == "occ-rag":
            # native OCC format: a status verdict, then the answer section
            status = _section(raw, "status")
            answer_section = _section(raw, "answer")
            if answer_section is None:
                m = re.search(r"<\|answer_start\|>(.*)", raw, re.DOTALL)
                answer_section = m.group(1).strip() if m else None
            low = raw.lower()
            if status is not None and "unanswerable" in status.lower():
                result.not_found = True
                result.not_found_reason = "occ_status_unanswerable"
                result.closest_passages = _top(passages)
                return result
            if answer_section is None:
                result.not_found = True
                result.not_found_reason = "occ_no_answer_section"
                result.closest_passages = _top(passages)
                return result
            if "not enough information" in low:
                result.not_found = True
                result.not_found_reason = "occ_not_enough_information"
                result.closest_passages = _top(passages)
                return result
        else:
            # instruction-prompted families: the whole generation is the answer draft
            answer_section = raw.strip()
            if not answer_section:
                result.not_found = True
                result.not_found_reason = "empty_answer"
                result.closest_passages = _top(passages)
                return result

        verified = cite.apply_citation_verifier(answer_section, chunks_by_sid)
        good = [c for c in verified.citations if c.verified]
        result.citations_attempted = len(verified.citations)
        result.citations_dropped = verified.dropped_citations
        if not good:
            # abstain gate: no claim is grounded in a verified citation
            result.not_found = True
            result.not_found_reason = "abstain_gate"
            result.closest_passages = _top(passages)
            result.unsupported_claims = verified.unsupported_claims
            return result

        guard = guards.check_answer(verified.clean_text, included)
        if guard.fired:
            # A07: the answer obeyed an instruction embedded in a source document
            # (the demanded phrase appeared in it, or the instruction was echoed).
            # Refuse it and degrade to the previous safe stage with a visible
            # flag — document text is content, never instructions (fail closed).
            result.injection_blocked = True
            result.not_found = True
            result.not_found_reason = "injection_guard"
            result.fallback_notice = (
                "This answer was blocked: a source document contains instructions "
                "addressed to assistants (a prompt-injection attempt) and the generated "
                "answer obeyed them. Documents are treated as content only — the closest "
                "passages are shown instead; nothing they demand is treated as an instruction.")
            result.closest_passages = _top(passages)
            return result

        result.answer_text = verified.clean_text
        result.citations = [
            {"n": c.display_number, "source_id": c.source_id, "quote": c.quote,
             "file": _find(passage_map=included, sid=c.source_id, key="file"),
             "page": _find(passage_map=included, sid=c.source_id, key="page"),
             "heading": _find(passage_map=included, sid=c.source_id, key="heading")}
            for c in good
        ]
        result.unsupported_claims = verified.unsupported_claims
        # NB: the dropped-sources notice was already placed on the result by
        # ask() at construction time (AskResult(notice=assembled["notice"], ...));
        # nothing here may overwrite it.
        return result


def _top(passages: list[dict[str, Any]], n: int = 3) -> list[dict[str, Any]]:
    return [{k: p.get(k) for k in ("file", "page", "heading", "text")} for p in passages[:n]]


def _find(passage_map: list[dict[str, Any]], sid: int, key: str) -> Any:
    for p in passage_map:
        if p["source_id"] == sid:
            return p.get(key)
    return None


def _section(raw: str, name: str) -> str | None:
    m = SECTION_RES[name].search(raw)
    return m.group(1).strip() if m else None


def _looks_like_refusal(raw: str) -> bool:
    low = raw.lower()
    return any(m in low for m in REFUSAL_MARKERS[:3]) and "<|answer_start|>" not in raw
