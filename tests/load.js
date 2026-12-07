// Loads the extension's plain scripts (no modules) into one vm context, as the browser would. Returns its globalThis.
// A last argument that is an object adds globals (a fake chrome, fetch …).
const vm = require('vm'), fs = require('fs'), path = require('path');
module.exports = (...files) => {
  const extra = typeof files[files.length - 1] === 'object' ? files.pop() : {};
  const c = { console, URL, URLSearchParams, ...extra };
  c.globalThis = c;
  vm.createContext(c);
  for (const f of files) vm.runInContext(fs.readFileSync(path.join(__dirname, '..', f), 'utf8'), c, { filename: f });
  return c;
};
