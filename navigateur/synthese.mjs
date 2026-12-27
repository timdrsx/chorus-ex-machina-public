// Synthèse de Chorus ex machina dans le navigateur : le moteur Python (appli/moteur) tourne tel quel sous Pyodide ;
// ses appuis natifs sont remplacés par du WASM (py/synthese_web.py) :
//  - modèles DiffSinger sous onnxruntime-web : acoustique coupé à « condition » (entrée toujours en WASM, diffusion
//    en WebGPU), vocodeur en WebGPU ; modèle de hauteur de la voix (moteur/hauteur.py) : partie linguistique en
//    WASM (mêmes plongements de phonèmes et de langues que l'entrée de l'acoustique, note d'étude interne), flot en
//    WebGPU ; tout en WASM si WebGPU manque ou si on le demande ;
//  - espeak-ng compilé en WASM pour les phonèmes, LAME compilé en WASM pour les MP3.
// Les modèles (poids float16, sans hasard interne) sont gardés dans le cache du navigateur après le premier
// téléchargement.
// ?ort=webgpu : paquet d'onnxruntime-web au moteur WebGPU natif (C++, réglable : storageBufferCacheMode…) au lieu
// d'ort.all (moteur WebGPU « JSEP » en JavaScript, celui du chantier 04). Dans le Worker, l'adresse de la page lui
// est transmise (moteur_page.mjs).
const PAQUET_ORT = { webgpu: 'ort.webgpu.min.mjs' }[new URLSearchParams(self.location.search).get('ort')]
  ?? 'ort.all.min.mjs';
// chargé par demarre() (pas d'await au niveau du module : le Worker perdrait son premier message)
let ort = null;
import { loadPyodide } from '/node_modules/pyodide/pyodide.mjs';
import { createMp3Encoder } from '/node_modules/wasm-media-encoders/dist/esnext/index.mjs';
import EspeakModule from '/node_modules/@echogarden/espeak-ng-emscripten/espeak-ng.js';
import { gpuPic, installeRecyclage, vide } from './tampons_gpu.mjs';
import { appelsRapides } from './appels_python.mjs';
import { installeMemoire, memoirePartagee, peuDeMemoire } from './memoire_wasm.mjs';

installeMemoire();  // avant le chargement d'onnxruntime-web, ici comme dans homr_page.mjs (qui importe ce fichier)

const MODELES = '/livraisons/modeles/web/';
const CACHE = 'chorus-modeles-v3';  // à changer quand un modèle change
const TYPES = { Float32Array: 'float32', BigInt64Array: 'int64', Int32Array: 'int32', Uint8Array: 'bool' };
const BLOC_MP3 = 4096;
// Vocodeur par morceaux au-delà d'une longueur de phrase (essais/vocodeur_morceaux.py) : en WebGPU, il rend du bruit
// à partir de 4 096 trames (2^21 échantillons, 47,5 s d'un seul souffle ; faisabilite/vocodeur_long.html) ; en
// WASM, sa mémoire croît avec la phrase (2 Go pour 51 s). Morceaux de 1 024 trames avec 32 trames de marge de part
// et d'autre, chacun partant de la phase où la source sinusoïdale en est : écart au vocodeur d'un bloc 2 à 5e-4,
// dix fois sous l'écart naturel d'un tirage de bruit à l'autre.
// En WebGPU, morceaux dès 1 024 trames (chantier 07b, décision de l'utilisateur du 2026-12-09 pour la bêta) : la
// mémoire du processus GPU suit la plus longue phrase vocodée d'un bloc, environ 1,1 Mo par trame (pic 3,9 -> 1,8 Go
// sur « Laissez-vous aimer », de quoi promettre une machine de 8 Go ; onde un peu différente, controle_chant égal).
// ?vocmax=<trames> : autre seuil pour les essais (4095 : un seul bloc jusqu'à la limite du vocodeur, comme avant).
const VOCODEUR_TRAMES_MAX = { webgpu: Number(new URLSearchParams(self.location.search).get('vocmax') ?? 1024), wasm: 2048 };
const MORCEAU = 1024;
// iPhone, iPad (mémoire partagée de 4 Go refusée, memoire_wasm.mjs) : la page y a bien moins de mémoire, carte graphique
// comprise ; morceaux huit fois plus courts, mêmes marges
const MORCEAU_REDUIT = 128;
const morceau = () => (memoirePartagee.reduite ? MORCEAU_REDUIT : MORCEAU);
// tampons WebGPU gardés d'un calcul à l'autre (tampons_gpu.mjs) ; ?garde=<Mo> pour les essais
const GARDE_TAMPONS = Number(new URLSearchParams(self.location.search).get('garde') ?? 0) * 1e6;
const MARGE = 32;
const PASSES_RAPIDES = 8;  // chant.PASSES_RAPIDES
const HOP = 512;
const PHASES = '/generator/m_source/l_sin_gen/RandomUniform_output_0';
const BRUIT = '/generator/m_source/l_sin_gen/RandomNormalLike_output_0';
// fichiers de voix lus par chant.Banque (le reste du dossier de la voix ne sert pas à la synthèse)
const FICHIERS_VOIX = (f) => /^configs\/(dsconfig\.yaml|character\.yaml|dsvocoder\/vocoder\.yaml|embeds\/.*\.emb)$/.test(f)
  || /^configs\/dspitch\/(dsconfig\.yaml|embeds\/.*\.emb)$/.test(f)
  || /^files\/(phonemes|languages)\.json$/.test(f);

