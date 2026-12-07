// Loads the extension's plain scripts (no modules) into one vm context, as the browser would. Returns its globalThis.
const vm = require('vm'), fs = require('fs'), path = require('path');
module.exports = (...files) => {
  const c = { console, URL, URLSearchParams };
  c.globalThis = c;
  vm.createContext(c);
  for (const f of files) vm.runInContext(fs.readFileSync(path.join(__dirname, '..', f), 'utf8'), c, { filename: f });
  return c;
};
