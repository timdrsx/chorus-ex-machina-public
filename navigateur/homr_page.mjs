// Lecture des scans dans la page (chantier 07h, code principal de homr depuis 07q) : homr tourne en Python sous Pyodide (appli/moteur/homr_lecteur.py), ses
// trois modèles sous onnxruntime-web. Segmentation et encodeur en WebGPU (ou WASM), décodeur toujours en WASM : ses
// nœuds fusionnés SkipLayerNormalization échouent en WebGPU (note d'étude interne).
//
// Module à appeler par l'interface (chantier 07a) :
//   const homr = await installeHomr(py, { ep: 'webgpu', fils: 4, dit });  // une fois, après pythonMoteur()/demarre()
//   puis lisPartition(py, nom, octets) (synthese.mjs) lit un scan (PDF ou image) comme l'appli avec
//   CHORUS_SCANS=homr : lecture.omr -> homr page par page -> arbitre (homr seul) -> projet.
//   homr.stats : temps de chargement et de calcul par modèle, appels, octets téléchargés.
// Les poids (151 Mo en float32) sont gardés dans le cache du navigateur après le premier téléchargement.
// Le site (navigateur/site/travail_site.mjs) appelle prepareHomr (partie JavaScript seule, avec precharge : les trois
// modèles téléchargés tout de suite, progression par dit) depuis une lecture déjà en cours, et Python finit
// l'installation lui-même (site_web._installe_scans) : on ne relance pas de code Python depuis ici pendant qu'une
// tâche Python attend.
import { copie, copies, liste, unParUn } from './synthese.mjs';

// Code principal de homr (chantier 07q : modèle 617, qui lit deux voix par portée et les clés octaviées, faux scans
// « moins en trop » 72,0 -> 92,2 % au contrôle) ; copié de WSL dans appli/outils/homr617 (PROVENANCE.txt). Ses trois
// petits modèles (relations des portées, morceaux de portée, chiffres) passent aussi par onnxruntime-web.
const HOMR = '/appli/outils/homr617/Lib/site-packages/';
const MODELES = {
  segmentation: HOMR + 'homr/segmentation/segnet_308-3296ccd40960f90ca6ab9c035cca945675d30a0f.onnx',
  encodeur: HOMR + 'homr/transformer/encoder_pytorch_model_617-b37c78a93962ecd3b4d64c17c1e4e9452e695497.onnx',
  decodeur: HOMR + 'homr/transformer/decoder_pytorch_model_617-b37c78a93962ecd3b4d64c17c1e4e9452e695497.onnx',
  relations: HOMR + 'homr/staff_relations/staff_relations_pdmx2-cc40992a36690003f7ed2bebe197016f19242fa6.onnx',
  pieces: HOMR + 'homr/staff_relations/staff_pieces_h1-165e413e0edb2d8d2486e2bface8f345e6641ec9.onnx',
  chiffres: HOMR + 'homr/number_recognition/numbers_v1.onnx',
};
const CACHE = 'chorus-homr-v2';  // à changer quand un modèle change (site/assemble.mjs le lit : cache du site)
// octets de chaque modèle (annoncés avant le premier scan ; site/assemble.mjs vérifie qu'ils sont justes)
export const TAILLES = { segmentation: 57_311_361, encodeur: 52_827_838, decodeur: 47_357_593, relations: 1_573_197,
  pieces: 1_378_747, chiffres: 14_226_192 };
// petits modèles : appelés par run(None, ...) (toutes leurs sorties, rendues à Python)
const PETITS = new Set(['relations', 'pieces', 'chiffres']);
export const TAILLE_MODELES = Object.values(TAILLES).reduce((a, b) => a + b, 0);
// sorties rendues à Python ; les autres (cache du décodeur, cache_out*) restent ici, Python n'en a qu'une poignée
const LEGERES = new Set(['out_rhythms', 'out_pitchs', 'out_lifts', 'out_positions', 'out_articulations', 'out_slurs',
  'attention', 'output']);
const VERS_ORT = { Float32Array: 'float32', BigInt64Array: 'int64', Int32Array: 'int32', Uint16Array: 'float16' };

const secondes = (t) => +((performance.now() - t) / 1000).toFixed(3);

