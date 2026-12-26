// Python sur iPhone (navigateur/appels_python.mjs), sous Node (~15 s, sans navigateur) :
//   node navigateur/essais/appels_ios.mjs
// Pyodide croit être sur un iPhone : il fait passer ses appels de fonctions C par JavaScript, et une tâche qui rend la
// main sous un tel appel tue Python (« SuspendError: trying to suspend JS frames » : lecture d'un PDF sans fin).
//   1. sans le relais, ce défaut est bien là (sinon cet essai ne prouve plus rien) ;
//   2. avec le relais, la tâche rend la main et finit ;
//   3. le nombre d'arguments lu par le relais est celui du relais de Pyodide (ref.test) pour toutes les fonctions.
// Code de sortie : 0 tout est juste, 1 sinon.
import { pathToFileURL } from 'node:url';
import path from 'node:path';

const { loadPyodide } = await import(pathToFileURL(path.resolve('navigateur/node_modules/pyodide/pyodide.mjs')));
const { appelsRapides } = await import(pathToFileURL(path.resolve('navigateur/appels_python.mjs')));
const appareil = (userAgent) => Object.defineProperty(globalThis, 'navigator', { value: { userAgent, platform: '' }, configurable: true });
const muet = { stdout: () => {}, stderr: () => {} };
let code = 0;
const juge = (nom, ok, detail = '') => { console.log(ok ? 'juste ' : 'ÉCHEC ', nom, detail); if (!ok) code = 1; };

// une attente sous une méthode C de Python (sort, puis une fonction du type property)
const TACHE = `
import js
from pyodide.ffi import run_sync
class A:
    @property
    def x(self):
        run_sync(js.Promise.resolve(1))
        return 1
def f():
    return sorted([3, 1], key=lambda k: A().x) == [3, 1]
f`;
const essaie = (py) => py.runPython(TACHE).callPromising().then((r) => (r === true ? 'fini' : String(r)), (e) => String(e));

appareil('iPhone');
const erreur = console.error;
console.error = () => {};  // l'erreur fatale attendue
const sans = await essaie(await loadPyodide(muet));
console.error = erreur;
juge('sans le relais, Python meurt', /SuspendError/.test(sans), sans);

const ios = await loadPyodide(muet);
juge('relais posé sur iOS', appelsRapides(ios) === true);
const avec = await essaie(ios);
juge('avec le relais, la tâche finit', avec === 'fini', avec);

appareil('Node');
const py = await loadPyodide(muet);
await py.loadPackage(['numpy'], { messageCallback: () => {} });
juge('rien de changé ailleurs que sur iOS', appelsRapides(py) === false);
const M = py._module;
const compte = M.wasmTable.get(M._PyEM_CountArgsPtr);
let vues = 0;
let fausses = 0;
for (let i = 1; i < M.wasmTable.length; i++) {
  const f = M.wasmTable.get(i);
  const n = f ? compte(i) : -1;
  if (n < 0) continue;  // autre type de fonction : jamais une méthode de Python
  vues += 1;
  if (f.length !== n) fausses += 1;
}
juge('même nombre d\'arguments que Pyodide', vues > 1000 && fausses === 0, `${vues} fonctions, ${fausses} fausses`);
process.exit(code);
