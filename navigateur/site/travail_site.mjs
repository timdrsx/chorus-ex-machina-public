// Worker du site : le moteur de l'appli (Pyodide) sert les routes de l'appli locale (appli/api.py, par
// navigateur/py/site_web.py). La page (api.js) lui passe chaque requête que son Service Worker (sw.js) a
// interceptée ; il répond {statut, entetes, corps}, comme serveur.py.
//
// Messages : la page envoie {id, type: 'api', methode, chemin, contenu (type), corps (ArrayBuffer)} ; le Worker
// répond {id, statut, entetes, corps}. Pendant le démarrage : {type: 'etat', texte}, puis {type: 'pret'} ou
// {type: 'panne', texte}. Ensuite, {type: 'etat', texte} montre un long chargement (lecture des scans au premier
// scan), et un texte vide le cache. {id, type: 'scans'} : ce que coûte la lecture d'un scan (octets à télécharger).
import { chargePdf, copie, demarre } from './synthese.mjs';
import { prepareHomr, resteHomr, TAILLE_MODELES } from './homr_page.mjs';
import { Stockage } from './stockage.mjs';
import { peuDeMemoire } from './memoire_wasm.mjs';
import { COMBIEN, ferme } from './mp3_lot.mjs';

const q = new URLSearchParams(self.location.search);
// téléphone (iPhone et iPad compris, reconnus à leur mémoire) : méthode rapide par défaut (site_web._qualite_telephone)
const TELEPHONE = peuDeMemoire() || !!(navigator.userAgentData?.mobile || /Android|Mobi/.test(navigator.userAgent));
const dit = (texte) => postMessage({ type: 'etat', texte });
const signale = (ou) => (e) => console.error(ou, e?.errno !== undefined ? `ErrnoError ${e.errno}` : e, e?.stack ?? '');
const taches = new Set();
// mode chant (iPhone, site_web._moteur_neuf) : ce Worker chante puis mixe, sans la lecture des PDF ; la page en lance un
// ordinaire quand les pistes sont faites
const CHANT = q.has('chant');
let chantFini = false;
// où en est le chant et ce qu'il tient en mémoire : gardé par la page, pour savoir ce qui l'a fait tomber (api.js)
const contexte = {};  // projet et voix en cours
const trace = (x) => {
  if (CHANT) postMessage({ type: 'trace', trace: { ...x, ...contexte, python_mo: python_mo(), moteur_s: Math.round(performance.now() / 1000) } });
};
async function renouvelle(chant) {
  await stockage.synchronise();
  console.info(`Mémoire du moteur remplacé : Python ${python_mo()} Mo, onnxruntime ${stats?.memoire_wasm?.mo ?? 0} Mo`);
  postMessage({ type: 'renouvelle', chant });
  return new Promise(() => {});  // ce Worker n'a plus rien à faire : la page l'arrête
}
// Python arrêté net (erreur fatale de Pyodide : plus aucun appel n'aboutit) : la page le dit au lieu d'attendre sans fin
let mort = null;
const ARRET = "Le moteur du site s'est arrêté. Rechargez la page : ce qui était déjà fait est gardé.";
function verifieMort(e) {
  if (mort || !e?.pyodide_fatal_error) return;
  mort = e;
  postMessage({ type: 'mort', texte: ARRET });
  for (const id of enCours.keys()) postMessage({ id, ...erreurMoteur(ARRET, e) });
  enCours.clear();
}
const erreurMoteur = (detail, e) => ({ statut: 500, entetes: { 'content-type': 'application/json' },
  corps: new TextEncoder().encode(JSON.stringify({ detail, detail_technique: String(e?.message ?? e) })) });
const FILS = Number(q.get('fils') ?? 4);
// lecture des scans par homr : en WASM par défaut (chantier 07h : plus rapide et moitié moins de mémoire que WebGPU
// sur le portable de mesure, ~42 s par page) ; ?scans=webgpu pour essayer
const EP_SCANS = q.get('scans') ?? 'wasm';
let homr = null;
let homrStats = null;  // temps et téléchargement de homr (diagnostic, bancs)
let py = null;
let stats = null;  // moteur de synthèse (diagnostic, bancs)
let stockage = null;
const memoire = {};  // Mo de la mémoire de Python à chaque étape du démarrage (diagnostic)
const python_mo = () => (py ? Math.round(py._module.HEAPU8.length / 2 ** 20) : null);
let sert = null;