// onnxruntime-web n'exécute qu'un calcul à la fois, toutes sessions comprises : deux tâches qui se croisent (un chant et
// un aperçu, un chant et la lecture d'un scan…) échouent ensemble (« Session already started », puis « null
// function »). Chaque calcul, ouverture ou fermeture de session attend donc la fin du précédent. Ne jamais appeler
// unParUn depuis f : elle s'attendrait elle-même.
let dernier = Promise.resolve();
export function unParUn(f) {
  const p = dernier.then(f);
  dernier = p.catch(() => {});
  return p;
}

const secondes = (t) => +((performance.now() - t) / 1000).toFixed(2);

async function octetsModele(nom, stats) {
  return new Uint8Array(await (await reponseModele(nom, stats)).arrayBuffer());
}

export async function reponseModele(nom, stats) {
  const url = MODELES + nom;
  let cache = null;
  let rep = null;
  try {
    cache = await caches.open(CACHE);
    rep = await cache.match(url);
  } catch { cache = null; }  // pas de cache (navigation privée…) : on télécharge à chaque fois
  stats.depuis_cache[nom] = !!rep;
  if (!rep) {
    rep = await fetch(url);
    if (!rep.ok) throw new Error(`Modèle introuvable : ${nom}`);
    if (cache) await cache.put(url, rep.clone());
  }
  return rep;
}

// float16 -> float32, valeurs exactes (Float16Array manque encore à des navigateurs)
let table16 = null;
function versFloat32(u16, out, a) {
  if (!table16) {
    table16 = new Float32Array(65536);
    for (let h = 0; h < 65536; h++) {
      const s = h & 0x8000 ? -1 : 1, e = (h >> 10) & 31, m = h & 1023;
      table16[h] = s * (e === 31 ? (m ? NaN : Infinity) : e ? 2 ** (e - 15) * (1 + m / 1024) : 2 ** -14 * (m / 1024));
    }
  }
  for (let i = 0; i < u16.length; i++) out[a + i] = table16[u16[i]];
}

// Ouvre un modèle sans que ses poids passent par la mémoire d'onnxruntime (navigateur/essais/prepare_legers.py) : les poids
// float16 de <nom>.onnx (blob, lu par morceaux) deviennent des données externes en float32. Mêmes calculs, au bit près.
// sorte : 'rapide' pour la diffusion en méthode rapide (mêmes poids, rapport 31).
export async function modeleLeger(nom, blob, sorte = 'leger') {
  const [g, t] = await Promise.all([fetch(`${MODELES}${nom}_${sorte}.graphe`), fetch(`${MODELES}${nom}_leger.json`)]);
  if (!g.ok || !t.ok) return null;  // non préparé : le modèle ordinaire sert
  const graphe = new Uint8Array(await g.arrayBuffer());
  const table = await t.json();
  const source = await blob();
  const poids = new Float32Array(table.taille / 4);
  for (const [ou, n, place] of table.poids) versFloat32(new Uint16Array(await source.slice(ou, ou + 2 * n).arrayBuffer()), poids, place / 4);
  return { graphe, externalData: [{ path: table.fichier, data: new Uint8Array(poids.buffer) }] };
}

async function liste(url) {
  const rep = await fetch(url + '?liste');
  if (!rep.ok) throw new Error(`Liste introuvable : ${url}`);
  return rep.json();
}

async function copie(py, url, dest) {
  const rep = await fetch(url);
  if (!rep.ok) throw new Error(`Fichier introuvable : ${url}`);
  py.FS.mkdirTree(dest.slice(0, dest.lastIndexOf('/')));
  py.FS.writeFile(dest, new Uint8Array(await rep.arrayBuffer()));
}

// Plusieurs fichiers [adresse, destination] demandés ensemble : l'un après l'autre, chacun attend l'aller-retour du
// précédent (le navigateur, lui, limite de lui-même les demandes simultanées).
const copies = (py, paires) => Promise.all(paires.map(([url, dest]) => copie(py, url, dest)));

