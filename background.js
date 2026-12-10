// Chrome/Edge run this as a service worker (loads settings.js here); Firefox runs it as an event page
// with the same scripts listed before it in the manifest.
if (typeof importScripts === 'function') importScripts('settings.js', 'i18n-settings.js', 'i18n-panel.js');

// Service worker: the panel's data from the Fragrance Notes API, shared prices and shop facts (opt-in), the note
// pop-up, shops people add themselves, price alerts.

// Words of a name, compared without accents and case. "N°5" / "Nº 5" / "No. 5" all become "no 5".
// Single letters count too (YSL "Y", "L'Homme"), so they must match like any other word.
const tokens = s => String(s).normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()
  .replace(/\bn\s*[°º]\s*|\bno\.\s*(?=\d)/g, 'no ')
  .split(/[^a-z0-9]+/).filter(Boolean);

// ---------- images ----------
// Shop pages may block outside images, so embed note and bottle pictures as data URLs.
const PHOTO_MS = 4000;   // a photo that takes longer is left out rather than holding up the panel
async function toDataUrl(url) {
  try {
    const r = await fetch(url, { credentials: 'omit', signal: AbortSignal.timeout(PHOTO_MS) });
    if (!r.ok) return '';
    const type = r.headers.get('content-type') || 'image/jpeg';
    const bytes = new Uint8Array(await r.arrayBuffer());
    let bin = '';
    for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    return `data:${type};base64,${btoa(bin)}`;
  } catch { return ''; }
}


