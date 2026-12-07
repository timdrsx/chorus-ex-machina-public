// Web Worker du prototype : tout le calcul (Pyodide, onnxruntime-web, espeak-ng, LAME) tourne ici, hors du fil de la
// page, qui reste fluide. Protocole : la page envoie {id, type, ...} ; le Worker répond {id, ok, ...} ou
// {id, ok: false, erreur}, et envoie en cours de route {type: 'etat', texte} et {type: 'progres', nom, i, n}.
import { chargeProjet, chante, demarre, lisPartition, nomsLignes } from './synthese.mjs';

let moteur = null;

const ACTIONS = {
  async demarre(m) {
    moteur ??= await demarre({ ...m.options, dit: (texte) => postMessage({ type: 'etat', texte }) });
    return { stats: moteur.stats };
  },
  async projet(m) {
    await chargeProjet(moteur.py, m.source, m.projet);
    return {};
  },
  async lis(m) {
    return { lu: await lisPartition(moteur.py, m.nom, m.octets) };
  },
  async lignes(m) {
    return { noms: nomsLignes(moteur.py, m.projet) };
  },
  async chante(m) {
    const r = await chante(moteur.py, m.projet, { progres: (nom, i, n) => postMessage({ type: 'progres', nom, i, n }) });
    const transfert = [...Object.values(r.stems).map((a) => a.buffer), ...r.mp3.map((f) => f.octets.buffer)];
    return { r, stats: moteur.stats, transfert };
  },
};

onmessage = async ({ data: m }) => {
  try {
    const { transfert = [], ...rep } = await ACTIONS[m.type](m);
    postMessage({ id: m.id, ok: true, ...rep }, transfert);
  } catch (e) {
    postMessage({ id: m.id, ok: false, erreur: String(e && e.message || e), pile: String(e && e.stack || '') });
  }
};
