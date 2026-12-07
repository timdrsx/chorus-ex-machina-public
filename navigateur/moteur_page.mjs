// Le moteur vu de la page : dans un Web Worker (travail.mjs, par défaut : la page reste fluide), ou dans la page
// elle-même (?worker=0, pour comparer). Même interface dans les deux cas.
import { chargeProjet, chante, demarre, lisPartition, nomsLignes } from './synthese.mjs';

export function moteurWorker({ etat, progres }) {
  const w = new Worker(new URL('./travail.mjs' + location.search, import.meta.url), { type: 'module' });
  const attente = new Map();
  let suivant = 0;
  w.onmessage = ({ data: m }) => {
    if (m.type === 'etat') return etat(m.texte);
    if (m.type === 'progres') return progres.f?.(m.nom, m.i, m.n);
    const p = attente.get(m.id);
    attente.delete(m.id);
    if (m.ok) p.ok(m);
    else p.non(Object.assign(new Error(m.erreur), { pile: m.pile }));
  };
  w.onerror = (e) => { for (const p of attente.values()) p.non(new Error(e.message ?? 'Worker arrêté')); attente.clear(); };
  const appel = (type, args = {}, transfert = []) => new Promise((ok, non) => {
    const id = ++suivant;
    attente.set(id, { ok, non });
    w.postMessage({ id, type, ...args }, transfert);
  });
  let stats = null;
  return {
    get stats() { return stats; },
    async demarre(options) { stats = (await appel('demarre', { options })).stats; },
    async projet(source, projet) { await appel('projet', { source, projet }); },
    async lis(nom, octets) { return (await appel('lis', { nom, octets }, [octets.buffer])).lu; },
    async lignes(projet) { return (await appel('lignes', { projet })).noms; },
    async chante(projet) { const m = await appel('chante', { projet }); stats = m.stats; return m.r; },
  };
}

export function moteurPage({ etat, progres }) {
  let m = null;
  return {
    get stats() { return m?.stats; },
    async demarre(options) { m ??= await demarre({ ...options, dit: etat }); },
    async projet(source, projet) { await chargeProjet(m.py, source, projet); },
    async lis(nom, octets) { return lisPartition(m.py, nom, octets); },
    async lignes(projet) { return nomsLignes(m.py, projet); },
    async chante(projet) { return chante(m.py, projet, { progres: (nom, i, n) => progres.f?.(nom, i, n) }); },
  };
}