// ---------- shared prices (opt-in) ----------
// Only while "Share prices anonymously" is on. What is sent: the perfume's Fragrance Notes id (or the name key of
// one the database doesn't know yet), size, price, currency and the shop's domain, plus a random install id that is
// deleted when sharing is turned off. No page URLs, no account, nothing else.
const PID_RE = /^[1-9]\d{0,8}$/;   // a Fragrantica perfume number: favourites and alerts from before 2.0
const priceId = id => typeof id === 'string' && (FN.isOwnId(id) || PID_RE.test(id));
// Sharing is on only when both halves of the one switch are (settings.js load: a half-on setting from before 1.3 is off).
const sharingOn = s => !!(s?.sharePrices && s?.shareFacts);
const sharing = async () => sharingOn((await chrome.storage.sync.get('settings')).settings);
async function installId() {
  let { 'fn:installId': id } = await chrome.storage.local.get('fn:installId');
  if (!id) { id = crypto.randomUUID(); await chrome.storage.local.set({ 'fn:installId': id }); }
  return id;
}
const communityCache = new Map();   // "perfumeId|currency" → { t, data }
async function communityPrices(perfumeId, currency) {
  if (!priceId(perfumeId) || !await sharing()) return null;
  const key = perfumeId + '|' + (currency || '');
  const c = communityCache.get(key);
  if (c && Date.now() - c.t < 10 * 60e3) return c.data;
  try {
    const q = /^[A-Z]{3}$/.test(currency || '') ? '?currency=' + currency : '';
    const r = await fetch(`${FN.API_BASE}/prices/${encodeURIComponent(perfumeId)}${q}`, { credentials: 'omit', signal: AbortSignal.timeout(8000) });
    if (!r.ok) return null;
    const data = await r.json();
    communityCache.set(key, { t: Date.now(), data });
    if (communityCache.size > 200) communityCache.delete(communityCache.keys().next().value);
    return data;
  } catch { return null; }
}
async function sharePrices(perfumeId, prices, pageUrl) {
  if (!priceId(perfumeId) || !Array.isArray(prices) || !await sharing()) return;
  let host;
  try { host = new URL(pageUrl).hostname; } catch { return; }
  // A site outside the built-in list ("Work on every website", a shop the user added) counts as its own domain; the
  // content script only sends from those when the page is a perfume (see content.js).
  const shop = FN.builtInShop(host) || FN.siteDomain(host);
  if (!shop) return;
  const id = await installId();
  const { 'fn:shared': sent = {} } = await chrome.storage.session.get('fn:shared').catch(() => ({}));
  const day = Date.now() - 864e5;
  for (const k of Object.keys(sent)) if (sent[k] < day) delete sent[k];
  for (const p of prices.slice(0, 8)) {
    if (!p.currency || !(p.ml > 0) || !(p.price > 0)) continue;   // without a currency sign we can't be sure
    const body = { perfumeId, ml: p.ml, price: p.price, currency: p.currency, shop };
    const k = Object.values(body).join('|');
    if (sent[k]) continue;   // already sent in the last day
    try {
      const r = await fetch(`${FN.API_BASE}/prices`, {
        method: 'POST', credentials: 'omit', signal: AbortSignal.timeout(8000),
        headers: { 'Content-Type': 'application/json', 'X-Install-Id': id }, body: JSON.stringify(body)
      });
      if (r.status === 429 || r.status >= 500) break;
      sent[k] = Date.now();   // rejected prices (422) aren't retried either
    } catch { break; }
  }
  await chrome.storage.session.set({ 'fn:shared': sent }).catch(() => {});
}
// "Help build the open perfume database" (off by default): facts a shop or brand site shows about a perfume
// (name, brand, concentration, sizes, barcode, the notes and family it lists). Nothing about the user;
// the random install id only lets the server limit how much one install sends.
const strList = (a, max, len) => (Array.isArray(a) ? a : []).map(x => String(x).trim().slice(0, len)).filter(Boolean).slice(0, max);
// The notes of a facts body. "mentioned" (note words from a text) only from a brand's own site; "listed" (a shop's
// labelled list without a layer, skins.nl "Geurnoten") from any shop, and only when there is one: servers before
// 2026-12-09 refuse the key.
function factNotes(f, host) {
  const n = { top: strList(f.notes?.top, 15, 40), heart: strList(f.notes?.heart, 15, 40), base: strList(f.notes?.base, 15, 40),
    mentioned: FN.officialSite(host) ? strList(f.notes?.mentioned, 20, 40) : [] };
  const listed = strList(f.notes?.listed, 20, 40);
  return listed.length ? { ...n, listed } : n;
}
async function shareFacts(perfumeId, f, pageUrl) {
  if (!f || typeof f !== 'object' || !await sharing()) return;
  let host;
  try { host = new URL(pageUrl).hostname; } catch { return; }
  const shop = FN.builtInShop(host) || FN.siteDomain(host);   // as in sharePrices
  if (!shop) return;
  const body = {
    shop,
    perfumeId: PID_RE.test(perfumeId || '') ? perfumeId : null,
    brand: String(f.brand || '').slice(0, 80),
    name: String(f.name || '').slice(0, 120),
    conc: ['extrait', 'parfum', 'edp', 'edt', 'edc'].includes(f.conc) ? f.conc : null,
    gender: ['m', 'f', 'u'].includes(f.gender) ? f.gender : null,
    sizes: (Array.isArray(f.sizes) ? f.sizes : []).map(Number).filter(x => x > 0 && x <= 1000).slice(0, 8),
    gtins: strList(f.gtins, 8, 14).filter(g => /^\d{8,14}$/.test(g)),
    notes: factNotes(f, host),
    families: strList(f.families, 6, 40),
    lang: /^[a-z]{2}(-[a-z]{2})?$/.test(f.lang || '') ? f.lang : null,
    year: Number.isInteger(f.year) && f.year >= 1900 && f.year <= new Date().getFullYear() ? f.year : null
  };
  // A brand's own site often doesn't name itself on the product page: the server fills in its house (Initio, 2026-12-02).
  if (!body.name || (!body.brand && !FN.officialSite(host))) return;
  // Once per perfume page and shop a day, unless the page now says more (a new extension version reads more notes,
  // or the page finished loading its notes): then the fuller facts replace the earlier ones on the server.
  const said = ['top', 'heart', 'base', 'mentioned', 'listed'].map(t => (body.notes[t] || []).length).join('.') + '.' + body.gtins.length;
  const k = shop + '|' + body.brand + '|' + body.name + '|' + body.conc + '|' + said;
  const { 'fn:factsSent': sent = {} } = await chrome.storage.session.get('fn:factsSent').catch(() => ({}));
  for (const x of Object.keys(sent)) if (sent[x] < Date.now() - 864e5) delete sent[x];
  if (sent[k]) return;
  try {
    const r = await fetch(`${FN.API_BASE}/facts`, {
      method: 'POST', credentials: 'omit', signal: AbortSignal.timeout(8000),
      headers: { 'Content-Type': 'application/json', 'X-Install-Id': await installId() }, body: JSON.stringify(body)
    });
    if (r.status < 500 && r.status !== 429) sent[k] = Date.now();
  } catch {}
  await chrome.storage.session.set({ 'fn:factsSent': sent }).catch(() => {});
}

