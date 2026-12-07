// Lecture complète canonisée d'un PDF sous Pyodide (pendant de canon_un.py) : node navigateur/faisabilite/canon_pyodide.mjs "<PDF>" <sortie.json>
import { loadPyodide } from 'pyodide';
import fs from 'node:fs'; import path from 'node:path';
const racine = path.resolve('.');
const py = await loadPyodide({ stdout: () => {}, stderr: () => {} });
py.mountNodeFS('/depot', racine);
py.mountNodeFS('/base', fs.realpathSync(path.join(racine, 'base')));
py.FS.mkdirTree('/travail');
for (const d of ['appli', 'essais', 'navigateur']) py.FS.symlink('/depot/' + d, '/travail/' + d);
py.FS.symlink('/base', '/travail/base');
await py.loadPackage(['micropip', 'numpy', 'scipy', 'pyyaml', 'fonttools', 'opencv-python'], { messageCallback: () => {} });
await py.pyimport('micropip').install(['pymupdf==1.28.2', 'music21']);
py.globals.set('F', process.argv[2]);
const s = await py.runPythonAsync(`import os, sys; os.chdir('/travail'); sys.path.insert(0, 'navigateur/faisabilite'); import canon_un; canon_un.canon_un(F)`);
fs.writeFileSync(process.argv[3], s);
