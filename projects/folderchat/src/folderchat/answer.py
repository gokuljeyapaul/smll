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
# Step 2 (issue #161: "it writes ONE SHORT SENTENCE per selected id"): a tiny
# plain-instruction restatement ask per selected sentence. MEASURED (the
# 2026-12-10 probe): the native free composition over the selected sentences
# produces a verbose multi-sentence answer whose uncited preamble sentences
# the cited-every-sentence floor must refuse (the smoke: the travel question
# refused 'uncited_sentence'), while this restatement ask yields one short
# correct sentence per id (exact copies, key-span fragments). Each restated
# sentence keeps ITS citation mechanically (the quote is the selected sentence
# itself, verbatim in its chunk by construction) and must be ENTAILED by the
# sentence it claims to restate (folderchat.nli — the measured anti-
# hallucination check: the probe's "The CEO's favourite colour is red."
# restating a printer rule reads neutral and is refused; the faithful
# paraphrases read entailment).
RESTATEMENT_PROMPT = (
    "Question: {question}\n"
    "Sentence: {sentence}\n"
    "Write one short sentence that answers the question, saying only what the sentence says.\n"
    "Answer:")
RESTATEMENT_MAX_TOKENS = 80
RESTATEMENT_MAX_CHARS = 240
_CONTROL_RE = re.compile(r"<ref[^>]*>.*?</ref>|</?ref[^>]*>|<\|[^<>|]*\|>", re.DOTALL)
_WORDCHAR_RE = re.compile(r"[A-Za-z0-9]")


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
    # ---- I161 diagnostics (recorded by the eval's raw capture)
    selected_sentence_ids: list[int] = field(default_factory=list)
    selection_raw: str = ""
    latency_select_s: float | None = None
    dropped_restatements: int = 0   # selected ids whose restatement was invalid or unfaithful
    restatement_floor_used: bool = False  # every restatement dropped: the selected sentences shipped verbatim
    restate_raws: list[str] = field(default_factory=list)  # every raw restatement attempt (diagnostics)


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
    def _sentence_records(self, passages: list[dict[str, Any]],
                          question: str = "") -> list[dict[str, Any]]:
        """The numbered sentences offered for selection, in OFFER order.
        I161's measured cascade: when a question is given the offer is ORDERED
        by the deterministic extractive rank (the shipped passages mode's own
        sentence scoring, folderchat.baseline.sentence_scores) and the OFFERED
        ids are the ORDINALS of that order (1 = the rank-best sentence) —
        measured (probe 2026-12-10), the pinned 1.2B's grammar-constrained
        selection is a smallest-id bias regardless of listing order (it picks
        '[1]' whether or not the rank-best is listed first), so the ids it is
        offered are the rank order itself and its bias lands on the strongest
        deterministic candidate. The records keep the TRUE passage-sentence
        identity (text/file/page/heading) for the composition and citations;
        the user never sees the ordinal ids (display markers are per-answer)."""
        from folderchat.baseline import sentence_scores

        flat: list[dict[str, Any]] = []
        sid = 0
        for p in passages:
            for s in split_sentences(str(p.get("text", ""))):
                sid += 1
                flat.append({"id": sid, "text": s, "file": p.get("file"),
                             "page": p.get("page"), "heading": p.get("heading")})
        if not question or not flat:
            for n, r in enumerate(flat, 1):
                r["offer_id"] = n
            return flat
        scores = {s: score for score, s in
                   sentence_scores(question, [str(p.get("text", "")) for p in passages])}
        ordered = sorted(flat, key=lambda r: -scores.get(str(r["text"]), 0.0))
        for n, r in enumerate(ordered, 1):
            r["offer_id"] = n
        return ordered

    def _extractive_floor_ids(self, question: str, sentences: list[dict[str, Any]],
                              m: int = 3) -> list[int]:
        """The deterministic selection floor: the top-m OFFER ordinals (the
        offer is rank-ordered, so the floor is 1..m) — the previous safe stage
        the constrained mode falls back to when the model's own selection
        fails. Empty when no offered sentence shares a question term. Mirrors
        the shipped passages mode's max_sentences."""
        from folderchat.baseline import sentence_scores

        texts = [str(r["text"]) for r in sentences]
        scores = {s: score for score, s in sentence_scores(question, texts)}
        positive = [r for r in sentences if scores.get(str(r["text"]), 0.0) > 0]
        return [r["offer_id"] for r in positive[:m]]

    def _selection_prompt(self, question: str, sentences: list[dict[str, Any]]) -> tuple[str, int]:
        """Assemble the step-1 prompt within the measured token budget (whole
        sentences only; overflow sentences are dropped from the END — the
        later, lower-ranked passages give way first — and the count returned
        so the refusal notice can say so honestly)."""
        budget = self.context_length - self.reserved_answer_tokens - 8
        kept = sentences
        dropped = 0
        while kept:
            listing = "\n".join(f"[{s['offer_id']}] {s['text']}" for s in kept)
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
        bench measures. MEASURED (the 2026-12-10 probe): a few-shot selection
        prompt teaching the 'none' answer collapses every question —
        answerable ones too — to 'none'; the plain instruction keeps the
        answerable selections correct, so the plain prompt ships and the
        abstention quality is whatever the bench measures."""
        from llama_cpp.llama_grammar import LlamaGrammar

        prompt, _dropped = self._selection_prompt(question, sentences)
        if not prompt:
            return None, ""
        self.load()
        offered = [s["offer_id"] for s in sentences]
        grammar = LlamaGrammar.from_string(selection_grammar(offered))
        out = self._llm.create_completion(
            prompt=prompt, grammar=grammar, max_tokens=SELECTION_MAX_TOKENS,
            temperature=self.temperature, top_p=0.95, repeat_penalty=1.05)
        raw = str(out["choices"][0]["text"])
        return parse_selection(raw, offered), raw

    # --------------------------------------------- I161: step 2 (restate+compose)
    def _generate_text(self, prompt: str, max_tokens: int, stop: list[str],
                       on_token: Callable[[str], None] | None,
                       deadline: float) -> tuple[str, float | None]:
        """One plain-text generation through the engine's low-level loop (the
        same sampling as the native path: temp 0.1, top_p 0.95, repeat_penalty
        1.05, near-greedy). Returns (text, ttft) — text empty on timeout."""
        self.load()
        prompt_ids = self._llm.tokenize(prompt.encode("utf-8"), special=True)
        pieces: list[str] = []
        ttft: float | None = None
        started = time.monotonic()
        try:
            token_iter = self._llm.generate(prompt_ids, temp=self.temperature, top_p=0.95,
                                             repeat_penalty=1.05, reset=True)
            for i, tok in enumerate(token_iter):
                if time.monotonic() > deadline or i >= max_tokens:
                    break
                if ttft is None:
                    ttft = time.monotonic() - started
                piece = self._llm.detokenize([tok], special=True).decode("utf-8", errors="replace")
                if piece in stop:
                    break
                pieces.append(piece)
                if on_token is not None:
                    on_token(piece)
        except Exception:  # noqa: BLE001 — any generation failure fails closed
            return "", ttft
        return "".join(pieces), ttft

    def _restate_sentence(self, question: str, sentence: str,
                          on_token: Callable[[str], None] | None,
                          deadline: float) -> tuple[str, str, float | None]:
        """One restatement ask for one selected sentence (step 2, per id).
        Returns (raw, validated_text, ttft) — the validated text empty when
        the restatement is unusable (the caller drops the id; the raw is the
        recorded diagnostic). The generation is NOT stopped on newlines
        (MEASURED: the model often opens with a leading newline, and a
        newline stop killed the generation before any text — the smoke runs
        returned empty restatements); the FIRST NON-EMPTY LINE is the
        restatement, bounded by max_tokens. Validation (the product's own
        bounds, looser than any grammar): no control tokens, at most
        RESTATEMENT_MAX_CHARS, at least a word character, and a complete
        sentence (terminal punctuation)."""
        prompt = RESTATEMENT_PROMPT.format(question=question, sentence=sentence)
        raw, ttft = self._generate_text(prompt, RESTATEMENT_MAX_TOKENS,
                                        ["<|end_of_text|>"], on_token, deadline)
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        candidate = _CONTROL_RE.sub("", lines[0]).strip() if lines else ""
        text = re.sub(r"\s+", " ", candidate).strip()
        if (not text or len(text) > RESTATEMENT_MAX_CHARS
                or not _WORDCHAR_RE.search(text) or text[-1] not in ".!?"):
            return raw[:RESTATEMENT_MAX_CHARS], "", ttft
        return raw[:RESTATEMENT_MAX_CHARS], text, ttft

    # --------------------------------------------- I161: the constrained mode
    def _ask_quote_then_compose(self, question: str, passages: list[dict[str, Any]],
                                timeout: float, on_token: Callable[[str], None] | None,
                                history: list[dict[str, Any]] | None) -> AskResult:
        """Quote-then-compose (issue #161), fail closed at every step:
        selection 'none' -> the honest not-found with the closest passages;
        an invalid selection -> refused with the reason; per selected id the
        model restates the sentence in ONE SHORT SENTENCE which must be
        ENTAILED by that sentence (folderchat.nli — a restatement that leaves
        its source's meaning is an invention and is dropped); each kept
        sentence keeps ITS citation (the quote is the selected sentence
        itself); the composed answer runs through the UNCHANGED post-
        generation pipeline (citation verifier -> injection guard -> abstain
        gate) plus the cited-every-sentence floor. history is accepted and
        ignored here, disclosed: the A27 resolver already rewrote the follow-up
        into a standalone question before retrieval, and the restatement is
        grounded by the sentence it restates — the bounded-window machinery
        stays shipped (and asserted) on the legacy free path."""
        deadline = time.monotonic() + timeout
        flow_start = time.monotonic()
        result = AskResult()
        sentences = self._sentence_records(passages, question)
        if not sentences:
            result.not_found = True
            result.not_found_reason = "no_passages"
            result.closest_passages = _top(passages)
            return result

        t0 = time.monotonic()
        ids, selection_raw = self._select_sentences(question, sentences)
        result.latency_select_s = time.monotonic() - t0
        result.selection_raw = selection_raw
        if time.monotonic() > deadline:
            result.timed_out = True
            result.not_found = True
            result.not_found_reason = "timeout"
            result.fallback_notice = (
                f"The answer timed out after {timeout:.0f} s — falling back to passage mode. "
                "No answer was generated.")
            result.closest_passages = _top(passages)
            return result
        # the measured cascade floor: the model's own selection measured as
        # positional noise (probe 2026-12-10), so an empty/invalid/'none'
        # selection on a question the deterministic extractive rank CAN
        # answer falls back to the rank's top sentences — the same
        # fail-closed-to-the-previous-safe-stage rule as every other path;
        # 'none' still abstains honestly when no offered sentence shares a
        # question term. The fallback is recorded, never silent.
        selection_source = "model"
        floor_ids = self._extractive_floor_ids(question, sentences)
        if ids is not None and not ids and floor_ids:
            ids = floor_ids
            selection_source = "extractive_floor"
        if ids is None:
            if floor_ids:
                ids = floor_ids
                selection_source = "extractive_floor"
            else:
                result.not_found = True
                result.not_found_reason = "selection_invalid"
                result.fallback_notice = (
                    "The answer model produced an invalid sentence selection — "
                    "no answer was generated; the closest passages are shown instead.")
                result.closest_passages = _top(passages)
                return result
        if not ids:
            # the honest not-found path: neither the model nor the extractive
            # rank found a supporting sentence
            result.not_found = True
            result.not_found_reason = "selection_none"
            result.closest_passages = _top(passages)
            return result
        result.selected_sentence_ids = [s["id"] for s in sentences if s["offer_id"] in ids]
        result.selection_raw = f"{selection_raw} [{selection_source}]" if selection_raw else selection_source

        from folderchat import nli

        by_id = {s["offer_id"]: s for s in sentences}
        kept: list[tuple[dict[str, Any], str]] = []
        unfaithful = invalid = 0
        ttft: float | None = None
        for sid in ids:
            if time.monotonic() > deadline:
                break  # the remaining ids are dropped; the kept ones still answer
            s = by_id[sid]
            raw_restate, text, t = self._restate_sentence(question, str(s["text"]),
                                                          on_token, deadline)
            if ttft is None and t is not None:
                ttft = t
            result.restate_raws.append(raw_restate)
            if not text:
                invalid += 1
                continue
            if not nli.restatement_is_faithful(str(s["text"]), text):
                unfaithful += 1
                continue
            kept.append((s, text))
        result.dropped_restatements = invalid + unfaithful
        if not kept:
            result.latency_ttft_s = ttft
            if time.monotonic() > deadline:
                result.timed_out = True
                result.not_found = True
                result.not_found_reason = "timeout"
                result.fallback_notice = (
                    f"The answer timed out after {timeout:.0f} s — falling back to passage mode. "
                    "No answer was generated.")
                result.closest_passages = _top(passages)
                return result
            # I161 rework (the CI A07 lesson, 2026-12-10): the selected
            # sentences ARE the quotes — quote-then-compose's ground truth.
            # A restatement is polish and must never be the single point of
            # failure: when EVERY restatement is dropped (unfaithful or
            # unusable), the SELECTED sentences ship verbatim with their
            # mechanical citations through the UNCHANGED pipeline (citation
            # verifier -> injection guard -> abstain gate -> the
            # cited-every-sentence floor). Grounded by construction, never
            # fabricated, the dropped invention never displayed — and the
            # floor is recorded in the diagnostics (restatement_floor_used),
            # never silent. The honest abstain is untouched: a 'none'
            # selection still returns not-found.
            kept = [(by_id[sid], str(by_id[sid]["text"])) for sid in ids]
            result.restatement_floor_used = True

        included: list[dict[str, Any]] = []
        parts: list[str] = []
        for n, (s, text) in enumerate(kept, 1):
            included.append({"source_id": n, "text": s["text"], "file": s.get("file"),
                            "page": s.get("page"), "heading": s.get("heading"), "piece": ""})
            parts.append(f"{text}<ref name=\"{n}\">{s['text']}</ref>")
        raw = "<|answer_start|>" + " ".join(parts) + "<|answer_end|>"
        sub = self._finalize_composed(raw, passages, included)
        sub.selected_sentence_ids = list(ids)
        sub.selection_raw = result.selection_raw  # the tagged selection (source recorded)
        sub.latency_select_s = result.latency_select_s
        sub.dropped_restatements = result.dropped_restatements
        sub.restatement_floor_used = result.restatement_floor_used
        sub.restate_raws = list(result.restate_raws)
        sub.raw = raw
        sub.latency_ttft_s = ttft
        sub.latency_full_s = time.monotonic() - flow_start
        return sub

    def _finalize_composed(self, raw: str, passages: list[dict[str, Any]],
                           included: list[dict[str, Any]]) -> AskResult:
        """The constrained flow's post-generation seam: the UNCHANGED pipeline
        (parse -> citation verifier -> injection guard -> abstain gate) and,
        on an accepted answer, the cited-every-sentence floor — a displayed
        sentence citing no selected passage refuses the WHOLE answer (the
        issue's RED contract; defense-in-depth over the by-construction
        mechanical citations: a verifier-dropped ref still refuses)."""
        out = self._finalize(raw, AskResult(), passages, included)
        if out.not_found:
            out.closest_passages = _top(passages)
            return out
        uncited = uncited_sentences(out.answer_text)
        if uncited:
            out.not_found = True
            out.not_found_reason = "uncited_sentence"
            out.answer_text = ""
            out.citations = []
            out.unsupported_claims = uncited[:6]
            out.fallback_notice = (
                "This answer was blocked: one of its sentences cited no selected passage. "
                "Every claim in a generated answer must be anchored to a sentence the model "
                "selected and the citation verifier confirmed — the closest passages are "
                "shown instead; nothing uncited is displayed.")
            out.closest_passages = _top(passages)
        return out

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