// Turning sharing off forgets the install id, so turning it on again starts as a new, unlinked install.
chrome.storage.onChanged.addListener((changes, area) => {
  const was = changes.settings?.oldValue, now = changes.settings?.newValue;
  if (area === 'sync' && (was?.sharePrices || was?.shareFacts) && !now?.sharePrices && !now?.shareFacts) {
    chrome.storage.local.remove(['fn:installId', 'fn:suggested']).catch(() => {});
    chrome.storage.session.remove(['fn:shared', 'fn:mine']).catch(() => {});
    communityCache.clear();
  }
});

// The panel's data, only from the Fragrance Notes API (2.0: no Fragrantica, no Bing, no hidden window).
// For everyone, not only users who share: anonymous questions (brand, name, concentration, gender, barcodes, or an
// id or search words; no install id), the server stores nothing and doesn't log them.
// Order (agreed with Tygo 2026-12-07): our database when it knows the perfume; else the notes the shop page lists;
// else nothing (the panel offers a Fragrantica search link, opened as a normal tab).
const api = async path => {
  const r = await fetch(FN.API_BASE + path, { credentials: 'omit', signal: AbortSignal.timeout(6000) });
  if (!r.ok) throw new Error('http ' + r.status);
  return r.json();
};
const factsQuery = f => {
  const q = new URLSearchParams();
  const gtins = strList(f.gtins, 8, 14).filter(g => /^\d{8,14}$/.test(g));
  if (gtins.length) q.set('gtin', gtins.join(','));
  if (f.brand) q.set('brand', String(f.brand).slice(0, 80));
  if (f.name) q.set('name', String(f.name).slice(0, 120));
  if (['extrait', 'parfum', 'edp', 'edt', 'edc'].includes(f.conc)) q.set('conc', f.conc);
  if (['m', 'f'].includes(f.gender)) q.set('gender', f.gender);
  // The notes the page lists: the server matches them to ours (names, photos, accords) for when it lacks the perfume.
  // A list without a layer goes with the text words: the panel shows both without a layer.
  for (const t of ['top', 'heart', 'base', 'mentioned']) {
    const list = strList(t === 'mentioned' ? [...(f.notes?.mentioned || []), ...(f.notes?.listed || [])] : f.notes?.[t], 30, 60).map(n => n.replace(/,/g, ' '));
    if (list.length) q.set(t, list.join(','));
  }
  return gtins.length || (f.brand && f.name) ? q : null;
};
// Distinct notes: since 2026-12-10 a note can sit in two layers (server catalog.merge_notes), it is still one note.
const confirmed = p => new Set(Object.values(p?.notes || {}).flat().filter(n => n.confirmed).map(n => n.key || n.name)).size;
const hasNotes = n => ['top', 'heart', 'base', 'mentioned', 'listed'].some(k => n?.[k]?.length);
// The panel shows a list without a layer with the text words (both without a layer).
const asShown = n => ({ ...n, mentioned: [...(Array.isArray(n.mentioned) ? n.mentioned : []), ...(Array.isArray(n.listed) ? n.listed : [])] });

// Pictures as data: URLs: shop pages may block outside images. Only our own photos are fetched.
const OUR_PHOTO = /^https:\/\/api\.fragrancenotes\.app\/photo\//;
async function inlinePictures(d) {
  const items = [...d.notes.flatMap(t => t.names), ...d.similar];
  const urls = [...new Set([...items.map(x => x.img), d.photo].filter(u => OUR_PHOTO.test(u || '')))].slice(0, 41);
  const map = Object.fromEntries(await Promise.all(urls.map(async u => [u, await toDataUrl(u)])));
  items.forEach(x => { x.img = map[x.img] || ''; });
  d.photoUrl = OUR_PHOTO.test(d.photo || '') ? d.photo : '';   // a favourite keeps this one
  d.photo = map[d.photo] || '';
  return d;
}

