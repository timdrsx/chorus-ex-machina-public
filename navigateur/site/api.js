// Aiguillage du site : l'interface de l'appli locale (app.js, inchangée) parle à /api/… ; ici, ces requêtes vont au
// moteur qui tourne dans un Worker de la page (travail_site.mjs), sans serveur de calcul.
//   - sw.js (Service Worker) intercepte chaque requête /api/… de la page (fetch, <img>, téléchargements) et la
//     passe ici ; on la confie au Worker et on rend sa réponse ;
//   - tant que le Service Worker ne tient pas la page et que le moteur démarre, fetch attend (app.js n'en sait rien) ;
//   - un seul onglet du site à la fois (verrou du navigateur) : deux moteurs écriraient les mêmes projets ;
//   - window.CHORUS_SITE dit à app.js ce que le site ne fait pas (MuseScore) et ce qu'il fait en plus.
'use strict';
(() => {
  const q = new URLSearchParams(location.search);
  // le Worker est à côté de ce script : /travail_site.mjs (serveur de développement), /chanter/… (site public)
  const ICI = document.currentScript?.src ?? location.href;
  window.CHORUS_SITE = {
    formats: '.pdf,.musicxml,.xml,.mxl,.png,.jpg,.jpeg,.tif,.tiff',
    formatsCorrige: '.musicxml,.xml,.mxl',
    conseilFormats: 'Le plus fiable : le fichier MusicXML (dans MuseScore, Finale, Sibelius… : Fichier > Exporter). '
      + 'Un PDF exporté par un logiciel de musique est lu exactement.',
    calculLocal: 'Tout se calcule dans ce navigateur : ta partition ne quitte pas ton appareil.',
    // lecture d'un scan dans la page (homr en WASM, chantier 07h) : ~42 s par page sur un portable ordinaire ;
    // valeur de départ, remplacée par la vitesse mesurée sur l'appareil (appli/web/attente.js)
    secondesParPage: 45,
    // textes du site à traduire (site/textes/<langue>.json) : alerte des scans
    textes: fetch(`/site/textes/${document.documentElement.lang || 'fr'}.json`).then((r) => r.json()).catch(() => null),
  };

  const bandeau = document.createElement('div');
  bandeau.id = 'moteur-etat';
  bandeau.setAttribute('role', 'status');
  bandeau.style.cssText = 'position:fixed;left:50%;bottom:1rem;transform:translateX(-50%);z-index:50;padding:.5rem 1rem;'
    + 'border-radius:.5rem;background:var(--carte,#fff);box-shadow:0 2px 10px rgba(0,0,0,.2);font-size:.9rem';
  const dit = (t) => {
    if (!t) { bandeau.remove(); return; }  // texte vide : le long chargement est fini
    bandeau.textContent = t;
    if (!bandeau.isConnected && document.body) document.body.append(bandeau);  // api.js est chargé avec defer
  };
  dit('Démarrage du moteur…');

  let resoudPret;
  let rejettePret;
  let moteurPret;
  const attendMoteur = () => { moteurPret = new Promise((ok, non) => { resoudPret = ok; rejettePret = non; }); };
  attendMoteur();
  const attente = new Map();
  let suivant = 0;
  let w = null;

  // Trace du chant sur iPhone (travail_site.mjs) : iOS ferme la page sans prévenir ni laisser d'erreur. La dernière trace dit à
  // l'ouverture suivante si la page est tombée (elle n'a pas été quittée) et où ; si c'était avec la carte graphique,
  // ce chant finit sur le processeur : plus lent, moitié moins de mémoire. Le suivant réessaie la carte graphique.
  const TRACE = 'chorus-trace', PROCESSEUR = 'chorus-chant-processeur-3', CHUTES = 'chorus-chutes';
  const memo = (cle, x) => {
    try {
      if (x === undefined) return JSON.parse(localStorage.getItem(cle));
      if (x === null) localStorage.removeItem(cle); else localStorage.setItem(cle, JSON.stringify(x));
    } catch { /* stockage refusé */ }
    return null;
  };
  const tombee = memo(TRACE);
  memo(TRACE, null);
  if (tombee?.calcul === 'webgpu') memo(PROCESSEUR, 1);
  if (tombee) memo(CHUTES, [...(memo(CHUTES) ?? []), tombee].slice(-5));
  // rouverte dans les dix minutes : le temps écoulé affiché compte depuis la demande (site_web.reprend_generation)
  const deSuite = !!tombee && Date.now() - Date.parse(tombee.quand) < 600_000;
  let calcul = null;
  function noteTrace(t) {
    if (t) calcul = t.calcul ?? calcul;
    memo(TRACE, t && { ...t, calcul, quand: new Date().toISOString() });
  }
  addEventListener('pagehide', () => memo(TRACE, null));
  // chutes de la page pendant le chant de ce projet, gardées jusqu'à la génération suivante
  window.CHORUS_SITE.trace = (projet) => (memo(CHUTES) ?? []).filter((t) => t.projet === projet)
    .map((t) => `La page est tombée : ${JSON.stringify(t)}`).join('\n') || null;
  window.CHORUS_SITE.nouveauChant = () => { memo(CHUTES, null); memo(PROCESSEUR, null); };

  async function demarreMoteur() {
    // site public (site/assemble.mjs) : pret() de site/web/site.mjs d'abord (fichiers lourds en cache, avec
    // progression) ; window.CHORUS_AVANT_MOTEUR est posé par la page /chanter/
    if (window.CHORUS_AVANT_MOTEUR) {
      dit('Préparation du site…');
      try { await window.CHORUS_AVANT_MOTEUR(); } catch (e) { rejettePret(e); return undefined; }
    }
    if (!navigator.locks) return lanceWorker();
    await new Promise((ok) => {
      navigator.locks.request('chorus-moteur', { ifAvailable: true }, (verrou) => {
        if (!verrou) {
          rejettePret(new Error('Chorus ex machina est déjà ouvert dans un autre onglet de ce navigateur : '
            + 'ferme cet onglet et continue dans l\'autre.'));
          ok();
          return undefined;
        }
        lanceWorker();
        ok();
        return new Promise(() => {});  // gardé tant que la page vit
      });
    });
  }

  // iPhone : le chant et le mixage se font chacun dans un Worker neuf (site_web._moteur_neuf), l'ancien rend sa mémoire.
  // Les lectures (GET) restées sans réponse sont redemandées au nouveau ; un envoi ne l'est pas, il a pu être fait.
  async function renouvelle(chant) {
    w.terminate();
    w = null;
    attendMoteur();
    moteurPret.catch((e) => dit(e.message));
    const restes = [...attente.values()];
    attente.clear();
    for (const { m, ok } of restes) {
      if (m.methode === 'GET') moteurPret.then(() => auMoteur(m)).then(ok, (e) => ok(enPanne(e)));
      else ok(m.type === 'api' ? enPanne(new Error('Le moteur du site redémarrait : réessaie.')) : {});
    }
    await new Promise((ok) => setTimeout(ok, 1000));  // le temps que Safari rende la mémoire de l'ancien
    lanceWorker(chant);
  }

  function lanceWorker(chant = false) {
    const requete = new URLSearchParams(location.search);
    if (chant) requete.set('chant', '1');
    if (chant && memo(PROCESSEUR)) requete.set('ep', 'wasm');
    if (deSuite) requete.set('tombee', '1');
    calcul = null;
    w = new Worker(`${new URL('travail_site.mjs', ICI).pathname}?${requete}`, { type: 'module' });
    w.onmessage = ({ data: m }) => {
      if (m.type === 'etat') return dit(m.texte);
      if (m.type === 'pret') { window.CHORUS_SITE.stats = m.stats; bandeau.remove(); resoudPret(); return undefined; }
      if (m.type === 'renouvelle') { renouvelle(m.chant); return undefined; }
      if (m.type === 'trace') { noteTrace(m.trace); return undefined; }
      if (m.type === 'mort') { dit(m.texte); return undefined; }  // Python arrêté : rien n'aboutira avant un rechargement
      if (m.type === 'panne') { rejettePret(new Error(m.texte)); return undefined; }
      // pistes faites (compteur anonyme du site public, chantier 07c : il ne reçoit que ce nombre)
      if (m.type === 'pistes') { dispatchEvent(new CustomEvent('chorus:pistes', { detail: { n: m.n } })); return undefined; }
      const p = attente.get(m.id);
      attente.delete(m.id);
      p?.ok(m);
      return undefined;
    };
    w.onerror = (e) => rejettePret(new Error(e.message ?? 'Le moteur du site s\'est arrêté.'));
  }

  function auMoteur(m) {
    return new Promise((ok) => {
      const id = ++suivant;
      attente.set(id, { m: { ...m, type: 'api' }, ok });
      const corps = m.corps ?? null;
      w.postMessage({ id, type: 'api', methode: m.methode, chemin: m.chemin, contenu: m.contenu, nom: m.nom, corps },
        corps ? [corps] : []);
    });
  }

  // diagnostic (console, bancs) : requêtes en cours, file du stockage, lectures et verrous de Python
  window.CHORUS_SITE.diag = () => new Promise((ok) => {
    if (!w) { ok(null); return; }  // moteur en cours de remplacement
    const id = ++suivant;
    attente.set(id, { m: {}, ok: (m) => ok(m.diag ?? null) });
    w.postMessage({ id, type: 'diag' });
  });
  // avant la lecture d'un scan : octets de la lecture des scans encore à télécharger ({reste, taille})
  window.CHORUS_SITE.scans = async () => {
    await moteurPret;
    return new Promise((ok) => {
      const id = ++suivant;
      attente.set(id, { m: {}, ok: (m) => ok(m.scans) });
      w.postMessage({ id, type: 'scans' });
    });
  };

  const enPanne = (e) => ({ statut: 503, entetes: { 'content-type': 'application/json' },
                            corps: new TextEncoder().encode(JSON.stringify({ detail: e.message })) });

  // requêtes interceptées par sw.js
  navigator.serviceWorker.addEventListener('message', async (e) => {
    if (e.data?.chorus !== 'api') return;
    const port = e.ports[0];
    let r;
    try {
      await moteurPret;
      const u = new URL(e.data.url);
      r = await auMoteur({ ...e.data, chemin: decodeURIComponent(u.pathname) });
    } catch (err) {
      r = enPanne(err);
    }
    port.postMessage(r, r.corps?.buffer ? [r.corps.buffer] : []);
  });
  navigator.serviceWorker.startMessages();

  const swPret = (async () => {
    // mêmes options que site/web/site.mjs : des options différentes relancent une mise à jour du Service Worker, qui
    // échoue hors ligne et fait rejeter register() (chantier 07b : toutes les requêtes /api/ échouaient hors ligne) ;
    // et hors ligne, un Service Worker déjà aux commandes suffit
    try {
      await navigator.serviceWorker.register('/sw.js', { scope: '/', updateViaCache: 'none' });
    } catch (e) {
      if (!navigator.serviceWorker.controller) throw e;
      console.warn('Service Worker non mis à jour (hors ligne ?)', e);
    }
    await navigator.serviceWorker.ready;
    if (!navigator.serviceWorker.controller) {
      await new Promise((ok) => navigator.serviceWorker.addEventListener('controllerchange', ok, { once: true }));
    }
  })();

  // Fichier déposé : remis au moteur sans passer par le Service Worker. Safari (iPhone, iPad, Mac) y vide le corps d'un
  // envoi FormData qui contient un fichier : le moteur ne recevait rien (« La demande envoyée à l'appli est incomplète »).
  async function envoieFichier(u, o) {
    const f = o.body.get('fichier');
    const corps = f instanceof File ? await f.arrayBuffer() : null;
    let r;
    try {
      await moteurPret;
      r = await auMoteur({ methode: o.method ?? 'POST', corps, nom: corps ? f.name : null,
                           chemin: decodeURIComponent(new URL(u, location.href).pathname) });
    } catch (e) {
      r = enPanne(e);
    }
    return new Response(r.corps, { status: r.statut, headers: r.entetes });
  }

  // fetch d'app.js : attend que le Service Worker tienne la page (sinon /api/… partirait vers le serveur de fichiers)
  const fetchOrigine = window.fetch.bind(window);
  window.fetch = async (u, o) => {
    if (!String(u instanceof Request ? u.url : u).includes('/api/')) return fetchOrigine(u, o);
    if (o?.body instanceof FormData) return envoieFichier(u, o);
    await swPret;
    try {
      return await fetchOrigine(u, o);
    } catch (e) {
      // une lecture (GET) qui n'a pas abouti est refaite une fois : Chrome peut arrêter puis relancer le Service
      // Worker pendant une requête ; un envoi (POST, PUT, DELETE) ne l'est pas, il pourrait passer deux fois
      if ((o?.method ?? (u instanceof Request ? u.method : 'GET')).toUpperCase() !== 'GET') throw e;
      console.warn('requête refaite', String(u), e);
      return fetchOrigine(u, o);
    }
  };

  // Durée annoncée avant de chanter (chantier 07b) : comptes de GET /api/projets/<id>/estimation (api.estimation :
  // phrases à chanter, secondes chantées, musique × fichiers à mixer) et coefficients par moteur, étalonnés sur des
  // générations mesurées (site/essais/duree_chant.mjs puis etalonne_duree.mjs ; rapport 07b-hors-ligne-wasm.md).
  // La qualité (pas de diffusion) multiplie la part chantée (phrases et secondes chantées) : hypothèse, toutes les
  // mesures sont en qualité standard (20 pas).
  // WebGPU (2026-12-08, portable, 10 générations de 7 chants du réglage) : écart moyen 15 %, pire 39 %, en
  // validation croisée par chant.
  // WASM (2026-12-10, même portable calme, Chrome sans adaptateur WebGPU, 5 générations de 4 chants dont une seule
  // voix chantée ; rapport 07-beta.md) : écart moyen 4 %, pire 9 %, en validation croisée. ~1,7 s de calcul par
  // seconde chantée, 2,6 fois WebGPU (« Nada » 158 s contre 61 s), comme le chantier 04b (1,19 × le temps réel).
  // La mesure du 2026-12-09 (« Nada » 2 582 s, 32 fois le temps chanté) n'a pas été reproduite : portable chargé.
  const COEFS = {
    webgpu: { fixe: 47.7, phrase: 0.907, chante: 0, mixage: 0.0598 },
    wasm: { fixe: 0, phrase: 0.931, chante: 1.74, mixage: 0 },
  };
  // sans WebGPU (navigateur, carte graphique ou pilote), le moteur chante en WASM sur le processeur : plus lent
  window.CHORUS_SITE.lenteur = () => {
    const s = window.CHORUS_SITE.stats;
    if (!s || s.ep !== 'wasm') return null;
    return s.ep_demande === 'webgpu'
      ? 'Ce navigateur n\'offre pas WebGPU : le chant se calcule sur le processeur, '
        + 'plusieurs fois plus lentement. '
        + 'Chrome ou Edge à jour, sur un ordinateur avec une carte graphique, vont plus vite.'
      : 'Le chant se calcule sur le processeur (WASM), plus lentement qu\'avec WebGPU.';
  };
  window.CHORUS_SITE.estimeGeneration = (c) => {
    const s = window.CHORUS_SITE.stats;
    if (!c || !s) return null;
    const ep = s.ep === 'webgpu' ? 'webgpu' : 'wasm';
    const k = COEFS[ep];
    const qualite = (c.qualite || 20) / 20;
    const secondes = (c.lignes ? k.fixe + qualite * (k.phrase * c.phrases + k.chante * c.secondes_chantees) : 2)
      + k.mixage * c.duree_musique * c.fichiers;
    const min = secondes / 60;
    const duree = min < 1.5 ? 'moins de 2 min' : min < 10 ? `environ ${Math.round(min)} min`
      : min < 60 ? `environ ${Math.round(min / 5) * 5} min` : `environ ${Math.floor(min / 60)} h ${String(Math.round(min % 60 / 5) * 5).padStart(2, '0')}`;
    const repris = c.lignes_reprises ? ` (${c.lignes_reprises} déjà chantée${c.lignes_reprises > 1 ? 's' : ''}, reprise${c.lignes_reprises > 1 ? 's' : ''})` : '';
    const lent = ep === 'wasm' ? ` — ${window.CHORUS_SITE.lenteur().replace(/\.$/, '')}` : '';
    return { secondes: Math.round(secondes), ep, lent: ep === 'wasm', duree,
             texte: `Durée estimée : ${duree} pour ${c.lignes} ligne${c.lignes > 1 ? 's' : ''} à chanter${repris}${lent}.` };
  };

  demarreMoteur();
  moteurPret.catch((e) => dit(e.message));
  window.CHORUS_SITE.pret = moteurPret;
  if (q.get('ep')) window.CHORUS_SITE.ep = q.get('ep');
})();
