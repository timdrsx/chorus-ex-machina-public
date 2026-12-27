// Essai de vitesse de l'appareil (rapport 31) : une passe de diffusion et l'étape finale du chant (vocodeur), sur 3 s de son.
// Lancé par la page (api.js) dans un Worker à part, une fois par calcul (?ep=wasm, puis webgpu), et arrêté ensuite : ce qu'il prend
// en mémoire est rendu. Rend {pass, base, final} en secondes de calcul par seconde chantée.
// ?limite=<pass du processeur> : une carte graphique déjà plus lente à la première étape n'est pas essayée plus loin.
import { modeleLeger, reponseModele } from './synthese.mjs';
import { installeRecyclage, vide } from './tampons_gpu.mjs';

const q = new URLSearchParams(location.search);
const EP = q.get('ep');
const LIMITE = Number(q.get('limite') ?? 0);
const L = 256, SECONDES = L * 512 / 44100;
const stats = { depuis_cache: {} };
try {
  const ort = await import('/node_modules/onnxruntime-web/dist/ort.all.min.mjs');
  ort.env.wasm.numThreads = Number(q.get('fils') ?? 4);
  ort.env.wasm.wasmPaths = '/node_modules/onnxruntime-web/dist/';
  if (EP === 'webgpu') {
    installeRecyclage();
    if (!await navigator.gpu?.requestAdapter()) throw new Error('aucune carte graphique');
  }
  const { diffusion } = await fetch('/livraisons/modeles/web/voix.json').then((r) => r.json())
    .then((v) => ({ diffusion: `${v.albus ?? 'albus'}_diffusion` }));
  let g = 1;
  const alea = () => { g = (g * 1103515245 + 12345) % 2147483648; return g / 2147483648; };
  const normal = (n, s = 1, m = 0) => Float32Array.from({ length: n }, () => m + s * (alea() + alea() + alea() - 1.5) * 2);
  const T = (d, dims, t = 'float32') => new ort.Tensor(t, d, dims);
  const ouvre = async (nom, graphe) => {
    const m = await modeleLeger(nom, async () => (await reponseModele(nom + '.onnx', stats)).blob(), graphe);
    if (!m) throw new Error(`modèle absent : ${nom}`);
    return ort.InferenceSession.create(m.graphe, { executionProviders: [EP], graphOptimizationLevel: 'all', externalData: m.externalData });
  };
  // le premier calcul prépare les programmes de la carte graphique : hors du compte ; ensuite, le meilleur de trois
  const mesure = async (s, x, n = 3) => {
    let mieux = Infinity;
    for (let i = 0; i <= n; i++) {
      const t = performance.now();
      const r = Object.values(await s.run(x))[0];
      await r.getData?.();
      if (EP === 'webgpu') vide(0);
      if (i) mieux = Math.min(mieux, (performance.now() - t) / 1000);
      await new Promise((ok) => setTimeout(ok, 50));
    }
    return mieux / SECONDES;
  };
  const d = await ouvre(diffusion, 'rapide');
  const x = { condition: T(normal(L * 384, .3), [1, L, 384]), depth: T(Float32Array.of(.6), []),
    '/diffusion/RandomNormalLike_output_0': T(normal(128 * L), [1, 1, 128, L]) };
  const passes = (n) => mesure(d, { ...x, steps: T(BigInt64Array.of(BigInt(n)), [], 'int64') });
  const un = await passes(1);
  const quatre = await passes(4);
  const pass = Math.max(1e-4, (quatre - un) / 3);
  const base = Math.max(0, un - pass);
  await d.release();
  let final = null;
  if (!LIMITE || pass < LIMITE) {
    const v = await ouvre('vocoder');
    final = await mesure(v, { mel: T(normal(L * 128, 1, -5), [1, L, 128]), f0: T(new Float32Array(L).fill(220), [1, L]),
      '/generator/m_source/l_sin_gen/RandomUniform_output_0': T(new Float32Array(9), [1, 1, 9]),
      '/generator/m_source/l_sin_gen/RandomNormalLike_output_0': T(normal(L * 512 * 9), [1, L * 512, 9]) });
  }
  postMessage({ pass, base, final });
} catch (e) { postMessage({ erreur: String(e?.message ?? e) }); }
