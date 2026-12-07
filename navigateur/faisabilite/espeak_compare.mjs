// Compare espeak-ng WASM à espeak-ng natif sur tout le vocabulaire des paroles de la base (espeak_natif.json).
// node navigateur/faisabilite/espeak_compare.mjs   (depuis la racine) ; seuls des comptes sont donnés pour le contrôle
import fs from 'node:fs';
import { chargeEspeak } from './espeak_wasm.mjs';

const natif = JSON.parse(fs.readFileSync('livraisons/04/espeak_natif.json', 'utf8'));
const espeak = await chargeEspeak();
const t0 = performance.now();
let n = 0;
for (const [jeu, d] of Object.entries(natif)) {
  for (const [langue, mots] of Object.entries(d)) {
    let memes = 0;
    const differents = [];
    for (const [mot, ph] of Object.entries(mots)) {
      n++;
      const w = espeak(mot, langue);
      if (JSON.stringify(w) === JSON.stringify(ph)) memes++;
      else differents.push(`${mot} : ${ph.join(' ')} -> ${w.join(' ')}`);
    }
    console.log(`${jeu.padEnd(8)} ${langue} : ${memes}/${Object.keys(mots).length} mots identiques`);
    if (jeu === 'reglage') for (const x of differents.slice(0, 10)) console.log('   ', x);
  }
}
console.log(`${n} mots en ${((performance.now() - t0) / 1000).toFixed(1)} s`);