// appelé par Python (site_web.py)
self.chorusSite = {
  attends: (ms) => new Promise((ok) => setTimeout(ok, ms)),
  // pendant la lecture d'un scan : les requêtes en cours passent d'abord, dans la limite de ms. Une requête demande
  // plusieurs tours du Worker (envoi du fichier, stockage) ; à un tour par calcul de homr, l'examen d'un fichier
  // prenait 10 s sur le portable
  async laissePasser(ms) {
    const fin = performance.now() + ms;
    do await new Promise((ok) => setTimeout(ok, 0)); while (enCours.size && performance.now() < fin);
  },
  tache(f) {
    // lancée au tour suivant, hors de la pile de la requête qui l'a demandée : une tâche démarrée par callPromising
    // depuis un appel Python lui-même suspendable corrompt la mémoire de Pyodide à sa première suspension
    // (« memory access out of bounds », Pyodide 0.29, Chrome 158 ; reproduit dans un Worker minimal)
    const p = new Promise((ok) => setTimeout(ok, 0))
      .then(() => f.callPromising())
      .catch((e) => { console.error('tâche', e); verifieMort(e); })
      .finally(() => { f.destroy(); taches.delete(p);
        if (CHANT && !taches.size) postMessage({ type: 'trace', trace: null });
        if (chantFini && !taches.size) renouvelle(false).catch(signale('renouvelle'));
        else stockage.synchronise().catch(signale('synchronise')); });
    taches.add(p);
  },
  assure: (ident) => stockage.assure(ident),
  taille: (ident, ...sous) => stockage.taille(ident, ...sous),
  modeChant: CHANT,
  trace: (etape) => trace({ etape }),
  chante: (projet, voix) => Object.assign(contexte, { projet, voix }),
  tombee: q.has('tombee'),
  renouvelle,
  libereModeles: () => self.chorus.libere(),
  finChant: () => { chantFini = CHANT; },
  chargeStem: (ident, nom) => stockage.chargeStem(ident, nom),
  oublieStems: (ident) => stockage.oublieStems(ident),
  effacePhrases: (ident) => stockage.effacePhrases(ident),
  chargeStems: (ident) => stockage.chargeStems(ident),
  stemsFinis: (ident) => { stockage.stemsFinis(ident).catch(signale('stemsFinis')); },
  synchronise: () => stockage.synchronise(),
  peuDeMemoire,  // iPhone, iPad
  telephone: TELEPHONE,
  mp3Ensemble: Number(q.get('mp3') ?? COMBIEN),  // ?mp3=0 : l'un après l'autre, ici (site/essais/assemblage.mjs)
  fermeMp3: ferme,
  pistesFaites: (n) => postMessage({ type: 'pistes', n }),
  // premier scan (site_web._installe_scans) : partie JavaScript de homr, modèles téléchargés avec leur progression
  installeHomr() {
    homr ??= prepareHomr(py, { ep: EP_SCANS, fils: FILS, dit, precharge: true })
      .then((r) => { homrStats = r.stats; dit(''); return r; })
      .catch((e) => { homr = null; dit(''); throw e; });
    return homr;
  },
};

const pret = (async () => {
  // ?ht=wasm : flot de hauteur en WASM ; ?tampons=onnx : sans le recyclage des tampons WebGPU (essais, synthese.mjs)
  const m = await demarre({ ep: q.get('ep') ?? 'webgpu', fils: FILS, ht: q.get('ht') ?? 'auto',
                            tampons: q.get('tampons') ?? 'recycle',
                            graine: Number(q.get('graine') ?? 0), dit });
  py = m.py;
  self.chorus.trace = trace;
  stats = m.stats;
  memoire.moteur = python_mo();
  if (!CHANT) {
    dit('Chargement de la lecture des PDF…');
    await chargePdf(py);
  }
  memoire.pdf = python_mo();
  await copie(py, '/appli/api.py', '/travail/appli/api.py');
  await copie(py, '/py/site_web.py', '/travail/navigateur/py/site_web.py');
  dit('Ouverture des partitions enregistrées…');
  stockage = new Stockage(py);
  await stockage.ouvre();
  await py.runPythonAsync('import site_web\nsite_web.installe()');
  const S = py.pyimport('site_web');
  sert = S.sert;
  S.reprend.callPromising().catch(signale('reprise'));  // lectures et générations coupées par la fermeture de l'onglet
  // pendant un calcul long, l'OPFS suit (un onglet fermé reprend où il en était)
  setInterval(() => { if (taches.size) stockage.synchronise().catch(signale('synchronise')); }, 3000);
  postMessage({ type: 'pret', stats: { ...m.stats, peu_de_memoire: peuDeMemoire(), telephone: TELEPHONE,
    mp3_ensemble: peuDeMemoire() ? 1 : self.chorusSite.mp3Ensemble || 1 } });
})();
pret.catch((e) => postMessage({ type: 'panne', texte: String(e?.message ?? e), pile: String(e?.stack ?? '') }));

