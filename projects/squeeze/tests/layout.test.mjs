// Phone, tablet and desktop: controls, gauges, buttons and mirrors never cover each other or leave the screen.
import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
import { serve } from '../scripts/serve.mjs';

const { chromium } = createRequire(import.meta.url)('playwright');
const server = await serve(), base = `http://127.0.0.1:${server.address().port}/`;
const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--disable-gpu-watchdog'] });
after(async () => { await browser.close(); server.close(); });

const SIZES = [['small phone', 360, 640, 1], ['phone', 390, 844, 1], ['phone on its side', 844, 390, 1], ['small phone on its side', 667, 375, 1], ['tablet', 820, 1180, 1], ['tablet on its side', 1180, 820, 1], ['laptop', 1280, 720, 0], ['desktop', 1920, 1080, 0]];

test('one page, turned and resized through every screen size, keeps everything visible and apart', async t => {
  for (const touch of [1, 0]) {
    const p = await browser.newPage({ viewport: { width: 390, height: 844 }, hasTouch: !!touch, isMobile: !!touch });
    await p.goto(base + '?test&job=lorry&shift=1'); await p.waitForFunction(() => window.game?.state === 'menu', null, { timeout: 60000 });
    await p.evaluate(async () => { window.requestAnimationFrame = () => 0; await new Promise(r => setTimeout(r, 60)); game.view.fixed = true; });
    for (const [name, w, h] of SIZES.filter(s => s[3] === touch)) await t.test(`${name} ${w}x${h}`, async () => {
      await p.setViewportSize({ width: w, height: h }); await p.waitForTimeout(150);
      const { bad, small, title } = await p.evaluate(async () => {
        const bad = [], small = [], title = document.title;
        const box = (n, e) => { const r = e.getBoundingClientRect(); return { n, l: r.left, t: r.top, r: r.right, b: r.bottom }; };
        const inside = q => { if (q.l < -1 || q.t < -1 || q.r > innerWidth + 1 || q.b > innerHeight + 1) bad.push(q.n + ' off screen'); };
        await game.menu(); const menu = document.getElementById('menu'); [menu, ...menu.querySelectorAll('h1, #play')].forEach(e => inside(box(e.id || e.tagName, e)));
        game.drive(); game.frame(10);
        document.getElementById('brief').classList.remove('faded'); const seen = [['#nav'], ['#grip'], ['#pedals [data-pedal=back]'], ['#pedals [data-pedal=brake]'], ['#pedals [data-pedal=go]'], ['#dash'], ['#top > div:first-child'], ['#view'], ['#restart'], ['#sound'], ['#home']].map(([s]) => box(s, document.querySelector(s))).filter(q => q.r > q.l);
        for (const m of game.view.mirrors) { const { x, y } = m.g.position, k = m.g.scale.y; seen.push({ n: m.name + ' mirror', l: x - k * m.aspect / 2, r: x + k * m.aspect / 2, t: innerHeight - y - k / 2, b: innerHeight - y + k / 2 }); }
        seen.forEach((a, i) => { inside(a); for (const b of seen.slice(i + 1)) if (Math.min(a.r, b.r) - Math.max(a.l, b.l) > 1 && Math.min(a.b, b.b) - Math.max(a.t, b.t) > 1) bad.push(`${a.n} covers ${b.n}`); });
        for (const q of seen.filter(q => /pedal|#view|#restart|#sound|#home/.test(q.n))) if (Math.min(q.r - q.l, q.b - q.t) < 43.5) small.push(q.n);
        return { bad, small, title };
      });
      assert.deepEqual(bad, []); assert.deepEqual(small, []); assert.equal(title, 'Squeeze');
    });
    await p.close();
  }
});
