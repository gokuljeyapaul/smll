import { loadCore, Sim, V, H, STEER, SLIP, JOLT, RAD } from './core.js';
import { buildLevel, goalMet, skew } from './level.js';
import { JOBS, daily, planShift, Shift } from './shift.js';
import { LICENCE, OFFENCES } from './law.js';
import { View } from './view.js';
import { along } from './lanes.js';
import { Input } from './input.js';
import { Audio } from './audio.js';
import { Hud } from './hud.js';
import { SatNav } from './satnav.js';
import { COPY } from './copy.js';

const ASK = new URLSearchParams(location.search), TEST = ASK.has('test'), $ = id => document.getElementById(id), DT = 1 / 120;
const save = (() => { try { return JSON.parse(localStorage.getItem('squeeze') ?? localStorage.getItem('one-more-dent')) ?? {}; } catch { return {}; } })();
save.levels ??= {}; save.muted ??= false;
const store = () => { try { localStorage.setItem('squeeze', JSON.stringify(save)); } catch {} };

const THEME = { clear: 'clear', dusk: 'dusk', rain: 'rain', night: 'nightfall', mist: 'mist', storm: 'tempest' };
let shift = null, plan = null, waiting = 0;
let core, levels, view, cluster, brakes = false, input, audio = new Audio(), sim, level, built, index = 0;
let badUntil = 0, honked = -9, state = 'loading', time = 0, scuffs = 0, dents = 0, settled = 0, noteUntil = 0, lastJolt = -9, stateAt = 0, auto = null;

function text(id, t) { const e = $(id); if (e.textContent !== t) e.textContent = t; }
function setState(s) { state = s; stateAt = performance.now(); document.body.dataset.state = s; input.live = s === 'drive'; view.hero = s === 'menu'; }
// A ticket outranks a passing remark, so remarks wait until it has been read.
function note(t, secs = 2.4, bad = false) { if (!bad && performance.now() < badUntil) return; text('note', t); $('note').classList.add('on'); $('note').classList.toggle('bad', bad); noteUntil = performance.now() + secs * 1000; if (bad) badUntil = noteUntil; }
function licence() { const n = shift?.points ?? 0; text('dents', shift ? COPY.licence(n) : COPY.dents(dents)); if (!shift) return; const e = $('points'); if (!e.children.length) e.append(...Array.from({ length: LICENCE }, () => document.createElement('i'))); [...e.children].forEach((p, i) => { p.className = i < n ? 'on' : ''; }); e.classList.toggle('low', n < 5); text('limit', String(built.limit)); }