// avance(n) : octets reçus du réseau (progression du premier téléchargement)
async function octets(url, stats, avance = () => {}) {
  let cache = null;
  let rep = null;
  try {
    cache = await caches.open(CACHE);
    rep = await cache.match(url);
  } catch { cache = null; }
  stats.depuis_cache[url.split('/').pop()] = !!rep;
  if (!rep) {
    rep = await fetch(url);
    if (!rep.ok) throw new Error(`Modèle de homr introuvable : ${url}`);
    // site public : le service worker l'a déjà rangé dans ce cache (en-tête x-empreinte) ; sinon on le garde ici
    if (cache && !rep.headers.get('x-empreinte')) await cache.put(url, rep.clone());
    const morceaux = [];
    let n = 0;
    const lecteur = rep.body.getReader();
    for (;;) {
      const { done, value } = await lecteur.read();
      if (done) break;
      morceaux.push(value);
      n += value.length;
      avance(value.length);
    }
    const b = new Uint8Array(n);
    let k = 0;
    for (const m of morceaux) { b.set(m, k); k += m.length; }
    stats.octets_modeles += b.length;
    stats.telecharges = (stats.telecharges ?? 0) + b.length;
    return b;
  }
  const b = new Uint8Array(await rep.arrayBuffer());
  stats.octets_modeles += b.length;
  return b;
}

// Octets des modèles de homr qui restent à télécharger (0 s'ils sont déjà dans le cache du navigateur).
export async function resteHomr() {
  let reste = 0;
  for (const [genre, url] of Object.entries(MODELES)) {
    let ici = null;
    try { ici = await (await caches.open(CACHE)).match(url); } catch { ici = null; }
    if (!ici) reste += TAILLES[genre];
  }
  return reste;
}

// ep : 'webgpu' (segmentation et encodeur) ou 'wasm' ; fils : fils du WASM ; ort : module onnxruntime-web déjà chargé
// (sinon ort.all) ; paquets : chargés par Pyodide (opencv, Pillow) ; dit(texte) pour suivre.
export async function installeHomr(py, options = {}) {
  const r = await prepareHomr(py, options);
  await py.runPythonAsync(INSTALLE_PY);
  r.stats.installation_s = +((performance.now() - r.t0) / 1000).toFixed(3);
  return { stats: r.stats };
}

// Ce que Python exécute pour finir l'installation (site_web._installe_scans fait de même).
const INSTALLE_PY = `
import os, sys
os.chdir('/travail')
for p in ('/travail/homr_paquets', 'appli'):
    if p not in sys.path:
        sys.path.insert(0, p)
from moteur import homr_lecteur
homr_lecteur.installe(homr_lecteur.moteur_navigateur())
`;

