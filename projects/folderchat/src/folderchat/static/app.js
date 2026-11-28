/* folderchat UI glue.
   htmx drives the interactions and swaps (ask shell, uploads, deletes); the SSE
   stream is consumed by the small vanilla glue below because the official htmx
   2.0.x SSE extension is incompatible with its own core distribution
   (selectAndSwap is not exported by any 2.0.x minified core) — see
   docs/evidence/S1/summary.json limitations.
*/
(function () {
  'use strict';

  function shareText() {
    var el = document.getElementById('share-text');
    return el ? el.textContent : '';
  }

  function afterSwapHooks() {
    var os = document.getElementById('os-share-btn');
    if (os && navigator.share) { os.hidden = false; }
    var cited = document.getElementById('cited');
    if (cited && cited.scrollIntoView) { cited.scrollIntoView({ block: 'center' }); }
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
      navigator.clipboard.writeText(shareText()).then(function () {
        btn.dataset.copied = '1';
        btn.textContent = 'Copied to clipboard';
      }, function () {
        btn.textContent = 'Copy failed — select the text below manually';
      });
      return;
    }
    var os = ev.target.closest ? ev.target.closest('#os-share-btn') : null;
    if (os && navigator.share) {
      navigator.share({ text: shareText() }).catch(function () { /* cancelled */ });
    }
  });

  wireSSE();
  afterSwapHooks();
})();
