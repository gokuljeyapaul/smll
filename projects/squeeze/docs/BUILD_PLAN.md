# Squeeze — build plan

## Purpose and honesty statement
A browser driving game in which you are a different driver every day: taxi, mountain lorry, rush-hour commute, courier, school bus, ambulance. Each day is a shift with a story, weather, traffic, stops and a clock. A crash costs time, then you drive on. The first nine tight streets stay as a side dish. It is a toy, not driver training: tyres, suspension and damage are simplified.

## Owner decisions and defaults
| Topic | Default taken | Owner can change by |
|---|---|---|
| Name | Squeeze, chosen by the owner | saying so; it appears in `copy.js`, `index.html` and docs |
| Traffic | shifts keep right, because the car models are left-hand drive; the first nine streets keep left | asking for the other side |
| Look | real car, building and tree models (CC BY, credited in the game) and photographed surfaces (CC0) | - |
| Language | rules in Blood 0.0.19 (WASM), drawing in JavaScript + three.js | see Architecture |
| Hosting | static files on GitHub Pages, no accounts, no tracking | - |

## Use cases
| ID | Title | Description |
|---|---|---|
| UC01 | Drive | Drive a four-wheeler from the seat with centre and side mirrors, or from above |
| UC02 | Crash and retry | Hit something, learn what, be back at the start at once, as often as needed |
| UC03 | Park or get out | Finish a street by stopping inside a bay or by reaching an exit |
| UC05 | Work a shift | Be today's driver, or pick a job: follow the sat-nav, make the stops, look after what you carry, get paid |
| UC04 | Add a pack | Drop a JSON file in and get new streets without touching code |

## Architecture
- `core/sim.blood`: vehicle motion, contact, clearance, parking, traffic and falling debris. Pure functions over flat buffers, no imports, 120 steps a second, so a drive is repeatable. Compiled to WASM and committed as `web/js/core-wasm.js`; a digest test fails if it is stale.
- `web/js/`: `core.js` wraps the module, `level.js` turns pack JSON into buffers, `view.js` draws the street with `carbody.js` (dents), `models.js` (props and cabin), `ik.js` (two-bone limbs), `fracture.js` (Voronoi pieces), `fx.js` (wet road, fire, rain, breakage, motion blur) and `hud.js`; `input.js`, `audio.js`, `copy.js`, `main.js` runs the loop.
- Shifts: `world.js` lays out the town (12 blocks, traffic on every road) and the mountain pass (1.3 km, 67 m of climb, four hairpins); `lanes.js` turns lanes into what the core drives along; `shift.js` picks the day's job, weather and trouble from a seed and runs the clock, stops, care and pay.
- Drawing a shift: `assets.js` loads models and draws traffic as instances, with a tenth of the triangles beyond 34 m; `scenery.js` builds town and mountain; `sky.js` draws the sky that also lights everything. Models were prepared with `scripts/assets/`.
- `web/packs/`: tight streets. No build step; `web/` is exactly what is hosted.
- Blood is pre-1.0 and changes without notice, so its reach is limited to the core, its version is pinned, and nobody needs the compiler unless they edit `core/`.

## Fixtures and metrics
`tests/planner.mjs` searches real car motions (hybrid A*) with the shipped collision core, then replays the route through the ordinary controls with traffic on. A street that cannot be finished without contact fails the build.

