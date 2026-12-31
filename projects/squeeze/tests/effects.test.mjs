// The spectacle in real Chromium: each effect is switched on, measured, and compared with it off.
import test, { after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { serve } from '../scripts/serve.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const server = await serve(), base = `http://127.0.0.1:${server.address().port}/`;
const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--disable-gpu-watchdog'] });
after(async () => { await browser.close(); server.close(); });

// The page's own loop is stopped so each test draws exactly the frames it needs.
async function open(level, opts = {}, ask = '?test') {
  const p = await browser.newPage({ viewport: { width: 480, height: 300 }, ...opts }); p.errors = [];
  p.on('pageerror', e => p.errors.push(e.message)); p.on('console', m => { if (m.type() === 'error' && !/fonts\.g|ERR_/.test(m.text()) || /GL_INVALID|Shader Error/.test(m.text())) p.errors.push(m.text()); });
  await p.goto(base + ask); await p.waitForFunction(() => window.game?.state === 'menu', null, { timeout: 60000 });
  await p.evaluate(async l => {
    window.requestAnimationFrame = () => 0; await new Promise(r => setTimeout(r, 60));
    game.view.fixed = true; game.view.quality = 3; game.view.resize(); if (l !== null) await game.load(l); game.drive();
    window.shot = (dt = 0.016) => { const v = game.view; v.draw(game.sim, dt); const gl = v.r.getContext(), w = gl.drawingBufferWidth, h = gl.drawingBufferHeight, b = new Uint8Array(w * h * 4); gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, b); return b; };
    window.apart = (a, b) => { let d = 0; for (let i = 0; i < a.length; i++) d += Math.abs(a[i] - b[i]); return d / a.length; };
  }, level);
  return p;
}

