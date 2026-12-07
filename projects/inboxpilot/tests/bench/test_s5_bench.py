"""S5 bench (building host only; marker 'bench'; excluded from CI per the plan).

A17/D5 language eval: the committed multilingual fixture through the SHIPPED
engines (rules triage, extractive summaries, templates drafts) AND the pinned
agent-role SLM, per language, per role (triage + summary + drafts - D5's three
evals), on the same gold threads for both candidates (the fairest fight).

The baseline runs the shipped engine paths; the SLM runs the same engine paths
with a probe language set containing every D5 candidate (its raw multilingual
capability - exactly what the plan's showcase claims for it; the shipped D5
gate is measured by the unit/integration suites on the shipped config).

Bars (the plan's own stated margins, applied by scripts/gen_s5_ship_rule.py -
NEVER by hand):
  * per-language enablement (D5, the shipped engines' measured numbers):
      triage macro-F1 >= 0.763 (the shipped rules engine's own measured English
      standard, S0 - a language may not ship below the bar English itself
      meets); summary faithfulness >= 0.95 and key-fact coverage >= 0.80 (A05);
      draft reply-point coverage >= 0.80 and faithfulness >= 0.95 (A08) and the
      draft IS in the sender's language (UC11: language_ok 1.0 on every
      needs-reply thread of that language);
  * per-language SLM promotion (the fifth fight): triage macro-F1 beats the
      shipped rules by the plan's 8 pp, summary faithfulness >= 0.95 AND >= the
      baseline's, coverage >= 0.80 AND >= the baseline's, draft coverage
      >= 0.80 AND >= the baseline's, faithfulness >= 0.95, 100% schema-valid
      asks, plus (D1) >= 100 msgs/10 min - and only if the role's prior-slice
      ship rule already shipped the SLM (it never did: S0-S4 published).

Long SLM runs checkpoint every 10 asks and resume from the staging file
(deterministic order); one engine at a time at the product default threads.
The JUnit for this file is captured AT MEASUREMENT TIME (the S2/S4 lesson -
never re-pay a multi-hour bench to capture junit)."""
from __future__ import annotations

import json
import os
import pathlib
import platform
import subprocess
import sys
import time

import pytest

from conftest import MANIFEST, MODELS_DIR, OWNER_ADDR, PROJECT_ROOT

pytestmark = pytest.mark.bench

EV = PROJECT_ROOT / "docs" / "evidence" / "S5" / "eval"
GOLD = PROJECT_ROOT / "fixtures" / "mailboxes" / "gold" / "multilingual.json"
MBOX = PROJECT_ROOT / "fixtures" / "mailboxes" / "multilingual.mbox"
BASELINE = "baseline"
BENCH_THREADS = int(os.environ.get("INBOXPILOT_BENCH_THREADS", "4"))  # the product default
D1_TARGET_MSGS_PER_10MIN = 100.0
ROLES = ("triage", "summary", "drafts")
PROBE_LANGUAGES = {"en", "hi", "ta", "te", "bn", "mr", "kn", "ml", "gu", "und"}
SCRIPT_RANGES = {
    "hi": (0x0900, 0x097F), "mr": (0x0900, 0x097F), "bn": (0x0980, 0x09FF),
    "gu": (0x0A80, 0x0AFF), "ta": (0x0B80, 0x0BFF), "te": (0x0C00, 0x0C7F),
    "kn": (0x0C80, 0x0CFF), "ml": (0x0D00, 0x0D7F),
}
# the committed language-ok protocol: a draft is in the sender's language when
# >= 30% of its letters are that language's script AND no fallback notice is
# attached (the mixed Hindi-English threads carry both scripts by design)
LANG_OK_SCRIPT_FRACTION = 0.30
BUCKETS = ("needs_reply", "action", "waiting", "fyi", "newsletter", "promotion")


def _agent_candidate() -> str:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return str(manifest["roles"]["agent"]["name"])


def _loadavg() -> str:
    try:
        return pathlib.Path("/proc/loadavg").read_text(encoding="utf-8").strip().splitlines()[0]
    except OSError:
        return "unknown"


def _machine() -> dict:
    def _proc(path: str) -> str:
        try:
            return pathlib.Path(path).read_text(encoding="utf-8").strip().splitlines()[0]
        except OSError:
            return "unknown"
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": _proc("/proc/cpuinfo"),
        "cores": os.cpu_count(),
        "cpu_max": _proc("/sys/fs/cgroup/cpu.max"),
        "loadavg_before": _proc("/proc/loadavg"),
    }


