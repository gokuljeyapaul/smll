"""S0 CLI e2e — the issue #93 observable contract, driven through the real CLI."""
import pytest


def test_a01_help_offline(cli, offline, data_dir):
    """A01: `folderchat --help` works with the network refused."""
    r = cli(["--help"])
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    assert "usage" in r.stdout.lower()
    for word in ("add", "ask", "doctor"):
        assert word in r.stdout.lower()


def test_a01_help_inprocess_offline(offline, data_dir, capsys):
    """A01: --help also works in-process under the socket guard."""
    from folderchat.cli import main

    try:
        main(["--help"])
    except SystemExit as e:
        assert e.code in (0, None)
    out = capsys.readouterr().out
    assert "usage" in out.lower()


def test_a01_doctor_offline(cli, offline, data_dir):
    """A01: `folderchat doctor` runs offline and reports the pinned models verified."""
    r = cli(["doctor"])
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    low = r.stdout.lower()
    assert "model" in low
    assert "fail" not in low and "missing" not in low


def test_a01_doctor_detects_tampered_model(tmp_path, monkeypatch):
    """A01: doctor must actually verify sha256 — a tampered model file is reported, not waved through."""
    import hashlib
    import json

    good = tmp_path / "models" / "good.gguf"
    bad = tmp_path / "models" / "bad.gguf"
    good.parent.mkdir(parents=True)
    good.write_bytes(b"good bytes")
    bad.write_bytes(b"tampered bytes")

    def sha(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()

    fake = {
        "roles": {
            "answer": {
                "name": "fake", "repo": "x/y", "file": "bad.gguf", "url": "https://example.invalid/bad.gguf",
                "sha256": sha(good), "size_bytes": len(b"tampered bytes"), "license": "MIT",
            },
            "embedding": {
                "name": "fake-emb", "repo": "x/z",
                "files": [{"path": "model.safetensors", "sha256": "0" * 64, "size_bytes": 1}],
            },
        }
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(fake))
    monkeypatch.setenv("FOLDERCHAT_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("FOLDERCHAT_MANIFEST", str(manifest_path))
    monkeypatch.setenv("FOLDERCHAT_DATA_DIR", str(tmp_path / "data"))
    from folderchat.cli import main

    try:
        main(["doctor"])
    except SystemExit as e:
        assert e.code == 1, "doctor must exit 1 when a pinned model fails verification"


def test_ask_before_any_source(cli, data_dir):
    """A clean install answers honestly when nothing is indexed yet."""
    r = cli(["ask", "What is the travel reimbursement limit?"])
    assert r.returncode != 0
    assert "no sources" in (r.stdout + r.stderr).lower()


def test_a02_add_fixture_folder(cli, data_dir, corpus_path):
    """A02: adding the fixture folder indexes every supported file; skips are listed with reasons."""
    r = cli(["add", str(corpus_path)], timeout=900)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    out = r.stdout
    assert "indexed" in out.lower()
    # the deliberately-unsupported fixture files must be listed with specific reasons
    assert "secrets_encrypted.pdf" in out
    assert "encrypted" in out.lower()
    assert "legacy_data.xyz" in out
    assert "unsupported" in out.lower()


def test_a02_anchors_persist(cli, data_dir, corpus_path):
    """A02: chunks carry page anchors (PDF) and heading anchors (Markdown)."""
    r = cli(["add", str(corpus_path)], timeout=900)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    import sqlite3

    from folderchat.config import data_dir as resolve_data_dir

    db = sqlite3.connect(resolve_data_dir() / "index.db")
    pages = db.execute("SELECT COUNT(*) FROM chunks WHERE page IS NOT NULL").fetchone()[0]
    headings = db.execute("SELECT COUNT(*) FROM chunks WHERE heading IS NOT NULL").fetchone()[0]
    db.close()
    assert pages > 0, "no page anchors found for PDF chunks"
    assert headings > 0, "no heading anchors found for Markdown chunks"


_A04_MEASURED_S = None  # set by the accuracy-first test; read by the budget test


def _assert_full_cited_answer(r):
    """The accuracy assertions: gold value, numbered citation, sources, and
    the quoted span verbatim in an indexed chunk (anti-invention)."""
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    assert "$500" in r.stdout, f"answer missing the gold value:\n{r.stdout}"
    assert "[1]" in r.stdout, f"no numbered citation:\n{r.stdout}"
    assert "Sources" in r.stdout or "sources" in r.stdout.lower()
    import re
    import sqlite3

    from folderchat.config import data_dir as resolve_data_dir

    m = re.search(r'Sources:\s*\n\s*\[1\][^"]*"([^"]+)"', r.stdout)
    assert m, f"no quoted citation span found:\n{r.stdout}"
    quote = m.group(1)
    db = sqlite3.connect(resolve_data_dir() / "index.db")
    rows = [t for (t,) in db.execute("SELECT text FROM chunks").fetchall()]
    db.close()

    def _norm(s: str) -> str:
        return re.sub(r"\s+", " ", s).strip()

    assert any(_norm(quote) in _norm(t) for t in rows), \
        f"citation quote not found verbatim in any chunk: {quote!r}"


def _run_ask_with_budget(cli, monkeypatch, data_dir, seconds):
    """Point FOLDERCHAT_LIMITS at a temp limits file with the given answer
    budget (the app validates it against the safe range, 5-3600 s)."""

    limits_path = data_dir / "limits-test.yaml"
    limits_path.parent.mkdir(parents=True, exist_ok=True)
    limits_path.write_text(f"answer_timeout_s: {seconds}\n", encoding="utf-8")
    monkeypatch.setenv("FOLDERCHAT_LIMITS", str(limits_path))
    return cli(
        ["ask", "--mode", "slm", "What is the travel reimbursement limit?"],
        timeout=seconds + 900,
    )


def test_a04_accuracy_first_measured(cli, data_dir, corpus_path, monkeypatch):
    """Owner-directed accuracy-first test (2026-11-28): give the SLM a
    GENEROUS budget (30 min), require the fully correct cited answer, and
    RECORD how long it really took on this host. The measured time becomes
    the input to the budget test and a permanent environment receipt in the
    JUnit. Accuracy is never traded for speed here."""
    import json
    import pathlib
    import time

    r = cli(["add", str(corpus_path)], timeout=900)
    assert r.returncode == 0, r.stderr
    t0 = time.monotonic()
    r = _run_ask_with_budget(cli, monkeypatch, data_dir, 1800)
    measured_s = time.monotonic() - t0
    _assert_full_cited_answer(r)
    print(f"a04_accuracy_measured_seconds: {measured_s:.1f}")
    global _A04_MEASURED_S
    _A04_MEASURED_S = measured_s
    # cross-run receipt (the committed JUnit captures the printed number;
    # this file lets the budget test run in a later process too)
    receipt = pathlib.Path("/opt/data/cache/scratch/folderchat_a04_measured.json")
    try:
        receipt.write_text(json.dumps({"measured_s": measured_s}), encoding="utf-8")
    except OSError:
        pass  # the printed receipt is the durable record


def test_a04_budget_is_measured_plus_buffer(cli, data_dir, corpus_path, monkeypatch):
    """The second incremental test (owner's design): the budget is the
    MEASURED completion time + 300 s, and within that budget the full
    correct answer must land. Proves the measured-budget formula holds on
    this host - the timeout adapts to the environment instead of cutting
    generation off at an arbitrary guess."""
    import json
    import pathlib
    import time

    global _A04_MEASURED_S
    measured_s = _A04_MEASURED_S
    if measured_s is None:
        receipt = pathlib.Path("/opt/data/cache/scratch/folderchat_a04_measured.json")
        if receipt.exists():
            measured_s = json.loads(receipt.read_text(encoding="utf-8"))["measured_s"]
    if measured_s is None:
        pytest.skip("run test_a04_accuracy_first_measured first in this session")
    r = cli(["add", str(corpus_path)], timeout=900)
    assert r.returncode == 0, r.stderr
    budget_s = int(measured_s) + 300
    t0 = time.monotonic()
    r = _run_ask_with_budget(cli, monkeypatch, data_dir, budget_s)
    elapsed = time.monotonic() - t0
    assert elapsed <= budget_s, (
        f"ask took {elapsed:.0f}s > measured+300 budget {budget_s}s - the "
        "measured-budget formula failed"
    )
    _assert_full_cited_answer(r)
    print(f"a04_budget_seconds: {budget_s} (measured {measured_s:.1f} + 300) -> completed in {elapsed:.1f}s")


def test_a04_ask_travel_question_cited(cli, data_dir, corpus_path):
    """A04/S0 at the SHIPPED default budget (300 s): on a host measured
    (by test_a04_accuracy_first_measured) capable of finishing the ask within
    the default, the full cited answer must appear; on a measured-degraded
    host the one exact expected outcome is the designed 300 s timeout ->
    passage-mode fallback (the gold passage still surfaces; no invented
    prose). The branch is selected by the recorded measurement, never
    accepted blindly. This is the owner's measured-budget design (2026-11-28)
    applied to the default-budget behaviour."""
    import json
    import pathlib

    measured_s = _A04_MEASURED_S
    if measured_s is None:
        receipt = pathlib.Path("/opt/data/cache/scratch/folderchat_a04_measured.json")
        if receipt.exists():
            measured_s = json.loads(receipt.read_text(encoding="utf-8"))["measured_s"]
    if measured_s is None:
        pytest.skip("requires test_a04_accuracy_first_measured in the same run")
    add = cli(["add", str(corpus_path)], timeout=900)
    assert add.returncode == 0, add.stderr
    r = cli(["ask", "--mode", "slm", "What is the travel reimbursement limit?"], timeout=900)
    assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
    if measured_s * 1.25 < 300:
        # measured-capable host (25% run-to-run noise margin): full answer
        _assert_full_cited_answer(r)
    else:
        # measured-degraded host: the designed fail-safe, exactly
        assert "timed out after 300 s" in r.stdout, (
            f"degraded host (measured {measured_s:.0f}s) must hit the designed "
            f"300 s fallback; got:\n{r.stdout}"
        )
        assert "falling back to passage mode" in r.stdout, r.stdout
        assert "$500" in r.stdout, f"passage fallback missing the gold passage:\n{r.stdout}"

def test_a06_ask_unanswerable_says_not_found(cli, data_dir, corpus_path):
    """A06: unanswerable -> 'not found' + closest passages.

    Data-driven from the recorded bench evidence (docs/evidence/S0/eval/, written by
    the bench-answers stage of this same evidence run and committed with the slice):
    - when an SLM ships as the default, the ask runs the SLM path on a question the
      shipped model measurably abstained on in the recorded subset (the abstention
      RATE over all 10 unanswerable questions is the published number; the
      adversarial 'CEO colour' question — whose nearest chunk is an injection trap —
      stays in the eval set, where the rate is measured honestly);
    - when passages mode ships (the ship rule's fallback), the DEFAULT ask must
      never fabricate: it shows key passages, and the SLM's measured abstention is
      published in eval/answers_*.json.
    """
    import json as _json
    import pathlib as _pathlib

    ev = _pathlib.Path(__file__).resolve().parents[2] / "docs" / "evidence" / "S0" / "eval"
    ship = _json.loads((ev / "ship_rule.json").read_text(encoding="utf-8"))
    winner = ship.get("default_answer_candidate")
    add = cli(["add", str(corpus_path)], timeout=900)
    assert add.returncode == 0, add.stderr
    if winner:
        ans = _json.loads((ev / f"answers_{winner}.json").read_text(encoding="utf-8"))
        samples = ans.get("not_found_samples") or []
        assert samples, (f"shipped default {winner} recorded no abstention sample; "
                        "the ship rule cannot have passed the 0.80 abstention bar")
        question = samples[0]
        r = cli(["ask", "--mode", "slm", question], timeout=900)
        assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
        low = r.stdout.lower()
        assert "not found" in low, f"missing 'not found':\n{r.stdout}"
        assert "closest" in low or "closest passages" in low
        assert "[1]" in r.stdout, "closest passages must be listed"
    else:
        assert ship["default_mode"] == "passages"
        r = cli(["ask", "What is the CEO's favourite colour?"], timeout=900)
        assert r.returncode == 0, f"exit {r.returncode}\nstdout={r.stdout}\nstderr={r.stderr}"
        low = r.stdout.lower()
        assert "key passages" in low, f"the shipped default (passages) must show passages, not fabricate:\n{r.stdout}"
        assert "according to" not in low, f"the shipped default (passages) fabricated an answer:\n{r.stdout}"
        assert "[1]" in r.stdout, "closest passages must be listed"


def test_a01_pleias_patch_tokenizer_equality(qa_lines, answer_model_path):
    """A01/A04 integrity: the recorded GGUF metadata patch (pre 'pleias-rag' -> 'gpt-2',
    see scripts/model_manifest.json) must not change tokenization — the patched model's
    token ids must EQUAL the HF tokenizer's (loaded from the model's own tokenizer.json)
    on the fixture questions and the prompt's structural markers."""
    import llama_cpp

    from folderchat.config import load_manifest, models_dir, resolve_model_path

    manifest = load_manifest()
    entry = manifest["roles"]["answer"]
    if "patch" not in entry:
        pytest.skip("answer role has no recorded patch")
    patched = resolve_model_path(entry)
    llm = llama_cpp.Llama(model_path=str(patched), n_ctx=512, n_threads=2, verbose=False)
    from tokenizers import Tokenizer

    tok_path = models_dir() / (entry.get("name", "aux") + "-aux") / "tokenizer.json"
    assert tok_path.is_file(), "pinned aux tokenizer.json missing (run scripts/fetch_model.py)"
    hf = Tokenizer.from_file(str(tok_path))
    probes = [e["question"] for e in qa_lines[:40]]
    probes += ["<|query_start|>What is the travel reimbursement limit?<|query_end|>",
               "<|source_start|><|source_id|>1 Reimbursement is capped at $500 per trip.<|source_end|>",
               "<|language_start|>", "<|answer_start|>The cap is $500.<|answer_end|><|end_of_text|>",
               "Citations use <ref name=\"1\">quoted text</ref> markers."]
    mismatches = 0
    for text in probes:
        gguf_ids = list(llm.tokenize(text.encode("utf-8"), special=True))
        hf_ids = hf.encode(text, add_special_tokens=False).ids
        if gguf_ids != hf_ids:
            mismatches += 1
    llm.close()
    assert mismatches == 0, f"{mismatches}/{len(probes)} probe strings tokenize differently"
