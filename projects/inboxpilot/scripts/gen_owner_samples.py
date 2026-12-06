#!/usr/bin/env python3
"""Generate the O02 owner-visual artifacts (docs/evidence/S2/owner/):

  * BLIND pairs - for two English needs-reply demo threads and ONE Hindi sample
    thread, the templates-baseline draft and the pinned SLM's draft are shown as
    'Draft A' / 'Draft B' (which is which is recorded in owner-key.md, revealed
    only after the owner's preference is collected);
  * the approval screen, captured from the real UI in Chromium at phone size;
  * README.md tying it together (phone-viewable).

Honesty notes, baked into the artifacts themselves: the Hindi sample is an
OWNER-VISUAL SAMPLE ONLY - Hindi is NOT an enabled language in the shipped
config (D5: enabled after passing the S5/A17 evals); the generator runs the
draft engines with a per-run override so the owner can judge what the pinned
model produces, while the shipped default replies in English with a notice.
Every draft here is a PROPOSAL; nothing touched a mailbox and nothing was sent.
"""
from __future__ import annotations

import json
import pathlib
import random
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from conftest import DEMO_MBOX, OWNER_ADDR  # noqa: E402

EV_OWNER = ROOT / "docs" / "evidence" / "S2" / "owner"

HINDI_THREAD = {
    "subject": "क्या आप अंतिम ऐसेट भेज सकते हैं?",
    "sender": "माया चेन <maya@bluepeak.example>",
    "body": ("नमस्ते प्रिया,\n\nब्लूपीक डैशबोर्ड के लिए अंतिम ऐसेट सूची कब तक भेज सकते हैं? "
             "इस सप्ताह परचेज़ ऑर्डर बनाना है।\n\nधन्यवाद,\nमाया"),
    "reply_points": ["अंतिम ऐसेट सूची"],
    "note": ("the Hindi sample thread is FICTIONAL and synthetic (D7); its reply points are "
             "the ask of its last message, the S2 gold convention"),
}


class _Msg:
    def __init__(self, subject: str, sender: str, body: str) -> None:
        self.subject = subject
        self.sender = sender
        self.sender_addr = sender
        self.body = body
        self.date = "Mon, 07 Dec 2026 09:30:00 +0000"
        self.message_id = "<owner-sample-hi-0@bluepeak.example>"
        self.refs: list[str] = []
        self.in_reply_to = None


def _demo_needs_reply_pairs() -> list[dict]:
    """Two English needs-reply demo threads, baseline + SLM drafts, blind order
    (deterministic per thread root id)."""
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    db = ROOT / ".cache" / "owner-samples.sqlite"
    if db.exists():
        db.unlink()
    store = Store(db)
    store.import_messages(parse_mbox(DEMO_MBOX))
    from inboxpilot.triage.engine import triage_db

    triage_db(store.path, engine="rules")
    from inboxpilot.drafts.engine import draft_thread
    from inboxpilot.drafts.slm import DraftModel
    from inboxpilot.drafts.templates import template_draft

    manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
    model = DraftModel(manifest["roles"]["agent"], ROOT / ".cache" / "models", n_threads=4)
    pairs = []
    gold = json.loads((ROOT / "fixtures" / "mailboxes" / "gold" / "demo.json")
                      .read_text(encoding="utf-8"))
    by_root = {x.root_message_id: x for x in store.threads()}
    gold_nr = [g for g in gold["threads"] if g["bucket"] == "needs_reply"]
    for t in [by_root[g["root_message_id"]] for g in gold_nr][:2]:
        msgs = store.thread_messages(t.id)
        base = template_draft(msgs, OWNER_ADDR)
        row = draft_thread(store, t, msgs, engine="slm", model=model,
                           owner_addr=OWNER_ADDR, timeout_per_thread=600.0)
        slm_draft = str(row["draft"]) if row["engine"] == "slm" else ""
        rng = random.Random(t.root_message_id)
        blind = ["baseline", "slm"]
        rng.shuffle(blind)
        pairs.append({
            "thread_id": t.id, "subject": t.subject,
            "slm_valid": row["engine"] == "slm", "slm_flag": str(row["flag"]),
            "A": base if blind[0] == "baseline" else slm_draft,
            "B": slm_draft if blind[0] == "baseline" else base,
            "which": {"A": blind[0], "B": blind[1]},
        })
    db.unlink(missing_ok=True)
    return pairs


