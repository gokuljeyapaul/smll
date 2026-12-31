import { loadCore, Sim, V, H, STEER, SLIP, JOLT, RAD } from './core.js';
import { buildLevel, goalMet, skew } from './level.js';
import { View } from './view.js';
import { Input } from './input.js';
import { Audio } from './audio.js';
import { Hud } from './hud.js';
import { COPY } from './copy.js';

const $ = id => document.getElementById(id), DT = 1 / 120, TEST = new URLSearchParams(location.search).has('test');
const save = (() => { try { return JSON.parse(localStorage.getItem('squeeze') ?? localStorage.getItem('one-more-dent')) ?? {}; } catch { return {}; } })();
save.levels ??= {}; save.muted ??= false;
const store = () => { try { localStorage.setItem('squeeze', JSON.stringify(save)); } catch {} };

let core, levels, view, cluster, brakes = false, input, audio = new Audio(), sim, level, built, index = 0;
let state = 'loading', time = 0, scuffs = 0, dents = 0, settled = 0, noteUntil = 0, lastJolt = -9, stateAt = 0, auto = null;

function text(id, t) { const e = $(id); if (e.textContent !== t) e.textContent = t; }
function setState(s) { state = s; stateAt = performance.now(); document.body.dataset.state = s; input.live = s === 'drive'; view.hero = s === 'menu'; }
function note(t, secs = 2.4) { text('note', t); $('note').classList.add('on'); noteUntil = performance.now() + secs * 1000; }

function load(i) {
  index = i; level = levels[i]; built = buildLevel(level);
  sim?.free(); sim = new Sim(core, built.vehicle, built); view.load(level, built);
  dents = 0; text('street', level.name); text('brief', level.brief); restart();
}
function restart() {
  sim.reset(built.start); sim.step(0, 0, 1, DT); time = scuffs = settled = 0; lastJolt = -9; auto = null; input.clear(); view.tidy(); view.shake = 0; view.v0 = 0; view.snap = true;
  $('note').classList.remove('on'); $('brief').classList.remove('faded'); text('dents', COPY.dents(dents));
}
function drive() { audio.start(); setState('drive'); document.activeElement?.blur(); }

function crash(prop, speed, i, v) {
  dents++; save.dents = (save.dents ?? 0) + 1; store();
  view.mark(sim.s); view.impact(sim, i, speed, Math.sign(v) || 1); view.shake = 0.35 + speed * 0.12; audio.crash(); brakes = true; hud(sim.gap(0), sim.gap(1), 1); setState('crash');
  const lines = COPY.crash[prop.t];
  text('sheet-title', lines[(dents - 1) % lines.length]); text('sheet-body', COPY.crashBody(dents, Math.max(1, Math.round(speed * 3.6))));
  $('marks').replaceChildren(); sheet(COPY.again, null); crack(); text('dents', COPY.dents(dents));
}
function win() {
  hud(sim.gap(0), sim.gap(1), 1);
  const off = skew(level.goal, sim.s[H]), marks = [[scuffs === 0, COPY.marks.clean], [time <= level.par, COPY.marks.quick(level.par)], level.goal.type === 'park' ? [off < 3 * RAD, COPY.marks.straight] : [dents === 0, COPY.marks.first]];
  const got = marks.filter(m => m[0]).length, old = save.levels[level.key] ?? 0;
  save.levels[level.key] = Math.max(got, old); save.done = { ...save.done, [level.key]: true }; store(); audio.win(); setState('won');
  const [title, body] = COPY.won[level.goal.type];
  text('sheet-title', title); text('sheet-body', `${body} ${time.toFixed(1)} s, ${dents ? COPY.dents(dents) : COPY.noDents}.`);
  $('marks').replaceChildren(...marks.map(([ok, name]) => { const li = document.createElement('li'); li.textContent = name; li.className = ok ? 'got' : 'missed'; li.setAttribute('aria-label', `${name}: ${ok ? 'yes' : 'no'}`); return li; }));
  sheet(index + 1 < levels.length ? COPY.next : COPY.menu, COPY.replay);
}
function sheet(primary, second) { text('primary', primary); text('second', second ?? ''); $('second').hidden = !second; setTimeout(() => $('primary').focus({ preventScroll: true }), 420); }
function primary() {
  if (performance.now() - stateAt < 380) return;   // swallow keys still held from the impact
  if (state === 'crash') { restart(); drive(); } else if (state === 'won') { if (index + 1 < levels.length) { load(index + 1); drive(); } else menu(); }
}
function second() { if (state === 'won') { dents = 0; restart(); drive(); } }

