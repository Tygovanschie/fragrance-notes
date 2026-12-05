// Counts one view of this perfume page for "most popular" on fragrancenotes.app (server/views.py, PRIVACY.md).
// Sends only the perfume id. Browsers only: bots that read pages without running scripts aren't counted, and
// neither are automated browsers, pages loaded in advance (prerender) until someone opens them, or the page
// right after voting. Sent to the API address directly, so it costs no Cloudflare Worker request.
(() => {
  const id = document.currentScript && document.currentScript.dataset.id;
  if (!id || !/^[0-9a-f]{12}$/.test(id) || navigator.webdriver || !navigator.sendBeacon) return;
  if (new URLSearchParams(location.search).has("vote")) return;
  const send = () => navigator.sendBeacon("https://api.fragrancenotes.app/views/seen", new URLSearchParams({ id }));
  if (document.prerendering) document.addEventListener("prerenderingchange", send, { once: true });
  else send();
})();
