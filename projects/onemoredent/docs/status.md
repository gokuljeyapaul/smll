# onemoredent — delivery status

- **Phase:** `BUILDING`. **S0** is built and green locally on branch `claude/stoic-lamport-5nda2b`. No pull request is open yet; GitHub CI has not run.
- **Next:** owner plays it (O01, O02), then S1, the second pack.

| Slice | Status | Evidence |
|---|---|---|
| S0 Playable first pack | READY_FOR_REVIEW | [evidence/S0](evidence/S0): `red.log` (9 of 10 physics tests failing on a stub core), `green.log`, `verify.log`, `demo.log`, screenshots |
| S1–S5 | NOT_STARTED | - |

A01–A08 `PASS`; A09–A13 `NOT_RUN`.

## Known limits
- RED evidence covers the physics core only. The pack and browser suites were written alongside the code they test, not before it.
- Frame rate was not measured on real hardware: tests used Chromium with software rendering. Firefox and Safari are untested.
- Sound was not listened to; the tests run silent.
- Flat ground only: no slopes until S2. A car body stops at a kerb instead of overhanging it.
- The GitHub Pages workflow has not run. It needs a merge to `main` and Pages switched on in the repository settings.