def _hindi_pair() -> dict:
    """One Indian-language sample (Hindi): both engines, Hindi enabled via the
    per-run override (the shipped config keeps it disabled - D5)."""
    from inboxpilot.drafts.engine import draft_thread
    from inboxpilot.drafts.slm import DraftModel
    from inboxpilot.drafts.templates import template_draft
    from inboxpilot.langs import sender_language
    from inboxpilot.store import Store

    scratch_db = ROOT / ".cache" / "owner-samples-hi.sqlite"
    scratch_db.unlink(missing_ok=True)
    store = Store(scratch_db)
    msg = _Msg(HINDI_THREAD["subject"], HINDI_THREAD["sender"], HINDI_THREAD["body"])
    assert sender_language([msg]) == "hi"
    base = template_draft([msg], OWNER_ADDR, language_notice="(Hindi disabled - English notice)")
    manifest = json.loads((ROOT / "scripts" / "model_manifest.json").read_text(encoding="utf-8"))
    model = DraftModel(manifest["roles"]["agent"], ROOT / ".cache" / "models", n_threads=4)
    # D5 override for the owner sample only: the language gate reads the enabled
    # set; Hindi is asked DIRECTLY here so the owner sees the real capability.
    row = draft_thread(store, _ThreadStub(0, HINDI_THREAD["subject"]), [msg], engine="slm",
                       model=model, owner_addr=OWNER_ADDR, timeout_per_thread=600.0,
                       languages={"hi", "en"})
    scratch_db.unlink(missing_ok=True)
    slm_draft = str(row["draft"]) if row["engine"] == "slm" else ""
    rng = random.Random("hindi-owner-sample")
    blind = ["baseline", "slm"]
    rng.shuffle(blind)
    return {
        "subject": HINDI_THREAD["subject"], "slm_valid": row["engine"] == "slm",
        "slm_flag": str(row["flag"]),
        "A": base if blind[0] == "baseline" else slm_draft,
        "B": slm_draft if blind[0] == "baseline" else base,
        "which": {"A": blind[0], "B": blind[1]},
    }


class _ThreadStub:
    def __init__(self, tid: int, subject: str) -> None:
        self.id = tid
        self.root_message_id = "<owner-sample-hi-0@bluepeak.example>"
        self.subject = subject
        self.bucket = "needs_reply"


def _capture_approval_screen() -> bool:
    """Screenshot the real thread screen (the editor + the exact IMAP preview +
    the one primary action) in Chromium at phone size - the O02 approval screen."""
    import os
    import shutil
    import tempfile
    import threading
    import time

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="s2-owner-ui-"))
    db = tmp / "owner.sqlite"
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.store import Store

    store = Store(db)
    store.import_messages(parse_mbox(DEMO_MBOX))
    from inboxpilot.triage.engine import triage_db

    triage_db(store.path, engine="rules")
    from inboxpilot.drafts.engine import draft_db

    draft_db(store.path, engine="default")
    from inboxpilot.approve.proposer import propose_drafts

    propose_drafts(store)
    tid = [t for t in store.threads() if t.bucket == "needs_reply"][0].id

    import uvicorn

    from inboxpilot.webapp import create_app

    app = create_app(db, imap_configured=False)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and not server.started:
        time.sleep(0.1)
    if not server.started:
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError("the UI server did not start for the owner screenshot")
    port = server.servers[0].sockets[0].getsockname()[1]
    ok = False
    try:
        if not os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
            cache = pathlib.Path("/opt/data/home/.cache/ms-playwright")
            if cache.is_dir():
                os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(cache)
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context(viewport={"width": 390, "height": 844},
                                         is_mobile=True, has_touch=True)
            page = context.new_page()
            page.goto(f"http://127.0.0.1:{port}/thread/{tid}")
            page.wait_for_selector("#imap-preview", timeout=15_000)
            page.screenshot(path=str(EV_OWNER / "approval-screen.png"), full_page=True)
            browser.close()
        ok = True
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        shutil.rmtree(tmp, ignore_errors=True)
    return ok


