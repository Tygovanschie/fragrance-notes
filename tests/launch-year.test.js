// node tests/launch-year.test.js — FN.launchYear reads a release year from a shop's "label: value" row.
const assert = require('assert');
const { FN } = require('./load')('settings.js');
const now = new Date().getFullYear();
assert.strictEqual(FN.launchYear('Year of launch', '2015'), 2015);
assert.strictEqual(FN.launchYear('Launch year:', ' 2019 '), 2019);
assert.strictEqual(FN.launchYear('Erscheinungsjahr', '2019'), 2019);
assert.strictEqual(FN.launchYear('Jaar van lancering', 'ca. 2012'), 2012);
assert.strictEqual(FN.launchYear('Lanceringsjaar', '2021'), 2021);
assert.strictEqual(FN.launchYear('Année de lancement', '2008'), 2008);
assert.strictEqual(FN.launchYear('Año de lanzamiento', '1985'), 1985);
assert.strictEqual(FN.launchYear('Anno di lancio', '2001'), 2001);
assert.strictEqual(FN.launchYear('Ano de lançamento', '2010'), 2010);
assert.strictEqual(FN.launchYear('Rok wprowadzenia', '2016'), 2016);
assert.strictEqual(FN.launchYear('Inhoud', '2015'), null);              // not a launch-year label
assert.strictEqual(FN.launchYear('Year of launch', '1850'), null);      // too early
assert.strictEqual(FN.launchYear('Year of launch', String(now + 1)), null);
assert.strictEqual(FN.launchYear('Year of launch', '2015 / 2016'), null);   // two years: not sure
assert.strictEqual(FN.launchYear('Year of launch', ''), null);
console.log('launch year: all passed');
