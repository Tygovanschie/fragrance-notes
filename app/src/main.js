// Fragrance Notes for Android. Screens: Discover (#/), a perfume (#/p/<id>), Saved (#/saved), a scan result
// (#/scan/<barcode>), a photo result (#/photo: the text on a box or bottle, read on the phone). Data from api.fragrancenotes.app/app/* (server/app_api.py): only what the website shows.
// Saved perfumes stay on the phone (localStorage); nothing about the user is sent anywhere.
import './style.css';
import { Capacitor } from '@capacitor/core';
import { App } from '@capacitor/app';
import { Haptics, ImpactStyle } from '@capacitor/haptics';
import { Camera, MediaTypeSelection } from '@capacitor/camera';
import { BarcodeScanner, BarcodeFormat } from '@capacitor-mlkit/barcode-scanning';
import { TextRecognition } from '@capacitor-mlkit/text-recognition';

const API = 'https://api.fragrancenotes.app/app';
const NATIVE = Capacitor.isNativePlatform();
const $app = document.getElementById('app');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

// ---------- icons and the logo ----------
const logo = size => `<svg width="${size}" height="${size}" viewBox="0 0 64 64" aria-hidden="true"><rect width="64" height="64" rx="15" fill="#7e2f63"/><path d="${LOGO_D}" fill="#fff"/></svg>`;
let LOGO_D = '';   // filled from the logo file shipped with the app (assets/logo.svg is copied to public/)
const I = {
  scan: '<svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2"/><path d="M7 8v8M10.5 8v8M14 8v8M17 8v8"/></svg>',
  search: '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
  back: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m15 18-6-6 6-6"/></svg>',
  camera: '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z"/><circle cx="12" cy="13.5" r="3.5"/></svg>',
  heart: '<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M12 20.5s-7.5-4.6-9.3-9.2C1.4 8 3.4 4.5 7 4.5c2.1 0 3.6 1.2 5 3 1.4-1.8 2.9-3 5-3 3.6 0 5.6 3.5 4.3 6.8-1.8 4.6-9.3 9.2-9.3 9.2z"/></svg>',
};

// A drawn bottle in the perfume's accord colours, where there's no photo (as on the website).
function bottle(accords) {
  const cols = (accords || []).slice(0, 3).map(a => a.bg);
  const c = cols.length ? cols : ['#c58bb0', '#7e2f63'];
  const id = 'g' + Math.random().toString(36).slice(2, 8);
  const stops = (c.length === 1 ? [c[0], c[0]] : c).map((x, i, a) => `<stop offset="${i / (a.length - 1)}" stop-color="${x}"/>`).join('');
  return `<svg viewBox="0 0 100 150" aria-hidden="true"><defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1">${stops}</linearGradient></defs>
    <rect x="39" y="8" width="22" height="20" rx="4" fill="#2b1426"/><rect x="33" y="27" width="34" height="9" rx="2" fill="#4a1a3b"/>
    <rect x="14" y="36" width="72" height="106" rx="12" fill="url(#${id})"/><rect x="14" y="36" width="72" height="106" rx="12" fill="#fff" opacity=".18"/></svg>`;
}

// ---------- data ----------
const memo = new Map();
async function get(path, fresh = false) {
  if (!fresh && memo.has(path)) return memo.get(path);
  const r = await fetch(API + path);
  if (!r.ok) { const err = new Error('HTTP ' + r.status); err.status = r.status; throw err; }
  const j = await r.json();
  memo.set(path, j);
  return j;
}
const saved = {
  all() {
    let list; try { list = JSON.parse(localStorage.getItem('fn:saved')) || []; } catch { list = []; }
    return list.map(p => ({ ...p, photo: p.photo && p.photo.replace('https://fragrancenotes.app/photo/', 'https://api.fragrancenotes.app/photo/') }));
  },
  has(id) { return this.all().some(p => p.id === id); },
  toggle(p) {
    const list = this.all(), on = !list.some(x => x.id === p.id);
    const next = on ? [{ id: p.id, brand: p.brand, name: p.name, conc: p.conc, photo: p.photo, accords: (p.accords || []).slice(0, 3) }, ...list]
      : list.filter(x => x.id !== p.id);
    try { localStorage.setItem('fn:saved', JSON.stringify(next)); } catch {}
    return on;
  },
};
const tap = () => NATIVE && Haptics.impact({ style: ImpactStyle.Light }).catch(() => {});