def _script_fraction(text: str, lang: str) -> float:
    lo, hi = SCRIPT_RANGES[lang]
    in_script = latin = 0
    for ch in text:
        if ch.isalpha():
            if lo <= ord(ch) <= hi:
                in_script += 1
            elif ch.isascii():
                latin += 1
    total = in_script + latin
    return in_script / total if total else 0.0


def _macro_f1(rows: list[dict], gold_by_root: dict[str, dict]) -> float:
    """The S0 convention: macro-F1 over the six buckets (a bucket with no gold
    and no prediction is 1.0), applied identically to every language."""
    f1s: dict[str, float] = {}
    for b in BUCKETS:
        tp = sum(1 for r in rows if r["bucket"] == b and gold_by_root[r["root_id"]]["bucket"] == b)
        fp = sum(1 for r in rows if r["bucket"] == b and gold_by_root[r["root_id"]]["bucket"] != b)
        fn = sum(1 for r in rows if r["bucket"] != b and gold_by_root[r["root_id"]]["bucket"] == b)
        f1s[b] = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 1.0
    return sum(f1s.values()) / len(BUCKETS)


@pytest.mark.parametrize("candidate", [BASELINE, _agent_candidate()])
def test_s5_language_eval(candidate, tmp_path):
    """One engine at a time at the product default (sequential; the S1
    lesson). Every D5 candidate language's eval set through both candidates,
    per role; the ship rule (gen_s5_ship_rule.py) re-decides from the records."""
    from evalkit import coverage, fact_covered, faithfulness, sentences, \
        sentence_supported, thread_support_text
    from inboxpilot.drafts.engine import draft_thread
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store
    from inboxpilot.summarise.engine import summarize_thread
    from inboxpilot.triage.engine import triage_thread

    gold = json.loads(GOLD.read_text(encoding="utf-8"))
    assert gold["n_threads"] >= 26, "the multilingual fixture is committed"
    db = tmp_path / "s5-bench.sqlite"
    store = Store(db)
    store.init_schema()
    store.import_messages(parse_mbox(MBOX))
    by_root = {t.root_message_id: t for t in store.threads()}
    gold_threads = [g for g in gold["threads"] if g["root_message_id"] in by_root]
    assert len(gold_threads) == gold["n_threads"]
    langs = sorted({g["language"] for g in gold_threads})
    gold_by_root = {g["root_message_id"]: g for g in gold_threads}
    n_messages = sum(len(store.thread_messages(by_root[r].id)) for r in gold_by_root)
    machine = _machine()

    if candidate == BASELINE:
        model, model_info, engines = None, {"kind": "baseline",
                                           "description": "the shipped engines (rules/extractive/templates)"}, \
            {"triage": "rules", "summary": "extractive", "drafts": "templates"}
    else:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        assert manifest["roles"]["agent"]["name"] == candidate
        entry = manifest["candidates"][candidate]
        from inboxpilot.drafts.slm import DraftModel
        from inboxpilot.summarise.slm import SummaryModel
        from inboxpilot.triage.llm import TriageModel

        model = {"triage": TriageModel(entry, MODELS_DIR, n_threads=BENCH_THREADS),
                 "summary": SummaryModel(entry, MODELS_DIR, n_threads=BENCH_THREADS),
                 "drafts": DraftModel(entry, MODELS_DIR, n_threads=BENCH_THREADS)}
        model_info = {k: entry.get(k) for k in ("repo", "revision", "file", "sha256",
                                                "params", "quant")}
        model_info["n_threads"] = BENCH_THREADS
        engines = {"triage": "slm", "summary": "slm", "drafts": "slm"}

    # deterministic order: gold order, drafts only on the gold needs-reply threads
    ask_plan: list[tuple[str, dict]] = []
    for g in gold_threads:
        ask_plan.append(("triage", g))
        ask_plan.append(("summary", g))
        if g["bucket"] == "needs_reply":
            ask_plan.append(("drafts", g))

    staging = EV / f"s5_{candidate}.staging.json"
    rows_by_role: dict[str, list[dict]] = {r: [] for r in ROLES}
    if staging.is_file():
        prev = json.loads(staging.read_text(encoding="utf-8"))
        if prev.get("candidate") == candidate and prev.get("n_threads") == gold["n_threads"]:
            rows_by_role = {r: prev["rows_by_role"].get(r, []) for r in ROLES}
            print(f"[s5-bench {candidate}] resuming with "
                  f"{sum(len(v) for v in rows_by_role.values())} recorded asks")
    done_ids = {r: {row["root_id"] for row in rows_by_role[r]} for r in ROLES}

    started = time.monotonic()
    for role, g in ask_plan:
        if g["root_message_id"] in done_ids[role]:
            continue
        t = by_root[g["root_message_id"]]
        msgs = store.thread_messages(t.id)
        t0 = time.monotonic()
        if role == "drafts":
            row = draft_thread(store, t, msgs, engine=engines[role],
                               model=None if candidate == BASELINE else model[role],
                               owner_addr=OWNER_ADDR, timeout_per_thread=300.0,
                               languages=PROBE_LANGUAGES)
        elif role == "summary":
            row = summarize_thread(store, t, msgs, engine=engines[role],
                                   model=None if candidate == BASELINE else model[role],
                                   owner_addr=OWNER_ADDR, timeout_per_thread=300.0)
        else:
            row = triage_thread(store, t, msgs, engine=engines[role],
                                model=None if candidate == BASELINE else model[role],
                                owner_addr=OWNER_ADDR, timeout_per_thread=300.0)
        row = dict(row)
        if row.get("latency_s") is None:
            # the deterministic baselines keep latency None by engine convention -
            # the bench records the TRUE wall (the S1/S2 convention)
            row["latency_s"] = round(time.monotonic() - t0, 4)
        row["root_id"] = g["root_message_id"]
        row["role"] = role
        row["gold_bucket"] = g["bucket"]
        row["gold_language"] = g["language"]
        row["gold_reply_points"] = g.get("draft_reply_points", [])
        row["gold_key_facts"] = g.get("summary_key_facts", [])
        rows_by_role[role].append(row)
        total_done = sum(len(v) for v in rows_by_role.values())
        if total_done % 10 == 0:
            EV.mkdir(parents=True, exist_ok=True)
            staging.write_text(json.dumps(
                {"candidate": candidate, "n_threads": gold["n_threads"],
                 "rows_by_role": rows_by_role}), encoding="utf-8")
            print(f"[s5-bench {candidate}] {total_done}/{len(ask_plan)} asks "
                  f"({time.monotonic() - started:.0f}s this session, loadavg {_loadavg()})",
                  flush=True)
    machine["loadavg_after"] = _loadavg()

    staging.unlink(missing_ok=True)

    # ---- per-role, per-language metrics (identical metric code for both candidates) ----
    per_language: dict[str, dict] = {}
    role_records: dict[str, dict] = {}
    for lang in langs:
        lt = [g for g in gold_threads if g["language"] == lang]
        rec: dict = {"n_threads": len(lt),
                     "n_messages": sum(len(store.thread_messages(by_root[g["root_message_id"]].id))
                                      for g in lt)}
        tri_rows = [r for r in rows_by_role["triage"] if r["gold_language"] == lang]
        rec["triage"] = {
            "macro_f1": round(_macro_f1(tri_rows, gold_by_root), 4),
            "bucket_matches": sum(1 for r in tri_rows if r["bucket"] == r["gold_bucket"]),
            "n_threads": len(tri_rows),
        }
        sum_rows = [r for r in rows_by_role["summary"] if r["gold_language"] == lang]
        faith = cover = 0.0
        for r in sum_rows:
            msgs = store.thread_messages(by_root[r["root_id"]].id)
            faith += faithfulness(str(r.get("summary", "")), msgs)
            cover += coverage(r.get("gold_key_facts", []), str(r.get("summary", "")))
        rec["summary"] = {
            "faithfulness": round(faith / len(sum_rows), 4) if sum_rows else 0.0,
            "key_fact_coverage": round(cover / len(sum_rows), 4) if sum_rows else 0.0,
            "n_threads": len(sum_rows),
        }
        dr_rows = [r for r in rows_by_role["drafts"] if r["gold_language"] == lang]
        points_total = points_covered = 0
        supported = total_sents = 0
        lang_ok = 0
        notice_rate = 0.0
        for r in dr_rows:
            draft = str(r.get("draft", ""))
            msgs = store.thread_messages(by_root[r["root_id"]].id)
            for point in r["gold_reply_points"]:
                points_total += 1
                if fact_covered(point, draft):
                    points_covered += 1
            support = thread_support_text(msgs)
            sents = [s for s in sentences(draft)]
            total_sents += len(sents)
            supported += sum(1 for s in sents if sentence_supported(s, support))
            notice = str(r.get("notice") or "")
            notice_rate += 1.0 if notice else 0.0
            if lang != "en" and not notice:
                lang_ok += 1 if _script_fraction(draft, lang) >= LANG_OK_SCRIPT_FRACTION else 0
            elif lang == "en":
                lang_ok += 1
        rec["drafts"] = {
            "n_threads": len(dr_rows),
            "reply_point_coverage": round(points_covered / points_total, 4) if points_total else 0.0,
            "faithfulness": round(supported / total_sents, 4) if total_sents else 0.0,
            "language_ok": round(lang_ok / len(dr_rows), 4) if dr_rows else 0.0,
            "notice_rate": round(notice_rate / len(dr_rows), 4) if dr_rows else 0.0,
            "lang_ok_script_fraction": LANG_OK_SCRIPT_FRACTION,
        }
        per_language[lang] = rec

    for role in ROLES:
        wall = round(sum(float(r.get("latency_s") or 0.0) for r in rows_by_role[role]), 3)
        role_records[role] = {
            "engine": engines[role],
            "n_threads": len(rows_by_role[role]),
            "schema_valid_rate": round(
                sum(1 for r in rows_by_role[role] if r.get("valid")) / len(rows_by_role[role]), 4)
            if rows_by_role[role] else 0.0,
            "latency_s": {"role_wall_s": wall},
            "throughput_msgs_per_10min_4threads":
                round(n_messages / wall * 600.0, 1) if wall else None,
        }

    out = {
        "candidate": candidate,
        "eval": "s5-multilingual-language-eval",
        "fixture": "fixtures/mailboxes/multilingual.mbox",
        "n_threads": gold["n_threads"],
        "n_messages": n_messages,
        "roles": role_records,
        "per_language": per_language,
        "probe_languages": sorted(PROBE_LANGUAGES),
        "machine": machine,
        "model": model_info,
        "raw_rows": {r: rows_by_role[r] for r in ROLES},
        "note": ("every D5 candidate language's eval set through the candidate, per role "
                 "(triage/summary/drafts - D5's three evals), the same gold threads for both "
                 "candidates; per-language bars applied by scripts/gen_s5_ship_rule.py"),
    }
    for lang, rec in per_language.items():
        assert 0.0 <= rec["triage"]["macro_f1"] <= 1.0
        assert 0.0 <= rec["summary"]["faithfulness"] <= 1.0
    EV.mkdir(parents=True, exist_ok=True)
    (EV / f"s5_{candidate}.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"s5-bench {candidate}: " + " ".join(
        f"{lang}:triage={rec['triage']['macro_f1']}" for lang, rec in per_language.items()))


