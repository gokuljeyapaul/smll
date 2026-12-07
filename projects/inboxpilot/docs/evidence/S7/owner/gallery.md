# O05 — the inboxpilot personality, before and after

> **For the owner.** Every pair below is the same product, before (the S6 tree, `a863eb2`) and after (S7, the personality rebuild). The *after* shots come from the PASSING `ui-validate` run — 80 cells (every screen × every listed state × phone 390×844 and desktop 1280×800 × light and dark), **zero violations**; the receipts are in [`../ui-audit/summary.json`](../ui-audit/summary.json) and [`../ui-audit/selftest.json`](../ui-audit/selftest.json) (the calibration: 15 seeded defects each caught by its expected detector, the clean control clean). Confirm: **It reads like `docs/PERSONALITY.md`: the main action is obvious on every screen, nothing feels cramped or noisy, and the tone is right.**
>
> The **before** was shot from a git worktree of the S6 tree over the demo store; dark was not reachable in the S6 UI (no toggle, no OS-scheme support), so the before is light-only — itself the honest measure of what S7 fixed. `connect` is after-only: the screen did not exist before S7.

## What changed on screen (the short read)

- **One obvious action per screen**: *Sync now* (inbox), *Save to Drafts* (thread), *Share briefing* (briefing), *Connect mailbox* (connect), *Approve* (the first waiting approval). Nothing else shouts.
- **The palette is the approved indigo** — fountain-pen blue on quiet surfaces, sharp 4–8px radii, compact spacing; dark is a first-class theme (the toggle follows your OS choice until you pick).
- **The voice is the personality's**: what needs you reads first, names and dates, no drama. The ⚠ symbol is gone (no emoji, ever); the hostile flag is plain words. The language notice says “Telugu isn't enabled for replies yet. This reply stays in English.” — the machine code lives behind a small *Why English?* disclosure, not in your face.
- **Internals are behind disclosures**: *How this works* (the inbox), *The full thread* and *Why this bucket* (a thread), *More server settings* / *Where the password lives* (connect). The default view carries no paths, codes or env names.
- **Designed states everywhere**: empty, loading (*Reading new mail…*), error (*Couldn't reach your mailbox* — with *Try again*), offline (*You're offline. Summaries and drafts still work.*), the archive confirm (*Archive these threads? / Not now*), and a styled “No thread matches that” page.

## Before / after — phone (390×844), light

| Screen | Before (S6) | After (S7) |
|---|---|---|
| Inbox | [before](before/inbox-390x844-light.png) | [after](after/inbox-list-390x844-light.png) |
| Thread | [before](before/thread-390x844-light.png) | [after](after/thread-draft-390x844-light.png) |
| Briefing | [before](before/briefing-390x844-light.png) | [after](after/briefing-briefing-390x844-light.png) |
| Approvals | [before](before/approvals-390x844-light.png) | [after](after/approvals-open-390x844-light.png) |
| Connect | — (new in S7) | [after](after/connect-empty-390x844-light.png) |

## Before / after — desktop (1280×800), light

| Screen | Before (S6) | After (S7) |
|---|---|---|
| Inbox | [before](before/inbox-1280x800-light.png) | [after](after/inbox-list-1280x800-light.png) |
| Thread | [before](before/thread-1280x800-light.png) | [after](after/thread-draft-1280x800-light.png) |
| Briefing | [before](before/briefing-1280x800-light.png) | [after](after/briefing-briefing-1280x800-light.png) |
| Approvals | [before](before/approvals-1280x800-light.png) | [after](after/approvals-open-1280x800-light.png) |
| Connect | — (new in S7) | [after](after/connect-empty-1280x800-light.png) |

## After — dark theme (new: dark was unreachable before S7)

| Screen | Phone | Desktop |
|---|---|---|
| Inbox | [after](after/inbox-list-390x844-dark.png) | [after](after/inbox-list-1280x800-dark.png) |
| Thread | [after](after/thread-draft-390x844-dark.png) | [after](after/thread-draft-1280x800-dark.png) |
| Briefing | [after](after/briefing-briefing-390x844-dark.png) | [after](after/briefing-briefing-1280x800-dark.png) |
| Approvals | [after](after/approvals-open-390x844-dark.png) | [after](after/approvals-open-1280x800-dark.png) |
| Connect | [after](after/connect-empty-390x844-dark.png) | [after](after/connect-empty-1280x800-dark.png) |

*(Every other state — loading, empty, error, offline, the archive confirm, the flagged thread, the connected mailbox, the executed queue — was audited too; these five per screen are the canonical views. The full cell list with zero violations is [`../ui-audit/cells.json`](../ui-audit/cells.json).)*
