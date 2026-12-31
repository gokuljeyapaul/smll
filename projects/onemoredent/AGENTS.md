# AGENTS.md — onemoredent

Browser driving game. Read `docs/BUILD_PLAN.md` first; root `AGENTS.md` rules apply.

- **Driving rules live in `core/sim.blood` only.** JavaScript never re-implements motion, contact or parking checks. After editing, run `bash scripts/build_core.sh` (Blood 0.0.19, clang 20) and commit `web/js/core-wasm.js` with it.
- **`web/` is the product.** No bundler, no network calls beyond its own files and the web font, no tracking. three.js is vendored at 0.180.0.
- **Effects must be measurable.** Each one has a check in `tests/effects.test.mjs` that compares it on and off, and each must cope with the lowest quality step in `view.js`.
- **New streets are data.** Add a pack JSON and list it in `web/packs/index.json`; format in `README.md`. `tests/packs.test.mjs` must prove each street can be finished. Never loosen the planner to pass a street; widen the street.
- **Strings live in `web/js/copy.js`**, in the voice of `docs/PERSONALITY.md`. Fictional shop names only.
- `?test` exposes `window.game` for the browser suite. It adds no behaviour.
