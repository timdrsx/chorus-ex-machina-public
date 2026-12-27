// Encodage des MP3 (LAME en WASM) : dans le Worker du moteur (encode), ou dans des Workers à part, plusieurs fichiers à la fois
// (encodeAPart) : l'assemblage des pistes d'un chant passait presque tout son temps ici, un fichier après l'autre, page figée.
// Même encodeur, mêmes octets dans les deux cas (site/essais/assemblage.mjs).
const BLOC = 4096;

// x : PCM int16 entrelacé -> MP3 à débit constant
export function encode(encodeur, x, sr, canaux, debit) {
  const n = x.length / canaux;
  encodeur.configure({ sampleRate: sr, channels: canaux, bitrate: debit });
  const voies = Array.from({ length: canaux }, () => new Float32Array(BLOC));
  const morceaux = [];
  let taille = 0;
  const garde = (m) => { morceaux.push(m.slice()); taille += m.length; };
  for (let i = 0; i < n; i += BLOC) {
    const l = Math.min(BLOC, n - i);
    for (let c = 0; c < canaux; c++) for (let k = 0; k < l; k++) voies[c][k] = x[(i + k) * canaux + c] / 32768;
    garde(encodeur.encode(voies.map((v) => v.subarray(0, l))));
  }
  garde(encodeur.finalize());
  const out = new Uint8Array(taille);
  let k = 0;
  for (const m of morceaux) { out.set(m, k); k += m.length; }
  return out;
}

// un cœur reste au moteur, qui mélange le fichier suivant
export const COMBIEN = Math.min(4, Math.max(1, (navigator.hardwareConcurrency || 2) - 1));
let ouvriers = [];

function embauche() {
  const o = { attente: new Map(), w: new Worker(new URL('./mp3_travail.mjs', import.meta.url), { type: 'module' }) };
  const rate = (e) => {  // tout ce qu'il faisait est rendu en échec
    console.warn('encodeur MP3', e?.message ?? e);
    ouvriers = ouvriers.filter((x) => x !== o);
    o.w.terminate();
    for (const ok of o.attente.values()) ok(null);
  };
  o.w.onerror = rate;
  o.w.onmessage = ({ data }) => {
    if (data.erreur) { rate(data.erreur); return; }
    o.attente.get(data.id)(data.mp3);
    o.attente.delete(data.id);
  };
  ouvriers.push(o);
  return o;
}

let suivant = 0;
export function encodeAPart(x, sr, canaux, debit) {
  return new Promise((ok) => {
    const libre = ouvriers.find((o) => !o.attente.size);
    const o = libre ?? (ouvriers.length < COMBIEN ? embauche() : ouvriers.reduce((a, b) => (b.attente.size < a.attente.size ? b : a)));
    const id = ++suivant;
    o.attente.set(id, ok);
    o.w.postMessage({ id, x, sr, canaux, debit }, [x.buffer]);
  });
}

export function ferme() {
  for (const o of ouvriers) { o.w.terminate(); for (const ok of o.attente.values()) ok(null); }
  ouvriers = [];
}
