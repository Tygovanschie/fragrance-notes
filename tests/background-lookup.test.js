// node tests/background-lookup.test.js — the panel's lookups in background.js, against fake API answers.
const assert = require('assert');
// Any chrome.* call does nothing and resolves to {} (storage reads, listeners, alarms).
const stub = new Proxy(function () {}, { get: (_, k) => (k === 'then' ? undefined : stub), apply: () => Promise.resolve({}) });
const runtime = new Proxy({ getURL: p => 'chrome-extension://test/' + p, id: 'test' }, { get: (t, k) => (k in t ? t[k] : stub) });
const chrome = new Proxy({}, { get: (_, k) => (k === 'runtime' ? runtime : stub) });
const asked = [];
let down = false;
const sauvage = conc => ({
  id: conc === 'edt' ? 'a9d474f9ba78' : 'f4d2b7dbe060', brand: 'Dior', name: 'Sauvage', conc, url: 'https://fragrancenotes.app/perfume/x',
  photo: 'https://api.fragrancenotes.app/photo/1.jpg?w=400', votes: { voters: 0, rating: null }, wear: null, accords: [], similar: [], labels: {},
  notes: { top: ['Bergamot', 'Pepper', 'Lavender'].map(name => ({ name, label: name, confirmed: true, photo: 'https://api.fragrancenotes.app/photo/n/x.jpg' })), heart: [], base: [] },
});
const route = path => {
  const u = new URL('https://x' + path), q = u.searchParams;
  if (u.pathname === '/catalog/search') {
    const all = [{ id: '188e0ed27a8a', brand: 'Dior', name: 'Sauvage Elixir', conc: 'parfum' },   // a looser fit listed first
                 { id: 'f4d2b7dbe060', brand: 'Dior', name: 'Sauvage', conc: 'edp' }, { id: 'a9d474f9ba78', brand: 'Dior', name: 'Sauvage', conc: 'edt' }];
    return { results: q.get('q') === 'dior sauvage' ? all : q.get('q') === 'dior' ? all : [] };
  }
  if (u.pathname === '/catalog/lookup') {
    if (q.get('id') === 'a9d474f9ba78' || q.get('fragrantica') === '31861' || (q.get('name') === 'Sauvage' && q.get('conc') === 'edt')) return { perfume: sauvage('edt'), key: null };
    return { perfume: null, key: q.get('brand') ? `${q.get('brand').toLowerCase()}|${q.get('name').toLowerCase()}|${q.get('conc') || ''}|${q.get('gender') || ''}` : null };
  }
  return null;
};
const fetch = async url => {
  if (down) throw new Error('offline');
  if (url.includes('/photo/')) return { ok: true, headers: { get: () => 'image/jpeg' }, arrayBuffer: async () => new Uint8Array([1, 2, 3]).buffer };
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
  assert.ok(a.data.photo.startsWith('data:image/jpeg;base64,'));
  assert.strictEqual(a.data.photoUrl, 'https://api.fragrancenotes.app/photo/1.jpg?w=400');   // kept with a favourite
  assert.ok(a.data.notes[0].names[0].img.startsWith('data:'));
  assert.ok(asked.at(-1).startsWith('/catalog/lookup?brand=Dior&name=Sauvage&conc=edt&gender=m&lang=nl'), asked.at(-1));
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

  // No connection: "failed", not a crash.
  down = true;
  assert.deepStrictEqual(await look({ query: 'something new' }), { error: 'failed' });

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
  console.log('background lookup: all passed');
})().catch(e => { console.error(e); process.exit(1); });