// ---------- pieces ----------
const row = p => `<li><a class="row" href="#/p/${esc(p.id)}">
  <span class="thumb">${p.photo ? `<img src="${esc(p.photo)}" alt="" loading="lazy">` : bottle(p.accords)}</span>
  <span class="t"><span class="b">${esc(p.brand)}</span><span class="n">${esc(p.name)}</span>
  ${p.conc ? `<span class="c">${esc(p.conc)}</span>` : ''}
  <span class="dots">${(p.accords || []).map(a => `<i style="background:${esc(a.bg)};width:${Math.max(10, a.share)}px"></i>`).join('')}</span></span></a></li>`;
const list = ps => `<ul class="list">${ps.map(row).join('')}</ul>`;
const spinner = '<div class="spin" role="status" aria-label="Loading"></div>';
const message = (title, text, actions = '') => `<div class="msg">${logo(56)}<h2>${esc(title)}</h2><p>${esc(text)}</p>${actions}</div>`;
const money = (v, cur) => { try { return new Intl.NumberFormat('en', { style: 'currency', currency: cur }).format(v); } catch { return `${v} ${cur}`; } };
const offline = () => message('No connection', 'Fragrance Notes needs the internet to look up perfumes. Check your connection and try again.',
  '<button class="btn" id="retry">Try again</button>');

// ---------- screens ----------
async function home() {
  $app.innerHTML = `<header class="top">${logo(30)}Fragrance Notes</header>
    <section class="hero"><h1>What does it smell like?</h1><p>Scan a bottle in the shop and see the notes the shops confirm.</p></section>
    <button class="scanbig" id="scanBig"><span class="ico">${I.scan}</span><span><b>Scan a barcode</b><small>On the box or under the bottle</small></span></button>
    <button class="photobtn" id="photoBig"><span class="ico">${I.camera}</span><span><b>Take a photo of the name</b><small>Box or bottle without a barcode? Photograph the front.</small></span></button>
    <form class="search" id="sf" role="search"><span>${I.search}</span><input id="q" type="search" placeholder="Search a perfume, brand or note" autocomplete="off" enterkeyhint="search" aria-label="Search"></form>
    <div id="res">${spinner}</div>`;
  document.getElementById('scanBig').onclick = scan;
  document.getElementById('photoBig').onclick = () => photo('camera');
  const q = document.getElementById('q'), res = document.getElementById('res');
  document.getElementById('sf').onsubmit = e => { e.preventDefault(); q.blur(); };
  const popular = async () => {
    try {
      const d = await get('/home');
      res.innerHTML = `<div class="sect"><h2>Popular</h2><small>${d.count} perfumes</small></div>${list(d.perfumes)}`;
    } catch { res.innerHTML = offline(); bindRetry(); }
  };
  let timer, seq = 0;
  q.value = sessionStorage.getItem('fn:q') || '';
  q.oninput = () => {
    clearTimeout(timer);
    const v = q.value.trim();
    sessionStorage.setItem('fn:q', q.value);
    if (!v) return popular();
    timer = setTimeout(async () => {
      const mine = ++seq;
      try {
        const d = await get('/search?q=' + encodeURIComponent(v));
        if (mine !== seq) return;
        res.innerHTML = d.perfumes.length ? `<div class="sect"><h2>Results</h2><small>${d.perfumes.length}</small></div>${list(d.perfumes)}`
          : message('Nothing found', `No perfume with a page matches “${v}” yet.`);
      } catch { if (mine === seq) { res.innerHTML = offline(); bindRetry(); } }
    }, 220);
  };
  q.value ? q.oninput() : popular();
}

