// espeak-ng compilé en WASM (paquet @echogarden/espeak-ng-emscripten) : même appel que paroles.espeak_api
// (espeak_TextToPhonemes, API, séparateur « _ »). Utilisable sous Node et dans le navigateur.
import EspeakModule from '@echogarden/espeak-ng-emscripten';

export const ESPEAK_VOIX = { fr: 'fr', de: 'de', it: 'it', es: 'es', en: 'en-us', 'en-gb': 'en', la: 'la', pt: 'pt', ja: 'ja' };

export async function chargeEspeak(options = {}) {
  const m = await EspeakModule(options);
  const w = new m.eSpeakNGWorker();
  let voix = null;
  // même découpage que paroles.espeak_api : propositions jointes, puis phonèmes séparés par « _ »
  return function espeakApi(mot, langue) {
    const v = ESPEAK_VOIX[langue] ?? langue;
    if (v !== voix) {
      w.set_voice(v, v);
      voix = v;
    }
    const brut = chaine(m, w.text_to_phonemes(mot, 1));
    const out = [];
    for (const morceau of brut.split(' | ').join(' ').split(/\s+/)) {
      for (let ph of morceau.split('_')) {
        ph = ph.replaceAll('ˈ', '').replaceAll('ˌ', '').replaceAll('-', '').trim();
        if (ph) out.push(ph);
      }
    }
    return out;
  };
}

const decodeur = new TextDecoder('utf-8');

// chaîne C (UTF-8, terminée par 0) rendue par le module : lue directement dans sa mémoire
function chaine(m, pointeur) {
  const p = typeof pointeur === 'number' ? pointeur : pointeur.ptr;
  const tas = m.HEAPU8;
  let fin = p;
  while (tas[fin] !== 0) fin++;
  return decodeur.decode(tas.subarray(p, fin));
}
