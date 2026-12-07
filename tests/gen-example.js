// The settings preview sample (example-data.js) from the live API: node tests/gen-example.js labels.json > example-data.js
// labels.json: {lang: {scale: pages.T[lang]["scale"]}} for every language, printed with json.dumps by python inside the
// fragrance-api container (server/pages.py has the vote answers; the headings come with each lookup).
const labels = require(process.argv[2]);
const ID = 'a9d474f9ba78';   // Dior Sauvage EDT
const DIST = { longevity: [2, 9, 41, 37, 11], sillage: [3, 22, 44, 23, 8], value: [6, 14, 38, 30, 12], gender: [1, 2, 9, 41, 47] };
(async () => {
  const out = {};
  for (const lang of Object.keys(labels)) {
    const r = await fetch(`https://api.fragrancenotes.app/catalog/lookup?id=${ID}&lang=${lang}`);
    const p = (await r.json()).perfume;
    const tier = l => (l || []).filter(n => n.confirmed).map(({ name, label, photo }) => ({ name, label, photo, confirmed: true }));
    const votes = { voters: 100, rating: { avg: 4.1, n: 100 } };
    for (const [f, d] of Object.entries(DIST)) {
      const rows = labels[lang].scale[f].map((label, i) => ({ label, n: d[i] }));
      votes[f] = { top: rows.reduce((a, b) => (b.n >= a.n ? b : a)).label, rows };
    }
    out[lang] = { id: p.id, brand: p.brand, name: p.name, url: '', photo: p.photo, year: p.year || 2015, votes, wear: p.wear,
      notes: { top: tier(p.notes.top), heart: tier(p.notes.heart), base: tier(p.notes.base) },
      accords: p.accords.map(({ name, width, bg, fg }) => ({ name, width, bg, fg })),
      similar: p.similar.map(({ name, brand, url, photo }) => ({ name, brand, url, photo })), labels: p.labels };
  }
  console.log(`// The settings preview: Dior Sauvage as the Fragrance Notes API answers it in each panel language (fetched
// ${new Date().toISOString().slice(0, 10)}, gen-example.js), with sample votes so every section shows. Not real votes or prices.
globalThis.FN_EXAMPLE = ${JSON.stringify(out)};

// Sample shop prices for the settings preview only (not real prices).
globalThis.FN_EXAMPLE_PRICES = [{ ml: 60, price: 89, currency: 'EUR' }, { ml: 100, price: 119, currency: 'EUR' }];

// Sample "other shops" prices for the settings preview.
globalThis.FN_EXAMPLE_ELSEWHERE = [{ host: 'douglas.nl', url: '#', per: 1.09, currency: 'EUR', ml: 100, t: Date.now() - 3 * 864e5 }, { host: 'notino.nl', url: '#', per: 1.32, currency: 'EUR', ml: 60, t: Date.now() - 12 * 864e5 }];
// Sample shared prices (shown in the preview when "Share prices anonymously" is on).
globalThis.FN_EXAMPLE_COMMUNITY = { currency: 'EUR', count: 14, sizes: [{ ml: 60, median: 1.45, count: 5, shops: { 'douglas.nl': 1.48, 'notino.nl': 1.32 }, lows: { 'douglas.nl': 89, 'notino.nl': 79 } }, { ml: 100, median: 1.15, count: 9, shops: { 'douglas.nl': 1.19, 'notino.nl': 1.09 }, lows: { 'douglas.nl': 119, 'notino.nl': 109 } }], cheapest: [{ shop: 'parfumdreams.de', perMl: 0.99, ml: 100, price: 99, t: Date.now() - 2 * 864e5 }, { shop: 'flaconi.nl', perMl: 1.05, ml: 100, price: 105, t: Date.now() - 6 * 864e5 }] };`);
})();