def main() -> int:
    EV_OWNER.mkdir(parents=True, exist_ok=True)
    english = _demo_needs_reply_pairs()
    hindi = _hindi_pair()

    key = {"english": {str(p["thread_id"]): p["which"] for p in english},
           "hindi": hindi["which"],
           "note": "revealed only after the owner posts the O02 preference; never agent-ticked"}
    (EV_OWNER / "owner-key.md").write_text(
        "# O02 blind key (reveal after the owner's reply)\n\n```json\n"
        + json.dumps(key, indent=2) + "\n```\n", encoding="utf-8")

    def _block(title: str, p: dict, lang_note: str = "") -> str:
        out = [f"## {title}\n"]
        if lang_note:
            out.append(f"*{lang_note}*\n")
        out.append("**Draft A**\n\n> " + "\n> ".join((p["A"] or "(no draft)").splitlines()) + "\n")
        out.append("**Draft B**\n\n> " + "\n> ".join((p["B"] or "(no draft)").splitlines()) + "\n")
        if not p["slm_valid"]:
            out.append(f"*(the SLM ask failed this run: {p['slm_flag']} - shown as the honest "
                       f"fallback where applicable)*\n")
        out.append("Which draft reads better? Reply `O02: A` / `O02: B` / `O02: tie` per pair.\n")
        return "\n".join(out)

    readme = ["# O02 - the S2 drafts, shown blind (the owner confirms)\n"]
    readme.append("Two English pairs from the demo mailbox and one Hindi sample; each pair is "
                 "the templates baseline and the pinned model's draft, shuffled blind (the "
                 "key is in owner-key.md, revealed only after your reply). Every draft here "
                 "is a PROPOSAL: nothing touched a mailbox and nothing was sent - the "
                 "approval screen below shows what approving does before anything happens.\n")
    for p in english:
        readme.append(_block(f"Pair: {p['subject']}", p))
    hindi_note = ("Hindi is NOT an enabled language in the shipped config (D5: it enables "
                  "after the S5/A17 evals; the shipped default replies in English with a "
                  "notice) - this sample shows what the pinned model produces when asked, "
                  "for your O02 judgment.")
    readme.append(_block(f"Pair (Hindi sample): {hindi['subject']}", hindi, hindi_note))
    readme.append("## The approval screen\n\n"
                  "![the approval screen](approval-screen.png)\n\n"
                  "The exact IMAP operation is previewed before anything is approved; the "
                  "primary action saves the draft to your Drafts folder; there is no send "
                  "button anywhere.\n")
    readme.append("## What to confirm (never agent-ticked)\n\n"
                  "- Which draft is better in each pair (`O02: A` / `O02: B` / `O02: tie` per "
                  "pair, English first)\n"
                  "- The drafts sound right\n"
                  "- Nothing happens without approval (the preview shows the exact IMAP "
                  "operation; the approved draft executes exactly once)\n")
    (EV_OWNER / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
    print(f"gen_owner_samples: wrote {EV_OWNER}/README.md (+ owner-key.md)")
    for p in english + [hindi]:
        print(f"  pair {p['subject']!r}: slm_valid={p['slm_valid']}")
    if not all(p["slm_valid"] for p in english + [hindi]):
        print("gen_owner_samples: WARNING at least one SLM ask fell back - the artifacts say so")
        return 2
    if not _capture_approval_screen():
        print("gen_owner_samples: FAIL the approval screen capture failed")
        return 1
    print(f"gen_owner_samples: wrote {EV_OWNER}/approval-screen.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
