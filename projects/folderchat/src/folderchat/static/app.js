/* folderchat UI glue.
   htmx drives the interactions and swaps (ask shell, uploads, deletes); the SSE
   stream is consumed by the small vanilla glue below because the official htmx
   2.0.x SSE extension is incompatible with its own core distribution
   (selectAndSwap is not exported by any 2.0.x minified core) — see
   docs/evidence/S1/summary.json limitations.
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
      navigator.clipboard.writeText(shareText(btn)).then(function () {
        btn.dataset.copied = '1';
        btn.textContent = 'Copied to clipboard';
      }, function () {
        btn.textContent = 'Copy failed — select the text below manually';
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
  // reflects the current state through aria-pressed and an accessible label.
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
    try {
      var saved = localStorage.getItem(KEY);
      if (saved === 'light' || saved === 'dark') { root.setAttribute('data-theme', saved); }
    } catch (e) { /* storage refused — the OS scheme still drives the tokens */ }
    function syncButton() {
      var btn = document.getElementById('theme-toggle');
      if (!btn) { return; }
      var dark = isDark();
      btn.setAttribute('aria-pressed', dark ? 'true' : 'false');
      btn.setAttribute('aria-label', dark ? 'Switch to light theme' : 'Switch to dark theme');
    }
    document.addEventListener('click', function (ev) {
      var btn = ev.target.closest ? ev.target.closest('#theme-toggle') : null;
      if (!btn) { return; }
      var next = isDark() ? 'light' : 'dark';
      root.setAttribute('data-theme', next);
      try { localStorage.setItem(KEY, next); } catch (e) { /* session-only choice */ }
      syncButton();
    });
    if (window.matchMedia) {
      var mq = window.matchMedia('(prefers-color-scheme: dark)');
      if (mq.addEventListener) { mq.addEventListener('change', syncButton); }
    }
    syncButton();
  })();
})();