// Phase (en tours) de la fondamentale au début de chaque trame, calculée comme la source l_sin_gen du vocodeur
// (float32) : avance f0 * 512 / 44100 par trame, ramenée dans [-0,5 ; 0,5[, cumulée, modulo 1.
function phasesDepart(f0) {
  const f = Math.fround;
  const out = new Float64Array(f0.length);
  let cum = 0;
  for (let t = 0; t < f0.length; t++) {
    out[t] = f(cum % 1);
    const avance = f(f(f0[t] / 44100) * HOP);
    cum = f(cum + f(f(f(avance + 0.5) % 1) - 0.5));
  }
  return out;
}

// Vocodeur par morceaux (voir VOCODEUR_TRAMES_MAX) : même calcul que essais/vocodeur_morceaux.py.
async function vocodeParMorceaux(session, feeds) {
  const T = feeds.f0.dims[1];
  const mel = feeds.mel.data, f0 = feeds.f0.data, phases = feeds[PHASES].data, bruit = feeds[BRUIT].data;
  const depart = phasesDepart(f0);
  const onde = new Float32Array(T * HOP);
  const pas = morceau();
  for (let a = 0; a < T; a += pas) {
    const b = Math.min(T, a + pas);
    const s = Math.max(0, a - MARGE), e = Math.min(T, b + MARGE);
    const ph = Float32Array.from(phases, (u, h) => { const x = (u + (h + 1) * depart[s]) % 1; return x < 0 ? x + 1 : x; });
    const y = (await unParUn(() => session.run({
      mel: new ort.Tensor('float32', mel.slice(s * 128, e * 128), [1, e - s, 128]),
      f0: new ort.Tensor('float32', f0.slice(s, e), [1, e - s]),
      [PHASES]: new ort.Tensor('float32', ph, [1, 1, 9]),
      [BRUIT]: new ort.Tensor('float32', bruit.slice(s * HOP * 9, e * HOP * 9), [1, (e - s) * HOP, 9]),
    }))).waveform.data;
    onde.set(y.subarray((a - s) * HOP, (b - s) * HOP), a * HOP);
  }
  return { data: onde, dims: [1, T * HOP] };
}

// Diffusion par morceaux, avec le même bruit (iPhone) : le modèle ne mêle que des trames voisines (convolutions de 31 trames),
// et une marge de 128 trames rend le mel d'un bloc à 7e-5 près (essais du rapport 29 ; un autre tirage de bruit : 0,58 en
// moyenne). La mémoire de la carte graphique ne suit plus la longueur de la phrase.
const DIFFUSION_MORCEAU = 1024;
const DIFFUSION_MARGE = 128;
const BRUIT_DIFFUSION = '/diffusion/RandomNormalLike_output_0';
export async function diffuseParMorceaux(ort, session, feeds, lance = (f) => f(), pas = DIFFUSION_MORCEAU) {
  const T = feeds.condition.dims[1], C = feeds.condition.dims[2], cond = feeds.condition.data, bruit = feeds[BRUIT_DIFFUSION].data;
  const mel = new Float32Array(T * 128);
  for (let a = 0; a < T; a += pas) {
    const b = Math.min(T, a + pas), s = Math.max(0, a - DIFFUSION_MARGE), e = Math.min(T, b + DIFFUSION_MARGE);
    const x = new Float32Array(128 * (e - s));  // bruit [1, 1, 128, trames]
    for (let k = 0; k < 128; k++) x.set(bruit.subarray(k * T + s, k * T + e), k * (e - s));
    const y = (await lance(() => session.run({ ...feeds, condition: new ort.Tensor('float32', cond.slice(s * C, e * C), [1, e - s, C]),
      [BRUIT_DIFFUSION]: new ort.Tensor('float32', x, [1, 1, 128, e - s]) }))).mel.data;
    mel.set(y.subarray((a - s) * 128, (b - s) * 128), a * 128);
    if (b === T) break;
  }
  return { data: mel, dims: [1, T, 128] };
}

