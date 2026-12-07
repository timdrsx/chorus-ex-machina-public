// Banc navigateur / Python de la synthèse : pour chaque projet, les rendus Python (deux passes de l'appli telle
// quelle, puis le moteur du prototype avec le même bruit que le navigateur), les rendus du navigateur (WebGPU, et
// WASM seul si demandé), puis compare_synthese.py. Un rendu déjà fait est gardé (reprise : même commande).
// Un calcul à la fois (budget mémoire), le serveur local doit tourner avec --depot.
//   node navigateur/essais/banc.mjs [--wasm id,id] <projet> ...      (depuis la racine du dépôt)
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';

const PY = '.venv/Scripts/python.exe';
const GRAINE = '1';
const args = process.argv.slice(2);
const iw = args.indexOf('--wasm');
const wasm = iw >= 0 ? args.splice(iw, 2)[1].split(',') : [];
const fait = (id, v) => fs.existsSync(`livraisons/04/synthese/${id}/${v}/journal.json`);

function lance(cmd, a) {
  const t = Date.now();
  const r = spawnSync(cmd, a, { stdio: ['ignore', 'pipe', 'pipe'], encoding: 'utf8', maxBuffer: 1 << 28 });
  const sortie = (r.stdout + r.stderr).split('\n').filter((l) => l && !/stringData|timestamp/.test(l));
  console.log(`  ${a.slice(1, 3).join(' ')} : ${((Date.now() - t) / 1000).toFixed(0)} s, code ${r.status}`);
  if (r.status !== 0) console.log(sortie.slice(-15).join('\n'));
  return sortie;
}

for (const id of args) {
  console.log(id);
  for (const [v, nom] of [['python', 'python'], ['python', 'python2'], ['meme_bruit', 'meme_bruit']]) {
    if (!fait(id, nom)) lance(PY, ['-X', 'utf8', 'navigateur/essais/rendu_python.py', id, v, GRAINE, '3', nom]);
  }
  for (const ep of ['webgpu', ...(wasm.includes(id) ? ['wasm'] : [])]) {
    const v = `navigateur_${ep}`;
    if (!fait(id, v)) {
      lance('node', ['navigateur/faisabilite/pilote.mjs',
        `http://127.0.0.1:8643/?auto=1&projet=${encodeURIComponent(id)}&ep=${ep}&fils=4&graine=${GRAINE}&depot=${v}`,
        '--sortie', `livraisons/04/synthese/${id}/${v}.page.json`]);
    }
  }
  console.log(lance(PY, ['-X', 'utf8', 'navigateur/essais/compare_synthese.py', id]).join('\n'));
}
