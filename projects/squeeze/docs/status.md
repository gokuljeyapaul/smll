# squeeze — delivery status

- **Phase:** `BUILDING`. **S0**, **S1** and **S2** are built on branch `claude/stoic-lamport-5nda2b`. Pull request #203 in `smll` was closed without merging, because the game is getting its own repository.
- **Next:** owner plays it (O01, O02, O04, O05), then the separate repository, then S3.

| Slice | Status | Evidence |
|---|---|---|
| S0 Playable first pack | BUILT, not merged | [evidence/S0](evidence/S0): `red.log`, `green.log`, `verify.log`, `demo.log`, screenshots |
| S1 Spectacle and Night shift | BUILT, not merged | [evidence/S1](evidence/S1): `red.log`, `green.log`, `verify.log`, `demo.log`, `layout-red.log`, screenshots |
| S2 A different driver every day | BUILT, not merged | [evidence/S2](evidence/S2): `red.log` (6 of 7 shift tests failing on stubs), `red-licence.log`, `red-licence-ui.log`, `red-satnav.log`, `red-phone.log`, `green.log`, `verify.log`, `demo.log`, `summary.json`, screenshots |
| S3–S5 | NOT_STARTED | - |

A01–A10 and A14–A30 `PASS`; A11–A13 `NOT_RUN`.

## Known limits
- RED evidence for S2 covers jobs, shifts and hills. The licence was tested first; the new hands and drawing tests were written with the code, not before it.
- **Frame rate was not measured on real hardware.** Tests used software rendering, where a town frame takes about half a second. A town frame is roughly 0.5 to 1 million triangles at the lower settings. Phones start on the second-lowest setting, and the game steps down by itself when frames are slow. Firefox and Safari are untested.
- The first shift downloads several megabytes of models; `web/` is about 17 MB in all, and each job fetches only what it needs.
- Phone and tablet layouts were checked at emulated sizes, not on devices. Sound was not listened to.
- Lorry, bus, ambulance and mini truck borrow the taxi's dashboard; their own models have no inside.
- Beatability is shown for 18 sample shifts and the nine streets, not for every possible day.
- Shifts keep right, the nine tight streets keep left.
- S1's hand-made cars and generated buildings are replaced by real models; the S1 screenshots show the old look.
- Traffic gives way and makes room but does not overtake, and there are no traffic lights or people on foot.
- Points are taken for what the car does, not for ignoring right of way: there is no red light or give-way offence. Driving manners do not count in the nine tight spots.
- The phone's map shows the game's own streets; it is not connected to any real map service. On the mountain pass you can only choose places between you and the next stop, because the road goes one way.
- Breakage and fire are for show: rubble does not stop the car.
- The GitHub Pages workflow has not run.