// Bring up a street or a shift. The old one stays on screen until the new one is ready.
async function open(l, b, name, brief) {
  const turn = ++waiting; document.body.classList.add('busy'); text('play', COPY.loadingShift);
  const ok = await view.load(l, b, k => { if (turn === waiting) text('loading', `${COPY.loadingShift} ${Math.round(k * 100)}%`); }); if (!ok || turn !== waiting) return false;
  level = l; built = b; sim?.free(); sim = new Sim(core, b.vehicle, b); dents = 0; text('street', name); text('brief', brief); document.body.dataset.kind = shift ? 'shift' : 'street'; document.body.classList.remove('busy'); text('play', COPY.play); restart(); return true;
}
function load(i) { index = i; shift = plan = null; const l = levels[i]; return open(l, buildLevel(l), l.name, l.brief); }
function take(p) {
  plan = p; const s = shift = new Shift(p), c = COPY.job[p.job], w = s.world; w.start = s.start; w.bay = [0, 0, s.bay.w / 2, s.bay.l / 2, 0]; aimBay(w, s.stop);
  return open({ id: p.job, theme: THEME[p.weather], vehicle: p.vehicle, zones: [], ground: [], goal: { ...s.stop, ...s.bay, type: 'stop' }, hero: 0.75 }, w, c.name, order());
}
// The sat-nav. Pick a place on the map and it takes you there; the job is one tap away again.
const spot = q => shift.world.map === 'pass' ? COPY.passPlaces[q.id] : `${COPY.blocks[q.block]}, ${COPY.sides[q.side]}`, seconds = m => m / 7;
let small, big, pickd = null, trip = null;
const aim = () => { aimBay(built, shift.target); view.goal({ ...shift.target, ...shift.bay, type: 'stop' }); $('brief').classList.remove('faded'); text('brief', shift.side ? spot(shift.side) : order()); };
const showMap = () => { const w = shift.world, names = w.map === 'pass' ? w.stops.map(q => ({ x: q.x, z: q.z, text: COPY.passPlaces[q.id] })) : w.blocks.map(b => ({ x: b.x, z: b.z, text: COPY.blocks[b.n] })); big.draw({ built: w, s: sim.s, route: trip, target: pickd, night: view.T.night, whole: true, names, places: shift.places(sim) }); };
function choose(q) { pickd = q; trip = shift.world.route({ x: sim.s[0], z: sim.s[1], h: sim.s[H] }, q); $('places').value = q.id; text('map-eta', COPY.eta(trip.length, seconds(trip.length))); showMap(); }
function openMap() {
  if (!shift || state !== 'drive' || shift.dwell > 0) return; setState('map'); input.clear();
  const list = shift.places(sim), job = shift.stop; if (!list.includes(job)) list.push(job); $('places').replaceChildren(...list.map(q => new Option(q === job ? `${COPY.map.now}: ${spot(q)}` : spot(q), q.id))); $('map-job').hidden = !shift.side; choose(shift.target); $('map-go').focus({ preventScroll: true });
}
function closeMap(q) { if (state !== 'map') return; if (q !== undefined) { shift.visit(q, sim); aim(); } setState('drive'); document.activeElement?.blur(); hud(sim.gap(0), sim.gap(1), DT); }
function tapMap(e) { const r = $('bigmap').getBoundingClientRect(), [x, z] = big.from(e.clientX - r.left, e.clientY - r.top), list = [...shift.places(sim), shift.stop]; choose(list.reduce((a, b) => Math.hypot(b.x - x, b.z - z) < Math.hypot(a.x - x, a.z - z) ? b : a)); }
const aimBay = (w, q) => { w.bay[0] = q.x; w.bay[1] = q.z; w.bay[4] = q.r * RAD; };
const order = () => { const c = COPY.job[plan.job], list = plan.map === 'pass' ? c.pass : c.pick; return list[Math.min(shift.n, list.length - 1)]; };
function restart() {
  document.body.dataset.inside = !view.top && !view.chase;
  if (shift && (shift.time > 0 || shift.done)) { shift = new Shift(plan); shift.world = built; shift.guide({ x: shift.start.x, z: shift.start.z, h: shift.start.r * RAD }); }
  if (shift) { aimBay(built, shift.stop); view.goal({ ...shift.stop, ...shift.bay, type: 'stop' }); text('brief', order()); text('care-name', COPY.job[plan.job].care); dents = 0; }
  sim.reset(built.start); shift?.before(sim); sim.step(0, 0, 1, DT); time = scuffs = settled = 0; lastJolt = -9; auto = null; input.clear(); view.tidy(); view.shake = 0; view.v0 = 0; view.snap = true;
  badUntil = 0; honked = -9; document.body.dataset.banned = false;
  $('note').classList.remove('on'); $('brief').classList.remove('faded'); licence();
}
function drive() { audio.start(); setState('drive'); document.activeElement?.blur(); }

