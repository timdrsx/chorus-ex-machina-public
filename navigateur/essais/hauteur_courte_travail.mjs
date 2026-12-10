// Worker de navigateur/essais/hauteur_courte.mjs : le modèle de hauteur du site (hauteur.onnx) sous onnxruntime-web,
// une phrase juste, une phrase dont le tirage de « /pre » est trop court (4 phonèmes : l'échec du chantier 07b),
// puis de nouveau des phrases justes, dans la même session ou une session refaite. Chaque étape est annoncée avant
// d'être lancée : la page voit où le Worker s'arrête, et un « ping » dit si son fil répond encore.
import { installeRecyclage, vide } from '/tampons_gpu.mjs';

const q = new URLSearchParams(self.location.search);
const EP = q.get('ep') ?? 'webgpu';
const RECYCLE = q.get('tampons') !== 'onnx' && EP === 'webgpu';
const APRES = q.get('apres') ?? 'meme';  // meme : même session ; recree : session rendue et refaite après l'erreur
const TIRAGE_COURT = Number(q.get('tirage') ?? 4);  // longueur du tirage de « /pre » de la phrase fautive
const dit = (m) => postMessage(m);
onmessage = ({ data }) => { if (data === 'ping') dit({ pong: performance.now() }); };

function entrees(ort, phonemes, tirage, n = 80) {
  const t = (type, data, dims) => new ort.Tensor(type, data, dims);
  const f = (k, v) => Float32Array.from({ length: k }, () => v);
  const durs = BigInt64Array.from({ length: phonemes }, (_, i) => BigInt(i < phonemes - 1 ? Math.floor(n / phonemes)
    : n - Math.floor(n / phonemes) * (phonemes - 1)));
  return {
    encoder_out: t('float32', Float32Array.from({ length: phonemes * 384 }, (_, i) => Math.sin(i)), [1, phonemes, 384]),
    ph_dur: t('int64', durs, [1, phonemes]),
    note_midi: t('float32', Float32Array.from([57, 59]), [1, 2]),
    note_dur: t('int64', BigInt64Array.from([BigInt(n / 2), BigInt(n / 2)]), [1, 2]),
    pitch: t('float32', f(n, 57), [1, n]),
    expr: t('float32', f(n, 1), [1, n]),
    retake: t('bool', Uint8Array.from({ length: n }, () => 1), [1, n]),
    spk_embed: t('float32', f(n * 384, 0), [1, n, 384]),
    steps: t('int64', BigInt64Array.from([10n]), []),
    '/RandomUniformLike_output_0': t('float32', f(tirage, 0.5), [1, tirage]),
    '/pitch_predictor/RandomNormalLike_output_0': t('float32', f(64 * n, 0.1), [1, 1, 64, n]),
  };
}

(async () => {
  const ort = await import('/node_modules/onnxruntime-web/dist/ort.all.min.mjs');
  ort.env.wasm.numThreads = 4;
  ort.env.wasm.wasmPaths = '/node_modules/onnxruntime-web/dist/';
  if (RECYCLE) installeRecyclage();
  const octets = new Uint8Array(await (await fetch('/livraisons/modeles/web/hauteur.onnx')).arrayBuffer());
  const ouvre = () => ort.InferenceSession.create(octets, {
    executionProviders: EP === 'webgpu' ? ['webgpu', 'wasm'] : ['wasm'], graphOptimizationLevel: 'all' });
  let s = await ouvre();
  const lance = async (nom, phonemes, tirage) => {
    dit({ etape: nom, debut: true });
    const t = performance.now();
    try {
      const r = await s.run(entrees(ort, phonemes, tirage));
      dit({ etape: nom, ok: true, ms: Math.round(performance.now() - t), dims: r.pitch_pred.dims });
    } catch (e) {
      dit({ etape: nom, ok: false, ms: Math.round(performance.now() - t), erreur: String(e?.message ?? e).slice(0, 300) });
    } finally {
      if (RECYCLE) vide();
    }
  };
  await lance('juste 1', 8, 8);
  await lance('fautive', 4, TIRAGE_COURT);
  if (APRES === 'recree') {
    dit({ etape: 'session refaite', debut: true });
    await s.release();
    s = await ouvre();
    dit({ etape: 'session refaite', ok: true });
  }
  await lance('juste 2', 8, 8);
  await lance('juste 3', 12, 12);
  dit({ fini: true });
})().catch((e) => dit({ panne: String(e?.stack ?? e) }));