async function perfume(id) {
  $app.innerHTML = spinner;
  let p;
  try { p = await get('/perfume/' + encodeURIComponent(id)); }
  catch (e) {
    $app.innerHTML = e.status === 404 ? message('Not found', 'This perfume has no page (anymore).', '<a class="btn" href="#/">Back</a>') : offline();
    return bindRetry();
  }
  const on = saved.has(p.id);
  const meta = [p.conc, p.gender].filter(Boolean).join(', ');
  const tiers = p.tiers.map(t => `<div class="tier"><h3>${esc(t.label)}<small>${esc(t.hint)}</small></h3><ul class="tiles">${t.notes.map(n =>
    `<li class="tile"><span class="ph" style="--c:${esc(n.color || '#b9a3b3')}">${n.photo ? `<img src="${esc(n.photo)}" alt="" loading="lazy">` : esc(n.name.slice(0, 1).toUpperCase())}</span>${esc(n.name)}</li>`).join('')}</ul></div>`).join('');
  const prices = p.prices ? `<section class="card"><h2>Lowest prices</h2><ul class="prices">${p.prices.sizes.map(s =>
    `<li><span>${s.ml} ml</span><span><b>${money(s.price, p.prices.currency)}</b><small>${esc(s.shop)}${s.shops > 1 ? `, of ${s.shops} shops` : ''}</small></span></li>`).join('')}</ul>
    <p class="note">The lowest price each shop had in the last 30 days, shared by people using the browser extension.</p></section>` : '';
  $app.innerHTML = `<div class="enter">
    <div class="bar"><button class="iconbtn" id="back" aria-label="Back">${I.back}</button>
      <button class="iconbtn${on ? ' on' : ''}" id="save" aria-label="${on ? 'Remove from saved' : 'Save'}" aria-pressed="${on}">${I.heart}</button></div>
    <section class="head"><span class="frame"><span class="inner">${p.photo ? `<img src="${esc(p.photo)}" alt="Bottle of ${esc(p.name)}">` : bottle(p.accords)}</span></span>
      <p class="b">${esc(p.brand)}</p><h1>${esc(p.name)}</h1>${meta ? `<p class="meta">${esc(meta)}</p>` : ''}</section>
    ${p.accords.length ? `<section class="card"><h2>Main accords</h2><div class="strip">${p.accords.map(a => `<i style="background:${esc(a.bg)};width:${a.share}%"></i>`).join('')}</div>
      <ul class="legend">${p.accords.map(a => `<li style="--c:${esc(a.bg)}">${esc(a.name)} <small>${a.share}%</small></li>`).join('')}</ul></section>` : ''}
    ${tiers ? `<section class="card"><h2>Notes</h2>${tiers}<p class="note">Only notes that two shops or the brand itself agree on.</p></section>` : ''}
    ${prices}
    <a class="weblink" href="${esc(p.url)}" target="_blank" rel="noopener">More on fragrancenotes.app</a></div>`;
  document.getElementById('back').onclick = () => (history.length > 1 ? history.back() : (location.hash = '#/'));
  document.getElementById('save').onclick = e => {
    const now = saved.toggle(p); tap();
    e.currentTarget.classList.toggle('on', now);
    e.currentTarget.setAttribute('aria-pressed', now);
    e.currentTarget.setAttribute('aria-label', now ? 'Remove from saved' : 'Save');
  };
}

function savedScreen() {
  const ps = saved.all();
  $app.innerHTML = `<header class="top">${logo(30)}Saved</header>` + (ps.length ? `<div class="sect"><h2>Your perfumes</h2><small>${ps.length}</small></div>${list(ps)}`
    : message('Nothing saved yet', 'Tap the heart on a perfume to keep it here. Saved perfumes stay on this phone.', '<a class="btn" href="#/">Discover perfumes</a>'));
}

