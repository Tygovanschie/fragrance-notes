// node tests/background-lookup.test.js — the panel's lookups in background.js, against fake API answers.
const assert = require('assert');
// Any chrome.* call does nothing and resolves to {} (storage reads, listeners, alarms).
const stub = new Proxy(function () {}, { get: (_, k) => (k === 'then' ? undefined : stub), apply: () => Promise.resolve({}) });
const runtime = new Proxy({ getURL: p => 'chrome-extension://test/' + p, id: 'test', getManifest: () => require('../manifest.json') }, { get: (t, k) => (k in t ? t[k] : stub) });
const chrome = new Proxy({}, { get: (_, k) => (k === 'runtime' ? runtime : stub) });
const asked = [];
let down = false;
const sauvage = conc => ({
  id: conc === 'edt' ? 'a9d474f9ba78' : 'f4d2b7dbe060', brand: 'Dior', name: 'Sauvage', conc, url: 'https://fragrancenotes.app/perfume/x',
  photo: 'https://api.fragrancenotes.app/photo/1.jpg?w=400', votes: { voters: 0, rating: null }, wear: null, accords: [], similar: [], labels: {},
  notes: { top: ['Bergamot', 'Pepper', 'Lavender'].map(name => ({ name, label: name, confirmed: true, photo: 'https://api.fragrancenotes.app/photo/n/x.jpg' })), heart: [], base: [] },
});
let photo = null;   // the next answer's bottle photo, when a case needs another one
const route = path => {
  const u = new URL('https://x' + path), q = u.searchParams;
  if (u.pathname === '/catalog/search') {
    const all = [{ id: '188e0ed27a8a', brand: 'Dior', name: 'Sauvage Elixir', conc: 'parfum' },   // a looser fit listed first
                 { id: 'f4d2b7dbe060', brand: 'Dior', name: 'Sauvage', conc: 'edp' }, { id: 'a9d474f9ba78', brand: 'Dior', name: 'Sauvage', conc: 'edt' }];
    // As the live catalog has it: Guilty only for men, and a parfum flanker.
    const guilty = [{ id: 'df647bc3492b', brand: 'Gucci', name: 'Guilty', conc: 'edt', gender: 'm' }, { id: '27033fc768e7', brand: 'Gucci', name: 'Guilty', conc: 'edp', gender: 'm' },
                    { id: '99986bef9354', brand: 'Gucci', name: 'Guilty Elixir de Gucci', conc: 'parfum', gender: 'm' }];
    const w = q.get('q').split(' ');
    return { results: w.includes('guilty') ? guilty : w.includes('dior') ? all : [] };
  }
  if (u.pathname === '/catalog/lookup') {
    const shop = q.get('top') || q.get('heart') || q.get('base') || q.get('mentioned') ? { shop: {   // the server matches them to our notes
      notes: Object.fromEntries(['top', 'heart', 'base', 'mentioned'].map(t => [t, (q.get(t) || '').split(',').filter(Boolean).map(name =>
        name === 'Citroen' ? { name, label: 'Lemon', photo: 'https://api.fragrancenotes.app/photo/n/lemon.jpg' } : { name, label: name, photo: null })])),
      accords: [{ key: 'citrus', name: 'citrus', width: 100, bg: '#f2c12e', fg: '#000000' }],
      wear: [{ key: 'winter', n: 5 }, { key: 'spring', n: 30 }, { key: 'summer', n: 60 }, { key: 'fall', n: 5 }, { key: 'day', n: 90 }, { key: 'night', n: 10 }] } } : {};
    if (q.get('id') === 'a9d474f9ba78' || q.get('fragrantica') === '31861' || (q.get('name') === 'Sauvage' && q.get('conc') === 'edt')) return { perfume: { ...sauvage('edt'), ...(photo ? { photo } : {}) }, key: null, ...shop };
    if (q.get('id') === 'df647bc3492b') return { perfume: { ...sauvage('edt'), id: 'df647bc3492b', brand: 'Gucci', name: 'Guilty' }, key: null };
    if (q.get('name') === 'Twice' && q.get('brand') === 'Dior') {   // 2 notes confirmed, vanilla in two layers
      const n = name => ({ name, label: name, confirmed: true });
      return { perfume: { ...sauvage('edt'), id: '0123456789cd', name: 'Twice', notes: { top: [n('Iris')], heart: [n('Vanilla')], base: [n('Vanilla')] } }, key: null, ...shop };
    }
    if (q.get('name') === 'Homme' && q.get('brand') === 'Dior') {   // known exactly, but no notes confirmed yet
      return { perfume: { ...sauvage('edt'), id: '0123456789ab', name: 'Homme', notes: { top: [{ name: 'Iris', label: 'Iris', confirmed: false }], heart: [], base: [] } }, key: null };
    }
    return { perfume: null, key: q.get('brand') ? `${q.get('brand').toLowerCase()}|${q.get('name').toLowerCase()}|${q.get('conc') || ''}|${q.get('gender') || ''}` : null, ...shop };
  }
  return null;
};
const fetched = [];
const fetch = async (url, opts = {}) => {
  if (down) throw new Error('offline');
  fetched.push(url);
  if (url.includes('/photo/slow')) {   // a photo that never comes: only the request's own time limit ends it
    return new Promise((_, no) => { opts.signal?.addEventListener('abort', () => no(new Error('timeout'))); setTimeout(() => no(new Error('test limit')), 15000); });
  }
  if (url.includes('/photo/')) return { ok: true, headers: { get: () => 'image/jpeg' }, arrayBuffer: async () => new Uint8Array([1, 2, 3]).buffer };
  if (!url.startsWith('https://api.fragrancenotes.app/')) return { ok: true, headers: { get: () => 'image/jpeg' }, arrayBuffer: async () => new Uint8Array([9]).buffer };
  const path = url.replace('https://api.fragrancenotes.app', '');
  asked.push(path);
  const body = route(path);
  return { ok: !!body, status: body ? 200 : 404, json: async () => body };
};
const g = require('./load')('settings.js', 'i18n-settings.js', 'i18n-panel.js', 'background.js',
  { chrome, fetch, AbortSignal, btoa, navigator: {} });
