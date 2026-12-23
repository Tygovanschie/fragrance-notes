// Perfume pages on fragrancenotes.app (server/pages.py frame(view=…); PRIVACY.md).
// 1. Counts one view of this perfume for "most popular" (server/views.py): sends only the perfume id, straight to the
//    API address, so it costs no Cloudflare Worker request. Browsers only: bots that read pages without running
//    scripts aren't counted, and neither are automated browsers, pages loaded in advance (prerender) until someone
//    opens them, or the page right after voting.
// 2. "Recently viewed": the last perfumes opened, kept in this browser only (localStorage "fn_recent") and never
//    sent anywhere. The Clear button removes them.
(() => {
  const me = document.currentScript;
  const d = me ? me.dataset : {};
  if (!d.id || !/^[0-9a-f]{12}$/.test(d.id)) return;

  if (!navigator.webdriver && navigator.sendBeacon && !new URLSearchParams(location.search).has("vote")) {
    const send = () => navigator.sendBeacon("https://api.fragrancenotes.app/views/seen", new URLSearchParams({ id: d.id }));
    if (document.prerendering) document.addEventListener("prerenderingchange", send, { once: true });
    else send();
  }

  const KEY = "fn_recent", MAX = 12, SHOW = 6;
  const ok = x => x && /^[0-9a-f]{12}$/.test(x.id) && /^\/perfume\/[0-9a-f]{12}(?:-[^\/?#\s]*)?$/.test(x.path) &&
    typeof x.name === "string" && typeof x.brand === "string" &&
    (!x.img || x.img.startsWith("https://api.fragrancenotes.app/photo/"));
  let list = [];
  try { list = JSON.parse(localStorage.getItem(KEY) || "[]").filter(ok); } catch (err) { return; }
  const others = list.filter(x => x.id !== d.id);
  const mine = { id: d.id, name: d.name || "", brand: d.brand || "", path: d.path || "", img: d.img || "" };
  if (!document.prerendering) {
    try { localStorage.setItem(KEY, JSON.stringify([mine, ...others].filter(ok).slice(0, MAX))); } catch (err) {}
  }

  const box = document.getElementById("recent");
  if (!box || !others.length) return;
  const lang = document.documentElement.lang;
  const prefix = lang && lang !== "en" ? "/" + lang : "";
  const ul = box.querySelector("ul");
  for (const x of others.slice(0, SHOW)) {
    const a = document.createElement("a");
    a.href = prefix + x.path;
    const pic = document.createElement(x.img ? "img" : "i");
    if (x.img) { pic.src = x.img; pic.alt = ""; pic.width = 40; pic.height = 40; pic.loading = "lazy"; }
    else pic.textContent = (x.name || x.brand).slice(0, 1).toUpperCase();
    const text = document.createElement("span");
    const brand = document.createElement("small");
    brand.textContent = x.brand;
    text.append(brand, x.name);
    a.append(pic, text);
    const li = document.createElement("li");
    li.append(a);
    ul.append(li);
  }
  box.hidden = false;
  box.querySelector(".rclear").addEventListener("click", () => {
    try { localStorage.removeItem(KEY); } catch (err) {}
    box.hidden = true;
  });
})();