async function byFacts(f, lang, query) {
  const q = factsQuery(f || {});
  if (!q) return query ? byQuery(query, lang) : { error: 'unknown', query: '' };
  q.set('lang', lang);
  const { perfume: p, key, shop: matched } = await api('/catalog/lookup?' + q);
  const shop = f.notes && typeof f.notes === 'object' ? asShown(f.notes) : null;
  if (p && confirmed(p) >= FN.OWN_MIN_CONFIRMED) {   // too few known notes for our accords: the shop's, if it lists notes
    return { data: FN.panelData(matched && !p.accords?.length ? { ...p, accords: matched.accords, wear: p.wear || matched.wear } : p, lang) };
  }
  if (hasNotes(shop)) {
    // The shop's notes as the server matched them to ours (our names and photos), and accords and when to wear from
    // them where the database has none.
    const base = p || { key, brand: f.brand, name: f.name, conc: f.conc };
    const full = matched ? { ...base, accords: base.accords?.length ? base.accords : matched.accords, wear: base.wear || matched.wear } : base;
    return { data: FN.panelData(full, lang, matched?.notes || shop) };
  }
  if (p) return { data: FN.panelData(p, lang) };   // the exact perfume, even before any of its notes is confirmed
  // No exact match and no notes on the page: the page's perfume name as typed words (shops name perfumes their own way),
  // held to the page's gender and concentration (byQuery).
  return query ? byQuery(query, lang, f) : { error: 'unknown', query: [f.brand, f.name].filter(Boolean).join(' ') };
}

async function byId(id, lang) {
  id = String(id || '');
  let q;
  if (/^[0-9a-f]{12}$/.test(id)) q = 'id=' + id;
  else if (PID_RE.test(id)) q = 'fragrantica=' + id;
  else if (FN.isOwnId(id)) {   // a name key: a favourite the database didn't know when it was saved
    const [brand, name, conc, gender] = id.split('|');
    q = new URLSearchParams({ brand, name, conc, gender }).toString();
  }
  if (!q) return { error: 'unknown', query: '' };
  const { perfume: p } = await api(`/catalog/lookup?${q}&lang=${lang}`);
  return p ? { data: FN.panelData(p, lang) } : { error: 'unknown', query: FN.isOwnId(id) && id.includes('|') ? id.split('|').slice(0, 2).join(' ') : '' };
}

// Typed in the panel or the toolbar menu. A perfume is picked only when one fits: every word of the query in its
// brand + name, and the concentration the query names (if any). Several fits (Sauvage EDT, EDP, Parfum) or only
// looser ones: "Did you mean" with up to 6 of them. From a shop's product page (page = its facts) only perfumes of the
// page's gender and concentration count, and only one with exactly the page's words is picked: the page's prices are
// shared under the pick, so a near miss (the men's version, a flanker) must never be taken for it.
async function byQuery(query, lang, page = null) {
  query = String(query || '').trim().slice(0, 100);
  const conc = page?.conc || FN.detectConc(query), words = tokens(FN.stripConc(query) || query);
  if (!words.length) return { error: 'unknown', query };
  let { results = [] } = await api('/catalog/search?q=' + encodeURIComponent(words.join(' ')));
  if (conc) results = results.filter(r => r.conc === conc);
  if (['m', 'f'].includes(page?.gender)) results = results.filter(r => !r.gender || r.gender === 'u' || r.gender === page.gender);
  const fits = results.filter(r => { const have = new Set(tokens(r.brand + ' ' + r.name)); return words.every(w => have.has(w)); });
  const exact = fits.filter(r => tokens(r.brand + ' ' + r.name).length === words.length);
  const pick = exact.length === 1 ? exact[0] : !page && fits.length === 1 ? fits[0] : null;
  if (pick) return byId(pick.id, lang);
  if (!results.length) return { error: 'unknown', query };
  const choices = fits.length ? [...exact, ...fits.filter(r => !exact.includes(r))] : results;   // the closest first
  return { error: 'notfound', candidates: choices.slice(0, 6).map(r => ({
    id: r.id, brand: r.brand, name: r.conc ? `${r.name} ${FN.CONC_PHRASE[r.conc]}` : r.name })) };
}

