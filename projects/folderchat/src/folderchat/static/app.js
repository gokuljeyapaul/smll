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
})();
