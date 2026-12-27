// Worker de la page de mesure : les trois modèles qui font tout le temps du chant, sur 4,5 s de son, calculs courts et espacés
// pour ne pas figer l'appareil. ?ep=wasm (processeur, onnxruntime-web sans WebGPU) ou webgpu.
import { installeMemoire, memoirePartagee } from '/memoire_wasm.mjs';
import { gpuPic, installeRecyclage, vide } from '/tampons_gpu.mjs';
import { modeleLeger } from '/legers.mjs';

const EP = new URLSearchParams(location.search).get('ep');
const L = 384, V = 128, dit = (texte) => postMessage({ type: 'dit', texte }), dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
installeMemoire();
try {
  if (EP === 'webgpu') installeRecyclage();
  const ort = await import('/ort/' + (EP === 'wasm' ? 'ort.wasm.min.mjs' : 'ort.all.min.mjs'));
  const fils = Math.min(4, navigator.hardwareConcurrency || 4);
  ort.env.wasm.numThreads = fils; ort.env.wasm.wasmPaths = '/ort/';
  const moteur = () => fichier('moteur_' + EP).then((b) => b.arrayBuffer());
  if (EP === 'webgpu') {
    const a = await navigator.gpu.requestAdapter();
    if (!a) throw new Error('aucune carte graphique offerte par le navigateur');
    postMessage({ type: 'info', info: { carte: [a.info?.vendor, a.info?.architecture, a.info?.description].filter(Boolean).join(' '), f16: a.features.has('shader-f16') } });
  } else postMessage({ type: 'info', info: { fils } });
  const parts = await (await fetch('parties.json')).json();
  const cache = await caches.open('chorus-mesure').catch(() => null);
  const fichier = async (nom) => {
    const b = [];
    for (let i = 0; i < parts[nom]; i++) {
      const u = `/modeles/${nom}.${i}`;
      let r = await cache?.match(u);
      if (!r) {
        dit(`téléchargement de ${nom}, partie ${i + 1} sur ${parts[nom]}…`);
        r = await fetch(u);
        if (!r.ok) throw new Error(`${u} : ${r.status}`);
        await cache?.put(u, r.clone()).catch(() => {});
      }
      b.push(await r.blob());
    }
    return new Blob(b);
  };
  ort.env.wasm.wasmBinary = await moteur();
  let g = 1; const alea = () => { g = (g * 1103515245 + 12345) % 2147483648; return g / 2147483648; };
  const normal = (n, s = 1) => Float32Array.from({ length: n }, () => s * (alea() + alea() + alea() - 1.5) * 2);
  const T = (t, d, dims) => new ort.Tensor(t, d, dims), f = (n, v) => new Float32Array(n).fill(v), i64 = (n, v) => new BigInt64Array(n).fill(BigInt(v));
  const N = L / 8, M = L / 48;
  const e = { condition: T('float32', normal(L * 384, .3), [1, L, 384]), depth: T('float32', f(1, .6), []),
    '/diffusion/RandomNormalLike_output_0': T('float32', normal(128 * L), [1, 1, 128, L]),
    encoder_out: T('float32', normal(N * 384, .3), [1, N, 384]), ph_dur: T('int64', i64(N, 8), [1, N]), note_midi: T('float32', f(M, 60), [1, M]), note_dur: T('int64', i64(M, 48), [1, M]),
    pitch: T('float32', f(L, 60), [1, L]), expr: T('float32', f(L, 1), [1, L]), retake: T('bool', new Uint8Array(L).fill(1), [1, L]), spk_embed: T('float32', normal(L * 384, .1), [1, L, 384]),
    '/RandomUniformLike_output_0': T('float32', f(N, .5), [1, N]), '/pitch_predictor/RandomNormalLike_output_0': T('float32', normal(64 * L), [1, 1, 64, L]) };
  async function mesure(nom, s, x) {
    dit('mesure en cours…');
    const feeds = Object.fromEntries(s.inputNames.map((k) => [k, x[k]]));
    const lance = async () => { const r = Object.values(await s.run(feeds))[0]; if (EP === 'webgpu') vide(); return r; };
    postMessage({ type: 'debut', nom });
    await lance();  // le premier prépare les programmes de la carte graphique
    const t = [];
    for (let i = 0; i < 3; i++) {
      await dort(250);
      const a = performance.now(); await lance(); t.push((performance.now() - a) / 1000);
      if (t[0] > 8) break;
    }
    t.sort((a, b) => a - b);
    postMessage({ type: 'temps', nom, s: +t[t.length >> 1].toFixed(4) });
  }
  const ouvre = async (nom) => {
    const b = await fichier(nom);
    dit(`ouverture de ${nom}…`);
    postMessage({ type: 'debut', nom: 'ouvre ' + nom });
    const m = await modeleLeger(nom, async () => b), a = performance.now();
    const s = await ort.InferenceSession.create(m.graphe, { executionProviders: [EP], graphOptimizationLevel: 'all', externalData: m.externalData });
    postMessage({ type: 'temps', nom: 'ouvre ' + nom, s: +((performance.now() - a) / 1000).toFixed(2) });
    return s;
  };
  let s = await ouvre('hauteur');
  await mesure('hauteur', s, { ...e, steps: T('int64', i64(1, 10), []) }); await s.release();
  s = await ouvre('albus_diffusion');
  for (const n of [1, 5]) await mesure('diffusion ' + n, s, { ...e, steps: T('int64', i64(1, n), []) });
  await s.release(); if (EP === 'webgpu') vide();
  s = await ouvre('vocoder');
  for (const v of [V, 2 * V]) {  // morceaux de l'iPhone, puis deux fois plus longs : la marge de 64 trames y pèse moins
    const K = v + 64;
    await mesure('vocodeur ' + v, s, { mel: T('float32', normal(K * 128).map((x) => x - 5), [1, K, 128]), f0: T('float32', f(K, 220), [1, K]),
      '/generator/m_source/l_sin_gen/RandomUniform_output_0': T('float32', f(9, 0), [1, 1, 9]), '/generator/m_source/l_sin_gen/RandomNormalLike_output_0': T('float32', normal(K * 512 * 9), [1, K * 512, 9]) });
  }
  postMessage({ type: 'info', info: { onnx_mo: Math.round((memoirePartagee.memoire?.buffer.byteLength ?? 0) / 2 ** 20), gpu_mo: EP === 'webgpu' ? gpuPic() : 0, reduite: memoirePartagee.reduite } });
  postMessage({ type: 'fin' });
} catch (x) { postMessage({ type: 'erreur', texte: String(x?.stack ?? x) }); }
