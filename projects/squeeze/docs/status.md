# squeeze — delivery status

- **Phase:** `BUILDING`. **S0** and **S1** are built and green locally on branch `claude/stoic-lamport-5nda2b`. Evidence logs from before the rename say `onemoredent`.
- **Next:** owner plays it (O01, O02, O04), then S2, hills and ramps.

| Slice | Status | Evidence |
|---|---|---|
| S0 Playable first pack | READY_FOR_MERGE, https://github.com/gokuljeyapaul/smll/pull/203 | [evidence/S0](evidence/S0): `red.log` (9 of 10 physics tests failing on a stub core), `green.log`, `verify.log`, `demo.log`, screenshots |
| S1 Spectacle and Night shift | READY_FOR_MERGE, https://github.com/gokuljeyapaul/smll/pull/203 | [evidence/S1](evidence/S1): `red.log` (6 of 6 geometry, traffic and debris tests failing on stubs), `green.log`, `verify.log`, `demo.log`, `layout-red.log` (all 8 screen sizes failing before the layout fix), screenshots |
| S2–S5 | NOT_STARTED | - |

A01–A09 and A14–A21 `PASS`; A10–A13 `NOT_RUN`.

## Known limits
- RED evidence covers the core, geometry, traffic and debris. The pack and browser suites, including `effects.test`, were written alongside the code they test, not before it.
- Frame rate was not measured on real hardware: tests used Chromium with software rendering. The game lowers its own quality when frames are slow. Firefox and Safari are untested.
- Phone and tablet layouts were checked at emulated sizes, not on devices.
- Sound was not listened to; the tests run silent.
- Breakage and fire are for show: rubble does not stop the car, and chunks do not touch each other or stack.
- Only the player's car dents. Traffic brakes in its lane but does not steer round you, and the core stops at a crash.
- Pack A09 also added engine features (`traffic`, `lamp`, `brazier`, two themes); a pack that uses only existing pieces needs no code.
- Flat ground only: no slopes until S2. A car body stops at a kerb instead of overhanging it.
- The GitHub Pages workflow has not run. It needs a merge to `main` and Pages switched on in the repository settings.
