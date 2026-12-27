// Assemble la page de mesure d'un appareil (chantier 31) dans <sortie>, pour une adresse d'essai à part du site :
//   node navigateur/mesure/assemble.mjs --donnees <racine des données> --sortie <dossier>
// Fichiers coupés en morceaux de 4 Mio (Cloudflare Pages : 25 au plus ; les petits passent mieux sur une connexion qui coupe). Mêmes modèles et même onnxruntime-web que le site.
import fs from 'node:fs';
import path from 'node:path';

const arg = (n) => process.argv[process.argv.indexOf(n) + 1];
const D = path.resolve(arg('--donnees')), S = path.resolve(arg('--sortie')), PART = 4 * 2 ** 20;
const ICI = path.resolve('navigateur');
const met = (f, b) => { const p = path.join(S, f); fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, b); };
for (const f of ['index.html', 'mesure.css', 'page.mjs', 'travail.mjs']) met(f, fs.readFileSync(path.join(ICI, 'mesure', f)));
for (const f of ['memoire_wasm.mjs', 'tampons_gpu.mjs']) met(f, fs.readFileSync(path.join(ICI, f)));
const source = fs.readFileSync(path.join(ICI, 'synthese.mjs'), 'utf8');
const a = source.indexOf('let table16'), b = source.indexOf('async function liste(');
if (a < 0 || b < a) throw new Error('modeleLeger introuvable dans synthese.mjs');
met('legers.mjs', `const MODELES = '/modeles/';\n${source.slice(a, b)}`);
const parts = {};
const coupe = (nom, f) => { const o = fs.readFileSync(f); parts[nom] = Math.ceil(o.length / PART); for (let i = 0; i < parts[nom]; i++) met(`modeles/${nom}.${i}`, o.subarray(i * PART, (i + 1) * PART)); };
const W = path.join(D, 'livraisons/04/modeles/web'), O = path.join(D, 'navigateur/node_modules/onnxruntime-web/dist');
for (const n of ['hauteur', 'albus_diffusion', 'vocoder']) {
  coupe(n, path.join(W, `${n}.onnx`));
  for (const x of ['graphe', 'json']) met(`modeles/${n}_leger.${x}`, fs.readFileSync(path.join(W, `${n}_leger.${x}`)));
}
for (const [nom, w] of [['wasm', 'ort-wasm-simd-threaded'], ['webgpu', 'ort-wasm-simd-threaded.jsep']]) {
  coupe(`moteur_${nom}`, path.join(O, `${w}.wasm`));
  met(`ort/${w}.mjs`, fs.readFileSync(path.join(O, `${w}.mjs`)));
}
// « ort » et non « node_modules » : Cloudflare Pages n'envoie pas ce dossier
for (const f of ['ort.wasm.min.mjs', 'ort.all.min.mjs']) met(`ort/${f}`, fs.readFileSync(path.join(O, f)));
met('parties.json', JSON.stringify(parts));
met('_headers', `/*
  Cross-Origin-Opener-Policy: same-origin
  Cross-Origin-Embedder-Policy: require-corp
  Cross-Origin-Resource-Policy: same-origin
  Content-Security-Policy: default-src 'self'; script-src 'self' 'wasm-unsafe-eval' blob:; style-src 'self' 'unsafe-inline'; connect-src 'self' blob: data:; worker-src 'self' blob:; object-src 'none'; base-uri 'self'; frame-ancestors 'none'
  X-Robots-Tag: noindex
  Referrer-Policy: no-referrer
`);
console.log(JSON.stringify(parts));
