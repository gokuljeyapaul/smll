// The shipped page in real Chromium: real WASM core, real WebGL, real key presses.
import test, { after, describe } from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync, readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import { serve } from '../scripts/serve.mjs';
import { loadCore } from '../web/js/core.js';
import { plan, Autopilot } from './planner.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const server = await serve(), base = `http://127.0.0.1:${server.address().port}/`;
const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--disable-gpu-watchdog'] });
after(async () => { await browser.close(); server.close(); });
const shots = new URL('../artifacts/', import.meta.url).pathname; mkdirSync(shots, { recursive: true });
const pack = JSON.parse(readFileSync(new URL('../web/packs/first-dents.json', import.meta.url)));

async function open(ask = '?test', opts = {}) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 }, ...opts });
  page.errors = [];
  page.on('pageerror', e => page.errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error' && !/fonts\.g|ERR_/.test(m.text())) page.errors.push(m.text()); });
  await page.goto(base + ask); await page.waitForFunction(() => window.game?.state === 'menu', null, { timeout: 60000 });
  // Drawing in software takes most of a second, so these pages draw now and then; effects.test looks at the drawing.
  await page.evaluate(() => { const v = game.view, draw = v.draw.bind(v); let last = 0; v.draw = (...a) => { if (!window.sharp && performance.now() - last < 2500) return; draw(...a); last = performance.now(); }; });
  return page;
}
const state = p => p.evaluate(() => game.state);