// Le moteur de calcul vu de Python : globalThis.chorus.{onnx, espeak, mp3}
// voc : EP du vocodeur, ht : EP du flot de hauteur ; 'auto' (le même que la diffusion), 'webgpu' ou 'wasm'
// cache : storageBufferCacheMode du WebGPU (onnxruntime-web : 'bucket' par défaut, garde tous les tampons d'une
// taille déjà vue ; 'lazyRelease' les rend à la fin de chaque calcul ; 'disabled' tout de suite). Sur une carte
// intégrée, la mémoire de la carte est celle de la machine (chantier 04b).
// tampons : 'recycle' (défaut) : tampons WebGPU recyclés et rendus après chaque calcul (tampons_gpu.mjs, chantier
// 07b) ; 'onnx' : cache d'onnxruntime-web seul (processus GPU jusqu'à 12 Go).
async function moteurs(stats, ep, voc, ht, cache, tampons) {
  let recycle = ep === 'webgpu' && tampons !== 'onnx';
  if (recycle) stats.recyclage = installeRecyclage();
  const webgpu = cache ? { name: 'webgpu', storageBufferCacheMode: cache } : 'webgpu';
  const session = async (nom, e, graphe = null) => {
    const t = performance.now();
    const options = { executionProviders: e === 'webgpu' ? [webgpu, 'wasm'] : ['wasm'], graphOptimizationLevel: 'all' };
    const leger = graphe || peuDeMemoire() ? await modeleLeger(nom.replace('.onnx', ''), async () => (await reponseModele(nom, stats)).blob(), graphe ?? undefined) : null;
    if (graphe && !leger) return null;
    // hors de l'attente : un téléchargement n'arrête pas les autres calculs
    const o = leger ? leger.graphe : await octetsModele(nom, stats);
    const s = await unParUn(() => ort.InferenceSession.create(o, leger ? { ...options, externalData: leger.externalData } : options));
    stats.ouverture_s[nom] = secondes(t);
    return s;
  };
  const voix = {};
  const vocodeur = {};
  // voix.json (prepare_modeles.py) : voix dont le modèle acoustique est le même fichier (Albus et Llane) ; un seul
  // téléchargement et une seule session pour elles
  const partage = await fetch(MODELES + 'voix.json').then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
  // diffusion : une seule des deux méthodes (ordinaire, rapide) ouverte à la fois
  const diffusions = {};
  const rend = (s) => Promise.resolve(s).then((x) => x && unParUn(() => x.release())).catch(() => {});
  const sessionsVoix = async (b, rapide) => {
    const p = partage[b] ?? b;
    if (diffusions[p] && diffusions[p].rapide !== rapide) {
      const vieille = diffusions[p].s;
      delete diffusions[p];
      await rend(vieille);
    }
    voix[p] ??= session(`${p}_avant.onnx`, 'wasm');
    diffusions[p] ??= { rapide, s: session(`${p}_diffusion.onnx`, ep, rapide ? 'rapide' : null) };
    return Promise.all([voix[p], diffusions[p].s]);
  };
  const choisis = (feeds, s) => Object.fromEntries(s.inputNames.map((k) => [k, feeds[k]]));
  const hauteur = {};

  // Après une erreur de calcul, la session d'onnxruntime-web est rendue et refaite au prochain appel : en WebGPU, un
  // nouveau calcul sur une session qui a échoué bloque le fil du Worker (onnxruntime-web 1.31.1, chantier
  // 07b-hauteur, navigateur/essais/hauteur_courte.mjs) ; le moteur du site ne répondait plus jusqu'au rechargement.
  const oublie = (genre, banque) => {
    let s = null;
    if (genre === 'linguistique') [s, hauteur.l] = [hauteur.l, undefined];
    else if (genre === 'hauteur') [s, hauteur.h] = [hauteur.h, undefined];
    else if (genre === 'acoustique') {
      const p = partage[banque] ?? banque;
      s = Promise.all([voix[p], diffusions[p]?.s]);
      delete voix[p];
      delete diffusions[p];
    } else {
      const e = voc === 'auto' ? ep : voc;
      [s, vocodeur[e]] = [vocodeur[e], undefined];
    }
    Promise.resolve(s).then((x) => Promise.all([x].flat().filter(Boolean).map((y) => unParUn(() => y.release()))))
      .catch(() => {});
    stats.sessions_refaites = (stats.sessions_refaites ?? 0) + 1;
  };

  // Tous les modèles hors de la mémoire (carte graphique comprise) ; le calcul suivant les rouvre. iPhone, avant le mixage.
  async function libere() {
    const s = (await Promise.all([...Object.values(voix), ...Object.values(diffusions).map((d) => d.s), ...Object.values(vocodeur), ...Object.values(hauteur)])).flat().filter(Boolean);
    for (const x of [voix, diffusions, vocodeur, hauteur]) for (const k of Object.keys(x)) delete x[k];
    for (const x of new Set(s)) await unParUn(() => x.release());
    if (recycle) await unParUn(() => vide(0));
  }

  async function calcule(genre, banque, feeds) {
    globalThis.chorus.trace?.({ etape: genre, trames: (feeds.f0 ?? feeds.pitch ?? feeds.tokens)?.dims[1], calcul: ep,
      onnx_mo: Math.round((memoirePartagee.memoire?.buffer.byteLength ?? 0) / 2 ** 20), gpu_mo: gpuPic() });
    try {
      return await calculeSession(genre, banque, feeds);
    } catch (e) {
      oublie(genre, banque);
      throw e;
    } finally {
      if (recycle) await unParUn(() => vide(GARDE_TAMPONS));
      // Safari ne rend les petits objets WebGPU (« bind groups », des milliers par phrase) qu'au ramasse-miettes, que rien ne
      // presse (onnxruntime n° 33750) : une allocation jetée tout de suite le réveille
      if (recycle && peuDeMemoire()) new Uint8Array(32 << 20).fill(1, 0, 1);
    }
  }

  async function calculeSession(genre, banque, feeds) {
    const t = performance.now();
    let sortie;
    if (genre === 'linguistique') {
      hauteur.l ??= session('linguistique.onnx', 'wasm');
      const s = await hauteur.l;
      sortie = (await unParUn(() => s.run(choisis(feeds, s)))).encoder_out;
    } else if (genre === 'hauteur') {
      hauteur.h ??= session('hauteur.onnx', ht === 'auto' ? ep : ht);
      const s = await hauteur.h;
      sortie = (await unParUn(() => s.run(choisis(feeds, s)))).pitch_pred;
    } else if (genre === 'acoustique') {
      let [avant, diffusion] = await sessionsVoix(banque, Number(feeds.steps.data[0]) === PASSES_RAPIDES);
      if (!diffusion) {  // méthode rapide introuvable (hors ligne…) : l'ordinaire, à 20 passes
        feeds = { ...feeds, steps: new ort.Tensor('int64', BigInt64Array.of(20n), feeds.steps.dims) };
        [avant, diffusion] = await sessionsVoix(banque, false);
      }
      const { condition } = await unParUn(() => avant.run(choisis(feeds, avant)));
      const entrees = choisis({ ...feeds, condition }, diffusion);
      sortie = peuDeMemoire() && condition.dims[1] > DIFFUSION_MORCEAU + 2 * DIFFUSION_MARGE
        ? await diffuseParMorceaux(ort, diffusion, entrees, unParUn) : (await unParUn(() => diffusion.run(entrees))).mel;
    } else {
      const e = voc === 'auto' ? ep : voc;
      vocodeur[e] ??= session('vocoder.onnx', e);
      const s = await vocodeur[e];
      if (feeds.f0.dims[1] <= (memoirePartagee.reduite ? MORCEAU_REDUIT : VOCODEUR_TRAMES_MAX[e])) {
        sortie = (await unParUn(() => s.run(feeds))).waveform;
      } else {
        sortie = await vocodeParMorceaux(s, feeds);
        stats.vocodeur_morceaux += 1;
      }
    }
    // plus haut atteint : une mémoire WebAssembly ne rétrécit jamais
    if (memoirePartagee.memoire) {
      stats.memoire_wasm = { mo: Math.round(memoirePartagee.memoire.buffer.byteLength / 2 ** 20), max_mo: memoirePartagee.max_mo };
    }
    stats.calcul_s[genre] = +(stats.calcul_s[genre] + secondes(t)).toFixed(2);
    stats.appels[genre] += 1;
    return { data: sortie.data, dims: sortie.dims };
  }

  // dans un Worker, Emscripten chercherait espeak-ng.data à côté du script du Worker
  const esp = await EspeakModule({ locateFile: (f) => '/node_modules/@echogarden/espeak-ng-emscripten/' + f });
  const travailleur = new esp.eSpeakNGWorker();
  let voixEspeak = null;
  const decodeur = new TextDecoder('utf-8');
  const chaine = (p) => {
    const ptr = typeof p === 'number' ? p : p.ptr;
    let fin = ptr;
    while (esp.HEAPU8[fin] !== 0) fin++;
    return decodeur.decode(esp.HEAPU8.subarray(ptr, fin));
  };

  const encodeur = await createMp3Encoder();

  // Carte graphique ou processeur, selon l'essai de vitesse de l'appareil (site/essai_vitesse.mjs) : avant un chant, jamais pendant
  async function choisit(e) {
    if (e === ep) return;
    await libere();
    if (e === 'webgpu' && tampons !== 'onnx') {
      recycle = true;
      stats.recyclage = installeRecyclage();
    }
    stats.ep = ep = e;
  }

  globalThis.chorus = {
    libere,
    choisit,
    // appelé par Python : les tableaux numpy sont copiés tout de suite (avant toute attente), car Pyodide
    // libère ses mandataires au retour de l'appel
    onnx(genre, banque, noms, tableaux) {
      const feeds = {};
      noms.forEach((k, i) => {
        const a = tableaux.get(i);
        const b = a.getBuffer();
        feeds[k] = new ort.Tensor(TYPES[b.data.constructor.name], b.data.slice(), b.shape);
        b.release();
        a.destroy();
      });
      return calcule(genre, banque, feeds);
    },
    // chaîne brute d'espeak_TextToPhonemes (IPA, phonèmes séparés par « _ »), propositions jointes par un espace
    espeak(mot, v) {
      if (v !== voixEspeak) {
        travailleur.set_voice(v, v);
        voixEspeak = v;
      }
      return chaine(travailleur.text_to_phonemes(mot, 1)).split(' | ').join(' ');
    },
    // PCM int16 entrelacé (numpy) -> MP3 à débit constant
    mp3(pcm, sr, canaux, debit) {
      const b = pcm.getBuffer();
      const x = b.data;
      const n = x.length / canaux;
      const voies = Array.from({ length: canaux }, () => new Float32Array(n));
      for (let i = 0; i < n; i++) for (let c = 0; c < canaux; c++) voies[c][i] = x[i * canaux + c] / 32768;
      b.release();
      encodeur.configure({ sampleRate: sr, channels: canaux, bitrate: debit });
      const morceaux = [];
      for (let i = 0; i < n; i += BLOC_MP3) morceaux.push(encodeur.encode(voies.map((v) => v.subarray(i, i + BLOC_MP3))).slice());
      morceaux.push(encodeur.finalize().slice());
      const out = new Uint8Array(morceaux.reduce((s, m) => s + m.length, 0));
      let k = 0;
      for (const m of morceaux) { out.set(m, k); k += m.length; }
      return out;
    },
    progres: () => {},
  };
}

