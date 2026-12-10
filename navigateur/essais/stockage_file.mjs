// Essai de navigateur/site/stockage.mjs, sans navigateur : les synchronisations demandées pendant qu'une autre tourne
// ne s'empilent pas (une seule en file, qui sert à tous). Sans cela, la lecture d'un scan sur le site restait
// « bloquée » 7 passes sur 10 (site/essais/scans_site.mjs) : le minuteur de 3 s du Worker ajoutait une
// synchronisation à la file plus vite qu'elles ne passaient, et les requêtes de la page attendaient derrière.
//   node navigateur/essais/stockage_file.mjs        (code 0 : juste, 1 : faux)
import assert from 'node:assert/strict';
import { DELAI_OPFS, ecritOpfs, Stockage } from '../site/stockage.mjs';

let parcours = 0;
const FS = { readdir: () => { parcours += 1; return ['.', '..']; } };  // un dossier de projets vide
const s = new Stockage({ FS });
let lache;
const bouchon = s.exclusif(() => new Promise((ok) => { lache = ok; }), 'lente');  // une opération en cours
await new Promise((ok) => setTimeout(ok, 0));
const demandes = Array.from({ length: 20 }, () => s.synchronise());
assert.equal(s.attente, 2, `file : ${s.attente} opérations (attendu : l'opération en cours et une synchronisation)`);
lache();
await bouchon;
await Promise.all(demandes);
assert.equal(parcours, 1, `${parcours} synchronisations faites pour 20 demandes groupées (attendu 1)`);
// une demande faite pendant qu'une synchronisation tourne en attend une nouvelle (elle doit voir ses fichiers)
const a = s.synchronise();
await new Promise((ok) => setTimeout(ok, 0));
const b = s.synchronise();
assert.notEqual(a, b);
await Promise.all([a, b]);
assert.equal(parcours, 3);

// une poignée que l'OPFS ne donne jamais (Chrome, .dates.json au premier scan) : l'écriture est abandonnée au bout
// du délai au lieu de garder la file ; si elle arrive en retard, elle est refermée
DELAI_OPFS.ms = 50;
let donne;
let fermee = false;
const fh = { createSyncAccessHandle: () => new Promise((ok) => { donne = ok; }) };
const dossier = { getFileHandle: async () => fh };
const t = Date.now();
assert.equal(await ecritOpfs(dossier, '.dates.json', new Uint8Array(1)), false);
assert.ok(Date.now() - t < 2000);
donne({ close: () => { fermee = true; } });
await new Promise((ok) => setTimeout(ok, 0));
assert.ok(fermee, 'poignée arrivée en retard non refermée');
// une poignée donnée à temps : écrite et refermée
const ecrit = [];
const bon = { getFileHandle: async () => ({ createSyncAccessHandle: async () => ({
  truncate: () => ecrit.push('truncate'), write: () => ecrit.push('write'), flush: () => ecrit.push('flush'),
  close: () => ecrit.push('close') }) }) };
assert.equal(await ecritOpfs(bon, 'a', new Uint8Array(1)), true);
assert.deepEqual(ecrit, ['truncate', 'write', 'flush', 'close']);
console.log('stockage_file : juste');
