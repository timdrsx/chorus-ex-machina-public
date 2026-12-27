// Worker d'un encodeur MP3 (mp3_lot.mjs)
import { createMp3Encoder } from '/node_modules/wasm-media-encoders/dist/esnext/index.mjs';
import { encode } from './mp3_lot.mjs';

const encodeur = createMp3Encoder();
onmessage = async ({ data: { id, x, sr, canaux, debit } }) => {
  try {
    const mp3 = encode(await encodeur, x, sr, canaux, debit);
    postMessage({ id, mp3 }, [mp3.buffer]);
  } catch (e) { postMessage({ erreur: String(e?.message ?? e) }); }
};
