// Shared by the content script, the options page and the toolbar popup.
(() => {
  const DEFAULTS = {
    enabled: true,         // master switch (toolbar popup)
    autoSearch: true,      // look up the perfume as soon as a product page loads
    allSites: false,       // also run on every website (needs the optional all-sites permission)
    autoOpen: false,       // open the panel by itself when results are found
    position: 'br',        // corner: 'br' | 'bl' | 'tr' | 'tl'
    theme: 'plum',
    style: 'rich',         // 'rich' (photos + accord colours) | 'simple'
    accStyle: 'strip',     // accords as one colour 'strip' or 'bars'
    themeAuto: false,      // follow the system's light/dark mode (uses the light or dark version of the chosen colour)
    lang: 'en',            // the panel's and the settings' language
    shortcut: '',          // keyboard shortcut to show/hide the panel, e.g. "Alt+F" (empty = none)
    sharePrices: false,    // opt-in: share prices seen on built-in shops anonymously, and show other users' prices
    shareFacts: false,     // opt-in: send the facts a built-in shop shows about a perfume to the open perfume database
    shareAsked: false,     // the one-time card in the panel asking to turn sharing on was answered
    sections: {
      summary: true, photo: true, meta: true, perMl: true, elsewhere: true, accords: true, notes: true, wear: true,
      longevity: true, sillage: true, priceValue: true, gender: true, similar: true
    }
  };

  // "What to show" in settings, in the same order as the panel (top to bottom). [key, title, description]
  const SECTION_GROUPS = [
    { key: 'header', items: [
      ['photo', 'Perfume photo', ''], ['meta', 'Year, gender & rating', ''], ['summary', 'Summary', '']
    ] },
    { key: 'scent', items: [['accords', 'Main accords', ''], ['notes', 'Notes', '']] },
    { key: 'wear', items: [['wear', 'When to wear', '']] },
    { key: 'votes', items: [['longevity', 'Longevity', ''], ['sillage', 'Sillage', ''], ['priceValue', 'Price value', ''], ['gender', 'Gender', '']] },
    { key: 'prices', items: [['perMl', 'Price per ml', ''], ['elsewhere', 'Other shops', '']] },
    { key: 'similar', items: [['similar', 'Reminds people of', '']] }
  ];
  const SECTION_LABELS = Object.fromEntries(SECTION_GROUPS.flatMap(g => g.items.map(([k, t]) => [k, t])));


  // Each theme sets the panel's CSS variables. Every colour has a light and a dark version.
  const THEMES = {
    plum: {
      name: 'Plum', bg: '#fffdfb', fg: '#2b1426', muted: '#5e4a59', label: '#8a6b80',
      head: '#2b1d2e', headFg: '#f6e9f2', accent: '#7e2f63', soft: '#c58bb0',
      chip: '#f4eef3', card: '#f8f1f6', border: '#e3d6e0', input: '#ffffff', inputBorder: '#dccdd8'
    },
    iris: {
      name: 'Iris', bg: '#fcfcfe', fg: '#1f1d29', muted: '#7d7a8c', label: '#6c6890',
      head: '#25223b', headFg: '#ecebf7', accent: '#5d58a6', soft: '#b5b1e0',
      chip: '#efeef8', card: '#f6f5fb', border: '#e6e4f2', input: '#ffffff', inputBorder: '#d1cee6'
    },
    amber: {
      name: 'Amber', bg: '#fffcf7', fg: '#2a2118', muted: '#8c7d6c', label: '#9a7448',
      head: '#2e2217', headFg: '#f6ead9', accent: '#a8692a', soft: '#e0bb8e',
      chip: '#f6ecdf', card: '#fbf5ec', border: '#efe3d3', input: '#ffffff', inputBorder: '#e0cfb9'
    },
    minimal: {
      name: 'Minimal', bg: '#ffffff', fg: '#1f2328', muted: '#6b7280', label: '#6b7280',
      head: '#f3f4f6', headFg: '#1f2328', accent: '#374151', soft: '#c3c7cf',
      chip: '#f3f4f6', card: '#f7f7f8', border: '#e5e7eb', input: '#ffffff', inputBorder: '#d1d5db'
    },
    plumDark: {
      name: 'Plum', dark: true, bg: '#1d1a1f', fg: '#efe8ee', muted: '#a59aa3', label: '#c49ab5',
      head: '#121014', headFg: '#f3e9f0', accent: '#e48ab8', soft: '#8f5a78',
      chip: '#2c2730', card: '#262229', border: '#332d36', input: '#151316', inputBorder: '#4a414d', onAccent: '#121014'
    },
    irisDark: {
      name: 'Iris', dark: true, bg: '#18171f', fg: '#e9e8f2', muted: '#a09eb2', label: '#aaa6dd',
      head: '#0f0e15', headFg: '#e9e8f5', accent: '#a7a3f2', soft: '#4d4a7a',
      chip: '#25243a', card: '#201f2a', border: '#2c2a3a', input: '#121118', inputBorder: '#403e57', onAccent: '#121118'
    },
    amberDark: {
      name: 'Amber', dark: true, bg: '#1c1814', fg: '#f1e8dc', muted: '#a89a89', label: '#d9a56b',
      head: '#120f0c', headFg: '#f3e6d4', accent: '#e3a45f', soft: '#7a5530',
      chip: '#2b241d', card: '#241e18', border: '#342b22', input: '#14110e', inputBorder: '#4a3e31', onAccent: '#1c1206'
    },
    minimalDark: {
      name: 'Minimal', dark: true, bg: '#18181b', fg: '#e4e4e7', muted: '#a1a1aa', label: '#a1a1aa',
      head: '#27272a', headFg: '#e4e4e7', accent: '#d4d4d8', soft: '#52525b',
      chip: '#27272a', card: '#202023', border: '#2e2e33', input: '#111113', inputBorder: '#3f3f46', onAccent: '#18181b'
    }
  };

  // The panel's languages (i18n-panel.js has all of them; the settings page falls back to English).
  const LANGS = {
    en: { name: 'English' },
    nl: { name: 'Nederlands' },
    de: { name: 'Deutsch' },
    fr: { name: 'Français' },
    es: { name: 'Español' },
    it: { name: 'Italiano' },
    pt: { name: 'Português (Brasil)' },
    pl: { name: 'Polski' },
    cs: { name: 'Čeština' },
    ro: { name: 'Română' },
    hu: { name: 'Magyar' },
    sv: { name: 'Svenska' },
    el: { name: 'Ελληνικά' },
    tr: { name: 'Türkçe' },
    ru: { name: 'Русский' },
    uk: { name: 'Українська' },
    sr: { name: 'Srpski' },
    mn: { name: 'Монгол' },
    ar: { name: 'العربية' },
    he: { name: 'עברית' },
    zh: { name: '中文' },
    ja: { name: '日本語' },
    ko: { name: '한국어' }
  };


  // Panel text the extension adds itself lives in i18n-panel.js (all 23 languages).
  // Section titles and vote labels normally come from the Fragrance Notes API in the panel's language; these are fallbacks.
  // Which browser and store this copy came from. The review link points to the store it was installed
  // from; null (no review request) for an unknown ID, such as an unpacked copy.
  const IS_FIREFOX = typeof chrome !== 'undefined' && !!chrome.runtime?.getURL && chrome.runtime.getURL('').startsWith('moz-extension:');
  const REVIEW_URL = ({
    hhhiolpcmkdkegcmjmpglcnfolohldgc: 'https://chromewebstore.google.com/detail/fragrance-notes/hhhiolpcmkdkegcmjmpglcnfolohldgc/reviews',
    'fragrance-notes@fragrancenotes.app': 'https://addons.mozilla.org/firefox/addon/fragrance-notes/reviews/',
    // Edge Add-ons: add the ID and link here once the listing is live.
  })[typeof chrome !== 'undefined' && chrome.runtime?.id] || null;

  const PANEL_KEYS = ['title', 'search', 'placeholder', 'notes', 'priceValue', 'data', 'cached', 'refresh', 'looking', 'noNotes', 'perMl', 'elsewhere', 'didYouMean', 'notFound', 'rating', 'typeHint', 'reloaded', 'failed', 'notAffiliated', 'great', 'fair', 'over', 'community', 'dealTip', 'lowestKnown', 'cheapestAt', 'typicalAt', 'shareAsk', 'shareAskD', 'shareOn', 'shareNo', 'privacy', 'lowest30', 'cheapestShort', 'typicalShort', 'close', 'fav', 'faved', 'favs', 'tierTop', 'tierHeart', 'tierBase', 'ownNotes', 'shareTeaser', 'rateIt', 'smellsLike', 'comesFrom', 'moreOnSite', 'wear', 'winter', 'spring', 'summer', 'fall', 'day', 'night', 'fromNotes', 'shopNotes', 'notInDb', 'lookFrag'];
  const EN_FALLBACK = { accords: 'Main accords', longevity: 'Longevity', sillage: 'Sillage', gender: 'Gender', similar: 'Reminds people of' };
  const t = (lang, key) => {
    const table = globalThis.FN_PANEL_I18N || {};
    const i = PANEL_KEYS.indexOf(key);
    if (i >= 0) return (table[lang] && table[lang][i]) || (table.en && table.en[i]) || key;
    return EN_FALLBACK[key] || key;
  };

  // Extension 2.0: our own perfume id (12 hex) or the name key of a perfume the database doesn't know yet (as the
  // server's KEY_RE). Fragrantica numbers (1.x favourites and alerts, see migrateIds) are not.
  const isOwnId = id => typeof id === 'string' && (/^[0-9a-f]{12}$/.test(id) ||
    /^[^|\x00-\x1f]{1,80}\|[^|\x00-\x1f]{1,120}\|(extrait|parfum|edp|edt|edc)?\|[mf]?$/.test(id));

  // The release year a shop states in a "label: value" row ("Year of launch: 2015", "Erscheinungsjahr 2019"), or
  // null. Collected with the shop facts since 2.0; the database keeps it when shops agree (never from Fragrantica).
  const YEAR_LABEL = /^(year of (launch|release)|launch year|release year|jaar van (lancering|introductie)|lanceringsjaar|introductiejaar|erscheinungsjahr|année de (lancement|sortie)|año de lanzamiento|anno di lancio|ano de lançamento|rok wprowadzenia)$/i;
  const launchYear = (label, value) => {
    if (!YEAR_LABEL.test(String(label || '').replace(/[:：]\s*$/, '').trim())) return null;
    const years = String(value || '').match(/\b(1[89]\d\d|2\d\d\d)\b/g) || [];
    const y = years.length === 1 ? +years[0] : 0;
    return y >= 1900 && y <= new Date().getFullYear() ? y : null;
  };

  // The panel's data (what panel-ui.js renderBody reads) from a GET /catalog/lookup perfume. shopNotes: the shop
  // page's own notes (content.js readFacts), shown instead of ours when the shop lists any.
  const TIERS = { top: 'tierTop', heart: 'tierHeart', base: 'tierBase' };
  // The API's answer ends up in a shop page's HTML: numbers are made numbers and links only our own pages here.
  const num = x => (Number.isFinite(+x) ? +x : 0);
  const ourPage = u => (/^https:\/\/fragrancenotes\.app\//.test(u || '') ? u : '');
  const vote = x => (x && Array.isArray(x.rows) ? { top: String(x.top ?? ''), rows: x.rows.map(r => ({ label: String(r?.label ?? ''), n: num(r?.n) })) } : null);
  const panelData = (p, lang, shopNotes = null) => {
    const v = p.votes || {};
    const chip = (name, img) => ({ name, img: img || '', url: '' });
    const fromShop = !!shopNotes && ['top', 'heart', 'base', 'mentioned'].some(k => shopNotes[k]?.length);
    const tiers = list => Object.keys(TIERS).map(k => ({ tier: k, label: t(lang, TIERS[k]), names: list(k) })).filter(x => x.names.length);
    const shopChip = n => (typeof n === 'string' ? chip(n) : chip(String(n?.label || n?.name || ''), n?.photo));   // as listed, or matched by the server
    let notes = fromShop ? tiers(k => (shopNotes[k] || []).map(shopChip))
      : tiers(k => (p.notes?.[k] || []).filter(n => n.confirmed).map(n => chip(n.label || n.name, n.photo)));
    if (fromShop && !notes.length) notes = [{ tier: '', label: '', names: shopNotes.mentioned.map(shopChip) }];
    return {
      id: p.id || p.key, title: `${p.brand} ${p.name}`, name: String(p.name ?? ''), url: ourPage(p.url), photo: p.photo || '',
      rating: v.rating ? num(v.rating.avg).toFixed(1) : '', ratingCount: v.rating ? num(v.rating.n) : 0,
      longevity: vote(v.longevity), sillage: vote(v.sillage), priceValue: vote(v.value), gender: vote(v.gender),
      wear: (p.wear || []).map(w => ({ label: t(lang, w.key), n: num(w.n) })), wearEstimated: true,
      accords: (p.accords || []).map(({ name, width, bg, fg }) => ({ name: String(name ?? ''), width: num(width), bg, fg })),
      notes, notesFrom: fromShop ? 'shop' : 'db',
      similar: (p.similar || []).map(x => ({ name: x.name, brand: x.brand, url: ourPage(x.url), img: x.photo || '' })),
      labels: { ...(p.labels || {}), wear: t(lang, 'wear') },
      year: p.year ? String(p.year) : '', audience: '',
    };
  };

  async function load() {
    try {
      const { settings } = await chrome.storage.sync.get('settings');
      const s = settings || {};
      const out = { ...DEFAULTS, ...s, sections: { ...DEFAULTS.sections, ...(s.sections || {}) } };
      // Migrate values from older versions.
      if (out.position === 'right') out.position = 'br';
      if (out.position === 'left') out.position = 'bl';
      if (!['br', 'bl', 'tr', 'tl'].includes(out.position)) out.position = 'br';
      if (out.theme === 'dark') out.theme = 'plumDark';
      out.theme = ({ ocean: 'iris', oceanDark: 'irisDark', sage: 'amber', sageDark: 'amberDark' })[out.theme] || out.theme;
      if (!THEMES[out.theme]) out.theme = 'plum';
      if (!LANGS[out.lang]) out.lang = 'en';
      // "Help other perfume lovers" is one switch for both. Settings from before 1.3 (two switches) can have only one
      // on: that counts as off, so nothing is shared that the one switch doesn't show (turning it on sets both).
      if (!out.sharePrices !== !out.shareFacts) out.sharePrices = out.shareFacts = false;
      return out;
    } catch {
      return structuredClone(DEFAULTS);
    }
  }

  // Turn "https://www.example.com/path" or "example.com" into "example.com".
  const cleanDomain = input => {
    let s = String(input || '').trim().toLowerCase();
    if (!s) return '';
    try { s = new URL(s.includes('://') ? s : 'https://' + s).hostname; } catch { return ''; }
    s = s.replace(/^www\./, '');
    return /^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(s) ? s : '';
  };
  const shopPatterns = domain => [`https://*.${domain}/*`, `http://*.${domain}/*`];

  // ---------- concentration (Parfum vs Eau de Parfum vs Extrait …) ----------
  // Many perfumes exist in several versions with the same name, so the concentration matters.
  const plainText = x => String(x || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[-_]/g, ' ');
  // Words that can follow the concentration at the end of a product name ("… Parfum EDP Spray 100 ml").
  // Gender words count too ("Sauvage Parfum Pour Homme", Sephora's "Parfum Barbati").
  const TRAIL = /^(parfum|perfume|edp|edt|edc|spray|vapo|vaporisateur|vaporizador|natural|sizetoken|pour|for|homme|femme|men|women|man|woman|him|her|herren|damen|uomo|donna|hombre|mujer|barbati|femei|unisex)$/;
  const SIZES = /\d+(?:[.,]\d+)?\s?(?:ml|oz)\b/gi;   // "100 ml" → one "sizetoken" (a bare "1" stays a name word)
  // "Eau de Parfum Intense" (Jean Paul Gaultier, Deloox) is how some shops write the concentration, not part of
  // the name: "Le Male Le Parfum Eau de Parfum Intense" is Le Male Le Parfum. ("Le Male Intense" keeps "Intense".)
  const PHRASES = /\b(extrait de parfum|eau de (?:parfum|toilette) intense|eau de parfum|eau de toilette|eau de cologne)\b/g;
  // "Parfum" only means the concentration when nothing but trailing words follows it:
  // "The Most Wanted Parfum" → yes; "Fugazzi Parfum 1" or "Parfums de Marly" → no.
  const words = t => t.replace(PHRASES, ' edp ').split(/[^a-z0-9.,]+/).filter(Boolean);
  // "Le Parfum" is a name ("Le Male Le Parfum", "Y Le Parfum", "Libre Le Parfum"), not the concentration, and so
  // is "Elixir de Parfum" (Gucci Guilty Elixir de Parfum Pour Homme).
  const isTrailingParfum = (ws, i) => ws[i] === 'parfum' && !['le', 'de'].includes(ws[i - 1]) && ws.slice(i + 1).every(w => TRAIL.test(w));

  function detectConc(text) {
    const t = ' ' + plainText(text).replace(SIZES, ' sizetoken ') + ' ';
    if (/\bextrait\b/.test(t)) return 'extrait';
    if (/(?<!\b(?:le|de) )\bparfum intense\b/.test(t)) return 'parfum';   // "Bottled Elixir - Parfum Intense"
    const ws = t.replace(PHRASES, m => ' ' + m.replace(/ /g, '_') + ' ').split(/[^a-z0-9_.,]+/).filter(Boolean);
    const plain = ws.map(w => (w.includes('_') ? 'edp' : w));
    if (plain.some((w, i) => isTrailingParfum(plain, i))) return 'parfum';
    if (/\beau de parfum\b|\bedp\b/.test(t)) return 'edp';
    if (/\beau de toilette\b|\bedt\b/.test(t)) return 'edt';
    if (/\beau de cologne\b|\bedc\b|\bcologne\b/.test(t)) return 'edc';
    return '';
  }
  function stripConc(text) {
    let s = String(text || '').replace(/(?<!\b(?:le|de) )\bparfum intense\b/gi, ' ').replace(/\b(extrait de parfum|eau de (?:parfum|toilette) intense|eau de parfum|eau de toilette|eau de cologne|extrait|edp|edt|edc|cologne)\b/gi, ' ');
    // Drop a trailing "Parfum" (the concentration) but keep it when it's part of the name ("Parfum 1").
    const parts = s.replace(SIZES, m => m.replace(/\s+/g, '')).split(/\s+/).filter(Boolean);
    const low = parts.map(p => (/^\d+(?:[.,]\d+)?(?:ml|oz)$/i.test(p) ? 'sizetoken' : plainText(p).replace(/[^a-z0-9.,]/g, '')));
    s = parts.filter((p, i) => !(['parfum', 'perfume'].includes(low[i]) && !['le', 'de'].includes(low[i - 1]) && low.slice(i + 1).every(w => !w || TRAIL.test(w)))).join(' ');
    return s.replace(/\s+/g, ' ').trim();
  }
  const CONC_PHRASE = { extrait: 'Extrait de Parfum', parfum: 'Parfum', edp: 'Eau de Parfum', edt: 'Eau de Toilette', edc: 'Cologne' };

  // The theme to use right now: with "automatic" on, the light or dark version of the chosen colour, following the system.
  const resolveTheme = S => {
    if (!S.themeAuto) return S.theme;
    const base = String(S.theme || 'plum').replace(/Dark$/, '');
    const dark = typeof matchMedia === 'function' && matchMedia('(prefers-color-scheme: dark)').matches;
    const key = dark ? base + 'Dark' : base;
    return THEMES[key] ? key : S.theme;
  };
  // The Fragrance Notes API: the panel's data for everyone; shared prices and facts only when the user turns that on.
  const API_BASE = 'https://api.fragrancenotes.app';
  // The panel shows the database's notes when at least this many are confirmed (two or more shops agree); with fewer,
  // the shop page's own notes when it lists them (background.js byFacts).
  const OWN_MIN_CONFIRMED = 3;
  // The Fragrance Notes logo (fn monogram, as the extension icon; source in fragrance-notes-mockups/logo-source).
  // Small sizes use the version with bigger letters. size: pixels, or a CSS length such as "1.2em".
  const LOGO = { main: 'M23.60 46.92L17.32 46.92L17.32 33.84L14.08 33.84L14.08 29.16L19.84 29.40L19.84 28.64Q18.32 28.36 17.34 27.62Q16.36 26.88 15.92 25.88Q15.48 24.88 15.48 23.72L15.48 23.72Q15.48 21.96 16.40 20.70Q17.32 19.44 19 18.76Q20.68 18.08 22.92 18.08L22.92 18.08Q24.88 18.08 26.48 18.54Q28.08 19 29.04 19.68L29.04 19.68L28.68 25.48Q27.68 24.80 26.42 24.36Q25.16 23.92 24.08 23.92L24.08 23.92Q22.96 23.92 22.20 24.50Q21.44 25.08 21.44 26.40L21.44 26.40Q21.44 27.44 21.90 27.96Q22.36 28.48 23.04 28.66Q23.72 28.84 24.40 28.84L24.40 28.84L29.04 28.84L29.04 33.84L23.60 33.84L23.60 46.92ZM35.28 46.92L28.84 46.92L28.84 34.20L28.84 25.80L34.04 25.80L34.12 32L34.92 32Q35.44 29.76 36.40 28.24Q37.36 26.72 38.84 25.98Q40.32 25.24 42.32 25.24L42.32 25.24Q46.04 25.24 47.98 27.84Q49.92 30.44 49.92 36.12L49.92 36.12L49.92 46.92L43.44 46.92L43.44 36.84Q43.44 33.56 42.50 32.06Q41.56 30.56 39.72 30.56L39.72 30.56Q38.20 30.56 37.22 31.48Q36.24 32.40 35.76 33.92Q35.28 35.44 35.28 37.32L35.28 37.32L35.28 46.92Z', small: 'M22.30 49.08L15.08 49.08L15.08 34.04L11.35 34.04L11.35 28.66L17.98 28.93L17.98 28.06Q16.23 27.74 15.10 26.89Q13.97 26.04 13.47 24.89Q12.96 23.74 12.96 22.40L12.96 22.40Q12.96 20.38 14.02 18.93Q15.08 17.48 17.01 16.70Q18.94 15.92 21.52 15.92L21.52 15.92Q23.77 15.92 25.61 16.45Q27.45 16.98 28.56 17.76L28.56 17.76L28.14 24.43Q26.99 23.64 25.54 23.14Q24.09 22.63 22.85 22.63L22.85 22.63Q21.56 22.63 20.69 23.30Q19.82 23.97 19.82 25.48L19.82 25.48Q19.82 26.68 20.34 27.28Q20.87 27.88 21.66 28.08Q22.44 28.29 23.22 28.29L23.22 28.29L28.56 28.29L28.56 34.04L22.30 34.04L22.30 49.08ZM35.81 49.08L28.41 49.08L28.41 34.45L28.41 24.79L34.39 24.79L34.48 31.92L35.40 31.92Q36.00 29.35 37.10 27.60Q38.20 25.85 39.91 25.00Q41.61 24.15 43.91 24.15L43.91 24.15Q48.19 24.15 50.42 27.14Q52.65 30.13 52.65 36.66L52.65 36.66L52.65 49.08L45.20 49.08L45.20 37.49Q45.20 33.72 44.12 31.99Q43.03 30.27 40.92 30.27L40.92 30.27Q39.17 30.27 38.04 31.33Q36.92 32.38 36.36 34.13Q35.81 35.88 35.81 38.04L35.81 38.04L35.81 49.08Z' };
  const logo = size => { const small = typeof size !== "number" || size <= 32;
    return `<svg viewBox="0 0 64 64" width="${size}" height="${size}" aria-hidden="true"><rect width="64" height="64" rx="${small ? 13 : 15}" fill="#7e2f63"/><path d="${small ? LOGO.small : LOGO.main}" fill="#fff"/></svg>`; };
  // On the extension's own pages, texts that name the button by its old look ("Click the 🌸") show the logo instead,
  // so the wording stays as translated in every language. Not in content scripts, and not inside shadow roots
  // (the settings preview is a shadow root; spring in "When to wear" is 🌱, so nothing looks like the old logo).
  const swapFlower = root => {
    const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, { acceptNode: n => n.nodeValue.includes("🌸") ? 1 : 3 });
    const hits = []; while (walk.nextNode()) hits.push(walk.currentNode);
    for (const t of hits) {
      const parts = t.nodeValue.split("🌸"), frag = document.createDocumentFragment();
      parts.forEach((x, i) => { if (i) { const s = document.createElement("span"); s.className = "fnlogo"; s.setAttribute("role", "img"); s.setAttribute("aria-label", "Fragrance Notes");
        s.style.cssText = "display:inline-block;vertical-align:-.2em;line-height:0"; s.innerHTML = logo("1.15em"); frag.append(s); } if (x) frag.append(x); });
      t.replaceWith(frag);
    }
  };
  if (typeof document !== "undefined" && /^(chrome|moz)-extension:$/.test(location.protocol)) {
    const start = () => { swapFlower(document.body); new MutationObserver(ms => ms.forEach(m => swapFlower(m.target.nodeType === 3 ? m.target.parentNode : m.target)))
      .observe(document.body, { childList: true, subtree: true, characterData: true }); };
    document.body ? start() : document.addEventListener("DOMContentLoaded", start);
  }

  // The shops in manifest.json. This list is frozen since 1.4.1: a new site there would make Chrome disable the
  // extension for every user until they accept the new permission. Newer shops come from the server instead.
  let builtIn = null;
  const manifestShops = () => (builtIn ||= new Set(chrome.runtime.getManifest().content_scripts[0].matches
    .map(m => m.replace(/^https?:\/\/\*\./, '').replace(/\/\*$/, ''))));
  // Shops supported after this version was published: GET /shops (background.js refreshShops), kept in
  // storage.local "fn:shops". They work once the user allows them (one click in the toolbar menu or Settings);
  // they need no store update, so the extension is never disabled for them.
  let extraShops = new Set(), extraOfficial = new Set();
  const setExtraShops = (list, official) => { extraShops = new Set(list || []); extraOfficial = new Set(official || []); };
  try { chrome.storage?.local?.get('fn:shops').then(o => { const s = o['fn:shops']; if (s) setExtraShops(s.list, s.official); }).catch(() => {}); } catch {}
  // The built-in shop a host belongs to ("nl.zalando.nl" → "zalando.nl"), or '' for shops the user added.
  const builtInShop = host => {
    const known = manifestShops();
    const parts = String(host || '').toLowerCase().replace(/^www\./, '').split('.');
    for (let i = 0; i < parts.length - 1; i++) {
      const d = parts.slice(i).join('.');
      if (known.has(d) || extraShops.has(d)) return d;
    }
    return '';
  };
  // The newer shops split into allowed ("on") and not yet allowed ("off").
  async function extraShopState() {
    const { 'fn:shops': s } = await chrome.storage.local.get('fn:shops');
    const list = s?.list || [];
    const granted = new Set((await chrome.permissions.getAll()).origins || []);
    const all = granted.has('https://*/*') || granted.has('<all_urls>');
    const on = [], off = [];
    for (const d of list) (all || granted.has(`https://*.${d}/*`) ? on : off).push(d);
    return { on, off };
  }

  // The country a shop sells to, from its domain ("douglas.de" → "DE"). Used to compare prices only with
  // shops in the same country. '' when unknown (international .com shops not in the list below).
  const TLD_COUNTRY = { nl:'NL', be:'BE', de:'DE', at:'AT', ch:'CH', fr:'FR', it:'IT', es:'ES', pt:'PT', pl:'PL', cz:'CZ', sk:'SK',
    ro:'RO', hu:'HU', hr:'HR', si:'SI', bg:'BG', lt:'LT', lv:'LV', ee:'EE', gr:'GR', se:'SE', dk:'DK', no:'NO', fi:'FI', ie:'IE',
    lu:'LU', uk:'GB', 'co.uk':'GB', au:'AU', 'com.au':'AU', nz:'NZ', 'co.nz':'NZ', ca:'CA', ae:'AE', sa:'SA', sg:'SG', my:'MY',
    jp:'JP', kr:'KR', 'co.kr':'KR', 'com.br':'BR', br:'BR', tr:'TR', 'com.tr':'TR', mx:'MX', 'com.mx':'MX', ua:'UA', rs:'RS', il:'IL', 'co.il':'IL' };
  const COM_COUNTRY = { 'sephora.com':'US', 'ulta.com':'US', 'saks.com':'US', 'saksfifthavenue.com':'US', 'bloomingdales.com':'US',
    'luckyscent.com':'US', 'aedes.com':'US', 'harrods.com':'GB', 'theperfumeshop.com':'GB', 'mecca.com':'AU',
    'galerieslafayette.com':'FR', 'lebonmarche.com':'FR', 'jovoyparis.com':'FR', 'noseparis.com':'FR',
    'perfume.com':'US', 'fragranceoutlet.com':'US', 'bluemercury.com':'US', 'nordstromrack.com':'US', 'flannels.com':'GB',
    'beautybase.com':'GB', 'hondoscenter.com':'GR', 'stockmann.com':'FI', 'beymen.com':'TR', 'gratis.com':'TR', 'myntra.com':'IN', 'purplle.com':'IN' };
  const shopCountry = host => {
    const h = String(host || '').toLowerCase().replace(/^www\./, '');
    for (const [d, c] of Object.entries(COM_COUNTRY)) if (h === d || h.endsWith('.' + d)) return c;
    const p = h.split('.');
    return TLD_COUNTRY[p.slice(-2).join('.')] || TLD_COUNTRY[p[p.length - 1]] || '';
  };
  // Favourites: one small entry per perfume in chrome.storage.sync ("fav:<our id or name key>", see isOwnId), so they
  // follow the user to other computers signed in to the same browser account. The perfume details themselves are
  // looked up again when needed.
  const FAV_MAX = 400;   // storage.sync allows 512 items in total
  const favs = {
    async all() {
      try {
        const o = await chrome.storage.sync.get(null);
        return Object.keys(o).filter(k => k.startsWith('fav:')).map(k => o[k]).filter(f => f && f.id).sort((a, b) => b.t - a.t);
      } catch { return []; }
    },
    async has(id) {
      if (!id) return false;
      try { return !!(await chrome.storage.sync.get('fav:' + id))['fav:' + id]; } catch { return false; }
    },
    async add(d) {
      const id = d?.id;
      if (!isOwnId(id)) return false;
      if ((await favs.all()).length >= FAV_MAX) return false;
      const img = /^https:\/\/api\.fragrancenotes\.app\/photo\//.test(d.photoUrl || '') ? d.photoUrl.slice(0, 200) : '';
      const entry = { id, name: String(d.title || '').slice(0, 120), img, t: Date.now() };
      try { await chrome.storage.sync.set({ ['fav:' + id]: entry }); return true; } catch { return false; }
    },
    async remove(id) { try { await chrome.storage.sync.remove(['fav:' + id, 'alert:' + id]); } catch {} }
  };

  // Before 2.0 favourites, price alerts and remembered prices were saved under Fragrantica perfume numbers. This moves
  // each one to our id where resolve(number) finds it (background.js asks the API once, on update); entries it can't
  // map stay as they are. Returns what to write and which keys to delete; store is a storage area's contents.
  async function migrateIds(store, resolve) {
    const set = {}, remove = [], ids = new Map();
    const idOf = async n => { if (!ids.has(n)) ids.set(n, await resolve(n).catch(() => null)); return ids.get(n); };
    for (const [k, v] of Object.entries(store)) {
      const m = k.match(/^(fav|alert):(\d+)$/);
      const id = m && await idOf(m[2]);
      if (!id) continue;
      set[`${m[1]}:${id}`] = m[1] === 'fav' ? { id, name: v?.name || '', t: v?.t || 0 } : v;
      remove.push(k);
    }
    const seen = store['fn:seen'];
    if (seen) {
      const next = {};
      let moved = false;
      for (const [k, rows] of Object.entries(seen)) {
        const id = /^\d+$/.test(k) && await idOf(k);
        if (id) moved = true;
        next[id || k] = [...(next[id || k] || []), ...rows];
      }
      if (moved) set['fn:seen'] = next;
    }
    return { set, remove };
  }

  // Brands' own websites (the same list as OFFICIAL_SITES in server/catalog.py): there the notes in the product text
  // count as official, so the extension also sends the notes the text names ("mentioned", without a tier).
  const OFFICIAL_SITES = new Set([
    'armani.com', 'armanibeauty.com', 'giorgioarmanibeauty.com', 'dior.fr', 'dior.com', 'chanel.fr', 'chanel.com',
    'guerlain.fr', 'guerlain.com', 'bulgari.com', 'prada.com', 'prada-beauty.com', 'rabanne.com', 'hugoboss.com',
    'gucci.com', 'burberry.com', 'versace.com', 'givenchybeauty.com', 'mugler.com', 'carolinaherrera.com',
    'jeanpaulgaultier.com', 'dolcegabbana.com', 'narcisorodriguez.com', 'valentino.com', 'valentino-beauty.com',
    'valentino-beauty.co.uk', 'valentino-beauty.us', 'valentino-beauty.fr', 'valentino-beauty.de', 'valentino-beauty.it',
    'ysl.com', 'yslbeauty.com', 'lancome.nl', 'lancome.de', 'lancome.fr', 'lancome.co.uk', 'zara.com',
    'goldfieldandbanks.com', 'etatlibredorange.com', 'profumum.com', 'tomford.com', 'tomfordbeauty.com',
    'acquadiparma.com', 'amouage.com', 'ateliercologne.com', 'bykilian.com', 'kilian.com', 'byredo.com',
    'clivechristian.com', 'creedboutique.com', 'creedfragrances.co.uk', 'diptyqueparis.com', 'exnihilo-paris.com',
    'florislondon.com', 'fredericmalle.com', 'hermes.com', 'jomalone.co.uk', 'jomalone.com', 'juliettehasagun.com',
    'kayali.com', 'lattafa.com', 'louisvuitton.com', 'maisoncrivelli.com', 'maisonfranciskurkdjian.com',
    'marcantoinebarrois.com', 'matiere-premiere.com', 'memoparis.com', 'minnewyork.com', 'nishane.com',
    'ortoparisi.com', 'penhaligons.com', 'sergelutens.com', 'smnovella.com', 'tizianaterenzi.com',
    'viktor-rolf.com', 'xerjoff.com', 'bdkparfums.com', 'bonparfumeur.com', 'essentialparfums.com',
    'initioparfums.com', 'lelabofragrances.com', 'maisonmargiela-fragrances.com', 'mancera-parfums.com',
    'montaleparfums.com', 'parfums-de-marly.com', 'rojaparfums.com',
    'azzaro.com', 'isseymiyakeparfums.com', 'montblanc.com', 'chloe.com', 'esteelauder.com', 'elizabetharden.com', 'cartier.com', 'boucheron.com', 'vancleefarpels.com', 'nasomatto.com', 'lartisanparfumeur.com', 'goutalparis.com', 'aesop.com', 'dsdurga.com', 'imaginaryauthors.com', 'zoologistperfumes.com', 'histoiresdeparfums.com', 'thedifferentcompany.com', 'ormondejayne.com', 'pnicolai.com', 'carnerbarcelona.com', 'fueguia.com', 'rasasi.com', 'arabianoud.com', 'swissarabian.com', 'rituals.com', 'bathandbodyworks.com', 'victoriassecret.com', 'phlur.com', 'ellisbrooklyn.com', 'vilhelmparfumerie.com', 'lancome.it', 'lancome.es', 'lancome.be', 'lancome-usa.com', 'yslbeauty.co.uk', 'yslbeauty.fr', 'yslbeautyus.com', 'giorgioarmanibeauty-usa.com',
    'yslbeauty.de',
    'yslbeauty.it',
    'yslbeauty.es',
    'yslbeauty.ca',
    'yslbeauty.com.au',
    'yslbeauty.ch',
    'giorgioarmanibeauty.com.au',
    'lancome.ca',
    'lancome.com.au',
    'lancome.pl',
    'lancome.se',
    'mugler.fr',
    'mugler.co.uk',
    'mugler.de',
    'mugler.nl',
    'esteelauder.co.uk',
    'esteelauder.fr',
    'esteelauder.de',
    'esteelauder.nl',
    'esteelauder.com.au',
    'esteelauder.ca',
    'jomalone.fr',
    'jomalone.de',
    'jomalone.nl',
    'jomalone.it',
    'jomalone.es',
    'jomalone.com.au',
    'jomalone.ca',
    'tomfordbeauty.co.uk',
    'tomfordbeauty.fr',
    'tomfordbeauty.com.au',
    'fredericmalle.co.uk',
    'fredericmalle.fr',
    'bykilian.co.uk',
    'bykilian.fr',
    'clinique.com',
    'ninaricci.com',
    'christianlouboutin.com',
    'kenzoparfums.com',
    'perfumesloewe.com',
    'loewe.com',
    'celine.com',
    'fendi.com',
    'zadig-et-voltaire.com',
    'shiseido.com',
    'armaf.com',
    'afnan.com',
    'alharamainperfumes.com',
    'ajmal.com',
    'maisonalhambra.com',
    'joop.com',
    'chopard.com',
    'moschino.com',
    'jimmychoo.com',
    'ferragamo.com',
    'coach.com',
    'michaelkors.com',
    'arianagrandefragrances.com',
    'soldejaneiro.com',
    'glossier.com',
    'mizensir.com',
    'mdci-parfums.com',
    'escentric.com',
    'commodityfragrances.com',
    'henryrose.com',
    'boysmells.com',
    'dossier.co',
    'alexandriafragrances.com',
    'lalique.com',
    'rochas.com',
    'loccitane.com',
    'eliesaab.com',
    'abercrombie.com',
    'cleanbeauty.com',
    'maisonlouismarie.com',
    'nestnewyork.com',
    'joloves.com',
    'moltonbrown.com',
    'moltonbrown.co.uk',
    'bondno9.com',
    'boadiceaperfumes.com',
    'electimuss.com',
    'arquiste.com',
    'atelierdesors.com',
    'masquemilano.com',
    'tauerperfumes.com',
    'ralphlauren.com',
    'calvinklein.com',
    'zinodavidoff.com',
    'lacoste.com',
    'diesel.com',
    'diptyqueparis.fr',
    'lattafaperfumes.com',
    'lattafa-usa.com',
    'maisonmargiela.com',
    'victoriassecret.co.uk',
    'creedfragrance.com'
  ]);
  const officialSite = host => { const b = builtInShop(host); return OFFICIAL_SITES.has(b) || extraOfficial.has(b); };
  // The site a host belongs to, as the server stores it (app.py site_domain): "nl.example.com" → "example.com",
  // "www.example.co.uk" → "example.co.uk". For data from sites outside the built-in list.
  const TWO_PART = new Set(['co', 'com', 'net', 'org', 'ac', 'gov', 'ne', 'or'].flatMap(a => ['uk', 'au', 'nz', 'jp', 'kr', 'il',
    'in', 'za', 'br', 'mx', 'ar', 'tr', 'sg', 'my', 'hk', 'tw', 'cn', 'id', 'th', 'ph', 'vn', 'pe', 'co', 'ec', 'uy', 'eg', 'sa',
    'pk', 'ng', 'ke', 'ua'].map(b => a + '.' + b)));
  const siteDomain = host => {
    const p = String(host || '').toLowerCase().replace(/^www\./, '').split('.');
    const d = p.slice(TWO_PART.has(p.slice(-2).join('.')) ? -3 : -2).join('.');
    return d.includes('.') && !TWO_PART.has(d) ? d : '';
  };

  // The first sentence of a note description (the note pop-ups show only that; the full text is on the website).
  const firstSentence = s => (String(s || '').trim().match(/^.+?[.!?](?=\s|$)/) || [String(s || '').trim()])[0];
  globalThis.FN = { logo, swapFlower, manifestShops, setExtraShops, extraShopState, firstSentence, API_BASE, OWN_MIN_CONFIRMED, IS_FIREFOX, REVIEW_URL, favs, builtInShop, officialSite, siteDomain, shopCountry, resolveTheme, detectConc, stripConc, CONC_PHRASE, cleanDomain, shopPatterns, DEFAULTS, SECTION_GROUPS, SECTION_LABELS, THEMES, LANGS, t, isOwnId, panelData, launchYear, migrateIds, loadSettings: load };
})();