// Answers kept an hour in memory (the service worker forgets them sooner when idle); "force" (Refresh) skips them.
// Few: they hold the pictures.
const panelCache = new Map();
async function panelLookup(msg) {
  const lang = FN.LANGS[msg.lang] ? msg.lang : 'en';
  const ck = JSON.stringify([lang, msg.id || '', msg.query || '', msg.facts ? [factsQuery(msg.facts)?.toString(), msg.facts.notes] : '']);
  const c = panelCache.get(ck);
  if (c && !msg.force && Date.now() - c.t < 3600e3) return { ...c.answer, cached: true };
  let answer;
  try {
    answer = msg.facts ? await byFacts(msg.facts, lang, msg.query) : msg.id ? await byId(msg.id, lang) : await byQuery(msg.query, lang);
    // A 1.x favourite under a Fragrantica number the database doesn't know: by its saved name ("Aventus Creed for men").
    if (answer.error === 'unknown' && PID_RE.test(String(msg.id || '')) && msg.query) {
      answer = await byQuery(String(msg.query).replace(/\s+for\s+(women and men|men and women|women|men)\s*$/i, ''), lang);
    }
  } catch {
    // The API can't be reached: a shop page's own notes still show (without an id: no favourite, no shared prices).
    const f = msg.facts;
    return hasNotes(f?.notes) ? { data: FN.panelData({ brand: String(f.brand || ''), name: String(f.name || ''), conc: f.conc }, lang, asShown(f.notes)) } : { error: 'failed' };
  }
  if (answer.data) await inlinePictures(answer.data);
  panelCache.set(ck, { t: Date.now(), answer });
  if (panelCache.size > 20) panelCache.delete(panelCache.keys().next().value);
  return answer;
}

// On install and update: the 1.x Fragrantica caches (results "c12:…", note pages "n2:…", opinions "pc1:…") go, and
// note descriptions ("n3:…") past their 3 days, which ownNote would fetch again anyway.
async function dropOldCaches(local = chrome.storage.local, now = Date.now()) {
  const all = await local.get(null);
  const old = Object.keys(all).filter(k => /^(c\d+|n2|pc1):/.test(k) || (k.startsWith('n3:') && !(now - all[k]?.t < 3 * 864e5)));
  if (old.length) await local.remove(old);
}
chrome.runtime.onInstalled.addListener(() => dropOldCaches());

// Favourites, price alerts and remembered prices saved under Fragrantica numbers (before 2.0) move to our ids once
// (FN.migrateIds; ones the database doesn't know stay). While the API can't be reached it tries again next start.
async function moveToOwnIds(sync = chrome.storage.sync, local = chrome.storage.local) {
  if ((await local.get('fn:ids2'))['fn:ids2']) return;
  let failed = false;
  const resolve = n => api(`/catalog/lookup?fragrantica=${n}`).then(r => r?.perfume?.id || null, () => { failed = true; return null; });
  for (const area of [sync, local]) {
    const { set, remove } = await FN.migrateIds(await area.get(null), resolve);
    if (Object.keys(set).length) await area.set(set);
    if (remove.length) await area.remove(remove);
  }
  if (!failed) await local.set({ 'fn:ids2': true });
}
chrome.runtime.onInstalled.addListener(() => moveToOwnIds().catch(() => {}));
chrome.runtime.onStartup.addListener(() => moveToOwnIds().catch(() => {}));