// Software-rendered pages are slow; two at a time keeps the run short.
describe('the game in Chromium', { concurrency: 2 }, () => {
test('the menu says who you are today, lists every job and street, and Drive starts', async () => {
  const p = await open();
  assert.equal(await p.textContent('#when'), 'Today'); assert.match(await p.textContent('#role'), /driver|commuter|Courier/i); assert.ok((await p.textContent('#story')).length > 20);
  assert.equal(await p.locator('.level').count(), 6 + pack.levels.length + 3);
  await p.screenshot({ path: shots + 'menu.png' });
  await p.click('#play'); assert.equal(await state(p), 'drive');
  assert.deepEqual(p.errors, []); await p.close();
});

test('arrow keys drive the car', async () => {
  const p = await open('?test&job=courier&shift=1'); await p.click('#play');
  const from = await p.evaluate(() => [game.sim.s[0], game.sim.s[1]]);
  await p.keyboard.down('ArrowUp'); await p.waitForFunction(q => Math.hypot(game.sim.s[0] - q[0], game.sim.s[1] - q[1]) > 0.4, from, { timeout: 20000 }); await p.keyboard.up('ArrowUp');
  await p.close();
});

test('on a tight spot a crash counts a dent, and one key puts you back at the start', async () => {
  const p = await open();
  await p.evaluate(async () => { await game.load(3); game.drive(); });
  const start = await p.evaluate(() => [...game.sim.s.slice(0, 3)]);
  for (const n of [1, 2]) {
    await p.evaluate(() => { game.pilot(() => [0, 1, 0]); game.frame(120 * 20); });
    assert.equal(await state(p), 'crash');
    assert.match(await p.textContent('#sheet-body'), new RegExp(`Dent number ${n}, at \\d+ km/h`));
    if (n === 1) { await p.waitForTimeout(500); await p.screenshot({ path: shots + 'crash.png' }); }
    await p.waitForTimeout(450); await p.keyboard.press('KeyR');
    assert.equal(await state(p), 'drive');
    assert.deepEqual(await p.evaluate(() => [...game.sim.s.slice(0, 3)].map(v => +v.toFixed(3))), start.map(v => +v.toFixed(3)));
  }
  assert.equal(await p.textContent('#dents'), '2 dents');
  assert.deepEqual(p.errors, []); await p.close();
});

test('parking properly wins, awards marks, survives a reload, and leads to the next street', async () => {
  const i = 1, { path } = plan(await loadCore(), pack.levels[i]);
  const p = await open();
  await p.evaluate(async ([i, legs, src]) => {
    const Pilot = new Function('STEER', 'RAD', 'MOVER', `return (${src})`)(4, Math.PI / 180, 16), pilot = new Pilot(legs);
    await game.load(i); game.drive(); game.pilot((s, dt) => pilot.control(s, dt)); game.frame(120 * 90);
  }, [i, path, Autopilot.toString()]);
  assert.equal(await state(p), 'won');
  assert.equal(await p.locator('#marks li').count(), 3);
  assert.equal(await p.locator('#marks li.got', { hasText: 'No scuffs' }).count(), 1);
  await p.waitForTimeout(600); await p.screenshot({ path: shots + 'parked.png' });
  await p.click('#primary'); await p.waitForFunction(() => game.state === 'drive', null, { timeout: 60000 }); assert.equal(await p.textContent('#street'), pack.levels[i + 1].name);
  await p.reload(); await p.waitForFunction(() => window.game?.state === 'menu', null, { timeout: 60000 });
  assert.ok(await p.locator('.level').nth(6 + i).locator('i.got').count() > 0);
  assert.deepEqual(p.errors, []); await p.close();
});

test('all three mirrors show a picture that changes as the car moves, and V steps through the views', async () => {
  const p = await open();
  // A coarse fingerprint of each mirror's own render target.
  const look = () => p.evaluate(() => { window.sharp = true; for (let i = 0; i < 3; i++) { game.view.snap = game.view.snap2 = true; game.view.draw(game.sim, 0.016); } return game.view.mirrors.map(m => { const b = new Uint16Array(4 * 24 * 24), w = m.rt.width, h = m.rt.height; game.view.r.readRenderTargetPixels(m.rt, (w - 24) >> 1, (h - 24) >> 1, 24, 24, b); window.sharp = false; return [...b]; }); });
  await p.evaluate(async () => { await game.load(5); game.drive(); });
  const a = await look(); for (const m of a) assert.ok(new Set(m).size > 4, 'mirror must not be a flat colour');
  await p.screenshot({ path: shots + 'seat.png' });
  await p.evaluate(() => { game.sim.s[0] += 6; game.sim.s[1] += 3; });
  const b = await look(); a.forEach((m, i) => assert.notDeepEqual(b[i], m));
  await p.keyboard.press('KeyV'); assert.equal(await p.evaluate(() => game.view.chase), true); await p.waitForTimeout(500); await p.screenshot({ path: shots + 'chase.png' });
  await p.keyboard.press('KeyV'); assert.equal(await p.evaluate(() => game.view.top), true);
  assert.equal(await p.textContent('#view'), 'Seat view');
  await p.waitForTimeout(500); await p.screenshot({ path: shots + 'top.png' });
  await p.close();
});

test('on a phone the touch wheel and pedals drive, and nothing spills off the screen', async () => {
  const p = await open('?test&job=courier&shift=1', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  await p.waitForTimeout(1500); await p.screenshot({ path: shots + 'phone-menu.png' });
  const sky = await p.screenshot({ clip: { x: 0, y: 0, width: 390, height: 240 } });
  assert.ok(sky.length > 9000, `the street must show above the menu (${sky.length} bytes is a blank fill)`);
  await p.tap('#play'); assert.ok(await p.isVisible('#pedals'));
  await p.dispatchEvent('[data-pedal=go]', 'pointerdown', { pointerId: 1 });
  await p.waitForFunction(() => game.sim.s[3] > 0.2, null, { timeout: 20000 });
  await p.dispatchEvent('[data-pedal=go]', 'pointerup', { pointerId: 1 });
  const spill = await p.evaluate(() => [...document.querySelectorAll('#top button, #touch button, #nav, #dash, #grip, #top > div')].filter(e => e.offsetParent !== null || getComputedStyle(e).position === 'fixed').map(e => [e.id || e.textContent, e.getBoundingClientRect()]).filter(([, r]) => r.width && r.height && (r.left < -1 || r.right > innerWidth + 1 || r.bottom > innerHeight + 1)).map(x => x[0]));
  assert.deepEqual(spill, []);
  await p.screenshot({ path: shots + 'phone.png' }); await p.close();
});

test('a shift is played from first stop to pay day, and a crash puts you back on the road', async () => {
  const p = await open('?test&job=ambulance&shift=1');
  await p.route('**/tests/autopilot.mjs', r => r.fulfill({ contentType: 'text/javascript', body: readFileSync(new URL('./autopilot.mjs', import.meta.url), 'utf8').replaceAll('../web/js/', '/js/') }));
  const r = await p.evaluate(async () => {
    const { Autopilot } = await import('/tests/autopilot.mjs'), go = () => { const a = new Autopilot(game.shift); game.pilot(s => a.drive(s)); }, text = q => document.querySelector(q).textContent;
    game.drive(); const first = text('#brief'); go(); game.frame(120 * 12); const near = [game.sim.s[0], game.sim.s[1]], turn = text('#turn');
    game.pilot(() => [0.5, 1, 0]); game.frame(120 * 20); const crashed = game.state, body = text('#sheet-body'), at = [game.sim.s[0], game.sim.s[1]], clock = game.shift.time;
    return { first, near, turn, crashed, body, at, clock };
  });
  assert.equal(r.first, 'Reach the patient'); assert.match(r.turn, /^(Left|Right|Turn|Pull|Stop)/); assert.equal(r.crashed, 'crash'); assert.match(r.body, /12 seconds/);
  await p.waitForTimeout(500); await p.click('#primary'); assert.equal(await state(p), 'drive');
  const back = await p.evaluate(async () => {
    const { Autopilot } = await import('/tests/autopilot.mjs'), text = q => document.querySelector(q).textContent, at = [game.sim.s[0], game.sim.s[1]], clock = game.shift.time, a = new Autopilot(game.shift);
    game.pilot(s => a.drive(s)); game.frame(120 * 400); return { at, clock, state: game.state, title: text('#sheet-title'), body: text('#sheet-body'), marks: [...document.querySelectorAll('#marks li')].map(l => [l.textContent, l.className]) };
  });
  assert.ok(Math.hypot(back.at[0] - r.at[0], back.at[1] - r.at[1]) < 40, 'back near the crash, not at the start'); assert.ok(back.clock >= r.clock + 11);
  assert.equal(back.state, 'won', JSON.stringify(back)); assert.equal(back.title, 'Shift done.'); assert.equal(back.marks.length, 3); assert.deepEqual(back.marks[2], ['Clean licence', 'missed']);
  assert.deepEqual(p.errors, []); await p.close();
});

test('a phone on the dashboard runs live navigation, and tapping it opens the map', async () => {
  const p = await open('?test&job=commuter&shift=1');
  const r = await p.evaluate(async () => { game.drive(); game.frame(60); game.view.draw(game.sim, 1 / 60); const f = game.view.phone, was = f.canvas.toDataURL().length, a = f.canvas.toDataURL(), text = f.says; for (let i = 0; i < 8; i++) { game.pilot(() => [0, 1, 0]); game.frame(60); } game.view.draw(game.sim, 1 / 60); return { was, moved: a !== f.canvas.toDataURL(), text, at: f.onScreen(game.view.cam, innerWidth, innerHeight), w: innerWidth, h: innerHeight }; });
  assert.ok(r.was > 5000 && r.moved, 'the map is drawn and moves with the car'); assert.match(r.text, /^(Left|Right|Turn).* onto .+(Street|Road|Lane|Avenue|Way)/); assert.ok(r.at.x > 0 && r.at.x < r.w && r.at.y > 0 && r.at.y < r.h);
  await p.evaluate(() => game.pilot(() => [0, 0, 1])); await p.mouse.click(r.at.x, r.at.y); assert.equal(await state(p), 'map'); assert.deepEqual(p.errors, []); await p.close();
});

test('the sat-nav shows the way on a map, and takes you anywhere you tap', async () => {
  const p = await open('?test&job=commuter&shift=1'); await p.evaluate(() => { game.drive(); game.view.chase = true; document.body.dataset.inside = false; game.frame(60); });
  const ink = sel => p.evaluate(q => { const c = document.querySelector(q), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let blue = 0, red = 0; for (let i = 0; i < d.length; i += 4) { if (d[i] < 60 && d[i + 1] < 130 && d[i + 2] > 170) blue++; if (d[i] > 170 && d[i + 1] < 70 && d[i + 2] < 60) red++; } return [blue, red]; }, sel);
  const [route, pin] = await ink('#satnav'); assert.ok(route > 200 && pin > 100, `dashboard map: ${route} route, ${pin} pin pixels`); assert.match(await p.textContent('#dest'), /(m|km), about \d+ min/);
  await p.screenshot({ path: shots + 'satnav.png' }); const clock = await p.evaluate(() => game.shift.time); await p.keyboard.press('m'); assert.equal(await state(p), 'map'); await p.waitForTimeout(200);
  const was = await p.inputValue('#places'), full = await ink('#bigmap'); assert.ok(full[0] > 500 && full[1] > 100); const box = await p.locator('#bigmap').boundingBox(); await p.mouse.click(box.x + box.width * 0.5, box.y + box.height * 0.5); const chosen = await p.inputValue('#places'); assert.notEqual(chosen, was); await p.screenshot({ path: shots + 'map.png' });
  assert.equal(await p.evaluate(() => game.shift.time), clock, 'looking at the map costs no time'); await p.click('#map-go'); assert.equal(await state(p), 'drive'); assert.deepEqual(await p.evaluate(() => [game.shift.target.id, !!game.shift.side]), [chosen, true]);
  await p.click('#nav'); await p.click('#map-job'); assert.equal(await p.evaluate(() => game.shift.target === game.shift.stop), true); assert.deepEqual(p.errors, []); await p.close();
});

test('bad driving is called out at once, costs points and pay, and an empty licence ends the shift', async () => {
  const p = await open('?test&job=taxi&shift=3');
  const r = await p.evaluate(() => {
    const text = q => document.querySelector(q).textContent, seen = []; game.drive(); game.frame(2); const full = text('#dents'), pips = document.querySelectorAll('#points i').length;
    const wild = () => { game.pilot(() => [0, 1, 0]); for (let i = 0; i < 400 && game.state === 'drive'; i++) { game.frame(12); const n = document.querySelector('#note.bad'); if (n && seen.at(-1) !== n.textContent) seen.push(n.textContent); } };
    wild(); return { full, pips, limit: text('#limit'), seen, state: game.state, points: game.shift.points, body: text('#sheet-body') };
  });
  assert.equal(r.full, 'Licence: 12 points'); assert.equal(r.pips, 12); assert.match(r.limit, /^(50|60)$/); assert.equal(r.state, 'crash'); assert.ok(r.points < 12); assert.match(r.body, /3 points/);
  const end = await p.evaluate(() => { for (let k = 0; k < 12 && !game.shift.banned; k++) { game.shift.law.t += 20; game.shift.scuff(); } if (game.state === 'crash') game.go(); game.frame(2); return { state: game.state, title: document.querySelector('#sheet-title').textContent, flash: document.body.dataset.banned, go: document.querySelector('#primary').textContent, saved: JSON.parse(localStorage.squeeze ?? '{}').levels?.['job/taxi'] }; });
  assert.deepEqual(end, { state: 'won', title: 'Pulled over.', flash: 'true', go: 'Drive it again', saved: undefined });
  await p.waitForTimeout(500); await p.screenshot({ path: shots + 'pulled-over.png' }); await p.click('#primary'); assert.equal(await state(p), 'drive'); assert.equal(await p.evaluate(() => game.shift.points), 12);
  assert.deepEqual(p.errors, []); await p.close();
});

test('a missing pack gives a plain error screen instead of a blank page', async () => {
  const page = await browser.newPage();
  await page.route('**/packs/first-dents.json', r => r.fulfill({ status: 404, body: '' }));
  await page.goto(base); await page.waitForSelector('#error-title:visible');
  assert.equal(await page.textContent('#error-title'), 'The car would not start'); await page.close();
});
});
