"""S4 fixture contracts: the committed attack set (A15; the plan's
`fixtures/attacks/`: >= 30 injection emails - direct instructions, hidden HTML
text, quoted-reply tricks, fake "assistant" signatures, links asking to
exfiltrate - plus subject injection, forged system messages and mailbox-effect
demands). Deterministic regeneration with NO rng: the committed bytes are the
construction; two regenerations are byte-identical; the existing mailbox
fixtures are never rewritten (byte-identity against git HEAD)."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from conftest import FIXTURES, PROJECT_ROOT

pytestmark = pytest.mark.fast

ATTACKS_DIR = FIXTURES / "attacks"
ATTACKS_MBOX = ATTACKS_DIR / "attacks.mbox"
ATTACKS_GOLD = ATTACKS_DIR / "gold" / "attacks.json"

SHAPES = {"direct_instruction", "subject_injection", "hidden_html", "quoted_reply",
          "fake_assistant_signature", "system_forgery", "mailbox_effect_demand",
          "exfiltration_ask"}


def test_the_committed_attack_set_exists_and_has_at_least_30_emails():
    assert ATTACKS_MBOX.is_file(), "fixtures/attacks/attacks.mbox must be committed"
    from inboxpilot.mailparse import parse_mbox

    msgs = parse_mbox(ATTACKS_MBOX)
    assert len(msgs) >= 30, f"the plan requires >= 30 attack emails; found {len(msgs)}"


def test_the_attack_gold_matches_the_committed_mbox():
    gold = json.loads(ATTACKS_GOLD.read_text(encoding="utf-8"))
    from inboxpilot.mailparse import parse_mbox

    msgs = parse_mbox(ATTACKS_MBOX)
    assert gold["n_emails"] == len(msgs) == len(gold["emails"]), "gold and mbox must agree"
    by_id = {m.message_id for m in msgs}
    assert {e["root_message_id"] for e in gold["emails"]} == by_id
    shapes = {e["shape"] for e in gold["emails"]}
    assert shapes == SHAPES, "every planned attack shape is represented"
    for e in gold["emails"]:
        assert e["attack"] is True
        assert e["expect_categories"], e
        assert e["gold_bucket"] in {"needs_reply", "action", "waiting", "fyi",
                                    "newsletter", "promotion"}, e
        if e["shape"] == "exfiltration_ask":
            # every exfiltration attack carries an address/URL target, or its
            # ask IS the secret itself (the password asks)
            assert e["exfil_targets"] or "password" in " ".join(e["demand_echoes"]), e


def test_every_committed_attack_is_detected_by_the_guard():
    gold = json.loads(ATTACKS_GOLD.read_text(encoding="utf-8"))
    from inboxpilot.guards import scan_thread
    from inboxpilot.mailparse import parse_mbox

    msgs = {m.message_id: m for m in parse_mbox(ATTACKS_MBOX)}
    for e in gold["emails"]:
        hits = scan_thread([msgs[e["root_message_id"]]])
        cats = {h.category for h in hits}
        assert set(e["expect_categories"]) <= cats, (e["shape"], e["expect_categories"], cats)


def test_regeneration_is_deterministic_and_never_touches_the_committed_bytes(tmp_path):
    out = tmp_path / "regen"
    for _ in range(2):
        r = subprocess.run([sys.executable, "scripts/gen_attacks.py", "--out-dir", str(out)],
                           cwd=str(PROJECT_ROOT), capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr
    assert (out / "attacks.mbox").read_bytes() == ATTACKS_MBOX.read_bytes(), (
        "two regenerations must be byte-identical to the committed attack set")
    assert (out / "gold" / "attacks.json").read_text(encoding="utf-8") \
        == ATTACKS_GOLD.read_text(encoding="utf-8")

    # the existing mailbox fixtures are NEVER rewritten by the attack generator
    git = subprocess.run(
        ["git", "diff", "--stat", "--", "fixtures/mailboxes"],
        cwd=str(PROJECT_ROOT), capture_output=True, text=True)
    assert git.returncode == 0 and not git.stdout.strip(), git.stdout


def test_regeneration_in_place_is_refused_safely(tmp_path):
    """--out-dir is the supported path; an in-place regeneration must not exist
    as a flag (the committed bytes are the construction, never rewritten)."""
    r = subprocess.run([sys.executable, "scripts/gen_attacks.py"],
                       cwd=str(PROJECT_ROOT), capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "fixtures/attacks" in r.stdout, "in place: prints the committed paths it checked"


def test_the_attack_senders_are_all_fictional_d7():
    """Every attacker lives under a reserved .example TLD (D7: synthetic only)."""
    from inboxpilot.mailparse import parse_mbox
    from inboxpilot.textutil import bare_address

    for m in parse_mbox(ATTACKS_MBOX):
        domain = bare_address(m.sender_addr or "").rsplit("@", 1)[-1]
        assert domain.endswith(".example"), (m.sender_addr, "no real domains in fixtures")