function crash(prop, speed, i, v) {
  dents++; save.dents = (save.dents ?? 0) + 1; store(); shift?.hit();
  view.mark(sim.s); view.impact(sim, i, speed, Math.sign(v) || 1); view.shake = 0.35 + speed * 0.12; audio.crash(); brakes = true; hud(sim.gap(0), sim.gap(1), 1); setState('crash');
  const lines = COPY.crash[prop.t];
  const kmh = Math.max(1, Math.round(speed * 3.6)); text('sheet-title', lines[(dents - 1) % lines.length]); text('sheet-body', shift ? COPY.crashShift(kmh) : COPY.crashBody(dents, kmh));
  $('marks').replaceChildren(); sheet(shift ? COPY.onward : COPY.again, null); crack(); licence();
}
// The end of a shift: three marks, and what you were paid.
function clockOff() {
  if (shift.banned) return pulled();
  hud(sim.gap(0), sim.gap(1), 1); const { marks, got, pay, fines } = shift.result(), c = COPY.job[plan.job], key = 'job/' + plan.job; save.levels[key] = Math.max(got, save.levels[key] ?? 0); save.done = { ...save.done, [key]: true }; save.earned = (save.earned ?? 0) + pay; save.next = { ...save.next, [plan.job]: (save.next?.[plan.job] ?? 1) + 1 }; store(); audio.win(); setState('won');
  text('sheet-title', COPY.shiftWon[0]); text('sheet-body', `${COPY.paid(pay, COPY.mins(shift.time))} ${fines && plan.job !== 'commuter' ? COPY.fined(fines) : ''}`.trim()); tally([[marks[0], COPY.shiftMarks.time], [marks[1], c.mark], [marks[2], COPY.shiftMarks.licence]]); sheet(COPY.another, COPY.replay);
}
// No points left: blue lights in the mirror, and a list of what it was for.
function pulled() {
  hud(sim.gap(0), sim.gap(1), 1); licence(); $('crack').width = 0; const count = {}; for (const o of shift.offences) count[o.kind] = (count[o.kind] ?? 0) + 1; audio.blues(); document.body.dataset.banned = true; setState('won');
  text('sheet-title', COPY.pulled[0]); text('sheet-body', COPY.pulled[1]); tally(Object.entries(count).map(([k, n]) => [false, COPY.times(COPY.offence[k], n)])); sheet(COPY.replay, COPY.menu);
}
const tally = marks => $('marks').replaceChildren(...marks.map(([ok, name]) => { const li = document.createElement('li'); li.textContent = name; li.className = ok ? 'got' : 'missed'; if (!shift?.banned) li.setAttribute('aria-label', `${name}: ${ok ? 'yes' : 'no'}`); return li; }));
function win() {
  hud(sim.gap(0), sim.gap(1), 1);
  const off = skew(level.goal, sim.s[H]), marks = [[scuffs === 0, COPY.marks.clean], [time <= level.par, COPY.marks.quick(level.par)], level.goal.type === 'park' ? [off < 3 * RAD, COPY.marks.straight] : [dents === 0, COPY.marks.first]];
  const got = marks.filter(m => m[0]).length, old = save.levels[level.key] ?? 0;
  save.levels[level.key] = Math.max(got, old); save.done = { ...save.done, [level.key]: true }; store(); audio.win(); setState('won');
  const [title, body] = COPY.won[level.goal.type];
  text('sheet-title', title); text('sheet-body', `${body} ${time.toFixed(1)} s, ${dents ? COPY.dents(dents) : COPY.noDents}.`);
  tally(marks);
  sheet(index + 1 < levels.length ? COPY.next : COPY.menu, COPY.replay);
}
function sheet(primary, second) { text('primary', primary); text('second', second ?? ''); $('second').hidden = !second; setTimeout(() => $('primary').focus({ preventScroll: true }), 420); }
function primary() {
  if (performance.now() - stateAt < 380) return;   // swallow keys still held from the impact
  if (state === 'crash') { if (shift) { const at = shift.crash(sim); if (shift.banned) return pulled(); sim.place(at); input.clear(); view.tidy(); view.snap = true; view.snap2 = true; $('crack').width = 0; } else restart(); drive(); }
  else if (state === 'won') { if (shift?.banned) { dents = 0; restart(); return drive(); } const go = shift ? take(planShift(plan.job, save.next[plan.job])) : index + 1 < levels.length ? load(index + 1) : null; if (go) go.then(ok => ok && drive()); else menu(); }
}
function second() { if (state === 'won') { if (shift?.banned) return menu(); dents = 0; restart(); drive(); } }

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

