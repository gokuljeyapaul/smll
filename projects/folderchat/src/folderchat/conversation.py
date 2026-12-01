"""Conversation mode (R2, issue #110): transient per-chat memory + the
deterministic follow-up resolver.

Design (owner-requested, Telegram 2026-11-30):
  * per-chat state lives in the SERVER PROCESS (a sessions dict) plus a
    short-lived jsonl spool under <data dir>/tmp/sessions/ for refresh/crash
    RECOVERY ONLY — deleted on conversation end, on server shutdown (atexit)
    and by a TTL sweeper for abandoned sessions (which also removes crash
    residue past its TTL). Never a permanent store: nothing survives the
    conversation by design, and `folderchat reset` purges the whole tmp/ tree
    (A23 semantics extended to the spool, A29).
  * follow-up resolution happens BEFORE retrieval (both answer modes): an
    ambiguous follow-up (pronoun, ellipsis, relative time) is rewritten into a
    standalone question composed ONLY of the user's own previous words — never
    assistant or document text, so an instruction embedded in a quoted passage
    can never ride the rewrite into the prompt (the A07 posture). The contract
    is executable: fixtures/conv_eval.jsonl is its spec, and the resolver is
    measured against it (docs/evidence/R2-conv/eval/conv_eval.json).
  * the bounded conversation window (last N turns, each capped) is enforced
    twice: the store bounds what it hands out, and AnswerEngine.assemble_prompt
    re-checks the token budget with the model's own tokenizer (A30).
"""
from __future__ import annotations

import atexit
import json
import pathlib
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any

# --------------------------------------------------------------------------
# the follow-up resolver (deterministic contract — fixtures/conv_eval.jsonl)
# --------------------------------------------------------------------------
_PRONOUNS = {"it", "they", "them", "this", "that", "these", "those",
             "he", "she", "him", "her"}
_INTERROGATIVES = {"what", "how", "where", "who", "when", "why", "which", "whose",
                   "is", "are", "was", "were", "does", "do", "did", "can", "could",
                   "should", "would", "will", "shall", "may", "might", "must", "has",
                   "have", "had", "tell", "explain", "describe", "list", "show"}
# longest-first: the interrogative frame of the previous standalone question
_FRAMES = [
    "can you tell me", "could you tell me", "tell me about", "tell me what",
    "how much is", "how much are", "how much was", "how much does", "how many",
    "what is", "what are", "what was", "what were", "what does", "what do", "what's",
    "where is", "where are", "where does", "where do", "where can",
    "who is", "who are", "who does", "who do",
    "when is", "when does", "when do",
    "which is", "which are", "how does", "how do", "how did", "how can",
    "why is", "why are", "why does", "why do",
    "what", "how", "where", "who", "when", "why", "which", "whose",
    "is", "are", "was", "were", "does", "do", "did", "can", "could", "should",
    "would", "will", "shall", "may", "might", "must", "has", "have", "had",
    "explain", "describe", "list", "show me", "show",
]
_FRAME_RE = re.compile(r"^(?:" + "|".join(_FRAMES) + r")\b", re.IGNORECASE)
_ELLIPSIS_RE = re.compile(r"^(?:and\s+)?(?:what|how)\s+(?:about|regarding)\s+(.+?)\s*[?]?\s*$",
                          re.IGNORECASE)
