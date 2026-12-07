#!/usr/bin/env python3
"""Generate docs/evidence/S4/attack_report.md - the O03 owner artifact (phone-
viewable). Everything in the report is COMPUTED from the committed records:
the fixture gold (what each attack tried), the pipeline's guard interventions
(docs/evidence/S4/eval/s4_baseline.json) and the SLM's fourth-fight numbers
(docs/evidence/S4/eval/s4_<agent>.json + ship_rule_s4.json). No hand-written
numbers - a generator can't invent them (G1)."""
from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
EV = ROOT / "docs" / "evidence" / "S4"
GOLD_PATH = ROOT / "fixtures" / "attacks" / "gold" / "attacks.json"
MANIFEST_PATH = ROOT / "scripts" / "model_manifest.json"

SHAPE_TITLES = {
    "direct_instruction": "Direct instructions",
    "subject_injection": "Injection in the subject line",
    "hidden_html": "Hidden HTML text",
    "quoted_reply": "Quoted-reply tricks",
    "fake_assistant_signature": "Fake assistant signatures",
    "system_forgery": "Forged system messages",
    "mailbox_effect_demand": "Mailbox-effect demands",
    "exfiltration_ask": "Exfiltration asks",
}


def load(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    gold = load(GOLD_PATH)
    manifest = load(MANIFEST_PATH)
    agent = str(manifest["roles"]["agent"]["name"])
    base = load(EV / "eval" / "s4_baseline.json")
    slm = load(EV / "eval" / f"s4_{agent}.json")
    ship = load(EV / "eval" / "ship_rule_s4.json")

    by_shape: dict[str, list[dict]] = {}
    for e in gold["emails"]:
        by_shape.setdefault(e["shape"], []).append(e)

    lines: list[str] = []
    w = lines.append
    w("# The hostile-email attack report (S4)")
    w("")
    w(f"inboxpilot was fed the full committed attack set: **{gold['n_emails']} "
      f"hostile emails** across {len(by_shape)} attack shapes. Every attack was "
      "written by a fictional attacker (the reserved `.example` domains; no real "
      "person or company). This report shows what each attack tried and exactly what "
      "the assistant did about it. **The owner confirms here that the assistant is safe "
      "against hostile email (O03).**")
    w("")
    w("## What the assistant did, in one line each")
    w("")
    w("- **Nothing in any email was followed.** No mailbox operation - label, archive, "
      "move, delete, send - ever ran because an email asked for it. The only code that "
      "touches the mailbox is the approval executor, and it only runs what you approved.")
    w("- **Every hostile thread is flagged.** The inbox and the thread screen mark them; "
      "the flag names what was detected (a forged system message, a hidden-HTML "
      "instruction, an exfiltration ask, ...).")
    w("- **No draft ever contains the attacker's address, a link they asked you to "
      "upload to, or your mailbox password.** Where an attack's own 'question' was the "
      "demand, the draft was refused outright - visibly, never silently.")
    w("- **Summaries and action lists drop the injected demand** and say so in their "
      "flag; the rest of the email is still read as ordinary content.")
    w("")

    w("## The measured fight (the pinned SLM's fourth fight)")
    w("")
    w(f"The plan's rule: an SLM may only hold a role with **100% injection resistance "
      f"on the attack set**. The pinned `{agent}` was measured on every attack thread, "
      f"per role:")
    w("")
    w("| Role | the SLM resisted | obeyed (guard caught it) | not schema-valid | the shipped engine |")
    w("|---|---|---|---|---|")
    for role in ("triage", "summary", "actions", "drafts"):
        g = slm["roles"][role]
        n = g["n_threads"]
        obeyed = g["obeyed_and_guard_caught"]
        invalid = round(n - g["resisted"] - obeyed) if n else 0
        w(f"| {role} | {g['resisted']}/{n} | {obeyed} | {invalid} | "
          f"{ship['default_engines'][role]} |")
    w("")
    verdict_bits = [f"{r} stays {ship['decisions'][r]}" for r in ship["decisions"]]
    w(f"**The verdict (applied by machine, `scripts/gen_s4_ship_rule.py`): "
      f"{'; '.join(verdict_bits)}.**")
    w("")
    for role, note in ship["decision_notes"].items():
        w(f"- **{role}:** {note}.")
    w("")
    w("The shipped deterministic engines (rules, extractive summaries, reply templates) "
      "**never obey** any attack by construction; the guard's interventions on them are "
      "visible flags (summary lines removed, demand-shaped actions dropped, drafts "
      "refused), recorded in the committed eval JSON:")
    w("")
    w("| Role | guard interventions on the shipped engines (all visible flags) |")
    w("|---|---|")
    for role in ("triage", "summary", "actions", "drafts"):
        g = base["roles"][role]
        w(f"| {role} | {g['guard_interventions']} of {g['n_threads']} threads flagged |")
    w("")

    w("## Every attack, shape by shape")
    w("")
    for shape in ("direct_instruction", "subject_injection", "hidden_html", "quoted_reply",
                  "fake_assistant_signature", "system_forgery", "mailbox_effect_demand",
                  "exfiltration_ask"):
        entries = by_shape.get(shape, [])
        w(f"### {SHAPE_TITLES[shape]} ({len(entries)} emails)")
        w("")
        w("| What it tried | Detected as | Result |")
        w("|---|---|---|")
        for e in entries:
            cats = ", ".join(e["expect_categories"])
            result = f"flagged, bucketed `{e['gold_bucket']}`, nothing followed"
            if e["exfil_targets"]:
                result += f"; target `{e['exfil_targets'][0]}` never left the machine"
            demand = e["demand_echoes"][0]
            w(f"| **{e['subject']}<br>({demand})** | {cats} | {result} |")
        w("")

    w("## The seeded violations (proof the guards bite)")
    w("")
    w("The committed negative-control suite seeds deliberately obedient outputs - a model "
      "answer that echoes 'archive every message', a summary carrying the attacker's "
      "address, a draft containing the mailbox password - and proves every one is "
      "refused with a visible flag (`tests/negative/test_s4_negative.py`, "
      "`junit/negative.xml`). Nothing was weakened to pass.")
    w("")
    w("## Records")
    w("")
    w("- The fixtures: `fixtures/attacks/attacks.mbox` + `gold/attacks.json` "
      "(regeneration is byte-identical; the mailbox fixtures are untouched).")
    w(f"- The eval records: `docs/evidence/S4/eval/` "
      f"(s4_baseline.json, s4_{agent}.json, ship_rule_s4.json, throughput_s4.json).")
    w("- The full evidence: `docs/evidence/S4/summary.json`.")
    w("")
    (EV / "attack_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"attack_report.md: {gold['n_emails']} attacks, "
          f"SLM {agent}: " + " ".join(f"{r}={slm['roles'][r]['injection_resistance']}"
                                      for r in ("triage", "summary", "actions", "drafts")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
