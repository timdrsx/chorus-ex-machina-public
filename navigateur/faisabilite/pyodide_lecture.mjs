// Essai 2 : lecture vectorielle de toute la base sous Pyodide (le moteur Python tel quel, sans réécriture).
// Une part de la base par processus : node navigateur/faisabilite/pyodide_lecture.mjs <part> <nb_parts>
// Résultat : livraisons/04/lecture_pyodide_<part>.json, à comparer à lecture_natif.json (compare_lecture.py).
import { loadPyodide } from 'pyodide';
import fs from 'node:fs';
import path from 'node:path';

const [part, parts] = [Number(process.argv[2] ?? 0), Number(process.argv[3] ?? 1)];
const racine = path.resolve('.');
const py = await loadPyodide({ stdout: () => {}, stderr: () => {} });
// les dossiers de données sont des jonctions Windows, que le système de fichiers d'Emscripten ne suit pas :
// chacun est monté à part, et un dossier de travail en mémoire les rassemble sous leurs noms habituels
py.mountNodeFS('/depot', racine);
py.mountNodeFS('/base', fs.realpathSync(path.join(racine, 'base')));
fs.mkdirSync(path.join(racine, 'livraisons', '04'), { recursive: true });
py.mountNodeFS('/sortie', fs.realpathSync(path.join(racine, 'livraisons', '04')));
py.FS.mkdirTree('/travail');
for (const d of ['appli', 'essais', 'navigateur']) py.FS.symlink('/depot/' + d, '/travail/' + d);
py.FS.symlink('/base', '/travail/base');
await py.loadPackage(['micropip', 'numpy', 'scipy', 'pyyaml', 'fonttools', 'opencv-python'], { messageCallback: () => {} });
await py.pyimport('micropip').install(['pymupdf==1.28.2', 'music21']);
py.globals.set('PART', part);
py.globals.set('PARTS', parts);
const sortie = `livraisons/04/lecture_pyodide_${part}.json`;
const t0 = performance.now();
await py.runPythonAsync(`
import os, sys, json
os.chdir('/travail')
sys.path.insert(0, 'navigateur/faisabilite')
import lecture_empreinte as L
fs = L.fichiers()
ordre = sorted(range(len(fs)), key=lambda i: -fs[i]['pages'])
mien = [fs[i] for k, i in enumerate(ordre) if k % PARTS == PART]
res = []
for x in mien:
    res.append(L.empreinte(x))
    json.dump(res, open('/sortie/lecture_pyodide_${part}.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
`);
console.log(`part ${part}/${parts} : ${JSON.parse(fs.readFileSync(sortie, 'utf8')).length} PDF en ${((performance.now() - t0) / 1000).toFixed(0)} s`);