function menu() { view.top = false; view.chase = false; if (!plan && !level) plan = TEST && ASK.get('job') ? planShift(ASK.get('job'), +ASK.get('shift') || 1) : daily(); labels(); const back = () => { setState('menu'); card(); list(); }; if (!level) return take(plan).then(back); restart(); back(); }
// The front of the menu: who you are, what for, and what it's like out there.
function card() {
  const today = daily(), same = plan && plan.job === today.job && plan.seed === today.seed; text('when', shift ? same ? COPY.today + (save.day === today.seed ? '' : '') : '' : level.pack);
  if (shift) { const c = COPY.job[plan.job]; text('role', c.name); text('story', c.stories[plan.story % c.stories.length]); chips(COPY.facts(COPY.place[plan.map], COPY.weather[plan.weather], COPY.twist[plan.twist], COPY.allowed(COPY.mins(shift.limit)))); }
  else { text('role', level.name); text('story', level.brief); chips([]); }
}
const chips = l => $('facts').replaceChildren(...l.map(t => { const li = document.createElement('li'); li.textContent = t; return li; }));
function list() {
  const out = [], head = t => { const h = document.createElement('h2'); h.textContent = t; out.push(h); }, row = (name, key, on, pick) => {
    const b = document.createElement('button'), n = document.createElement('span'), m = document.createElement('span'), got = save.levels[key] ?? 0;
    n.textContent = name; m.className = 'tally'; m.setAttribute('aria-label', save.done?.[key] ? `${got} of 3 marks` : 'not finished');
    for (let k = 0; k < 3; k++) { const d = document.createElement('i'); if (k < got) d.className = 'got'; m.append(d); }
    b.append(n, m); b.className = 'level'; b.setAttribute('aria-current', on); b.onclick = () => { if (!on) pick().then(ok => { if (ok) { setState('menu'); card(); list(); } }); }; b.ondblclick = drive; out.push(b);
  };
  const today = daily(); if (!shift || plan.job !== today.job || plan.seed !== today.seed) row(`${COPY.today}: ${COPY.job[today.job].name}`, 'job/' + today.job, false, () => take(daily()));
  head(COPY.jobs); for (const j of Object.keys(JOBS)) row(COPY.job[j].name, 'job/' + j, !!shift && plan.job === j, () => take(planShift(j, save.next?.[j] ?? 1)));
  head(COPY.spots); levels.forEach((l, i) => row(l.name, l.key, !shift && i === index, () => load(i)));
  const at = $('levels').scrollTop; $('levels').replaceChildren(...out); $('levels').scrollTop = at;
}
function labels() {
  text('view', view.top ? COPY.view.seat : view.chase ? COPY.view.top : COPY.view.chase); text('sound', save.muted ? COPY.sound.on : COPY.sound.off); audio.mute(save.muted);
}
function toggleView() { setTimeout(() => { document.body.dataset.inside = view.inside; }); if (view.top) view.top = false; else if (view.chase) { view.chase = false; view.top = true; } else view.chase = true; view.snap = true; labels(); $('crack').width = 0; }

function tick(dt) {
  const s = sim.s, [st, th, br] = auto ? auto(sim, dt) : input.read(s[V], dt);
  // The faster you go, the less wheel you get: nobody turns full lock at 50.
  const full = built.vehicle.lock * RAD, most = Math.min(1, Math.atan(6.4 * built.vehicle.wheelbase / Math.max(1, s[V] * s[V])) / full * 1.15); shift?.before(sim);
  const speed = Math.abs(s[V]), before = s[V], hit = sim.step(auto ? st : Math.max(-most, Math.min(most, st)), th, br, dt); time += dt;
  if (auto) input.steer = st;
  brakes = br > 0.05 || th * s[V] < 0;
  if (hit > 0) return crash(built.things[hit - 1], speed, hit - 1, before);
  if (shift) { shift.after(sim, dt); time = shift.time; }
  if (hit < 0) { scuffs++; shift?.scuff(); audio.scuff(); view.shake = 0.08; input.throttle = input.reverse = 0; note(COPY.scuff); }
  if (s[JOLT] > 1.25 && time - lastJolt > 1) { lastJolt = time; scuffs++; audio.thud(); view.shake = 0.14; note(COPY.hard); }
  if (s[SLIP] > 0.3 && speed > 2.5) note(COPY.slide, 0.8);
  if (shift) return work();
  const corners = sim.cornersIn(built.bay), g = level.goal;
  if (goalMet(g, corners, s[V], s[H])) { settled += dt; if (g.type === 'reach' || settled > 0.5) win(); } else {
    settled = 0;
    if (corners === 4 && g.type === 'park') note(skew(g, s[H]) > 90 * RAD ? COPY.nose : skew(g, s[H]) > 20 * RAD ? COPY.crooked : COPY.settle, 0.3);
  }
}