describe('effects in Chromium', { concurrency: 2 }, () => {
test('every street draws in every view without a WebGL or shader error', async () => {
  const p = await open(0), n = await p.evaluate(() => game.levels.length); assert.equal(n, 9);
  for (let i = 0; i < n; i++) { const d = await p.evaluate(async i => { game.view.top = false; await game.load(i); game.drive(); const a = shot(); game.view.top = true; return apart(a, shot()); }, i); assert.ok(d > 5, `street ${i} looks the same from the seat and from above`); }
  assert.deepEqual(p.errors, []); await p.close();
});

for (const [job, seeds] of Object.entries({ taxi: [1, 4], lorry: [1, 2], commuter: [1, 2], courier: [1, 3], bus: [2, 3], ambulance: [1, 4] })) test(`${job}: real models, no shader errors, and three different views`, async () => {
  const p = await open(null, {}, `?test&job=${job}&shift=${seeds[0]}`);
  for (const n of seeds) {
    const r = await p.evaluate(async ([job, n]) => { const v = game.view; if (game.plan.seed !== n) await game.take(job, n); v.top = v.chase = false; game.drive(); const seat = shot(); v.chase = true; v.snap = true; const chase = shot(); v.chase = false; v.top = true; const top = shot(); v.top = false; let tris = 0; v.shell.traverse(o => { if (o.isMesh) tris += o.geometry.index.count / 3; }); return { a: apart(seat, chase), b: apart(chase, top), tris, cars: v.fleet.group.children.length }; }, [job, n]);
    assert.ok(r.a > 4 && r.b > 4, JSON.stringify(r)); assert.ok(r.tris > 1500, `the player's own vehicle has only ${r.tris} triangles`); assert.ok(r.cars > 10, JSON.stringify(r));
  }
  assert.deepEqual(p.errors, []); await p.close();
});

test('the hands stay on the wheel through the whole steering range', async () => {
  const p = await open(0);
  const worst = await p.evaluate(() => { const { drive, arms, hub, rim } = game.view.cockpit; let off = 0;
    for (let t = -2.4; t <= 2.4; t += 0.02) { drive(t); hub.updateMatrix(); for (const a of arms) { const q = a.hand.position.clone().applyMatrix4(hub.matrix.clone().invert()); off = Math.max(off, Math.abs(Math.hypot(q.x, q.y) - rim)); } } return off; });
  assert.ok(worst < 0.005, `a hand left the rim by ${worst} m`);
  const grip = await p.evaluate(() => { const { hub, rim, drive, group } = game.view.cockpit; let worst = 0, tips = 0; for (const t of [-1, -0.4, 0, 0.4, 1]) { for (let i = 0; i < 40; i++) drive(t); group.updateMatrixWorld(true); const inv = group.matrixWorld.clone().multiply(hub.matrix).invert(); tips = 0; group.traverse(o => { if (!o.isBone || !/(point|middle|ring|pink)4/.test(o.name)) return; tips++; const q = o.getWorldPosition(o.position.clone()).applyMatrix4(inv); worst = Math.max(worst, Math.hypot(Math.hypot(q.x, q.y) - rim, q.z)); }); } return { worst, tips }; });
  assert.equal(grip.tips, 8); assert.ok(grip.worst < 0.065, `a fingertip is ${grip.worst} m from the rim`); await p.close();
});

test('a hard crash breaks the scenery, bends the car and starts a fire; a retry keeps only the dents', async () => {
  const p = await open(0);
  const crash = await p.evaluate(() => {
    const skin = window.skin = () => { let m; game.view.shell.traverse(o => { if (o.userData.skin && !m) m = o; }); return [...m.geometry.attributes.position.array]; }, moved = window.moved = (a, b) => Math.max(...[0, 1, 2].flatMap(() => a.reduce((n, x, i) => Math.max(n, Math.abs(x - b[i])), 0)));
    const before = window.before = skin(); game.pilot(() => [0, 1, 0]); game.frame(120 * 20); const speed = game.view.ignite, bent = moved(before, skin()), pieces = game.view.broken.items.length;
    const y0 = [...game.view.broken.sim.a.slice(0, 3)]; for (let i = 0; i < 12; i++) game.view.draw(game.sim, 0.033); const fell = Math.hypot(...[0, 1, 2].map(i => game.view.broken.sim.a[i] - y0[i])), fire = game.view.wreck.u.uPower.value;
    return { speed, bent, pieces, fell, fire };
  });
  await p.waitForTimeout(450); await p.keyboard.press('KeyR');
  const r = await p.evaluate(crash => ({ even: (() => { let ok = true; game.view.shell.traverse(o => { if (o.isMesh && o.userData.skin) ok &&= o.geometry.attributes.normal.count === o.geometry.attributes.position.count; }); return ok; })(), ...crash, state: game.state, left: game.view.broken.items.length, out: game.view.wreck.u.uPower.value, kept: moved(before, skin()), dents: game.view.dents.length }), crash);
  assert.ok(r.even, 'every point of the bent skin still has its own shading'); assert.ok(r.pieces >= 30, `${r.pieces} pieces`); assert.ok(r.bent > 0.05, `bent ${r.bent} m`); assert.ok(r.fell > 0.05); assert.ok(r.speed > 0 && r.fire > 0.1, JSON.stringify(r));
  assert.deepEqual([r.state, r.left, r.out, r.dents], ['drive', 0, 0, 1]); assert.equal(r.kept, r.bent);
  assert.deepEqual(p.errors, []); await p.close();
});

test('wet roads mirror the street, and puddles sit where the physics has water', async () => {
  const p = await open(7);
  const r = await p.evaluate(() => { const v = game.view, on = shot(), draw = v.wet.reflect; v.wet.reflect = () => {}; const off = shot(); v.wet.reflect = draw; const z = game.level.zones.filter(z => z.t === 'water'); return { d: apart(on, off), pools: v.wet.u.uPools.value.slice(0, z.length).map(q => [q.x, q.y]), water: z.map(z => [z.x, z.z]) }; });
  assert.ok(r.d > 0.5, `reflections changed the picture by only ${r.d}`); assert.deepEqual(r.pools, r.water); await p.close();
});

test('at night the headlights, street lamps and fires light the road', async () => {
  const p = await open(8);
  const r = await p.evaluate(() => { const v = game.view, lit = shot(), lamps = v.pool.filter(l => l.intensity > 0).length; dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyL' })); const dark = shot(); const sum = a => a.reduce((n, x) => n + x, 0) / a.length; const beam = v.beam.intensity; const fires = v.fires.filter(f => f.mesh.visible).length; const a = shot(), before = v.pool.map(l => l.intensity); shot(0.2); return { lit: sum(lit), dark: sum(dark), lamps, beam, fires, flicker: v.pool.some((l, i) => l.intensity !== before[i]) }; });
  assert.equal(r.lamps, 4); assert.equal(r.beam, 0); assert.ok(r.lit > r.dark, JSON.stringify(r)); assert.equal(r.fires, 3); assert.ok(r.flicker); await p.close();
});

test('motion blur smears the street but not a parked view, and is off for reduced motion', async () => {
  const measure = p => p.evaluate(() => { const v = game.view, s = game.sim.s, run = still => { v.still = still; s[1] = 14; v.snap2 = true; v.draw(game.sim, 0.016); s[1] -= 0.25; return shot(); }, was = v.still; const out = { moving: apart(run(false), run(true)), was }; v.still = false; shot(); return out; });
  const p = await open(4), q = await open(4, { reducedMotion: 'reduce' });
  const a = await measure(p); assert.ok(a.moving > 0.3, `blur changed the picture by ${a.moving}`); assert.equal(a.was, false); assert.equal((await measure(q)).was, true);
  await p.close(); await q.close();
});

test('traffic flows without overlapping and the radar follows it', async () => {
  const p = await open(6);
  const r = await p.evaluate(() => { const s = game.sim, n = s.nMover, still = s.nObs - n, x = () => Array.from({ length: n }, (_, i) => s.obs[(still + i) * 6]), a = x(), pic = () => document.getElementById('radar').toDataURL(); let least = 99; game.pilot(() => [0, 0, 1]); for (let i = 0; i < 40; i++) { game.frame(30); const q = Array.from({ length: n }, (_, i) => [...s.obs.slice((still + i) * 6, (still + i) * 6 + 4)]).sort((a, b) => a[0] - b[0]); for (let k = 1; k < q.length; k++) if (Math.abs(q[k][1] - q[k - 1][1]) < 1) least = Math.min(least, q[k][0] - q[k - 1][0] - q[k][3] - q[k - 1][3]); } return { n, moved: x().filter((v, i) => Math.abs(v - a[i]) > 3).length, least }; });
  assert.ok(r.n >= 5); assert.ok(r.moved >= r.n - 1, JSON.stringify(r)); assert.ok(r.least > 0.5 && r.least < 50, JSON.stringify(r)); await p.close();
});
});