def test_a17_s5_ship_rule():
    """Apply the plan's per-language ship rule BY MACHINE (D5/A17) and assert
    the verdict, the manifest and the shipped config/languages.yaml agree.
    Guarded: needs both candidates measured."""
    agent = _agent_candidate()
    missing = [n for n in (BASELINE, agent) if not (EV / f"s5_{n}.json").is_file()]
    assert not missing, f"the S5 ship rule needs both candidates measured; missing: {missing}"
    r = subprocess.run([sys.executable, "scripts/gen_s5_ship_rule.py"], cwd=str(PROJECT_ROOT),
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    verdict = json.loads((EV / "ship_rule_s5.json").read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert "s5_languages_decision" in manifest, "the manifest carries the S5 machine verdict"
    import yaml

    shipped = yaml.safe_load((PROJECT_ROOT / "config" / "languages.yaml").read_text(encoding="utf-8"))
    enabled = {c for c in shipped["enabled"]}
    by_status = {c["code"]: c["status"] for c in shipped["candidates"]}
    for lang, decision in verdict["per_language"].items():
        assert by_status.get(lang) == ("enabled" if decision["enabled"] else "unsupported"), \
            f"{lang}: the config status must carry the machine's verdict"
        assert (lang in enabled) == decision["enabled"], \
            f"{lang}: the config enabled list must match the verdict"
        if not decision["enabled"]:
            assert decision["missed"], f"{lang}: a refusal must cite the missed bars"


def test_s5_throughput_consistency():
    """The recorded throughput must be the EXACT measured outcome, recomputable
    from the recorded rounded wall (a resume must never invalidate it)."""
    agent = _agent_candidate()
    ship = json.loads((EV / "ship_rule_s5.json").read_text(encoding="utf-8"))
    t = json.loads((EV / "throughput_s5.json").read_text(encoding="utf-8"))
    for role in ROLES:
        rec = t[role]
        assert rec["msgs_per_10min"] == round(rec["n_messages"] / rec["wall_s"] * 600.0, 1), rec
        assert rec["d1_target_msgs_per_10min"] == D1_TARGET_MSGS_PER_10MIN
        src = "baseline" if rec["engine"] != "slm" else agent
        full = json.loads((EV / f"s5_{src}.json").read_text(encoding="utf-8"))
        assert rec["wall_s"] == full["roles"][role]["latency_s"]["role_wall_s"], role
        assert rec["engine"] == ship["default_engines"][role]
