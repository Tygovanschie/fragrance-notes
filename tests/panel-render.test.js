// node tests/panel-render.test.js — renderBody draws a real /catalog/lookup answer (tests/sauvage-lookup.json, Dutch).
const assert = require('assert');
const g = require('./load')('settings.js', 'i18n-panel.js', 'panel-ui.js');
const { FN, FN_UI } = g;
const p = require('./sauvage-lookup.json').perfume;
const S = { ...FN.DEFAULTS, lang: 'nl', sections: { ...FN.DEFAULTS.sections } };

let html = FN_UI.renderBody(FN.panelData(p, 'nl'), S, {});
assert.ok(html.includes(FN.t('nl', 'fromNotes')), 'wear says it is worked out from the notes');
assert.ok(!html.includes('(ODbL)</div>') && !html.includes(FN.t('nl', 'ownNotes')), 'no confirmed-by line under database notes');
assert.ok(html.includes(p.labels.accords), 'accords heading from the API');
// The brand on its own line above the perfume's name.
assert.ok(/class="brand">Dior<\/div>\s*<h2>[^]*?Sauvage[^]*?<\/h2>/.test(html), 'brand line, then the name');
assert.ok(!/<h2>[^<]*Dior/.test(html.replace(/<a [^>]*>/g, '')), 'no brand in the name line');
// The concentration as a tile, with its usual share of perfume oil.
const concs = { edt: 'Eau de Toilette', edp: 'Eau de Parfum', parfum: 'Parfum', extrait: 'Extrait de Parfum', edc: 'Cologne' };
const oil = { edt: '5–15%', edp: '15–20%', parfum: '20–30%', extrait: '20–30%', edc: '2–5%' };
for (const c of Object.keys(concs)) {
  const h = FN_UI.renderBody(FN.panelData({ ...p, conc: c }, 'nl'), S, {});
  assert.ok(h.includes(`<b>${concs[c]}</b><span>${oil[c]} ${FN.t('nl', 'oil')}</span>`), c);
}
assert.ok(!FN_UI.renderBody(FN.panelData({ ...p, conc: '' }, 'nl'), S, {}).includes(FN.t('nl', 'oil')), 'no tile without a concentration');
assert.strictEqual(FN.t('nl', 'oil'), 'parfumolie');
// No sillage tile in the summary (Tygo 2026-12-09: too many tiles); its vote block below stays.
{
  const v = { top: 'Sterk', rows: [{ label: 'Sterk', n: 2 }] };
  const h = FN_UI.renderBody(FN.panelData({ ...p, votes: { voters: 2, sillage: v, longevity: v } }, 'nl'), S, {});
  const tiles = h.match(/<div class="tiles">[^]*?<\/div><\/div>(?!<div class="tile)/)[0];
  assert.strictEqual((tiles.match(/<b>Sterk<\/b>/g) || []).length, 1, 'only the longevity tile, no sillage tile');
  assert.ok(h.includes(`<b>Sterk</b><span>${p.labels.longevity}</span>`), 'longevity tile stays');
}
assert.ok(!/https:\/\/api\.fragrancenotes\.app\/photo/.test(html), 'on shop pages only data: pictures');
assert.ok(!/fragrantica/i.test(html), 'nothing from Fragrantica');

html = FN_UI.renderBody(FN.panelData(p, 'nl'), S, { allowRemote: true });
assert.ok(html.includes('https://api.fragrancenotes.app/photo/'), 'the settings preview may show our photos');

html = FN_UI.renderBody(FN.panelData({ key: 'creed|aventus|edp|m', brand: 'Creed', name: 'Aventus' }, 'nl', { top: ['Ananas'], heart: [], base: [] }), S, {});
assert.ok(html.includes(FN.t('nl', 'shopNotes')), 'shop notes say so');
assert.ok(!html.includes(FN.t('nl', 'ownNotes')));
assert.ok(!html.includes('<a href=""'), 'no empty title link for a perfume without a page');
// No photo: the website's drawn bottle in the perfume's accord colours, its name on the label; similar perfumes too.
html = FN_UI.renderBody(FN.panelData({ ...p, photo: null, name: 'Sauvage <Elixir>', similar: [{ name: 'Eros', brand: 'Versace', url: 'https://fragrancenotes.app/perfume/x', photo: null }] }, 'nl'), S, {});
assert.ok(/class="photo ph"[^>]*><svg/.test(html), 'placeholder bottle');
assert.ok(html.includes('>Sauvage</text>') && html.includes('>&lt;Elixir&gt;</text>'), 'name on the label, escaped');
assert.ok(html.includes(p.accords[0].bg), 'accord colour');
assert.ok(/class="simc"[^]*?class="ph"/.test(html), 'similar card bottle');

// The votes sit behind one closed line that names the most-voted answers; when to wear has no percentages.
{
  const v = (top) => ({ top, rows: [{ label: top, n: 2 }] });
  const d = FN.panelData({ ...p, votes: { voters: 2, longevity: v('Lang'), sillage: v('Sterk'), gender: v('Heren') } }, 'nl');
  const h = FN_UI.renderBody(d, S, {});
  assert.ok(h.includes('<details class="votes people"><summary><h3>' + FN.t('nl', 'people') + '</h3>'), 'votes start folded');
  assert.ok(/<span class="muted">\s*Sterk · Heren<\/span><\/summary>/.test(h), 'top answers on the closed line');
  assert.ok(FN_UI.renderBody(d, S, { peopleOpen: true }).includes('people" open>'), 'stays open on a redraw');
  assert.ok(!FN_UI.renderBody(d, { ...S, sections: { ...S.sections, longevity: false, sillage: false, priceValue: false, gender: false } }, {}).includes('votes people'), 'no line without votes');
  assert.ok(!/class="wc[^>]*>[^]*?\d+%/.test(h.slice(h.indexOf('class="wear"'), h.indexOf('votes people'))) && h.includes('class="wc hi"'), 'best seasons highlighted, no shares');
}

// The settings preview (options.js): the sample in every panel language, with its votes and our photos.
const ex = require('./load')('settings.js', 'i18n-panel.js', 'panel-ui.js', 'example-data.js', 'i18n-settings.js');
for (const lang of Object.keys(ex.FN.LANGS)) {
  const sample = ex.FN_EXAMPLE[lang];
  assert.ok(sample, 'sample for ' + lang);
  // "What to show" in settings: every part has a name (the panel's own, else a settings text) and a description.
  for (const k of Object.keys(ex.FN.DEFAULTS.sections)) {
    assert.ok(sample.labels[k] || ex.FN.t(lang, k) !== k || ex.FN_st(lang, k + '_t') !== k + '_t', `${lang} ${k} name`);
    assert.ok(ex.FN_st(lang, k + '_d') !== k + '_d', `${lang} ${k} description`);
  }
  const out = ex.FN_UI.renderBody(ex.FN.panelData(sample, lang), { ...S, lang }, { allowRemote: true, noRefresh: true });
  assert.ok(out.includes(ex.FN.t(lang, 'fromNotes')) && out.includes(sample.votes.longevity.top) && out.includes(sample.labels.accords), lang);
  assert.ok(out.includes('https://api.fragrancenotes.app/photo/') && !/fragrantica|fimgs/i.test(out), lang);
}
console.log('panel render: all passed');