// The note pop-up: the Fragrance Notes description of a note (how it smells, where it comes from) and its page on
// fragrancenotes.app. Anonymous like the lookup above: only the note's name and the language, no install id.
// Kept 3 days in this browser (texts are rewritten at night); null when the site has no page for the note.
async function ownNote(key, lang) {
  key = String(key || '').slice(0, 60);
  lang = /^[a-z]{2}$/.test(lang || '') ? lang : 'en';
  if (!key) return null;
  const ck = `n3:${lang}:${key}`;
  const c = (await chrome.storage.local.get(ck))[ck];
  if (c && Date.now() - c.t < 3 * 864e5) return c.data;
  try {
    const r = await fetch(`${FN.API_BASE}/catalog/note?key=${encodeURIComponent(key)}&lang=${lang}`, { credentials: 'omit', signal: AbortSignal.timeout(6000) });
    if (!r.ok) return null;
    const data = (await r.json())?.note || null;
    if (data && !/^https:\/\/fragrancenotes\.app\//.test(data.url || '')) return null;
    await chrome.storage.local.set({ [ck]: { t: Date.now(), data } });
    return data;
  } catch { return null; }
}

// "You helped confirm …" in the toolbar menu: what this install's shared facts did for the database. Only for
// installs that share (they have an install id; none is made here), read-only on the server. Kept 10 minutes.
async function myContribution() {
  const { 'fn:installId': id } = await chrome.storage.local.get('fn:installId');
  if (!id) return null;
  const { 'fn:mine': c } = await chrome.storage.session.get('fn:mine').catch(() => ({}));
  if (c && Date.now() - c.t < 600e3) return c.data;
  try {
    const r = await fetch(`${FN.API_BASE}/facts/mine`, {
      credentials: 'omit', headers: { 'X-Install-Id': id }, signal: AbortSignal.timeout(6000)
    });
    if (!r.ok) return null;
    const data = await r.json();
    await chrome.storage.session.set({ 'fn:mine': { t: Date.now(), data } }).catch(() => {});
    return data;
  } catch { return null; }
}

// ---------- messaging ----------
chrome.runtime.onMessage.addListener((msg, sender, send) => {
  (async () => {
    if (msg.type === 'open-options') { chrome.runtime.openOptionsPage(); return send({ ok: true }); }
    if (msg.type === 'open-favs') { chrome.tabs.create({ url: chrome.runtime.getURL('favourites.html') }); return send({ ok: true }); }
    if (msg.type === 'community') return send(await communityPrices(msg.perfumeId, msg.currency));
    if (msg.type === 'share') { sharePrices(msg.perfumeId, msg.prices, sender.url); return send({ ok: true }); }
    if (msg.type === 'facts') { shareFacts(msg.perfumeId, msg.facts, sender.url); return send({ ok: true }); }
    if (msg.type === 'mine') return send(await myContribution());
    if (msg.type === 'ownNote') return send(await ownNote(msg.key, msg.lang));
    if (msg.type === 'lookup') return send(await panelLookup(msg));
  })();
  return true; // async reply
});

// The toolbar button opens popup.html (enable/disable, add this site, settings).

// ---------- shops you add yourself ----------
// Each added shop needs the user's permission for that site; we then register the content
// scripts for it so the 🌸 appears there just like on the built-in shops.
async function syncCustomShops() {
  try {
    const { customShops = [] } = await chrome.storage.sync.get('customShops');
    try { await chrome.scripting.unregisterContentScripts({ ids: ['fn-custom'] }); } catch {}
    try { await chrome.scripting.unregisterContentScripts({ ids: ['fn-all'] }); } catch {}
    // Optional: run on every website (the content script only shows the 🌸 on perfume product pages).
    const { settings } = await chrome.storage.sync.get('settings');
    const ALL = ['https://*/*', 'http://*/*'];
    if (settings?.allSites && await chrome.permissions.contains({ origins: ALL })) {
      await chrome.scripting.registerContentScripts([{
        id: 'fn-all', matches: ALL, js: ['settings.js', 'i18n-panel.js', 'panel-ui.js', 'content.js'], runAt: 'document_idle'
      }]);
    }
    const granted = [];
    for (const d of customShops) {
      for (const pattern of FN.shopPatterns(d)) {
        if (await chrome.permissions.contains({ origins: [pattern] })) granted.push(pattern);
      }
    }
    // Newer supported shops (GET /shops) the user allowed. With "every website" on, fn-all already covers them.
    if (!(settings?.allSites && await chrome.permissions.contains({ origins: ALL }))) {
      const { on } = await FN.extraShopState();
      for (const d of on) if (!customShops.includes(d)) granted.push(...FN.shopPatterns(d));
    }
    if (granted.length) {
      await chrome.scripting.registerContentScripts([{
        id: 'fn-custom', matches: granted, js: ['settings.js', 'i18n-panel.js', 'panel-ui.js', 'content.js'], runAt: 'document_idle'
      }]);
    }
  } catch (e) { console.warn('Fragrance Notes: could not register custom shops', e); }
}
chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== 'sync') return;
  if (changes.customShops || (changes.settings && changes.settings.oldValue?.allSites !== changes.settings.newValue?.allSites)) syncCustomShops();
});
chrome.permissions.onAdded.addListener(async () => {
  // Finish an "Add this site" started from the toolbar menu.
  const { 'fn:pendingShop': pending } = await chrome.storage.local.get('fn:pendingShop');
  if (pending?.domain && await chrome.permissions.contains({ origins: FN.shopPatterns(pending.domain) })) {
    await chrome.storage.local.remove('fn:pendingShop');
    const { customShops = [] } = await chrome.storage.sync.get('customShops');
    if (!customShops.includes(pending.domain)) await chrome.storage.sync.set({ customShops: [...customShops, pending.domain] });
    try {
      await chrome.scripting.executeScript({ target: { tabId: pending.tabId }, files: ['settings.js', 'i18n-panel.js', 'panel-ui.js', 'content.js'] });
    } catch {}
  }
  syncCustomShops();
});
chrome.permissions.onRemoved.addListener(syncCustomShops);
chrome.runtime.onStartup.addListener(syncCustomShops);
chrome.runtime.onInstalled.addListener(syncCustomShops);