// Partie JavaScript de l'installation : paquets Python de homr copiés dans /travail/homr_paquets, globalThis.chorusHomr
// (appelé par homr_lecteur.moteur_navigateur). precharge : les trois modèles téléchargés (ou lus du cache) et ouverts
// tout de suite, avec la progression par dit, au lieu d'attendre le premier calcul.
export async function prepareHomr(py, { ep = 'webgpu', fils = 4, ort = null, dit = () => {}, precharge = false } = {}) {
  const stats = { ep_demande: ep, fils, depuis_cache: {}, octets_modeles: 0, ouverture_s: {}, calcul_s: {},
                  appels: {}, installation_s: 0 };
  const t0 = performance.now();
  ort ??= await import('/node_modules/onnxruntime-web/dist/ort.all.min.mjs');
  if (!ort.env.wasm.wasmPaths) {
    ort.env.wasm.numThreads = fils;
    ort.env.wasm.wasmPaths = '/node_modules/onnxruntime-web/dist/';
  }
  if (ep === 'webgpu' && !(navigator.gpu && await navigator.gpu.requestAdapter())) {
    ep = 'wasm';
    dit('WebGPU indisponible : lecture des scans en WASM (plus lente).');
  }
  stats.ep = ep;
  dit('Chargement de la lecture des scans (homr)…');
  // déjà chargés par chargePdf dans le site : loadPackage n'est pas rappelé pendant qu'une tâche Python attend
  if (!['opencv-python', 'pillow'].every((p) => p in (py.loadedPackages ?? {}))) {
    await py.loadPackage(['opencv-python', 'pillow'], { messageCallback: () => {} });
  }
  // typing_extensions (homr.model) : un seul fichier pur Python, pris au homr installé comme homr et musicxml
  await copie(py, HOMR + 'typing_extensions.py', '/travail/homr_paquets/typing_extensions.py');
  for (const paquet of ['homr']) {
    await copies(py, (await liste(HOMR + paquet + '/')).filter((f) => !f.includes('__pycache__') && !f.endsWith('.onnx'))
      .map((f) => [HOMR + paquet + '/' + f, '/travail/homr_paquets/' + paquet + '/' + f]));
  }
  // fichiers vides à la place des modèles : homr en vérifie l'existence (chiffres) ; le calcul se fait ici
  for (const url of Object.values(MODELES)) {
    const f = '/travail/homr_paquets/' + url.slice(HOMR.length);
    py.FS.mkdirTree(f.slice(0, f.lastIndexOf('/')));
    py.FS.writeFile(f, new Uint8Array(0));
  }

  const sessions = {};
  let recu = 0;
  const avance = (n) => {
    recu += n;
    dit(`Téléchargement de la lecture des scans : ${Math.round(recu / 1e6)} Mo sur ${Math.round(TAILLE_MODELES / 1e6)} Mo`);
  };
  const session = (genre) => (sessions[genre] ??= (async () => {
    const b = await octets(MODELES[genre], stats, avance);
    const t = performance.now();
    const e = genre === 'decodeur' ? 'wasm' : ep;
    const s = await unParUn(() => ort.InferenceSession.create(b, {
      executionProviders: e === 'webgpu' ? ['webgpu', 'wasm'] : ['wasm'], graphOptimizationLevel: 'all' }));
    stats.ouverture_s[genre] = secondes(t);
    return s;
  })());
  const gardes = new Map();
  let n = 0;

  globalThis.chorusHomr = {
    stats,
    // appelé par Python (homr_lecteur.moteur_navigateur) : les tableaux numpy sont copiés tout de suite, avant toute
    // attente, car Pyodide libère ses mandataires au retour de l'appel
    onnx(genre, cles, tableaux, poignees, noms) {
      const feeds = {};
      const utilisees = [];
      cles.forEach((k, i) => {
        if (poignees[i] >= 0) {
          feeds[k] = gardes.get(poignees[i]);
          utilisees.push(poignees[i]);
          return;
        }
        const a = tableaux.get(i);
        const b = a.getBuffer();
        feeds[k] = new ort.Tensor(VERS_ORT[b.data.constructor.name], b.data.slice(), b.shape);
        b.release();
        a.destroy();
      });
      return (async () => {
        if (genre === 'decodeur' && feeds.cache_len && feeds.cache_len.data[0] === 0n) {
          // nouvelle portée : le cache de la précédente (dernier pas) ne servira plus
          for (const x of gardes.values()) x.dispose?.();
          gardes.clear();
        }
        const s = await session(genre);
        const t = performance.now();
        if (!noms.length) noms = [...s.outputNames];  // run(None, ...) d'un petit modèle
        const out = await unParUn(() => s.run(feeds, noms));
        stats.calcul_s[genre] = +((stats.calcul_s[genre] ?? 0) + secondes(t)).toFixed(3);
        stats.appels[genre] = (stats.appels[genre] ?? 0) + 1;
        for (const p of utilisees) { gardes.get(p)?.dispose?.(); gardes.delete(p); }
        return noms.map((nom) => {
          const x = out[nom];
          if (!LEGERES.has(nom) && !PETITS.has(genre)) {
            gardes.set(++n, x);
            return { poignee: n, dims: x.dims };
          }
          const d = x.data;
          return { poignee: -1, dims: x.dims, type: x.type, data: new Uint8Array(d.buffer, d.byteOffset, d.byteLength) };
        });
      })();
    },
  };
  if (precharge) {
    // l'un après l'autre : un seul modèle de 50 Mo en mémoire à la fois pendant son ouverture
    for (const genre of Object.keys(MODELES)) await session(genre);
  }
  stats.preparation_s = secondes(t0);
  return { stats, t0 };
}

// homr sur une seule image déjà dans le système de fichiers de Pyodide (essais : comparaison au Python natif). Rend
// le chemin du MusicXML écrit à côté, ou null.
export async function lisImage(py, chemin) {
  py.globals.set('IMAGE', chemin);
  return py.runPythonAsync(`
from moteur import lecture
from pathlib import Path
x = lecture._homr(Path(IMAGE))
str(x) if x else None
`);
}