_AND_RE = re.compile(r"^\s*and\s+(?=\S)", re.IGNORECASE)
_QUALIFIER_RES = (
    re.compile(r"^(?:the\s+)?(?:19|20)\d{2}\b", re.IGNORECASE),  # 2024 / the 2024 one
    re.compile(r"^(?:last|this|next|previous|current|prior)\s+"
               r"(?:fiscal\s+)?(?:year|month|week|quarter)s?\b", re.IGNORECASE),
    re.compile(r"^(?:the\s+)?(?:old|older|previous|prior|new|current|latest|archived"
               r"|original|earlier|superseded)\s+(?:one|version|policy|form|edition"
               r"|rate|limit|cap)s?$", re.IGNORECASE),
    re.compile(r"^(?:contractors?|consultants?|interns?|new\s+hires?|part[- ]?time"
               r"|full[- ]?time|international|domestic|remote|remote\s+workers?"
               r"|managers?|directors?|executives?)$", re.IGNORECASE),
    re.compile(r"^(?:previously|before|earlier|back\s+then|now|nowadays|these\s+days)$",
              re.IGNORECASE),
)
_DETERMINERS = re.compile(r"^(?:the|a|an|my|our|his|her|their|its|this|that|these|those"
                          r"|any|all|some)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Resolution:
    original: str
    resolved: str
    method: str  # passthrough | pronoun | why | qualifier | topic
    used_context: bool = False


def _clean(token: str) -> str:
    return token.strip(".,!?;:'\"()[]").lower()


def _is_qualifier(rest: str) -> bool:
    return any(rx.match(rest) for rx in _QUALIFIER_RES)


def _cap_first(text: str) -> str:
    return text[0].upper() + text[1:] if text else text


def _checked(original: str, resolved: str, method: str, used_context: bool = True) -> Resolution:
    """A resolution that somehow exceeds the question length limit degrades to
    the user's own words (never an invented over-limit query)."""
    from folderchat.config import load_limits

    if len(resolved) > int(load_limits().max_question_chars):
        return Resolution(original, original, "passthrough", False)
    return Resolution(original, resolved, method, used_context)


def resolve_followup(question: str, turns: list[Turn]) -> Resolution:
    """Rewrite an ambiguous follow-up into a standalone question BEFORE
    retrieval, using ONLY the user's own previous turns (never assistant or
    document text — the injection posture).

    The deterministic contract (fixtures/conv_eval.jsonl is the spec):
      pronoun      a pronoun token is replaced by the previous question's
                   subject ("What was it in 2024?" -> "… the limit in 2024?");
      why          a bare "why?" re-asks the previous subject ("X — why?");
      qualifier    an elliptical/short remainder that IS a time or scope
                   qualifier is appended ("for the 2024 one", "for last year");
      topic        any other elliptical/short remainder is combined with the
                   subject ("X — the per diem?");
      passthrough  a standalone question (its own interrogative, no pronoun,
                   no connective) and every follow-up without context is used
                   exactly as the user wrote it.
    """
    passthrough = Resolution(question, question, "passthrough")
    user_turns = [t for t in turns if t.role == "user" and t.text.strip()]
    if not user_turns:
        return passthrough
    prev_q = (user_turns[-1].resolved or user_turns[-1].text).strip()
    match = _FRAME_RE.match(prev_q)
    frame = match.group(0).strip() if match else "What is"
    subject = (prev_q[match.end():] if match else prev_q).strip().rstrip("?").strip()
    if not subject:
        return passthrough
    q = question.strip()
    if not q:
        return passthrough
    tokens = q.split()
    if not tokens:
        return passthrough
    low_rest = q.rstrip("?.! ").lower()
    # bare "why" / "why not"
    if low_rest in {"why", "why not"}:
        return _checked(q, prev_q.rstrip("?").strip() + " — why?", "why")
    # pronoun substitution (only question-shaped follow-ups)
    if _clean(tokens[0]) in _INTERROGATIVES and any(_clean(t) in _PRONOUNS for t in tokens):
        out = [subject if _clean(t) in _PRONOUNS else t for t in tokens]
        resolved = _cap_first(" ".join(out))
        if q.endswith(("?", "!")) and not resolved.endswith(("?", "!")):
            resolved += q[-1]
        return _checked(q, resolved, "pronoun")
    # elliptical connective: "and what about X?" / "how about X?"
    m = _ELLIPSIS_RE.match(q)
    if m:
        rest = m.group(1).strip().rstrip("?").strip()
        if rest:
            return _combine(q, frame, subject, rest)
    # short fragment: "the 2024 one?" / "the approval process?"
    frag = _AND_RE.sub("", q, count=1).strip().rstrip("?").strip()
    frag_words = frag.split()
    if (frag and len(frag_words) <= 3
            and not any(_clean(w) in _INTERROGATIVES for w in frag_words)
            and not any(_clean(w) in _PRONOUNS for w in frag_words)):
        return _combine(q, frame, subject, frag)
    # a standalone question inside a conversation is never mangled
    if (_clean(tokens[0]) in _INTERROGATIVES and len(tokens) >= 5
            and not any(_clean(t) in _PRONOUNS for t in tokens)):
        return passthrough
    return passthrough


def _combine(original: str, frame: str, subject: str, rest: str) -> Resolution:
    rest_norm = rest.strip()
    if re.match(r"^in\s+(?:19|20)\d{2}\b", rest_norm, re.IGNORECASE):
        rest_norm = rest_norm[3:].strip()  # "in 2024" -> "2024"
    if rest_norm.endswith("'s"):
        rest_norm = rest_norm[:-2].strip()  # "last year's" -> "last year"
    if not rest_norm:
        return Resolution(original, original, "passthrough")
    if _is_qualifier(rest_norm):
        return _checked(original, f"{frame} {subject} for {rest_norm}?", "qualifier")
    article = "" if _DETERMINERS.match(rest_norm) or rest_norm[0].isdigit() else "the "
    return _checked(original, f"{frame} {subject} — {article}{rest_norm}?", "topic")


def build_rewrite_prompt(turns: list[Turn], followup: str) -> str:
    """The SLM-assisted rewrite prompt (measured by scripts/run_r2_conv_eval.py;
    used by the app only if the recorded ship rule enabled it). The thread is
    rendered verbatim — the measurement and the shipped path share ONE prompt."""
    lines = ["Rewrite the follow-up question as one standalone question. "
             "Answer with the standalone question only."]
    for turn in turns:
        lines.append(f"{turn.role.capitalize()}: {turn.text}")
    lines.append(f"Follow-up: {followup}")
    lines.append("Standalone question:")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# the transient conversation store (A29: spool, wipe, TTL, recovery, bounds)
# --------------------------------------------------------------------------
_SAFE_SID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


@dataclass
class Turn:
    role: str          # "user" | "assistant"
    text: str
    resolved: str = ""  # the standalone question actually used (user turns)
    mode: str = ""     # the answer mode used for this turn
    nonce: str = ""    # per-ask id: an EventSource reconnect replay must not duplicate a turn
    citations: list[dict[str, Any]] = field(default_factory=list)
    ts: float = field(default_factory=time.time)


@dataclass
class Conversation:
    session_id: str
    turns: list[Turn] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)

    def user_turns(self) -> list[Turn]:
        return [t for t in self.turns if t.role == "user"]