function work() {
  const c = COPY.job[plan.job];
  for (const e of shift.events.splice(0)) {
    if (e === 'stop') { note(c.at[Math.min(shift.n, c.at.length - 1)] ?? c.at[0], 2.2); audio.sensor(9); }
    if (e === 'go') { aimBay(built, shift.stop); view.goal({ ...shift.stop, ...shift.bay, type: 'stop' }); text('brief', order()); $('brief').classList.remove('faded'); }
    if (e === 'arrived') { aim(); note(COPY.map.off, 2.6); audio.sensor(9); }
    if (e === 'late') note(COPY.late, 3); if (e === 'reroute') note(COPY.reroute, 1.4); if (e === 'done' || e === 'banned') return clockOff();
    const kind = e.startsWith('offence:') && e.slice(8); if (kind) { const o = OFFENCES[kind]; licence(); if (kind !== 'crash') { note(COPY.ticket(COPY.offence[kind], o.points, o.fine), 3, true); audio.ticket(); if (kind === 'side' || kind === 'weave') horn(); } }
  }
  if (shift.law.wrong) { horn(); if (shift.law.held.side > 0.9) note(COPY.keepRight, 0.6); } else if (shift.law.held.speed > 0.2 || shift.law.held.race > 0.1) note(COPY.slow(built.limit), 0.6);
  if (shift.rough > 2.5) note(COPY.rough, 1);
  if (shift.dwell > 0) input.throttle = 0;
}
// Whoever is near enough to mind leans on the horn.
function horn() { if (time - honked < 2.6) return; const o = sim.obs, s = sim.s; for (let i = sim.nObs - sim.nMover; i < sim.nObs; i++) if (Math.hypot(o[i * 6] - s[0], o[i * 6 + 1] - s[1]) < 24) { honked = time; return audio.honk(); } }
const ARROWS = { left: 'M36 42V26a10 10 0 0 0-10-10H8M18 6 8 16l10 10', right: 'M12 42V26a10 10 0 0 1 10-10h18M30 6l10 10-10 10', hairleft: 'M38 44V20a12 12 0 0 0-24 0v18M4 28l10 10 10-10', hairright: 'M10 44V20a12 12 0 0 1 24 0v18M44 28 34 38 24 28', stop: 'M24 42V8M10 22 24 8l14 14' };
let drawn = '';
function guide() {
  const n = shift.next; if (!n || !shift.target) return; const kind = (n.hairpin ? 'hair' : '') + n.side, d = COPY.near(n.d), near = n.side === 'stop' && shift.away < 14;
  if (drawn !== kind) { drawn = kind; $('arrow').setAttribute('d', ARROWS[kind]); } text('turn', near ? COPY.nav.here : COPY.nav[kind](d));
  text('dest', `${spot(shift.target)}. ${COPY.eta(shift.left, seconds(shift.left))}`); ring(); if (!view.inside) small.draw({ built, s: sim.s, route: shift.route, at: shift.at, target: shift.target, night: view.T.night });
  const left = shift.limit - shift.time; text('time', left >= 0 ? COPY.clock(COPY.mins(left)) : COPY.over(COPY.mins(-left))); $('care-bar').value = shift.care;
}
// The phone on the dashboard redraws ten times a second, which is plenty for a map.
let rang = 0;
function ring() {
  if (!view.inside || view.phone === undefined) return; const now = performance.now(); if (!TEST && now - rang < 100) return; rang = now;
  const n = shift.next, q = n.side === 'stop' ? shift.target : along(shift.route, Math.min(shift.route.length, shift.at + n.d + 16)), [way, i] = built.street(q.x, q.z), road = way === 'pass' ? COPY.streets.pass : COPY.streets[way][i];
  view.phone.draw({ built, s: sim.s, route: shift.route, at: shift.at, next: n, target: shift.target, night: view.T.night, place: spot(shift.target), onto: road, left: shift.left, secs: seconds(shift.left) });
}
function hud(front, rear, dt) {
  const s = sim.s, kmh = Math.round(Math.abs(s[V]) * 3.6);
  text('kmh', String(kmh)); text('gear', s[V] < -0.05 || input.held.has('back') && s[V] <= 0.05 ? 'R' : 'D'); if (shift) guide(); else text('time', time.toFixed(0) + ' s'); text('beams', view.T.night || view.T.dim || level.theme === 'basement' ? (view.lit ? COPY.beams.on : COPY.beams.off) : '');
  cluster.draw(sim, built, level.goal, view.dents, input.throttle || (input.reverse ?? 0), front, rear, dt, shift?.route);
  $('wheel').style.transform = `rotate(${-(s[STEER] / (built.vehicle.lock * RAD)) * 137}deg)`;
  if (time > 7 && !shift) $('brief').classList.add('faded');
  if (performance.now() > noteUntil) { $('note').classList.remove('on'); }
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
  if (!sim) return; audio.run(sim.s[V], input.throttle || -(input.reverse ?? 0), state === 'drive');
  const h = input.held, yaw = h.has('lookL') ? 1.0 : h.has('lookR') ? -1.0 : input.drag.yaw, k = 1 - Math.exp(-dt * (input.drag.on ? 25 : 9));
  view.look.yaw += (Math.max(-1.5, Math.min(1.5, yaw)) - view.look.yaw) * k; view.look.pitch += (Math.max(-0.5, Math.min(0.4, input.drag.pitch)) - view.look.pitch) * k;
  if (level && state !== 'map') view.draw(sim, dt, brakes && state !== 'menu');
}

