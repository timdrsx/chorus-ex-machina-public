// Essai 1 : le moteur Python (lecture des PDF, lignes, paroles) se charge-t-il sous Pyodide ?
// Lancer depuis la racine du dépôt : node navigateur/faisabilite/pyodide_paquets.mjs
import { loadPyodide } from 'pyodide';
import path from 'node:path';

const racine = path.resolve('.');
const t0 = performance.now();
const py = await loadPyodide();
const t1 = performance.now();
py.mountNodeFS('/depot', racine);
await py.loadPackage(['micropip', 'numpy', 'scipy', 'pyyaml', 'fonttools', 'opencv-python']);
const micropip = py.pyimport('micropip');
await micropip.install(['pymupdf==1.28.2', 'music21']);
const t2 = performance.now();
const r = await py.runPythonAsync(`
import sys, importlib, time
sys.path.insert(0, '/depot/appli')
res = {}
for m in ['numpy', 'scipy', 'pymupdf', 'music21', 'fontTools', 'cv2', 'yaml',
          'moteur.texte_pdf', 'moteur.formes', 'moteur.lettres', 'moteur.vectoriel', 'moteur.lecture',
          'moteur.lignes', 'moteur.edition', 'moteur.paroles']:
    t = time.time()
    try:
        x = importlib.import_module(m)
        res[m] = 'ok %s (%.1f s)' % (getattr(x, '__version__', getattr(x, 'VERSION_STR', '')), time.time() - t)
    except Exception as e:
        res[m] = 'ERREUR %s: %s' % (type(e).__name__, e)
import pymupdf
res['pymupdf.version'] = str(pymupdf.version)
import json; json.dumps(res, ensure_ascii=False)
`);
console.log('Pyodide prêt en', ((t1 - t0) / 1000).toFixed(1), 's ; paquets en', ((t2 - t1) / 1000).toFixed(1), 's');
for (const [k, v] of Object.entries(JSON.parse(r))) console.log(k.padEnd(20), v);