// Pyodide, les paquets Python du moteur (PyMuPDF à part : il ne sert qu'à lire les PDF) et le code d'appli/moteur
// dans /travail/appli/moteur.
export async function pythonMoteur({ dit = () => {} } = {}) {
  dit('Chargement de Python (Pyodide)…');
  const py = await loadPyodide({ indexURL: '/node_modules/pyodide/' });
  appelsRapides(py);
  await py.loadPackage(['micropip', 'numpy', 'pyyaml'], { messageCallback: () => {} });
  const roues = await (await fetch('/paquets/liste.json')).json();
  await py.pyimport('micropip').install(roues.filter((r) => !/pymupdf/.test(r)).map((r) => location.origin + '/paquets/' + r));
  dit('Chargement du moteur…');
  await copies(py, (await liste('/appli/moteur/')).filter((f) => !f.includes('__pycache__'))
    .map((f) => ['/appli/moteur/' + f, '/travail/appli/moteur/' + f]));
  return py;
}

// PyMuPDF (roue wasm), chargé au premier PDF lu, et PP-OCR (installeOcr).
export async function chargePdf(py) {
  if (py.__pdf) return;
  const roues = await (await fetch('/paquets/liste.json')).json();
  // pillow : découpe et mise à l'échelle des zones lues par PP-OCR (metronome.lit_image, ocr_paroles.ppocr_lignes)
  await py.loadPackage(['fonttools', 'scipy', 'opencv-python', 'pillow'], { messageCallback: () => {} });
  // sans dépendances : la roue wasm de PyMuPDF déclare pytest et pipcl (outils de sa construction), que micropip irait
  // chercher sur PyPI
  await py.pyimport('micropip').install.callKwargs(
    roues.filter((r) => /pymupdf/.test(r)).map((r) => location.origin + '/paquets/' + r), { deps: false });
  await installeOcr(py);
  py.__pdf = true;
}