async function requete(m) {
  // après une génération en échec, ou pendant qu'elle tourne, ce moteur ne sait pas lire de partition
  if (CHANT && m.nom != null) {
    return { statut: 409, entetes: { 'content-type': 'application/json' }, corps: new TextEncoder().encode(JSON.stringify({ detail: taches.size
      ? 'Des pistes sont en cours de génération : attendez la fin pour déposer une autre partition.'
      : 'Rechargez la page, puis déposez à nouveau la partition.' })) };
  }
  let brut = null;
  let nom = null;
  let octets = null;
  if (m.nom != null) {  // fichier déposé, remis tel quel par la page (api.js, envoieFichier)
    nom = m.nom;
    octets = new Uint8Array(m.corps);
  } else if (m.corps && m.corps.byteLength) {
    if ((m.contenu ?? '').startsWith('multipart/form-data')) {
      const f = (await new Response(m.corps, { headers: { 'content-type': m.contenu } }).formData()).get('fichier');
      if (f && typeof f !== 'string') {
        nom = f.name;
        octets = new Uint8Array(await f.arrayBuffer());
      }
    } else brut = new Uint8Array(m.corps);
  }
  // undefined, pas null : Python reçoit None (null devient pyodide.ffi.JsNull)
  const r = await sert.callPromising(m.methode, m.chemin, brut ?? undefined, nom ?? undefined, octets ?? undefined);
  try {
    const entetes = r.get('entetes').toJs({ dict_converter: Object.fromEntries });
    const c = r.get('corps');
    const b = c.getBuffer('u8');
    const corps = b.data.slice();
    b.release();
    c.destroy();
    return { statut: r.get('statut'), entetes, corps };
  } finally { r.destroy(); }
}

const enCours = new Map();  // requêtes en cours (diagnostic)

onmessage = async ({ data: m }) => {
  if (m.type === 'diag') {  // diagnostic : ce que le moteur fait en ce moment
    let python = null;
    try {
      python = py?.runPython("import json, api; json.dumps({'lectures': list(api.LECTURES), "
        + "'verrou_lecture': api._verrou_lecture.locked(), 'travaux': list(api.TRAVAUX)})");
    } catch (e) { python = String(e); }
    postMessage({ id: m.id, diag: { stats, python_mo: python_mo(), memoire, taches: taches.size, stockage: stockage?.attente ?? 0,
      stockage_op: stockage?.depuis ? `${stockage.etape ?? '?'} depuis ${Math.round((Date.now() - stockage.depuis) / 1000)} s` : null, python,
      requetes: [...enCours.values()].map(([c, t]) => `${c} depuis ${Math.round((Date.now() - t) / 1000)} s`) } });
    return;
  }
  if (m.type === 'scans') {  // avant la lecture d'un scan : la page annonce le téléchargement qu'il demande
    let reste = TAILLE_MODELES;
    try { reste = await resteHomr(); } catch { /* pas de cache : tout est à télécharger */ }
    postMessage({ id: m.id, scans: { reste, taille: TAILLE_MODELES, ep: EP_SCANS, stats: homrStats } });
    return;
  }
  if (m.type === 'calcul') {  // carte graphique ou processeur (api.js, essaiVitesse) ; pendant un chant, rien ne change
    let fait = false;
    try {
      await pret;
      fait = stats.ep === m.ep || (!taches.size && !CHANT);
      if (fait) await self.chorus.choisit(m.ep);
    } catch (e) { fait = false; console.error('choix du calcul', e); }
    postMessage({ id: m.id, fait });
    return;
  }
  if (m.type !== 'api') return;
  if (mort) { postMessage({ id: m.id, ...erreurMoteur(ARRET, mort) }); return; }
  enCours.set(m.id, [`${m.methode} ${m.chemin}`, Date.now()]);
  let rep;
  try {
    await pret;
    rep = await requete(m);
  } catch (e) {
    console.error(e);
    verifieMort(e);
    rep = erreurMoteur("Le moteur du site a rencontré un problème inattendu. Rechargez la page (F5) ; si cela recommence, signalez-le.", e);
  }
  if (!enCours.has(m.id)) return;  // déjà répondu : Python s'est arrêté pendant la requête
  enCours.delete(m.id);
  postMessage({ id: m.id, ...rep }, [rep.corps.buffer]);
  stockage?.synchronise().catch(signale('synchronise'));
};
