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
const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
after(async () => { await browser.close(); server.close(); });
const shots = new URL('../artifacts/', import.meta.url).pathname; mkdirSync(shots, { recursive: true });
const pack = JSON.parse(readFileSync(new URL('../web/packs/first-dents.json', import.meta.url)));

async function open(opts = {}) {
  const page = await browser.newPage({ viewport: { width: 1280, height: 720 }, ...opts });
  page.errors = [];
  page.on('pageerror', e => page.errors.push(e.message));
  page.on('console', m => { if (m.type() === 'error' && !/fonts\.g|ERR_/.test(m.text())) page.errors.push(m.text()); });
  await page.goto(base + '?test'); await page.waitForFunction(() => window.game?.state === 'menu', null, { timeout: 60000 });
  return page;
}
const state = p => p.evaluate(() => game.state);

// Software-rendered pages are slow; two at a time keeps the run short.
describe('the game in Chromium', { concurrency: 2 }, () => {
test('the menu lists every street and Drive starts one', async () => {
  const p = await open();
  assert.equal(await p.locator('.level').count(), pack.levels.length + 3);
  await p.screenshot({ path: shots + 'menu.png' });
  await p.click('#play'); assert.equal(await state(p), 'drive');
  assert.deepEqual(p.errors, []); await p.close();
});

test('arrow keys drive the car', async () => {
  const p = await open(); await p.click('#play');
  const z = await p.evaluate(() => game.sim.s[1]);
  await p.keyboard.down('ArrowUp'); await p.waitForFunction(z => game.sim.s[1] < z - 0.4, z, { timeout: 20000 }); await p.keyboard.up('ArrowUp');
  await p.close();
});

test('a crash counts a dent, names what was hit, and one key puts you back at the start', async () => {
  const p = await open();
  await p.evaluate(() => { game.load(3); game.drive(); });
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
  await p.evaluate(([i, legs, src]) => {
    const Pilot = new Function('STEER', 'RAD', 'MOVER', `return (${src})`)(4, Math.PI / 180, 16), pilot = new Pilot(legs);
    game.load(i); game.drive(); game.pilot((s, dt) => pilot.control(s, dt)); game.frame(120 * 90);
  }, [i, path, Autopilot.toString()]);
  assert.equal(await state(p), 'won');
  assert.equal(await p.locator('#marks li').count(), 3);
  assert.equal(await p.locator('#marks li.got', { hasText: 'No scuffs' }).count(), 1);
  await p.waitForTimeout(600); await p.screenshot({ path: shots + 'parked.png' });
  await p.click('#primary'); assert.equal(await p.textContent('#street'), pack.levels[i + 1].name);
  await p.reload(); await p.waitForFunction(() => window.game?.state === 'menu', null, { timeout: 60000 });
  assert.ok(await p.locator('.level').nth(i).locator('i.got').count() > 0);
  assert.deepEqual(p.errors, []); await p.close();
});

test('all three mirrors show a picture that changes as the car moves, and V gives the top view', async () => {
  const p = await open();
  // A coarse fingerprint of each mirror's own render target.
  const look = () => p.evaluate(() => { game.view.draw(game.sim, 0.016); return game.view.mirrors.map(m => { const b = new Uint16Array(4 * 24 * 24), w = m.rt.width, h = m.rt.height; game.view.r.readRenderTargetPixels(m.rt, (w - 24) >> 1, (h - 24) >> 1, 24, 24, b); return [...b]; }); });
  await p.evaluate(() => { game.load(5); game.drive(); });
  const a = await look(); for (const m of a) assert.ok(new Set(m).size > 4, 'mirror must not be a flat colour');
  await p.screenshot({ path: shots + 'seat.png' });
  await p.evaluate(() => { game.sim.s[0] += 6; game.sim.s[1] += 3; });
  const b = await look(); a.forEach((m, i) => assert.notDeepEqual(b[i], m));
  await p.keyboard.press('KeyV'); assert.equal(await p.evaluate(() => game.view.top), true);
  assert.equal(await p.textContent('#view'), 'Seat view');
  await p.waitForTimeout(500); await p.screenshot({ path: shots + 'top.png' });
  await p.close();
});

test('on a phone the touch wheel and pedals drive, and nothing spills off the screen', async () => {
  const p = await open({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
  await p.waitForTimeout(1500); await p.screenshot({ path: shots + 'phone-menu.png' });
  const sky = await p.screenshot({ clip: { x: 0, y: 0, width: 390, height: 240 } });
  assert.ok(sky.length > 9000, `the street must show above the menu (${sky.length} bytes is a blank fill)`);
  await p.tap('#play'); assert.ok(await p.isVisible('#pedals'));
  await p.dispatchEvent('[data-pedal=go]', 'pointerdown', { pointerId: 1 });
  await p.waitForFunction(() => game.sim.s[3] > 0.2, null, { timeout: 20000 });
  await p.dispatchEvent('[data-pedal=go]', 'pointerup', { pointerId: 1 });
  const spill = await p.evaluate(() => [...document.querySelectorAll('button, #dash, #grip, #top > div')].filter(e => e.offsetParent !== null || getComputedStyle(e).position === 'fixed').map(e => [e.id || e.textContent, e.getBoundingClientRect()]).filter(([, r]) => r.width && (r.left < -1 || r.right > innerWidth + 1 || r.bottom > innerHeight + 1)).map(x => x[0]));
  assert.deepEqual(spill, []);
  await p.screenshot({ path: shots + 'phone.png' }); await p.close();
});

test('a missing pack gives a plain error screen instead of a blank page', async () => {
  const page = await browser.newPage();
  await page.route('**/packs/first-dents.json', r => r.fulfill({ status: 404, body: '' }));
  await page.goto(base); await page.waitForSelector('#error-title:visible');
  assert.equal(await page.textContent('#error-title'), 'The car would not start'); await page.close();
});
});