const plain = x => JSON.parse(JSON.stringify(x));
const look = msg => g.panelLookup({ lang: 'nl', ...msg }).then(plain);

(async () => {
  // A shop page of a perfume the database knows: our data, pictures inlined, the question has no install id.
  let a = await look({ facts: { brand: 'Dior', name: 'Sauvage', conc: 'edt', gender: 'm', notes: { top: ['Citroen'], heart: [], base: [] } } });
  assert.strictEqual(a.data.id, 'a9d474f9ba78');
  assert.strictEqual(a.data.notesFrom, 'db');
  assert.strictEqual(a.data.accords[0]?.name, 'citrus');   // ours has too few known notes for accords: the shop's
  assert.ok(a.data.photo.startsWith('data:image/jpeg;base64,'));
  assert.strictEqual(a.data.photoUrl, 'https://api.fragrancenotes.app/photo/1.jpg?w=400');   // kept with a favourite
  assert.ok(a.data.notes[0].names[0].img.startsWith('data:'));
  assert.ok(asked.at(-1).startsWith('/catalog/lookup?brand=Dior&name=Sauvage&conc=edt&gender=m&top=Citroen&lang=nl'), asked.at(-1));
  // The same again comes from memory; Refresh (force) asks again.
  assert.strictEqual((await look({ facts: { brand: 'Dior', name: 'Sauvage', conc: 'edt', gender: 'm', notes: { top: ['Citroen'], heart: [], base: [] } } })).cached, true);
  const n = asked.length;
  await look({ force: true, facts: { brand: 'Dior', name: 'Sauvage', conc: 'edt', gender: 'm', notes: { top: ['Citroen'], heart: [], base: [] } } });
  assert.strictEqual(asked.length, n + 1);

  // Not in the database, the shop lists notes: the shop's notes, the name key as id.
  a = await look({ facts: { brand: 'Creed', name: 'Aventus', conc: 'edp', gender: 'm', notes: { top: ['Ananas'], heart: [], base: ['Musk'] } } });
  assert.strictEqual(a.data.id, 'creed|aventus|edp|m');
  assert.strictEqual(a.data.notesFrom, 'shop');
  assert.deepStrictEqual(a.data.notes.map(t => t.tier), ['top', 'base']);

  // The shop's notes go with the question and come back matched to ours: our names, photos, accords, when to wear.
  a = await look({ lang: 'en', facts: { brand: 'Creed', name: 'Aventus', conc: 'edp', gender: 'm', notes: { top: ['Citroen', 'Ananas'], heart: [], base: ['Musk'] } } });
  assert.ok(asked.at(-1).includes('top=Citroen%2CAnanas') && asked.at(-1).includes('base=Musk'), asked.at(-1));
  assert.deepStrictEqual(a.data.notes[0].names.map(n => n.name), ['Lemon', 'Ananas']);
  assert.ok(a.data.notes[0].names[0].img.startsWith('data:image/'), 'our note photo');
  assert.strictEqual(a.data.accords[0].name, 'citrus');
  assert.strictEqual(a.data.wear.find(w => w.label === 'Summer').n, 60);
  assert.strictEqual(a.data.notesFrom, 'shop');

  // Not in the database and no notes on the page: "unknown", with words for the Fragrantica search link.
  a = await look({ facts: { brand: 'Creed', name: 'Viking', notes: { top: [], heart: [], base: [] } } });
  assert.deepStrictEqual(a, { error: 'unknown', query: 'Creed Viking' });

  // No exact match and no notes on the page: the page's perfume name is searched like typed words.
  a = await look({ query: 'Dior Sauvage Eau de Toilette', facts: { brand: 'Dior', name: 'Sauvage Spray', notes: { top: [], heart: [], base: [] } } });
  assert.strictEqual(a.data.id, 'a9d474f9ba78');
  a = await look({ query: 'Creed Viking Cologne', facts: { brand: 'Creed', name: 'Viking Cologne', notes: { top: [], heart: [], base: [] } } });
  assert.deepStrictEqual(a, { error: 'unknown', query: 'Creed Viking Cologne' });

  // Typed: several concentrations fit → "Did you mean" with each named; naming one picks it.
  a = await look({ query: 'Dior Sauvage' });
  assert.strictEqual(a.error, 'notfound');
  assert.deepStrictEqual(a.candidates.map(c => c.name), ['Sauvage Eau de Parfum', 'Sauvage Eau de Toilette', 'Sauvage Elixir Parfum']);
  a = await look({ query: 'dior sauvage eau de toilette' });
  assert.strictEqual(a.data.id, 'a9d474f9ba78');
  a = await look({ query: 'Dior' });   // only looser fits: all as choices
  assert.strictEqual(a.candidates.length, 3);
  assert.deepStrictEqual(await look({ query: 'zzz qqq' }), { error: 'unknown', query: 'zzz qqq' });

  // By id: ours, an old Fragrantica number (1.x favourites), a name key.
  assert.strictEqual((await look({ id: 'a9d474f9ba78' })).data.id, 'a9d474f9ba78');
  assert.strictEqual((await look({ id: '31861' })).data.id, 'a9d474f9ba78');
  assert.ok(asked.includes('/catalog/lookup?fragrantica=31861&lang=nl'));
  assert.deepStrictEqual(await look({ id: 'creed|viking||' }), { error: 'unknown', query: 'creed viking' });

  // A shop page the database doesn't know exactly and without notes: its name is searched, but only a perfume of the
  // page's own gender and concentration, with exactly its words, is picked (never the men's Guilty on a women's page).
  a = await look({ query: 'Gucci Guilty Eau de Toilette', facts: { brand: 'Gucci', name: 'Guilty', conc: 'edt', gender: 'f', notes: { top: [], heart: [], base: [] } } });
  assert.strictEqual(a.error, 'unknown', JSON.stringify(a));
  a = await look({ query: 'Gucci Guilty Parfum', facts: { brand: 'Gucci', name: 'Guilty', conc: 'parfum', gender: 'm', notes: { top: [], heart: [], base: [] } } });
  assert.ok(!a.data, 'a flanker with more words is not picked for this page');
  assert.deepStrictEqual(a.candidates?.map(c => c.id), ['99986bef9354']);
  a = await look({ query: 'Gucci Guilty Eau de Toilette', facts: { brand: 'Gucci', name: 'Guilty Pour Homme', conc: 'edt', gender: 'm', notes: { top: [], heart: [], base: [] } } });
  assert.strictEqual(a.data?.id, 'df647bc3492b', 'the page\'s own gender and concentration with the same words is picked');
  // Known exactly but no notes confirmed yet, and none on the page: that perfume, not a search.
  const before = asked.length;
  a = await look({ query: 'Dior Homme', facts: { brand: 'Dior', name: 'Homme', conc: 'edt', gender: 'm', notes: { top: [], heart: [], base: [] } } });
  assert.strictEqual(a.data?.id, '0123456789ab');
  assert.ok(!asked.slice(before).some(p => p.startsWith('/catalog/search')), 'no search');

  // An old favourite under a Fragrantica number the database doesn't know opens by its saved name.
  a = await look({ id: '5', query: 'Sauvage Eau de Toilette Dior for men' });
  assert.strictEqual(a.data?.id, 'a9d474f9ba78', JSON.stringify(a));

  // What the API answers goes onto shop pages: only our own photos are fetched; nothing else.
  photo = 'https://evil.example/x.jpg';
  fetched.length = 0;
  a = await look({ id: 'a9d474f9ba78', force: true });
  assert.ok(!fetched.some(u => u.includes('evil.example')), 'no outside picture fetched');
  assert.strictEqual(a.data.photo, '');
  // A photo that hangs doesn't hold up the panel.
  photo = 'https://api.fragrancenotes.app/photo/slow.jpg';
  const t0 = Date.now();
  a = await look({ id: 'a9d474f9ba78', force: true });
  assert.ok(Date.now() - t0 < 8000, 'photo time limit');
  assert.strictEqual(a.data.photo, '');
  photo = null;

  // No connection: "failed", not a crash; on a shop page that lists notes, those notes still show.
  down = true;
  assert.deepStrictEqual(await look({ query: 'something new' }), { error: 'failed' });
  a = await look({ facts: { brand: 'Creed', name: 'Aventus', conc: 'edp', gender: 'm', notes: { top: ['Bergamot'], heart: [], base: [] } } });
  assert.strictEqual(a.data?.notesFrom, 'shop', JSON.stringify(a));
  assert.ok(!a.data.id, 'no id without the API (no favourite, no prices)');

  // Favourites saved under Fragrantica numbers move to our ids once; offline it waits for the next start.
  const area = o => ({ o, get: async k => (k ? { [k]: o[k] } : { ...o }), set: async x => Object.assign(o, x), remove: async ks => ks.forEach(k => delete o[k]) });
  const sync = area({ 'fav:31861': { id: '31861', url: 'u', name: 'Sauvage Dior', t: 3 }, 'fav:5': { id: '5', name: 'Gone', t: 1 } }), local = area({});
  await g.moveToOwnIds(sync, local);
  assert.ok(!local.o['fn:ids2'], 'offline: not marked done');
  assert.ok(sync.o['fav:31861']);
  down = false;
  await g.moveToOwnIds(sync, local);
  assert.deepStrictEqual(plain(sync.o), { 'fav:a9d474f9ba78': { id: 'a9d474f9ba78', name: 'Sauvage Dior', t: 3 }, 'fav:5': { id: '5', name: 'Gone', t: 1 } });
  assert.strictEqual(local.o['fn:ids2'], true);

  // A shop's labelled list without a layer (skins.nl "Geurnoten"): sent as "listed" from any shop, only when there
  // is one (an older server refuses the key); a shop's text words ("mentioned") stay brand-site only.
  assert.deepStrictEqual(plain(g.factNotes({ notes: { listed: ['Bergamot', 'Cipres'] } }, 'www.skins.nl').listed), ['Bergamot', 'Cipres']);
  assert.ok(!('listed' in g.factNotes({ notes: { top: ['Bergamot'] } }, 'www.skins.nl')));
  assert.deepStrictEqual(plain(g.factNotes({ notes: { mentioned: ['Vanilla'] } }, 'www.skins.nl').mentioned), []);
  assert.deepStrictEqual(plain(g.factNotes({ notes: { mentioned: ['Vanilla'] } }, 'www.armani.com').mentioned), ['Vanilla']);
  // The panel shows the list for a perfume we lack: it goes to the lookup with the text words.
  await look({ facts: { brand: 'Matiere Premiere', name: 'Vanilla Powder', conc: 'edp', notes: { top: [], heart: [], base: [], listed: ['Kokosnoot', 'Witte muskus'] } } });
  assert.ok(asked.some(p => p.includes('mentioned=Kokosnoot%2CWitte+muskus')), asked.at(-1));

  // A note in two layers is one confirmed note: 2 notes are too few for ours, so the shop's list shows.
  a = await look({ facts: { brand: 'Dior', name: 'Twice', conc: 'edt', notes: { top: ['Citroen'], heart: [], base: [] } } });
  assert.strictEqual(a.data.notesFrom, 'shop', JSON.stringify(a.data.notes));

  // On install and update: 1.x Fragrantica caches go, and note descriptions past their 3 days; everything else stays.
  const now = Date.now(), old = { t: now - 4 * 864e5, data: 1 }, fresh = { t: now - 864e5, data: 1 };
  const store = area({ 'c12:en:x': 1, 'n2:https://www.fragrantica.com/notes/a-1.html': 1, 'pc1:31861': old, 'n3:en:bergamot': old,
    'n3:nl:lemon': fresh, 'fn:installId': 'i', 'fn:seen': {} });
  await g.dropOldCaches(store, now);
  assert.deepStrictEqual(Object.keys(store.o).sort(), ['fn:installId', 'fn:seen', 'n3:nl:lemon']);
  console.log('background lookup: all passed');
})().catch(e => { console.error(e); process.exit(1); });