// PP-OCR (reconnaissance de lignes de texte du moteur, py/ocr_web.py) sous onnxruntime-web, en WASM : le tempo écrit
// des PDF au texte en contours (vectoriel._tempo_image) et, plus tard, les paroles des scans. Seul l'alphabet
// (2 ko) est lu ici ; le modèle (7,9 Mo, gardé dans le cache du navigateur) n'est téléchargé et ouvert qu'au premier
// appel, c'est-à-dire seulement pour un PDF qui en a besoin. globalThis.chorusOcr.stats : téléchargement, ouverture,
// appels et temps de calcul.
export async function installeOcr(py) {
  if (globalThis.chorusOcr) return;
  const rep = await fetch(MODELES + 'ppocr.json');
  if (!rep.ok) return;  // modèle non préparé (prepare_modeles.py ppocr) : le moteur fait comme sans PP-OCR
  const { character } = await rep.json();
  if (!ort) {
    ort = await import('/node_modules/onnxruntime-web/dist/' + PAQUET_ORT);
    ort.env.wasm.wasmPaths = '/node_modules/onnxruntime-web/dist/';
  }
  const stats = { depuis_cache: {}, ouverture_s: {}, appels: 0, calcul_s: 0, detail: [] };
  let session = null;
  globalThis.chorusOcr = {
    stats,
    // x : tableau numpy float32 [1, 3, 48, L], copié tout de suite (Pyodide libère son mandataire au retour)
    async ppocr(x) {
      const b = x.getBuffer('f32');
      const entree = new ort.Tensor('float32', b.data.slice(), b.shape);
      b.release();
      const t = performance.now();
      session ??= octetsModele('ppocr.onnx', stats).then((o) => unParUn(() => ort.InferenceSession.create(o,
        { executionProviders: ['wasm'], graphOptimizationLevel: 'all' }))).then((s) => {
        stats.ouverture_s['ppocr.onnx'] = secondes(t);
        return s;
      });
      const s = await session;
      const t2 = performance.now();
      const y = (await unParUn(() => s.run({ x: entree })))[s.outputNames[0]];
      stats.calcul_s = +(stats.calcul_s + secondes(t2)).toFixed(3);
      stats.appels += 1;
      if (stats.detail.length < 200) stats.detail.push([entree.dims[3], secondes(t2)]);  // [largeur, secondes]
      return { data: y.data, dims: y.dims };
    },
  };
  await copie(py, '/py/ocr_web.py', '/travail/navigateur/py/ocr_web.py');
  py.globals.set('PPOCR_CHARACTER', character);
  await py.runPythonAsync(`
import sys
for d in ('/travail/appli', '/travail/navigateur/py'):  # avant ou après os.chdir('/travail') : chemins absolus
    if d not in sys.path:
        sys.path.insert(0, d)
import ocr_web
ocr_web.installe_navigateur(PPOCR_CHARACTER)
`);
}

