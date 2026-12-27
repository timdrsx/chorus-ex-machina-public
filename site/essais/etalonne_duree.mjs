// Durée annoncée avant de chanter contre la durée réelle, sur les mesures de duree_chant.mjs :
//   node site/essais/etalonne_duree.mjs <f.json> [autres.json …]
// La formule est celle de la page (navigateur/site/api.js, secondesChant), relue ici, sans la correction apprise sur l'appareil :
// « portable » avec la vitesse de référence, « essai » avec l'essai de vitesse fait pendant la mesure.
import fs from 'node:fs';

const source = fs.readFileSync('navigateur/site/api.js', 'utf8');
const formule = new Function(`${source.split('// --- durée (début)')[1].split('// --- durée (fin)')[0]}; return secondesChant;`)();
const pc = (v) => `${v >= 0 ? '+' : ''}${(v * 100).toFixed(0)} %`;
const ecarts = { portable: [], essai: [] };
for (const f of process.argv.slice(2)) {
  for (const p of JSON.parse(fs.readFileSync(f, 'utf8')).partitions) {
    if (p.etat !== 'fini' || !p.compte) continue;
    const ep = p.ep ?? 'webgpu';
    const s = { portable: formule(p.compte, ep, null, p.mp3_ensemble).tout, essai: formule(p.compte, ep, p.vitesse, p.mp3_ensemble).tout };
    for (const k of Object.keys(s)) ecarts[k].push(s[k] / p.generation_s - 1);
    console.log(`${p.fichier.split(/[\\/]/).pop()} (${ep}, qualité ${p.compte.qualite}) : réel ${p.generation_s.toFixed(0)} s, `
      + Object.entries(s).map(([k, v]) => `${k} ${v.toFixed(0)} s (${pc(v / p.generation_s - 1)})`).join(', '));
  }
}
for (const [k, e] of Object.entries(ecarts)) {
  console.log(`${k} : écart moyen ${pc(e.reduce((a, x) => a + Math.abs(x), 0) / e.length)}, pire ${pc(e.reduce((a, x) => (Math.abs(x) > Math.abs(a) ? x : a), 0))}`);
}