async function boot() {
  text('loading', COPY.loading);
  const get = async f => { const r = await fetch(f); if (!r.ok) throw new Error(`${f}: ${r.status}`); return r.json(); };
  [core, levels] = await Promise.all([loadCore(), get('packs/index.json').then(i => Promise.all(i.packs.map(p => get('packs/' + p)))).then(ps => ps.flatMap(p => p.levels.map(l => ({ ...l, pack: p.name, key: `${p.id}/${l.id}` }))))]);
  await Promise.race([document.fonts?.load('800 40px Overpass'), new Promise(r => setTimeout(r, 1200))]).catch(() => {});
  view = new View($('scene'), core); cluster = new Hud($('gauge'), $('radar')); small = new SatNav($('satnav')); big = new SatNav($('bigmap')); input = new Input($('scene'), $('grip'), document.querySelectorAll('[data-pedal]'));
  text('help', matchMedia('(pointer: coarse)').matches ? COPY.controls.touch : COPY.controls.keys);
  text('credits', COPY.credits); $('play').onclick = () => { if (!document.body.classList.contains('busy')) drive(); }; $('primary').onclick = primary; $('second').onclick = second; $('home').onclick = menu;
  for (const [id, t] of [['map-title', COPY.map.title], ['map-open', COPY.map.open], ['map-close', COPY.map.close], ['map-hint', COPY.map.hint], ['map-go', COPY.map.go], ['map-job', COPY.map.job]]) text(id, t); $('places').setAttribute('aria-label', COPY.map.place);
  $('nav').onclick = openMap; let press = null; $('scene').addEventListener('pointerdown', e => { press = [e.clientX, e.clientY]; }); $('scene').addEventListener('pointerup', e => { if (press && shift && view.inside && Math.hypot(e.clientX - press[0], e.clientY - press[1]) < 8 && view.phone.hit(view.cam, e.clientX, e.clientY, innerWidth, innerHeight)) openMap(); press = null; }); $('map-close').onclick = () => closeMap(); $('map-go').onclick = () => closeMap(pickd); $('map-job').onclick = () => closeMap(null); $('bigmap').onclick = tapMap; $('places').onchange = e => choose([...shift.places(sim), shift.stop].find(q => q.id === e.target.value));
  $('view').onclick = () => { toggleView(); $('view').blur(); }; $('restart').onclick = () => { restart(); drive(); };
  $('sound').onclick = () => { save.muted = !save.muted; store(); labels(); $('sound').blur(); };
  addEventListener('keydown', e => {
    if (e.repeat || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.code === 'KeyM' || e.code === 'Escape' && state === 'map') return state === 'map' ? closeMap() : openMap();
    if (state === 'map') return;
    if (e.code === 'KeyV' && state !== 'menu') toggleView();
    if (e.code === 'KeyL') view.lit = !view.lit;
    if (e.code === 'KeyR') { if (state === 'crash') primary(); else if (state === 'drive') restart(); else if (state === 'won') { if (shift?.banned) primary(); else second(); } }
    if (e.code === 'Escape' && state !== 'menu') menu();
    if (e.code === 'Space' && state === 'crash') { e.preventDefault(); primary(); }
    if (e.code === 'Enter' && state === 'menu' && document.activeElement === document.body) drive();
  });
  addEventListener('resize', () => { view.resize(); if (state === 'map') showMap(); });
  $('scene').addEventListener('webglcontextlost', () => location.reload());
  document.addEventListener('visibilitychange', () => { if (document.hidden) { audio.run(0, 0, false); input.held.clear(); } });
  await menu(); requestAnimationFrame(frame);
  if (TEST) window.game = { get state() { return state; }, get sim() { return sim; }, get level() { return level; }, get time() { return time; }, get dents() { return dents; }, get shift() { return shift; }, get plan() { return plan; }, view, levels, load, go: () => { stateAt = -1e4; primary(); }, take: (j, n) => take(planShift(j, n)), drive, menu, pilot(f) { auto = f; }, tick, frame(n) { for (let i = 0; i < n && state === 'drive'; i++) tick(DT); if (state === 'drive') hud(sim.gap(0), sim.gap(1), DT); }, get auto() { return auto; } };
}
boot().catch(e => {
  console.error(e); document.body.dataset.state = 'error';
  text('error-title', COPY.error.title); text('error-body', COPY.error.body); $('reload').onclick = () => location.reload();
});