// Démarre le moteur de synthèse : Python et le moteur, les voix, et les appuis WASM.
// options : ep 'webgpu' | 'wasm', voc et ht (EP du vocodeur et du flot de hauteur, 'auto' : ep), fils (WASM),
// graine (bruit), dit(texte) pour suivre le démarrage.
export async function demarre({ ep = 'webgpu', voc = 'auto', ht = 'auto', cache = null, tampons = 'recycle', fils = 4,
                                 graine = 0, dit = () => {} } = {}) {
  const stats = { ep_demande: ep, voc, ht, cache, tampons, ort: PAQUET_ORT, depuis_cache: {}, ouverture_s: {},
                  calcul_s: { linguistique: 0, hauteur: 0, acoustique: 0, vocodeur: 0 },
                  appels: { linguistique: 0, hauteur: 0, acoustique: 0, vocodeur: 0 }, vocodeur_morceaux: 0,
                  demarrage_s: {} };
  if (ep === 'webgpu') {
    const ad = navigator.gpu ? await navigator.gpu.requestAdapter() : null;
    if (!ad) {
      ep = 'wasm';
      dit('WebGPU indisponible : calcul en WASM (plus lent).');
    } else {
      stats.limites = { maxStorageBufferBindingSize: ad.limits.maxStorageBufferBindingSize,
                        maxBufferSize: ad.limits.maxBufferSize };
    }
  }
  stats.ep = ep;
  // sans carte graphique sur iPhone : le paquet sans WebGPU, deux fois plus petit (code compilé compris)
  ort ??= await import('/node_modules/onnxruntime-web/dist/' + (ep === 'wasm' && peuDeMemoire() ? 'ort.wasm.min.mjs' : PAQUET_ORT));
  ort.env.wasm.numThreads = fils;
  ort.env.wasm.wasmPaths = '/node_modules/onnxruntime-web/dist/';
  let t = performance.now();
  const py = await pythonMoteur({ dit });
  stats.demarrage_s.python = secondes(t);
  t = performance.now();
  dit('Chargement des voix…');
  await Promise.all(['llane', 'albus'].map(async (b) => copies(py, (await liste(`/voix/${b}/`)).filter(FICHIERS_VOIX)
    .map((f) => [`/voix/${b}/${f}`, `/travail/outil/voix/${b}/${f}`]))));
  await copie(py, '/py/synthese_web.py', '/travail/navigateur/py/synthese_web.py');
  await moteurs(stats, ep, voc, ht, cache, tampons);
  py.globals.set('GRAINE', graine);
  await py.runPythonAsync(`
import os, sys
os.chdir('/travail')
sys.path[:0] = ['appli', 'navigateur/py']
import synthese_web as S
S.installe(S.moteur_navigateur(), GRAINE, S.lameenc_navigateur())
from moteur import projet
S.espeak_navigateur()
`);
  stats.demarrage_s.moteur = secondes(t);
  return { py, stats };
}

export { copie, copies, liste };

