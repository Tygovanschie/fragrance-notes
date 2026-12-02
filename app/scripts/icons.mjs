// Writes every Android launcher icon and splash image straight into android/app/src/main/res, from the logo
// (assets/logo.svg, the same file as site/img/icon.svg): the fn letters in white on plum. Run after `cap add android`.
import sharp from 'sharp';
import { readFileSync, writeFileSync, readdirSync, existsSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

const root = fileURLToPath(new URL('..', import.meta.url));
const res = join(root, 'android/app/src/main/res');
if (!existsSync(res)) throw new Error('android/ is missing: run `npx cap add android` first');

const d = readFileSync(join(root, 'assets/logo.svg'), 'utf8').match(/<path d="([^"]+)"/)[1];
const PLUM = '#7e2f63', PAPER = '#f4eef3';
// The letters sit in the 64-unit logo box; scale them into a w×h image, using `part` of the shorter side.
const letters = (w, h, part) => {
  const s = (Math.min(w, h) * part) / 64;
  return `<g transform="translate(${(w - 64 * s) / 2} ${(h - 64 * s) / 2}) scale(${s})"><path d="${d}" fill="#fff"/></g>`;
};
const png = (w, h, body, file) => {
  mkdirSync(join(file, '..'), { recursive: true });
  return sharp(Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}">${body}</svg>`)).png().toFile(file);
};

const jobs = [];
// Launcher icons per density: legacy square (rounded), round, and the adaptive foreground (108dp canvas,
// letters inside the 66dp safe zone so no launcher mask cuts them).
const DENS = { mdpi: 1, hdpi: 1.5, xhdpi: 2, xxhdpi: 3, xxxhdpi: 4 };
for (const [name, k] of Object.entries(DENS)) {
  const dir = join(res, `mipmap-${name}`), i = 48 * k, f = 108 * k;
  jobs.push(png(i, i, `<rect width="${i}" height="${i}" rx="${i * 0.22}" fill="${PLUM}"/>${letters(i, i, 0.78)}`, join(dir, 'ic_launcher.png')));
  jobs.push(png(i, i, `<circle cx="${i / 2}" cy="${i / 2}" r="${i / 2}" fill="${PLUM}"/>${letters(i, i, 0.7)}`, join(dir, 'ic_launcher_round.png')));
  jobs.push(png(f, f, letters(f, f, 0.42), join(dir, 'ic_launcher_foreground.png')));
}
// Adaptive icon background colour.
writeFileSync(join(res, 'values/ic_launcher_background.xml'),
  `<?xml version="1.0" encoding="utf-8"?>\n<resources>\n    <color name="ic_launcher_background">${PLUM}</color>\n</resources>\n`);

// Splash: every splash.png the Capacitor template made, redrawn at its own size: the plum logo tile on paper.
for (const dir of readdirSync(res).filter((n) => n.startsWith('drawable'))) {
  const file = join(res, dir, 'splash.png');
  if (!existsSync(file)) continue;
  const { width: w, height: h } = await sharp(file).metadata();
  const t = Math.min(w, h) * 0.22;
  jobs.push(png(w, h,
    `<rect width="${w}" height="${h}" fill="${PAPER}"/><rect x="${(w - t) / 2}" y="${(h - t) / 2}" width="${t}" height="${t}" rx="${t * 0.23}" fill="${PLUM}"/>${letters(w, h, 0.17)}`,
    file));
}
await Promise.all(jobs);
console.log(`icons: ${jobs.length} images written to android/app/src/main/res`);
