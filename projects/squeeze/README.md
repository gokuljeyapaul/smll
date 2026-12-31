# Squeeze

You’ll fit. Probably. A browser driving game about tight bays, bad roads and one unbothered cow, for phone, tablet and desktop.

![Fire lane, after a small misjudgement](docs/evidence/S1/fire-crash.jpg)

**Play online:** <https://gokuljeyapaul.github.io/smll/squeeze/>, once GitHub Pages is switched on for this repository.

**Play locally:** `node scripts/serve.mjs`, then open the printed address. There is no build step.

| Key | Does |
|---|---|
| Arrows or WASD | steer, go, brake then reverse |
| Space | brake |
| V | seat view or top view |
| Q, E, or drag | look around |
| L | headlights |
| R | restart |

On a phone or tablet, held either way: wheel on the left, pedals on the right.

## Add a street

Packs are JSON files in `web/packs/`, listed in `index.json`. Metres; `+x` is right, `-z` is up in the top view; `r` is degrees, 0 facing up, positive turning left.

```json
{
  "id": "my-pack", "name": "My pack",
  "levels": [{
    "id": "first", "name": "First", "vehicle": "hatch", "brief": "Park by the wall.", "par": 30, "theme": "street",
    "start": { "x": 0, "z": 8, "r": 0 },
    "goal": { "type": "park", "x": 0, "z": -6, "w": 2.6, "l": 5, "r": 0 },
    "ground": [{ "t": "road", "x": 0, "z": 0, "w": 8, "l": 30 }],
    "zones": [{ "t": "breaker", "x": 0, "z": 2, "w": 8, "l": 0.9 }],
    "props": [{ "t": "wall", "x": 0, "z": -9.5, "w": 6, "l": 0.3, "h": 1.6 }],
    "movers": [{ "t": "auto", "path": [[-20, 5], [20, 5]], "speed": 4, "wait": 3, "wrap": true }]
  }]
}
```

- **Vehicles:** `hatch`, `suv`, `van`. **Themes:** `street`, `lot`, `basement`, `wet`, `night`, `storm`.
- **Goals:** `park` (stop inside; `"nose": true` also fixes the direction) or `reach`.
- **Props:** `car suv auto bike cow tree cone bin bollard pillar lamp brazier`, plus `wall kerb building` with `w`, `l` (and `h`).
- **Zones:** `breaker pothole water gravel`. **Movers** walk their path and wait for you.
- **Traffic:** `"traffic": [{ "path": [[45, 3.6], [-45, 3.6]], "speed": 6, "every": 15, "mix": ["car", "auto"], "colors": ["#fff"] }]` fills a lane with a vehicle every 15 m. They keep their distance and queue behind you.

Then run `bash scripts/demo.sh`. It drives every street itself and fails if one cannot be finished without a scratch.

## How it is built

Driving, contact, parking, traffic and debris rules are written in [Blood](https://github.com/anomalyco/blood) (`core/sim.blood`) and compiled to a 28 KB WebAssembly module with no imports. JavaScript and [three.js](https://threejs.org) (MIT) draw the rest: no model or texture files, every car, building, flame and puddle is made in code. Dents stay on the car until you change street. Plan: [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md). Status: [docs/status.md](docs/status.md).