function crack() {
  const c = $('crack'), g = c.getContext('2d'), w = c.width = innerWidth, h = c.height = innerHeight, x = w * (0.35 + Math.random() * 0.3), y = h * (0.35 + Math.random() * 0.2);
  if (!view.inside) return;
  const ray = Array.from({ length: 13 }, (_, i) => { const a = i / 13 * 6.283 + Math.random() * 0.35, p = []; let r = 6, b = a; const end = Math.min(w, h) * (0.25 + Math.random() * 0.55); while (r < end) { p.push([x + Math.cos(b) * r, y + Math.sin(b) * r]); r += 18 + Math.random() * 46; b += (Math.random() - 0.5) * 0.16; } return p; });
  for (const [col, lw, o] of [['rgba(20,28,34,.35)', 2.6, 1.5], ['rgba(255,255,255,.85)', 1.3, 0]]) {
    g.strokeStyle = col; g.lineWidth = lw; g.beginPath();
    for (const p of ray) p.forEach(([a, b], i) => g[i ? 'lineTo' : 'moveTo'](a + o, b + o));
    for (let k = 1; k < 5; k++) ray.forEach((p, i) => { const q = ray[(i + 1) % ray.length]; if (p[k] && q[k] && (i * k) % 3) { g.moveTo(p[k][0] + o, p[k][1] + o); g.lineTo(q[k][0] + o, q[k][1] + o); } });
    g.stroke();
  }
}

function menu() {
  const next = levels.findIndex(l => !save.done?.[l.key]);
  load(next < 0 ? 0 : next); view.top = false; labels(); setState('menu'); list();
}
function list() {
  let pack = null; const out = [];
  levels.forEach((l, i) => {
    if (l.pack !== pack) { pack = l.pack; const h = document.createElement('h2'); h.textContent = pack; out.push(h); }
    const b = document.createElement('button'), n = document.createElement('span'), m = document.createElement('span'), got = save.levels[l.key] ?? 0;
    n.textContent = l.name; m.className = 'tally'; m.setAttribute('aria-label', save.done?.[l.key] ? `${got} of 3 marks` : 'not finished');
    for (let k = 0; k < 3; k++) { const d = document.createElement('i'); if (k < got) d.className = 'got'; m.append(d); }
    b.append(n, m); b.className = 'level'; b.setAttribute('aria-current', i === index); b.onclick = () => { if (i !== index) load(i); setState('menu'); list(); };
    b.ondblclick = drive; out.push(b);
  });
  $('levels').replaceChildren(...out);
}
function labels() {
  text('view', view.top ? COPY.view.seat : COPY.view.top); text('sound', save.muted ? COPY.sound.on : COPY.sound.off); audio.mute(save.muted);
}
function toggleView() { view.top = !view.top; view.snap = true; labels(); $('crack').width = 0; }

function tick(dt) {
  const s = sim.s, [st, th, br] = auto ? auto(sim, dt) : input.read(s[V], dt);
  const speed = Math.abs(s[V]), before = s[V], hit = sim.step(st, th, br, dt); time += dt;
  if (auto) input.steer = st;
  brakes = br > 0.05 || th * s[V] < 0;
  if (hit > 0) return crash(built.things[hit - 1], speed, hit - 1, before);
  if (hit < 0) { scuffs++; audio.scuff(); view.shake = 0.08; input.throttle = input.reverse = 0; note(COPY.scuff); }
  if (s[JOLT] > 1.25 && time - lastJolt > 1) { lastJolt = time; scuffs++; audio.thud(); view.shake = 0.14; note(COPY.hard); }
  if (s[SLIP] > 0.3 && speed > 2.5) note(COPY.slide, 0.8);
  const corners = sim.cornersIn(built.bay), g = level.goal;
  if (goalMet(g, corners, s[V], s[H])) { settled += dt; if (g.type === 'reach' || settled > 0.5) win(); } else {
    settled = 0;
    if (corners === 4 && g.type === 'park') note(skew(g, s[H]) > 90 * RAD ? COPY.nose : skew(g, s[H]) > 20 * RAD ? COPY.crooked : COPY.settle, 0.3);
  }
}