// Show the welcome page once, on a fresh install (not on updates or browser updates).
chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === 'install') chrome.tabs.create({ url: chrome.runtime.getURL('welcome.html') }).catch(() => {});
});

// Show "OFF" on the toolbar icon while the extension is disabled.
async function updateBadge() {
  try {
    const { settings } = await chrome.storage.sync.get('settings');
    const off = settings && settings.enabled === false;
    // "NEW": newer supported shops the user hasn't been told about yet (the toolbar menu offers them).
    const fresh = !off && (await newShopsToOffer()).length > 0;
    await chrome.action.setBadgeText({ text: off ? 'OFF' : fresh ? 'NEW' : '' });
    await chrome.action.setBadgeBackgroundColor({ color: fresh ? '#7e2f63' : '#6b6b6b' });
  } catch {}
}

// ---------- shops supported after this version was published ----------
// manifest.json's shop list is frozen (a new site there would disable the extension for everyone until they accept
// it). Newer shops come from GET /shops once a day: an anonymous request (no install id, nothing about the user),
// answered with the server's shop list. They start working once the user allows them in one click.
async function refreshShops() {
  try {
    const r = await fetch(`${FN.API_BASE}/shops`, { credentials: 'omit', signal: AbortSignal.timeout(8000) });
    if (r.ok) {
      const j = await r.json();
      const ok = d => typeof d === 'string' && d.length <= 100 && /^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(d);
      const known = FN.manifestShops();
      const list = [...new Set((j.shops || []).filter(ok))].filter(d => !known.has(d)).slice(0, 5000);
      const official = [...new Set((j.official || []).filter(ok))].slice(0, 5000);
      await chrome.storage.local.set({ 'fn:shops': { list, official, t: Date.now() } });
      FN.setExtraShops(list, official);
    }
  } catch {}
  await syncCustomShops();
  await updateBadge();
}
// Not yet allowed and not yet offered in the toolbar menu ("fn:shopsSeen" = the ones already offered).
async function newShopsToOffer() {
  const { off } = await FN.extraShopState();
  const { 'fn:shopsSeen': seen = [] } = await chrome.storage.local.get('fn:shopsSeen');
  const s = new Set(seen);
  return off.filter(d => !s.has(d));
}
chrome.runtime.onInstalled.addListener(() => {
  refreshShops();
  chrome.alarms?.create('fnShops', { periodInMinutes: 24 * 60, delayInMinutes: 24 * 60 });
});
chrome.runtime.onStartup.addListener(() => {
  chrome.alarms?.get('fnShops').then(a => { if (!a) chrome.alarms.create('fnShops', { periodInMinutes: 24 * 60, delayInMinutes: 5 }); }).catch(() => {});
});
chrome.alarms?.onAlarm.addListener(a => { if (a.name === 'fnShops') refreshShops(); });
chrome.storage.onChanged.addListener((changes, area) => { if (area === 'local' && changes['fn:shopsSeen']) updateBadge(); });
chrome.permissions.onAdded.addListener(updateBadge);
chrome.permissions.onRemoved.addListener(updateBadge);
chrome.storage.onChanged.addListener((changes, area) => { if (area === 'sync' && changes.settings) updateBadge(); });
chrome.runtime.onStartup.addListener(updateBadge);
chrome.runtime.onInstalled.addListener(updateBadge);