// A barcode: straight to its perfume, or say what we know.
async function scanResult(code) {
  $app.innerHTML = spinner;
  let r;
  try { r = await get('/barcode?gtin=' + encodeURIComponent(code)); }
  catch (e) { $app.innerHTML = e.status === 400 ? notFound(code, 'That isn’t a barcode we can read.') : offline(); bindManual(); return bindRetry(); }
  if (r.id) return location.replace('#/p/' + r.id);
  $app.innerHTML = r.found
    ? message(`${r.brand} ${r.name}`.trim() || 'Known, no page yet', 'We know this perfume, but its notes aren’t confirmed by enough shops yet. Browsing it in a shop with the extension helps.',
      '<button class="btn" id="again">Scan another</button>')
    : notFound(code);
  bindManual();
  document.getElementById('again')?.addEventListener('click', scan);
}
const notFound = (code, why) => message('Not in the database yet', why || `No perfume has barcode ${code} yet. Try searching by name.`,
  `<button class="btn" id="again">Scan again</button> <button class="btn ghost" id="byPhoto">Take a photo of the name</button>
   <form class="manual" id="manual"><input inputmode="numeric" pattern="[0-9]*" placeholder="Type a barcode" aria-label="Barcode"><button class="btn" type="submit">Go</button></form>`);
function bindManual() {
  const ph = document.getElementById('byPhoto');
  if (ph) ph.onclick = () => photo('camera');
  const f = document.getElementById('manual');
  if (f) f.onsubmit = e => { e.preventDefault(); const v = f.querySelector('input').value.replace(/\D/g, ''); if (v) location.hash = '#/scan/' + v; };
}
function bindRetry() { const b = document.getElementById('retry'); if (b) b.onclick = () => { memo.clear(); render(); }; }

// ---------- the scanner (Google's ML Kit code scanner: no camera permission needed, nothing leaves the phone) ----------
async function scan() {
  tap();
  if (!NATIVE) { location.hash = '#/scan/manual'; return; }
  try {
    const { available } = await BarcodeScanner.isGoogleBarcodeScannerModuleAvailable();
    if (!available) {
      $app.innerHTML = message('Getting the scanner ready', 'Android is downloading Google’s barcode scanner once. This takes a moment.') + spinner;
      await new Promise(resolve => {
        BarcodeScanner.addListener('googleBarcodeScannerModuleInstallProgress', ev => { if (ev.state === 4 || ev.state === 5) resolve(); });
        BarcodeScanner.installGoogleBarcodeScannerModule().catch(resolve);
      });
    }
    const { barcodes } = await BarcodeScanner.scan({ formats: [BarcodeFormat.Ean13, BarcodeFormat.Ean8, BarcodeFormat.UpcA, BarcodeFormat.UpcE] });
    const code = barcodes?.[0]?.rawValue?.replace(/\D/g, '');
    if (code) { Haptics.impact({ style: ImpactStyle.Medium }).catch(() => {}); location.hash = '#/scan/' + code; }
    else render();
  } catch (e) {
    if (/cancel/i.test(String(e?.message))) return render();
    $app.innerHTML = message('The scanner didn’t start', 'You can type the barcode instead (the numbers under the stripes).', '') ;
    $app.querySelector('.msg').insertAdjacentHTML('beforeend', '<form class="manual" id="manual"><input inputmode="numeric" placeholder="Type a barcode" aria-label="Barcode"><button class="btn" type="submit">Go</button></form>');
    bindManual();
  }
}

