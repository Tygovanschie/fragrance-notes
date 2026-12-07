// node tests/panel-data.test.js — FN.panelData turns a /catalog/lookup answer (or shop notes) into what the panel shows.
const assert = require('assert');
const g = require('./load')('settings.js', 'i18n-panel.js');
const { FN } = g;
// Objects made in the vm have its own Array/Object prototypes: compare their JSON.
const plain = x => JSON.parse(JSON.stringify(x));
const same = (a, b, m) => assert.deepStrictEqual(plain(a), plain(b), m);
const row = (label, n) => ({ label, n });
const full = {
  id: 'a9d474f9ba78', brand: 'Dior', name: 'Sauvage', year: 2015, url: 'https://fragrancenotes.app/nl/perfume/a9d474f9ba78-dior-sauvage',
  photo: 'https://api.fragrancenotes.app/photo/x.jpg?w=400',
  notes: {
    top: [{ name: 'Bergamot', label: 'Bergamot', photo: 'https://api.fragrancenotes.app/photo/n/bergamot.jpg?w=144', confirmed: true },
          { name: 'Peper', label: 'Peper', photo: null, confirmed: false }],
    heart: [{ name: 'Lavendel', label: 'Lavendel', photo: null, confirmed: true }],
    base: [],
  },
  votes: { voters: 2, rating: { avg: 4.5, n: 2 }, longevity: { top: 'Lang', rows: [row('Kort', 0), row('Lang', 2)] },
           sillage: null, value: { top: 'Goed', rows: [row('Goed', 1)] }, gender: null },
  wear: [['winter', 22], ['spring', 25], ['summer', 23], ['fall', 30], ['day', 57], ['night', 43]].map(([key, n]) => ({ key, n })),
  accords: [{ key: 'citrus', name: 'Citrus', width: 60, bg: '#f5d76e', fg: '#000000' }],
  similar: [{ id: 'bbbbbbbbbbbb', name: 'Eros', brand: 'Versace', url: 'https://fragrancenotes.app/nl/perfume/b', photo: null }],
  labels: { accords: 'Hoofdaccoorden', similar: 'Ruikt vergelijkbaar', longevity: 'Houdbaarheid', sillage: 'Sillage', priceValue: 'Prijs-kwaliteit', gender: 'Voor wie' },
};

// A perfume the database knows, with votes.
let d = FN.panelData(full, 'nl');
assert.strictEqual(d.id, 'a9d474f9ba78');
assert.strictEqual(d.title, 'Dior Sauvage');
assert.strictEqual(d.rating, '4.5');
assert.strictEqual(d.ratingCount, 2);
assert.strictEqual(d.year, '2015');
assert.strictEqual(d.audience, '');
same(d.notes.map(t => t.tier), ['top', 'heart']);          // empty tiers left out
assert.strictEqual(d.notes[0].label, FN.t('nl', 'tierTop'));
same(d.notes[0].names, [{ name: 'Bergamot', img: 'https://api.fragrancenotes.app/photo/n/bergamot.jpg?w=144', url: '' }]);  // unconfirmed Peper left out
assert.strictEqual(d.notesFrom, 'db');
assert.strictEqual(d.wear.length, 6);
same(d.wear[0], { label: FN.t('nl', 'winter'), n: 22 });
assert.strictEqual(d.wearEstimated, true);
same(d.priceValue, full.votes.value);
same(d.longevity, full.votes.longevity);
assert.strictEqual(d.sillage, null);
same(d.similar, [{ name: 'Eros', brand: 'Versace', url: 'https://fragrancenotes.app/nl/perfume/b', img: '' }]);
assert.strictEqual(d.labels.wear, FN.t('nl', 'wear'));
assert.strictEqual(d.labels.accords, 'Hoofdaccoorden');
same(d.accords, [{ name: 'Citrus', width: 60, bg: '#f5d76e', fg: '#000000' }]);

// No votes, no accords, no wear: empty, not broken.
d = FN.panelData({ ...full, year: null, wear: null, votes: { voters: 0, rating: null, longevity: null, sillage: null, value: null, gender: null } }, 'en');
assert.strictEqual(d.rating, '');
assert.strictEqual(d.longevity, null);
same(d.wear, []);
assert.strictEqual(d.year, '');

// The shop's own notes (perfume in the database but the shop lists notes, or a perfume it doesn't know yet).
const shop = { top: ['Citroen'], heart: [], base: ['Amber', 'Musk'], mentioned: [] };
d = FN.panelData(full, 'en', shop);
assert.strictEqual(d.notesFrom, 'shop');
same(d.notes.map(t => [t.tier, t.names.map(n => n.name)]), [['top', ['Citroen']], ['base', ['Amber', 'Musk']]]);
assert.strictEqual(d.rating, '4.5');                                          // the rest still from the database

// Only notes the shop names in its text, without tiers: one tier without a heading.
d = FN.panelData(full, 'en', { top: [], heart: [], base: [], mentioned: ['Iris', 'Vanilla'] });
same(d.notes, [{ tier: '', label: '', names: [{ name: 'Iris', img: '', url: '' }, { name: 'Vanilla', img: '', url: '' }] }]);

// A perfume the database doesn't know: the name key is its id (prices, favourites).
const key = 'creed|aventus|edp|m';
d = FN.panelData({ key, brand: 'Creed', name: 'Aventus' }, 'en', shop);
assert.strictEqual(d.id, key);
assert.strictEqual(d.title, 'Creed Aventus');
assert.strictEqual(d.url, '');
assert.strictEqual(d.photo, '');
same([d.rating, d.wear, d.similar, d.accords], ['', [], [], []]);

for (const id of ['a9d474f9ba78', key, 'gucci|guilty||']) assert.strictEqual(FN.isOwnId(id), true, id);
for (const id of ['64501', 'x|y', '', 'A9D474F9BA78', 'a|b|eau|m', undefined]) assert.strictEqual(FN.isOwnId(id), false, String(id));
console.log('panel-data: all passed');
