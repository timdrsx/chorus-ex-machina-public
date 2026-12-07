// Prépare les fichiers servis localement par le prototype (hors git) :
//  - roues Python absentes de la distribution Pyodide (PyMuPDF wasm, music21 et ses dépendances pures, cmudict)
//    dans navigateur/paquets/ ;
//  - roues de la distribution Pyodide nécessaires, dans node_modules/pyodide/ (à côté de pyodide.mjs).
// Lancer depuis la racine du dépôt après `cd navigateur && npm install` : node navigateur/prepare.mjs
import fs from 'node:fs';
import path from 'node:path';

const ICI = path.resolve('navigateur');
const PAQUETS = path.join(ICI, 'paquets');
const PYODIDE = path.join(ICI, 'node_modules', 'pyodide');
const CDN = 'https://cdn.jsdelivr.net/pyodide/v0.29.5/full/';
// versions figées : celles du Python natif quand elles existent
const PYPI = [['pymupdf', '1.28.2', 'pyemscripten_2025_0_wasm32'], ['music21', '10.5.2', 'py3-none-any'],
              ['chardet', '7.7.0', 'py3-none-any'], ['jsonpickle', '4.1.4', 'py3-none-any'],
              ['webcolors', '25.10.0', 'py3-none-any'], ['cmudict', '1.1.3', 'py3-none-any'],
              ['importlib-resources', '7.1.0', 'py3-none-any'], ['importlib-metadata', '10.1.0', 'py3-none-any'],
              ['zipp', '4.1.2', 'py3-none-any']];
// (versions figées le 2026-11-19 : importlib-metadata 10.2 demande lazy-importer, que micropip allait chercher
// sur PyPI à chaque démarrage de la page, avec des échecs par moments)
const DISTRIBUTION = ['micropip', 'numpy', 'scipy', 'pyyaml', 'fonttools', 'opencv-python', 'matplotlib',
                      'joblib', 'more-itertools', 'requests'];

async function telecharge(url, dest) {
  if (fs.existsSync(dest)) return false;
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url} : ${r.status}`);
  fs.writeFileSync(dest, Buffer.from(await r.arrayBuffer()));
  return true;
}

fs.mkdirSync(PAQUETS, { recursive: true });
const liste = [];
for (const [nom, version, tag] of PYPI) {
  const j = await (await fetch(`https://pypi.org/pypi/${nom}/${version ? version + '/' : ''}json`)).json();
  const f = j.urls.find((u) => u.filename.endsWith(tag + '.whl'));
  if (!f) throw new Error(`pas de roue ${tag} pour ${nom} ${version}`);
  if (await telecharge(f.url, path.join(PAQUETS, f.filename))) console.log('téléchargé', f.filename);
  liste.push(f.filename);
}
fs.writeFileSync(path.join(PAQUETS, 'liste.json'), JSON.stringify(liste, null, 1));

// distribution Pyodide : chaque paquet et ses dépendances, d'après pyodide-lock.json
const lock = JSON.parse(fs.readFileSync(path.join(PYODIDE, 'pyodide-lock.json'), 'utf8'));
const vus = new Set();
const pile = [...DISTRIBUTION];
while (pile.length) {
  const n = pile.pop();
  if (vus.has(n)) continue;
  vus.add(n);
  const p = lock.packages[n];
  pile.push(...p.depends);
  if (await telecharge(CDN + p.file_name, path.join(PYODIDE, p.file_name))) console.log('téléchargé', p.file_name);
}
console.log(`${liste.length} roues PyPI, ${vus.size} paquets de la distribution Pyodide : prêts`);