// Copie un projet déjà lu (etat.json, partition.pkl) depuis une adresse du serveur, ou depuis des fichiers choisis
// par l'utilisateur ({nom: Uint8Array}), dans /travail/projets/<id>/.

export async function chargeProjet(py, source, id) {
  const dest = `/travail/projets/${id}/`;
  py.FS.mkdirTree(dest);
  for (const f of ['etat.json', 'partition.pkl']) {
    if (typeof source === 'string') await copie(py, source + f, dest + f);
    else py.FS.writeFile(dest + f, source[f]);
  }
}

// Noms des lignes du projet (pour les barres de progression).
export function nomsLignes(py, id) {
  py.globals.set('ID', id);
  return JSON.parse(py.runPython(`import json
from pathlib import Path
json.dumps(list(json.loads(Path('/travail/projets', ID, 'etat.json').read_text(encoding='utf-8'))['reglages']['voix']))`));
}

// Chante le projet : audio de chaque ligne, puis MP3 (mixage de l'appli). Rend les MP3, les lignes brutes
// (Float32Array, 44,1 kHz) et le journal des entrées du modèle.
export async function chante(py, id, { progres = () => {} } = {}) {
  globalThis.chorus.progres = progres;
  py.globals.set('ID', id);
  const t = performance.now();
  await py.runPythonAsync(`
import json, shutil
from pathlib import Path
from js import chorus
projet.RACINE = Path('/travail/projets')
P = projet.Projet(ID)
RES = S.synthese(P, progres=lambda nom, i, n: chorus.progres(nom, i, n))
shutil.rmtree('/travail/sortie', ignore_errors=True)
MP3 = [str(f) for f in S.mixe(P, RES, '/travail/sortie')]
JOURNAL = json.dumps(RES['journal'], ensure_ascii=False)
`);
  const secondesTotal = secondes(t);
  const mp3 = py.globals.get('MP3').toJs().map((f) => ({ nom: f.split('/').pop(), octets: py.FS.readFile(f) }));
  const stems = {};
  const res = py.globals.get('RES');
  const pyStems = res.get('stems');
  for (const nom of pyStems.keys()) {
    const a = pyStems.get(nom);
    const b = a.getBuffer('f32');
    stems[nom] = b.data.slice();
    b.release();
    a.destroy();
  }
  pyStems.destroy();
  res.destroy();
  return { mp3, stems, journal: JSON.parse(py.globals.get('JOURNAL')), secondes: secondesTotal };
}

// Lit un PDF numérique ou un MusicXML comme l'appli (projet.Projet.creer puis lire) : rend l'identifiant du projet.
// Une partition scannée (PDF ou image) est lue par homr seul si homr_page.installeHomr a été appelé (chantier 07h),
// sinon l'utilisateur est renvoyé vers l'appli locale. Un fichier MuseScore demande le programme MuseScore, qui ne
// tourne pas dans un navigateur (export MusicXML).
export async function lisPartition(py, nom, octets) {
  const ext = nom.toLowerCase().split('.').pop();
  if (['mscz', 'mscx'].includes(ext)) {
    throw new Error("Fichier MuseScore : exporte-le en MusicXML depuis MuseScore (Fichier > Exporter), ou lis-le avec l'appli locale.");
  }
  const image = ['png', 'jpg', 'jpeg', 'tif', 'tiff', 'bmp'].includes(ext);
  if (!['pdf', 'musicxml', 'xml', 'mxl'].includes(ext) && !(image && globalThis.chorusHomr)) {
    throw new Error(`Format non pris en charge : .${ext}`);
  }
  if (ext === 'pdf' || image) await chargePdf(py);
  py.globals.set('NOM', nom);
  py.globals.set('OCTETS', octets);
  py.globals.set('SCANS', !!globalThis.chorusHomr);
  const r = JSON.parse(await py.runPythonAsync(`
import json
from pathlib import Path
from moteur import lecture
def _scan(*a, **k):
    raise lecture.ErreurLecture("Partition scannée : la reconnaissance des scans (Audiveris) ne tourne pas dans "
                                "un navigateur. Lis-la avec l'appli Chorus ex machina sur ton ordinateur.")
if not SCANS:
    lecture.omr = _scan
projet.Projet.pages = lambda self: None  # images des pages : inutiles ici
projet.RACINE = Path('/travail/projets')
projet.RACINE.mkdir(parents=True, exist_ok=True)
P = projet.Projet.creer(NOM, bytes(OCTETS.to_py()))
P.lire()
json.dumps({'id': P.id, 'statut': P.etat['statut'], 'erreur': P.etat.get('erreur'), 'source': P.etat.get('source')})
`));
  if (r.statut !== 'pret') throw new Error(r.erreur ?? 'lecture échouée');
  return r;
}
