/* folderchat UI glue.
   htmx drives the interactions and swaps (ask shell, uploads, deletes); the SSE
   stream is consumed by the small vanilla glue below because the official htmx
   2.0.x SSE extension is incompatible with its own core distribution
   (selectAndSwap is not exported by any 2.0.x minified core) — see
   docs/evidence/S1/summary.json limitations.

   R3 (issue #118, the calm librarian): every user-visible string this script
   can produce comes from static/copy.json — the server renders it onto the
   elements as data-* attributes, so no prose lives in this file.
*/
(function () {
  'use strict';

  function shareText(btn) {
    // R2: scoped to the turn's own result block — with a thread of turns,
    // #share-text ids repeat and a global lookup would copy the wrong turn.
    var scope = btn && btn.closest ? btn.closest('.result-block') : null;
    var el = scope ? scope.querySelector('.share-text') : null;
    if (!el) { el = document.getElementById('share-text'); }
    return el ? el.textContent : '';
  }

  function afterSwapHooks() {
    var os = document.getElementById('os-share-btn');
    if (os && navigator.share) { os.hidden = false; }
    var cited = document.getElementById('cited');
    if (cited && cited.scrollIntoView) { cited.scrollIntoView({ block: 'center' }); }
    // R2 conversation mode: sync the hidden conversation-id inputs from the
    // swapped content's data-new-cid (the ask turn carries it; /conv/end's
    // response carries an empty one to clear). The LAST match wins: the
    // conv-root itself also carries the attribute (empty) and precedes every
    // turn in the DOM, so a first-match lookup would always clear the id.
    var matches = document.querySelectorAll('[data-new-cid]');
    var nc = matches.length ? matches[matches.length - 1] : null;
    if (nc) {
      var val = nc.getAttribute('data-new-cid') || '';
      ['conv-cid', 'end-cid'].forEach(function (id) {
        var el = document.getElementById(id);
        if (el && el.value !== val) { el.value = val; }
      });
    }
    // R2-ui (issue #111) designed states: retire the empty state the moment a
    // turn lands (it comes back fresh when /conv/end swaps the root), and
    // retire a turn's loading status once its result block is in.
    var empty = document.getElementById('thread-empty');
    if (empty) { empty.hidden = !!document.querySelector('#answer-area .turn'); }
    Array.prototype.forEach.call(document.querySelectorAll('.turn'), function (t) {
      var st = t.querySelector('.status');
      if (st && t.querySelector('.result-block')) { st.hidden = true; }
    });
  }

  function connectSSE(elt) {
    var url = elt.getAttribute('sse-connect');
    if (!url || elt.dataset.sseConnected) { return; }
    elt.dataset.sseConnected = '1';
    var targets = elt.querySelectorAll('[sse-swap]');
    var es = new EventSource(url);
    targets.forEach(function (t) {
      var name = t.getAttribute('sse-swap');
      es.addEventListener(name, function (ev) {
        var swap = t.getAttribute('hx-swap') || 'innerHTML';
        if (swap === 'beforeend') { t.insertAdjacentHTML('beforeend', ev.data); }
        else { t.innerHTML = ev.data; }
        afterSwapHooks();
      });
    });
    es.addEventListener('done', function () {
      setTimeout(function () { es.close(); }, 250);
    });
  }

  function wireSSE() {
    document.querySelectorAll('[sse-connect]').forEach(connectSSE);
  }

  document.addEventListener('htmx:afterSwap', function () { wireSSE(); afterSwapHooks(); });

  document.addEventListener('click', function (ev) {
    var btn = ev.target.closest ? ev.target.closest('#share-btn') : null;
    if (btn && navigator.clipboard && navigator.clipboard.writeText) {
      // the feedback copy comes from copy.json (rendered as data attributes)
      var ok = btn.getAttribute('data-copy-ok');
      var fail = btn.getAttribute('data-copy-fail');
      navigator.clipboard.writeText(shareText(btn)).then(function () {
        btn.dataset.copied = '1';
        if (ok) { btn.textContent = ok; }
      }, function () {
        if (fail) { btn.textContent = fail; }
      });
      return;
    }
    var os = ev.target.closest ? ev.target.closest('#os-share-btn') : null;
    if (os && navigator.share) {
      navigator.share({ text: shareText(os) }).catch(function () { /* cancelled */ });
    }
  });

  wireSSE();
  afterSwapHooks();

  // R2-ui (issue #111): the light+dark theme system. The OS scheme drives the
  // tokens until the user chooses; the choice lands as data-theme on the root
  // (overriding the media query) and persists via localStorage. The button
  // reflects the current state through aria-pressed and an accessible label —
  // the label copy comes from copy.json (data-label-dark/light).
  (function () {
    var KEY = 'folderchat-theme';
    var root = document.documentElement;
    function schemeDark() {
      return !!(window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
    }
    function isDark() {
      var attr = root.getAttribute('data-theme');
      if (attr === 'dark') { return true; }
      if (attr === 'light') { return false; }
      return schemeDark();
    }
    function apply(choice) {
      if (choice === 'light' || choice === 'dark') { root.setAttribute('data-theme', choice); }
      else { root.removeAttribute('data-theme'); }
    }
    try {
      var saved = localStorage.getItem(KEY);
      if (saved === 'light' || saved === 'dark') { apply(saved); }
      else if (saved === 'system') { apply(null); }
    } catch (e) { /* storage refused — the OS scheme still drives the tokens */ }
    function syncButton() {
      var btn = document.getElementById('theme-toggle');
      if (!btn) { return; }
      var dark = isDark();
      btn.setAttribute('aria-pressed', dark ? 'true' : 'false');
      var label = btn.getAttribute(dark ? 'data-label-light' : 'data-label-dark');
      if (label) { btn.setAttribute('aria-label', label); }
    }
    document.addEventListener('click', function (ev) {
      var btn = ev.target.closest ? ev.target.closest('#theme-toggle') : null;
      if (btn) {
        var next = isDark() ? 'light' : 'dark';
        apply(next);
        try { localStorage.setItem(KEY, next); } catch (e) { /* session-only choice */ }
        syncButton();
        return;
      }
      // the settings screen's explicit theme choices (PERSONALITY §8)
      var choice = ev.target.closest ? ev.target.closest('[data-theme-choice]') : null;
      if (choice) {
        var val = choice.getAttribute('data-theme-choice');
        try { localStorage.setItem(KEY, val); } catch (e) { /* session-only */ }
        apply(val === 'system' ? null : val);
        syncButton();
      }
    });
    if (window.matchMedia) {
      var mq = window.matchMedia('(prefers-color-scheme: dark)');
      if (mq.addEventListener) { mq.addEventListener('change', syncButton); }
    }
    syncButton();
  })();

  // R3 (issue #118): the offline banner — the personality's offline state,
  // shown the moment the device goes offline, hidden when it is back.
  (function () {
    function sync() {
      var banner = document.getElementById('offline-banner');
      if (banner) { banner.hidden = navigator.onLine; }
    }
    window.addEventListener('online', sync);
    window.addEventListener('offline', sync);
    sync();
  })();
})();
