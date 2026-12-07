// node tests/panel-render.test.js — renderBody draws a real /catalog/lookup answer (tests/sauvage-lookup.json, Dutch).
const assert = require('assert');
const g = require('./load')('settings.js', 'i18n-panel.js', 'panel-ui.js');
const { FN, FN_UI } = g;
const p = require('./sauvage-lookup.json').perfume;
const S = { ...FN.DEFAULTS, lang: 'nl', sections: { ...FN.DEFAULTS.sections } };

let html = FN_UI.renderBody(FN.panelData(p, 'nl'), S, {});
assert.ok(html.includes(FN.t('nl', 'fromNotes')), 'wear says it is worked out from the notes');
assert.ok(html.includes(FN.t('nl', 'ownNotes')), 'database notes say so');
assert.ok(html.includes(p.labels.accords), 'accords heading from the API');
assert.ok(html.includes('Dior Sauvage'));
assert.ok(!/https:\/\/api\.fragrancenotes\.app\/photo/.test(html), 'on shop pages only data: pictures');
assert.ok(!/fragrantica/i.test(html), 'nothing from Fragrantica');

html = FN_UI.renderBody(FN.panelData(p, 'nl'), S, { allowRemote: true });
assert.ok(html.includes('https://api.fragrancenotes.app/photo/'), 'the settings preview may show our photos');

html = FN_UI.renderBody(FN.panelData({ key: 'creed|aventus|edp|m', brand: 'Creed', name: 'Aventus' }, 'nl', { top: ['Ananas'], heart: [], base: [] }), S, {});
assert.ok(html.includes(FN.t('nl', 'shopNotes')), 'shop notes say so');
assert.ok(!html.includes(FN.t('nl', 'ownNotes')));
assert.ok(!html.includes('<a href=""'), 'no empty title link for a perfume without a page');
console.log('panel render: all passed');
