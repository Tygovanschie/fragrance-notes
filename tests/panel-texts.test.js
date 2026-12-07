// node tests/panel-texts.test.js — every language has the 2.0 panel texts, at the right places.
const assert = require('assert');
const g = require('./load')('settings.js', 'i18n-panel.js');
const { t } = g.FN;
const ADDED = ['wear', 'winter', 'spring', 'summer', 'fall', 'day', 'night', 'fromNotes', 'shopNotes', 'notInDb', 'lookFrag'];
const langs = Object.keys(g.FN_PANEL_I18N);
assert.strictEqual(langs.length, 23);
for (const l of langs) {
  assert.strictEqual(g.FN_PANEL_I18N[l].length, g.FN_PANEL_I18N.en.length, l);
  for (const k of ADDED) assert.ok(t(l, k) && t(l, k) !== k, `${l} ${k}`);
  assert.ok(!/Fragrantica/.test(t(l, 'placeholder') + t(l, 'data') + t(l, 'looking') + t(l, 'noNotes') + t(l, 'notFound')), l);
}
assert.strictEqual(t('en', 'fall'), 'Autumn');
assert.strictEqual(t('nl', 'winter'), 'Winter');
assert.strictEqual(t('nl', 'lookFrag'), 'Opzoeken op Fragrantica');
assert.strictEqual(t('cs', 'smellsLike'), t('en', 'smellsLike'));   // no 1.4 texts in Czech: English, as before
assert.strictEqual(t('cs', 'wear'), 'Kdy nosit');
assert.strictEqual(t('de', 'smellsLike'), 'Wie es riecht');
console.log('panel texts ok');
