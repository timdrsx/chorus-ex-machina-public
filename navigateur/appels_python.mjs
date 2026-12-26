// Appels rapides des fonctions C de Python sur iPhone et iPad.
//
// CPython appelle ses fonctions C par un relais (Python/emscripten_trampoline.c) qui doit connaître leur nombre
// d'arguments. Ailleurs, une petite fonction WebAssembly le lit dans le type de la fonction (ref.test). Sur iOS, Pyodide
// y renonce (bogue 293113 de WebKit sur ce test) et passe CHAQUE appel par JavaScript : c'est plus lent, et une tâche ne
// peut plus rendre la main (JSPI) quand ce détour est dans sa pile d'appels.
// Ici, le nombre d'arguments est gardé dans une table d'octets, remplie au premier appel de chaque fonction par
// Function.length (nombre de paramètres d'une fonction WebAssembly exportée) : ni ref.test, ni JavaScript ensuite.
// Sans effet là où Pyodide a déjà son relais rapide.

// (module (import "e" "m" (func $inconnu (param i32) (result i32))) (memory (export "t") 16)
//   (func (export "f") (param $p i32) (result i32) (local $n i32)
//     (if (i32.lt_u (local.get $p) (i32.const 1048576)) (then
//       (if (local.tee $n (i32.load8_u (local.get $p))) (then (return (i32.sub (local.get $n) (i32.const 1)))))))
//     (call $inconnu (local.get $p))))
const MODULE = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 6, 1, 96, 1, 127, 1, 127, 2, 7, 1, 1, 101, 1, 109, 0, 0, 3, 2,
  1, 0, 5, 3, 1, 0, 16, 7, 9, 2, 1, 102, 0, 1, 1, 116, 2, 0, 10, 37, 1, 35, 1, 1, 127, 32, 0, 65, 128, 128, 192, 0, 73, 4,
  64, 32, 0, 45, 0, 0, 34, 1, 4, 64, 32, 1, 65, 1, 107, 15, 11, 11, 32, 0, 16, 0, 11]);

// py : Pyodide juste chargé. Rend vrai si le relais a été posé.
export function appelsRapides(py) {
  const M = py._module;
  if (M._PyEM_CountArgsPtr !== 0) return false;  // relais de Pyodide en service, ou autre version de Pyodide
  const decalage = M.HEAP32[M.__PyEM_EMSCRIPTEN_COUNT_ARGS_OFFSET >> 2];
  const place = (M.__PyRuntime + decalage) >> 2;
  if (!(decalage > 0) || M.HEAP32[place] !== 0) return false;
  let table = null;
  const { exports: { f, t } } = new WebAssembly.Instance(new WebAssembly.Module(MODULE), { e: { m: (p) => {
    const n = M.wasmTable.get(p).length;
    if (p < table.length) table[p] = Math.min(n, 9) + 1;
    return n;  // plus de 3 : Python lève SystemError, comme avec le relais de Pyodide
  } } });
  table = new Uint8Array(t.buffer);
  // une place rendue peut resservir à une fonction d'un autre type
  const libres = M.freeTableIndexes;
  libres.push = (...places) => {
    for (const p of places) if (p < table.length) table[p] = 0;
    return Array.prototype.push.apply(libres, places);
  };
  const ptr = M.addFunction(f, 'ii');
  M._PyEM_CountArgsPtr = ptr;
  M.HEAP32[place] = ptr;
  return true;
}