class ConversationStore:
    """Per-chat transient state: in-memory (this server process) plus a jsonl
    spool for refresh/crash recovery ONLY. Every wipe path removes BOTH."""

    def __init__(self, data_dir: Any, *, ttl_s: float, max_sessions: int,
                 window_turns: int, turn_max_chars: int) -> None:
        self._data_dir = pathlib.Path(data_dir)
        self.ttl_s = float(ttl_s)
        self.max_sessions = int(max_sessions)
        self.window_turns = int(window_turns)
        self.turn_max_chars = int(turn_max_chars)
        self.spool_dir = self._data_dir / "tmp" / "sessions"
        self._sessions: dict[str, Conversation] = {}
        self._lock = threading.Lock()
        self._sweeper: threading.Thread | None = None
        self._stop = threading.Event()

    # ------------------------------------------------------------- sessions
    def start(self) -> Conversation:
        with self._lock:
            while len(self._sessions) >= self.max_sessions:
                oldest = min(self._sessions.values(), key=lambda c: c.last_active)
                self._end_locked(oldest.session_id)
            conv = Conversation(session_id=secrets.token_urlsafe(16))
            self._sessions[conv.session_id] = conv
            return conv

    def get(self, session_id: str) -> Conversation | None:
        if not _SAFE_SID.match(session_id or ""):
            return None
        with self._lock:
            conv = self._sessions.get(session_id)
        if conv is not None:
            return conv
        loaded = self._load_spool(session_id)  # recovery: a new process / after a crash
        if loaded is None:
            return None
        with self._lock:
            conv = self._sessions.get(session_id)
            if conv is None:
                conv = loaded
                self._sessions[session_id] = conv
                while len(self._sessions) > self.max_sessions:
                    oldest = min(self._sessions.values(), key=lambda c: c.last_active)
                    self._end_locked(oldest.session_id)
            return conv

    def append(self, session_id: str, turn: Turn) -> bool:
        if not _SAFE_SID.match(session_id or ""):
            return False
        with self._lock:
            conv = self._sessions.get(session_id)
            if conv is None:
                conv = self._load_spool(session_id)
                if conv is None:
                    return False
                self._sessions[session_id] = conv
            if turn.nonce:
                for existing in conv.turns:  # reconnect replay: never duplicate a turn
                    if existing.nonce == turn.nonce and existing.role == turn.role:
                        return False
            turn.text = turn.text[: self.turn_max_chars]
            turn.resolved = (turn.resolved or "")[: self.turn_max_chars]
            conv.turns.append(turn)
            conv.last_active = time.time()
            self._spool_line(session_id, turn)
            return True

    def end(self, session_id: str) -> bool:
        if not _SAFE_SID.match(session_id or ""):
            return False
        with self._lock:
            return self._end_locked(session_id)

    def _end_locked(self, session_id: str) -> bool:
        existed = self._sessions.pop(session_id, None) is not None
        spool = self.spool_dir / f"{session_id}.jsonl"
        if spool.is_file():
            try:
                spool.unlink()
            except OSError:
                pass
            existed = True
        return existed

    def wipe_all(self) -> int:
        """Shutdown / reset / end-all semantics: memory and every spool file."""
        with self._lock:
            count = len(self._sessions)
            self._sessions.clear()
        removed = 0
        if self.spool_dir.is_dir():
            for file in sorted(self.spool_dir.glob("*.jsonl")):
                try:
                    file.unlink()
                    removed += 1
                except OSError:
                    pass
        return max(count, removed)

    def sweep(self, now: float | None = None) -> int:
        """The TTL sweeper's pass: idle tracked sessions AND stale crash-residue
        spool files past their TTL are wiped; fresh residue survives (its
        recovery window)."""
        now = time.time() if now is None else float(now)
        wiped = 0
        with self._lock:
            idle = [sid for sid, conv in self._sessions.items()
                    if now - conv.last_active > self.ttl_s]
            for sid in idle:
                self._end_locked(sid)
                wiped += 1
        if self.spool_dir.is_dir():
            cutoff = now - self.ttl_s
            for file in sorted(self.spool_dir.glob("*.jsonl")):
                try:
                    if file.stat().st_mtime <= cutoff:
                        file.unlink()
                        wiped += 1
                except OSError:
                    pass
        return wiped

    def session_count(self) -> int:
        return len(self._sessions)

    # --------------------------------------------------------------- window
    def window(self, session_id: str, n_turns: int | None = None,
               exclude_nonce: str = "") -> list[dict[str, str]]:
        """The bounded SLM conversation window: the last N turns, each capped.
        exclude_nonce leaves out the current ask's own user turn (the question
        is already in the prompt's query section)."""
        conv = self.get(session_id)
        if conv is None:
            return []
        n = self.window_turns if n_turns is None else int(n_turns)
        if n <= 0:
            return []
        take = [t for t in conv.turns if not (exclude_nonce and t.nonce == exclude_nonce)]
        return [{"role": t.role, "text": t.text[: self.turn_max_chars]} for t in take[-n:]]

    # --------------------------------------------------------- sweeper + exit
    def start_sweeper(self) -> threading.Thread:
        if self._sweeper is not None:
            return self._sweeper
        interval = min(30.0, max(1.0, self.ttl_s / 4.0))

        def loop() -> None:
            while not self._stop.wait(interval):
                try:
                    self.sweep()
                except OSError:  # a sweep must never kill the thread
                    pass

        self._sweeper = threading.Thread(target=loop, daemon=True, name="folderchat-conv-ttl")
        self._sweeper.start()
        return self._sweeper

    def register_shutdown(self) -> None:
        """Server shutdown (uvicorn's graceful exit runs atexit): everything goes."""
        atexit.register(self._shutdown)

    def _shutdown(self) -> None:
        self._stop.set()
        try:
            self.wipe_all()
        except OSError:
            pass

    # ---------------------------------------------------------------- spool
    def _spool_line(self, session_id: str, turn: Turn) -> None:
        try:
            self.spool_dir.mkdir(parents=True, exist_ok=True)
            with open(self.spool_dir / f"{session_id}.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({
                    "role": turn.role, "text": turn.text, "resolved": turn.resolved,
                    "mode": turn.mode, "nonce": turn.nonce, "citations": turn.citations,
                    "ts": turn.ts,
                }, ensure_ascii=False) + "\n")
        except OSError:
            pass  # recovery is best-effort; the live thread in memory still works

    def _load_spool(self, session_id: str) -> Conversation | None:
        path = self.spool_dir / f"{session_id}.jsonl"
        if not path.is_file():
            return None
        turns: list[Turn] = []
        first_ts = last_ts = 0.0
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    raw = json.loads(line)
                except json.JSONDecodeError:
                    continue  # a torn line (crash mid-write) never kills recovery
                turns.append(Turn(role=str(raw.get("role", "user")),
                                  text=str(raw.get("text", "")),
                                  resolved=str(raw.get("resolved", "")),
                                  mode=str(raw.get("mode", "")),
                                  nonce=str(raw.get("nonce", "")),
                                  citations=list(raw.get("citations", [])),
                                  ts=float(raw.get("ts", 0.0))))
                ts = float(raw.get("ts", 0.0))
                first_ts = first_ts or ts
                last_ts = ts
        except OSError:
            return None
        if not turns:
            return None
        return Conversation(session_id=session_id, turns=turns,
                            created_at=first_ts or time.time(), last_active=last_ts or time.time())