## Acceptance criteria
| ID | Pri | Plat | UC | Criterion | Verification |
|---|---|---|---|---|---|
| A01 | P0 | host | UC01 | Turning circle equals wheelbase / tan(steer) within 5 cm; braking is longer on water | core.test |
| A02 | P0 | host | UC02 | Contact is a crash above 0.45 m/s and a recoverable scuff below it | core.test |
| A03 | P0 | host | UC03 | Every street starts clear and can be finished without contact | packs.test |
| A04 | P0 | web | UC01 | Three mirrors show live pictures; V switches to the top view | e2e.test |
| A05 | P0 | web | UC02 | After a crash one key returns the car to the start and counts the dent | e2e.test |
| A06 | P0 | web | UC03 | Parking wins, awards marks, and progress survives a reload | e2e.test |
| A07 | P0 | web | UC01 | Touch wheel and pedals work at 390 px wide with nothing off screen | e2e.test |
| A08 | P1 | web | UC04 | A missing pack gives a plain error screen | e2e.test |
| A09 | P1 | host | UC04 | A second pack ships with no change to code outside `web/packs/` | packs.test |
| A14 | P0 | host | UC01 | Traffic follows, queues and never touches another vehicle or a stopped player | spectacle.test, effects.test |
| A15 | P0 | web | UC02 | A hard crash breaks scenery into falling chunks, bends the body and starts a fire; a retry clears all but the dents | effects.test |
| A16 | P0 | web | UC01 | The driver's hands stay within 5 mm of the wheel rim over the steering range | effects.test |
| A29 | P0 | web | UC05 | A map shows the route, distance and time left; any marked place can be chosen by tap or from a list, and the job is one tap away again | shifts.test, e2e.test |
| A30 | P0 | web | UC05 | From the seat, a phone on the dashboard runs live navigation with the next turn, street and arrival time; tapping it opens the map | e2e.test |
| A17 | P0 | web | UC01 | Wet roads mirror the street, with puddles exactly where the physics has water | effects.test |
| A18 | P0 | web | UC01 | Headlights, street lamps and fires light night streets; L switches the headlights | effects.test |
| A19 | P0 | web | UC01 | Motion blur follows the car's movement and is off when the device asks for reduced motion | effects.test |
| A20 | P0 | web | UC01 | Every street draws from the seat and from above with no shader or WebGL error | effects.test |
| A21 | P0 | web | UC01 | One page adapts to phone, tablet and desktop, either way up: controls, gauges, buttons and mirrors stay on screen, apart, and at least 44 px to touch | layout.test |
| A10 | P0 | host | UC05 | Hills: a slope holds you back going up and pushes you going down | shifts.test |
| A22 | P0 | host | UC05 | At least six jobs, each with its own vehicle; no job on two days running; the same day is the same for everyone | shifts.test |
| A23 | P0 | host | UC05 | Eighteen sample shifts, three per job, in town and over the pass, can be finished on time without a dent | shifts.test |
| A24 | P0 | web | UC05 | In the browser a shift runs from first stop to pay, and a crash costs 12 seconds and puts you back on the road nearby | e2e.test, shifts.test |
| A25 | P0 | web | UC05 | Every job draws its real models from the seat, from behind and from above with no shader or WebGL error | effects.test |
| A26 | P0 | web | UC05 | Every model's author, licence and link is shown in the game | verify.sh, credits page |
| A27 | P0 | web | UC05 | Every shift starts with 12 licence points; speeding, the wrong side, the pavement, swerving, scrapes and crashes cost points and money; at zero you are pulled over unpaid; careful driving loses none | shifts.test, e2e.test |
| A28 | P0 | web | UC05 | The driver has modelled hands with jointed fingers that stay closed round the rim through the whole steering range | effects.test |
| A11 | P1 | host | UC03 | Valet streets: move several cars, and tow a trailer | packs.test |
| A12 | P1 | web | UC01 | UI audit clean on every screen, phone and desktop | ui audit |
| A13 | P1 | web | UC01 | 60 frames a second on the owner's phone with mirrors on | owner device |

## Conformance
| ID | Slice | Refs | Artifact | The owner confirms |
|---|---|---|---|---|
| O01 | S0 | UC01 | playable page | the car feels natural from the seat, and the mirrors help |
| O02 | S0 | UC02 | playable page | crashing is funny enough to retry |
| O04 | S1 | UC01 | playable page | the effects help the mood without hiding the driving |
| O05 | S2 | UC05 | playable page | it feels like a driving game, and the cars and town look real |
| O03 | S4 | UC01 | playable page | the name and the look |

## Slices
### S0 — Playable first pack
**Acceptance IDs:** A01 A02 A03 A04 A05 A06 A07 A08
Observable result: six streets, three vehicles, seat and top views, crash and retry, hosted as static files.
### S1 — Spectacle and Night shift
**Acceptance IDs:** A09 A14 A15 A16 A17 A18 A19 A20 A21
Observable result: three night streets in a second pack, with hard-surface vehicles, a driver whose arms follow the wheel, generated buildings, flowing traffic, wet reflections, live lights, breakage, fire, motion blur and a new instrument cluster.
### S2 — A different driver every day
**Acceptance IDs:** A10 A22 A23 A24 A25 A26 A27 A28 A29 A30
Observable result: open the page and you are today's driver, in a realistic vehicle, in a living town or on a mountain pass.
### S3 — Valet and trailer
**Acceptance IDs:** A11
Observable result: a street where other cars must be moved first, and one with a trailer.
### S4 — UI/UX polish
**Acceptance IDs:** A12
Observable result: approved personality, clean audit on every screen.
### S5 — Conformance and demo
**Acceptance IDs:** A13
Observable result: a recorded playthrough of every pack and a frame-rate check on a real phone.

## Toolchain and preflight
Play and test: Node 22 and Chromium. Edit the core: Blood 0.0.19, clang 20 and wasm-ld 20 (`scripts/build_core.sh`).

## CI and evidence strategy
`scripts/{setup,test,demo,verify}.sh` run in the shared `monorepo / verify` check. Logs live in `docs/evidence/<slice>/`.

## Autonomy and merge policy
Root `AGENTS.md` applies. Pages publishes only from `main`.

## Risks
| Risk | Answer |
|---|---|
| A Blood release breaks the core | version pinned, generated module committed, core is one small file that ports to any WASM language |
| Several renders a frame are heavy on old phones | four quality steps chosen from measured frame time: lower resolution, no reflections, side mirrors in turn, fewer shadow updates; to be measured on a device in S5 |
| A new pack is impossible to finish | the planner fails the build |