// ---------- price alerts for favourites ----------
// Set on the favourites page ("alert:<perfume id>" in storage.sync: size in ml, price, currency). Every six
// hours the prices other users shared (the same request as the panel's comparison, so only while sharing is on)
// are checked; when a shop's lowest price for that size is at or below the alert price, one notification is shown.
// The same or a higher price isn't announced again within a week. Notifications need the optional "notifications"
// permission, which the favourites page asks for when the first alert is set.
const ALERT_EVERY_MIN = 360;
function scheduleAlerts() {
  chrome.alarms?.get('priceAlerts').then(a => { if (!a) chrome.alarms.create('priceAlerts', { periodInMinutes: ALERT_EVERY_MIN, delayInMinutes: 10 }); }).catch(() => {});
}
chrome.runtime.onStartup.addListener(scheduleAlerts);
chrome.runtime.onInstalled.addListener(scheduleAlerts);
chrome.alarms?.onAlarm.addListener(a => { if (a.name === 'priceAlerts') checkAlerts().catch(() => {}); });

let alertClicksOn = false;
function listenAlertClicks() {
  if (alertClicksOn || !chrome.notifications) return;
  alertClicksOn = true;
  chrome.notifications.onClicked.addListener(id => {
    if (!id.startsWith('alert:')) return;
    chrome.tabs.create({ url: chrome.runtime.getURL('favourites.html#' + encodeURIComponent(id.slice(6))) }).catch(() => {});
    chrome.notifications.clear(id);
  });
}
listenAlertClicks();

async function checkAlerts() {
  if (!chrome.notifications || !await sharing()) return;
  listenAlertClicks();
  const all = await chrome.storage.sync.get(null);
  const list = Object.entries(all).filter(([k, v]) => k.startsWith('alert:') && v && v.price > 0 && v.ml > 0);
  if (!list.length) return;
  const S = await FN.loadSettings();
  const { 'fn:alerted': told = {} } = await chrome.storage.local.get('fn:alerted');
  for (const [k, a] of list) {
    const id = k.slice(6);
    const data = await communityPrices(id, a.cur);
    const size = (data?.sizes || []).find(s => Math.abs(s.ml - a.ml) < 0.5);
    const best = Object.entries(size?.lows || {}).sort((x, y) => x[1] - y[1])[0];
    if (!best || best[1] > a.price) continue;
    const prev = told[id];
    if (prev && prev.price <= best[1] && Date.now() - prev.t < 7 * 864e5) continue;
    const cur = data.currency || a.cur || 'EUR';
    let price;
    try { price = new Intl.NumberFormat(S.lang, { style: 'currency', currency: cur }).format(best[1]); } catch { price = `${best[1].toFixed(2)} ${cur}`; }
    const name = all['fav:' + id]?.name || 'Fragrance Notes';
    await chrome.notifications.create('alert:' + id, {
      type: 'basic', iconUrl: chrome.runtime.getURL('icons/128.png'),
      title: FN_st(S.lang, 'al_notifT', { name }),
      message: FN_st(S.lang, 'al_notifD', { ml: Math.round(a.ml), price, shop: best[0] })
    }).catch(() => {});
    told[id] = { price: best[1], t: Date.now() };
  }
  await chrome.storage.local.set({ 'fn:alerted': told });
}

// ---------- shops people add themselves (opt-in) ----------
// While sharing is on, the domains of shops the user added in Settings (only the domain, e.g. "armani.com") are
// sent once, so popular ones can be reviewed and added to the built-in list. Built-in shops are skipped here and on
// the server. "fn:suggested" remembers what was sent; it's cleared with the install id when sharing is turned off.
async function suggestCustomShops() {
  try {
    if (!await sharing()) return;
    const { customShops = [] } = await chrome.storage.sync.get('customShops');
    const { 'fn:suggested': sent = [] } = await chrome.storage.local.get('fn:suggested');
    const todo = [...new Set(customShops.map(d => String(d).toLowerCase().replace(/^www\./, '')))]
      .filter(d => /^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(d) && d.length <= 100 && !FN.builtInShop(d) && !sent.includes(d)).slice(0, 20);
    if (!todo.length) return;
    const r = await fetch(`${FN.API_BASE}/shops/suggest`, {
      method: 'POST', credentials: 'omit', signal: AbortSignal.timeout(8000),
      headers: { 'Content-Type': 'application/json', 'X-Install-Id': await installId() },
      body: JSON.stringify({ domains: todo })
    });
    if (r.ok) await chrome.storage.local.set({ 'fn:suggested': [...sent, ...todo].slice(-200) });
  } catch {}
}
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === 'sync' && (changes.customShops || changes.settings)) suggestCustomShops();
});
chrome.runtime.onStartup.addListener(suggestCustomShops);