function hud(front, rear, dt) {
  const s = sim.s, kmh = Math.round(Math.abs(s[V]) * 3.6);
  text('kmh', String(kmh)); text('gear', s[V] < -0.05 || input.held.has('back') && s[V] <= 0.05 ? 'R' : 'D'); text('time', time.toFixed(0) + ' s'); text('beams', view.T.night || level.theme === 'basement' ? (view.lit ? COPY.beams.on : COPY.beams.off) : '');
  cluster.draw(sim, built, level.goal, view.dents, input.throttle || (input.reverse ?? 0), front, rear, dt);
  $('wheel').style.transform = `rotate(${-(s[STEER] / (built.vehicle.lock * RAD)) * 137}deg)`;
  if (time > 7) $('brief').classList.add('faded');
  if (performance.now() > noteUntil) $('note').classList.remove('on');
}

let then = 0, acc = 0;
function frame(now) {
  requestAnimationFrame(frame);
  const dt = Math.min(0.1, (now - then) / 1000 || 0); then = now;
  if (state === 'drive') {
    acc += dt; while (acc >= DT && state === 'drive') { acc -= DT; tick(DT); }
    const front = sim.gap(0), rear = sim.gap(1); hud(front, rear, dt);
    if (Math.abs(sim.s[V]) > 0.03) audio.sensor(sim.s[V] < 0 ? rear : front);
  }
  audio.run(sim.s[V], input.throttle || -(input.reverse ?? 0), state === 'drive');
  const h = input.held, yaw = h.has('lookL') ? 1.0 : h.has('lookR') ? -1.0 : input.drag.yaw, k = 1 - Math.exp(-dt * (input.drag.on ? 25 : 9));
  view.look.yaw += (Math.max(-1.5, Math.min(1.5, yaw)) - view.look.yaw) * k; view.look.pitch += (Math.max(-0.5, Math.min(0.4, input.drag.pitch)) - view.look.pitch) * k;
  view.draw(sim, dt, brakes && state !== 'menu');
}

async function boot() {
  text('loading', COPY.loading);
  const get = async f => { const r = await fetch(f); if (!r.ok) throw new Error(`${f}: ${r.status}`); return r.json(); };
  [core, levels] = await Promise.all([loadCore(), get('packs/index.json').then(i => Promise.all(i.packs.map(p => get('packs/' + p)))).then(ps => ps.flatMap(p => p.levels.map(l => ({ ...l, pack: p.name, key: `${p.id}/${l.id}` }))))]);
  await Promise.race([document.fonts?.load('800 40px Overpass'), new Promise(r => setTimeout(r, 1200))]).catch(() => {});
  view = new View($('scene'), core); cluster = new Hud($('gauge'), $('radar')); input = new Input($('scene'), $('grip'), document.querySelectorAll('[data-pedal]'));
  text('help', matchMedia('(pointer: coarse)').matches ? COPY.controls.touch : COPY.controls.keys);
  $('play').onclick = drive; $('primary').onclick = primary; $('second').onclick = second; $('home').onclick = menu;
  $('view').onclick = () => { toggleView(); $('view').blur(); }; $('restart').onclick = () => { restart(); drive(); };
  $('sound').onclick = () => { save.muted = !save.muted; store(); labels(); $('sound').blur(); };
  addEventListener('keydown', e => {
    if (e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.code === 'KeyV' && state !== 'menu') toggleView();
    if (e.code === 'KeyL') view.lit = !view.lit;
    if (e.code === 'KeyR') { if (state === 'crash') primary(); else if (state === 'drive') restart(); else if (state === 'won') second(); }
    if (e.code === 'Escape' && state !== 'menu') menu();
    if (e.code === 'Space' && state === 'crash') { e.preventDefault(); primary(); }
    if (e.code === 'Enter' && state === 'menu' && document.activeElement === document.body) drive();
  });
  addEventListener('resize', () => view.resize());
  $('scene').addEventListener('webglcontextlost', () => location.reload());
  document.addEventListener('visibilitychange', () => { if (document.hidden) { audio.run(0, 0, false); input.held.clear(); } });
  menu(); requestAnimationFrame(frame);
  if (TEST) window.game = { get state() { return state; }, get sim() { return sim; }, get level() { return level; }, get time() { return time; }, get dents() { return dents; }, view, levels, load, drive, menu, pilot(f) { auto = f; }, tick, frame(n) { for (let i = 0; i < n && state === 'drive'; i++) tick(DT); } };
}
boot().catch(e => {
  console.error(e); document.body.dataset.state = 'error';
  text('error-title', COPY.error.title); text('error-body', COPY.error.body); $('reload').onclick = () => location.reload();
});