// ---------- a photo of the box or bottle: the phone reads the text (ML Kit, on the phone), the server finds the perfume ----------
// Only the words read are sent (in the address, which the server never logs), never the photo.
let lastPhoto = null;   // {read, perfumes} for #/photo
async function photo(from) {
  tap();
  if (!NATIVE) { $app.innerHTML = message('Photos work in the app', 'On the phone, the app reads the name from a photo of the box or bottle.', '<a class="btn" href="#/">Back</a>'); return; }
  let uri;
  try {
    uri = from === 'gallery'
      ? (await Camera.chooseFromGallery({ mediaType: MediaTypeSelection.Photo, limit: 1 })).results?.[0]?.uri
      : (await Camera.takePhoto({ quality: 85, targetWidth: 2000, targetHeight: 2000, correctOrientation: true })).uri;
  } catch (e) { return; }   // cancelled: stay where we were
  if (!uri) return;
  $app.innerHTML = message('Reading the label', 'Looking for the brand and the name.') + spinner;
  let read = '';
  try { read = (await TextRecognition.processImage({ path: uri })).text || ''; }
  catch { read = ''; }
  let perfumes = [], sure = false;
  if (read.trim()) {
    try { ({ perfumes, sure } = await get('/match?text=' + encodeURIComponent(read.slice(0, 1500)), true)); }
    catch { $app.innerHTML = offline(); return bindRetry(); }
  }
  if (sure) { Haptics.impact({ style: ImpactStyle.Medium }).catch(() => {}); return location.replace('#/p/' + perfumes[0].id); }
  lastPhoto = { read, perfumes };
  if (location.hash === '#/photo') photoResult(); else location.hash = '#/photo';
}
function photoResult() {
  if (!lastPhoto) return home();
  const { read, perfumes } = lastPhoto;
  const words = read.split(/\s+/).filter(Boolean).slice(0, 30).join(' ');
  const again = '<div class="acts"><button class="btn" id="again">Take another photo</button> <button class="btn ghost" id="gallery">Choose a photo</button></div>';
  $app.innerHTML = perfumes.length
    ? `<div class="enter"><header class="top">${logo(30)}Is it one of these?</header>${list(perfumes)}
       <p class="readtext">Read on the photo: <span>${esc(words)}</span></p>${again}</div>`
    : message(read.trim() ? 'No perfume matches' : 'No text found',
        read.trim() ? `We read “${words}”, but no perfume with a page matches it. Try the side with the name on it, or search by name.`
          : 'Get close enough that the name fills most of the photo, in good light, without glare on the glass.', again);
  document.getElementById('again').onclick = () => photo('camera');
  document.getElementById('gallery').onclick = () => photo('gallery');
}

// ---------- routing ----------
function render() {
  const h = location.hash || '#/';
  document.querySelectorAll('.tabs a').forEach(a => a.classList.toggle('on', (a.dataset.tab === 'saved') === h.startsWith('#/saved') && !h.startsWith('#/p/')));
  window.scrollTo(0, 0);
  let m;
  if ((m = h.match(/^#\/p\/([0-9a-f]{12})$/))) return perfume(m[1]);
  if (h === '#/saved') return savedScreen();
  if (h === '#/photo') return photoResult();
  if (h === '#/scan/manual') { $app.innerHTML = message('Type a barcode', 'Scanning works in the Android app; here you can type the numbers under the stripes.', ''); $app.querySelector('.msg').insertAdjacentHTML('beforeend', '<form class="manual" id="manual"><input inputmode="numeric" placeholder="Barcode" aria-label="Barcode"><button class="btn" type="submit">Go</button></form>'); return bindManual(); }
  if ((m = h.match(/^#\/scan\/(\d{6,14})$/))) return scanResult(m[1]);
  return home();
}

async function start() {
  try { LOGO_D = (await (await fetch('logo.svg')).text()).match(/<path d="([^"]+)"/)[1]; } catch { LOGO_D = ''; }
  document.getElementById('scanTab').innerHTML = I.scan;
  document.getElementById('scanTab').onclick = scan;
  window.addEventListener('hashchange', render);
  if (NATIVE) {
    App.addListener('backButton', () => { if ((location.hash || '#/') !== '#/') history.back(); else App.exitApp(); });
  }
  render();
}
start();
