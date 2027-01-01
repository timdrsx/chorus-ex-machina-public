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
    calculLocal: 'Tout se calcule dans ce navigateur : ta partition ne quitte ton appareil que si tu crées un lien pour la partager.',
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
  // l'ouverture suivante si la page est tombée (elle n'a pas été quittée) et où. Jamais de secours sur le processeur : sur un
  // téléphone, plus de 30 min et un appareil brûlant (iPhone 17) ; le chant reprend à la phrase en cours, une fois.
  const TRACE = 'chorus-trace', CHUTES = 'chorus-chutes';
  const memo = (cle, x) => {
    try {
      if (x === undefined) return JSON.parse(localStorage.getItem(cle));
      if (x === null) localStorage.removeItem(cle); else localStorage.setItem(cle, JSON.stringify(x));
    } catch { /* stockage refusé */ }
    return null;
  };
  const tombee = memo(TRACE);
  memo(TRACE, null);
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
  // durée annoncée au départ : gardée pour la page rouverte pendant le chant (moteur neuf de l'iPhone, page tombée)
  const ESTIMATION = 'chorus-estimation';
  window.CHORUS_SITE.estimation = (projet) => { const e = memo(ESTIMATION); return e?.id === projet ? e : null; };
  window.CHORUS_SITE.nouveauChant = (estimation) => {
    memo(CHUTES, null);
    memo(ESTIMATION, estimation);
    chrono = estimation ? { ...estimation, debut: Date.now() } : null;
  };

  async function demarreMoteur() {
    // site public (site/assemble.mjs) : pret() de site/web/site.mjs d'abord (fichiers lourds en cache, avec
    // progression) ; window.CHORUS_AVANT_MOTEUR est posé par la page /chanter/
    if (window.CHORUS_AVANT_MOTEUR) {
      dit('Préparation du site…');
      try { await window.CHORUS_AVANT_MOTEUR(); } catch (e) { rejettePret(e); return undefined; }
    }
    if (!navigator.locks) return lanceWorker();
    // page neuve du chant : l'ancienne peut tenir le verrou un instant de plus
    for (let i = 0; suiteDuChant && i < 20 && (await navigator.locks.query()).held.some((v) => v.name === 'chorus-moteur'); i++) {
      await new Promise((ok) => setTimeout(ok, 500));
    }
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

  // iPhone : le chant part d'une page neuve (rapport 29). Remplacer seulement le Worker faisait tomber la page 6 à 8 s plus tard :
  // la mémoire de la lecture n'était pas encore rendue. /neuve/ fait changer de processus, puis cette page se rouvre et lance
  // directement le moteur du chant, sans celui de la lecture. Le reste passe par l'OPFS (suite.txt, site_web._moteur_neuf).
  const CHANT = 'chorus-chant';
  const enChant = memo(CHANT);
  const suiteDuChant = !!enChant && Date.now() - enChant.quand < 600_000;
  function pageNeuve() {
    w.terminate();
    w = null;
    attendMoteur();
    moteurPret.catch(() => {});
    dit('Préparation du chant…');
    const hash = location.hash.replace(/\/3$/, '/4');  // la page des pistes, si l'appli n'y était pas encore passée
    memo(CHANT, { quand: Date.now(), url: location.pathname + location.search + hash, chrono });
    location.replace('/neuve/');
  }

  // iPhone : le chant et le mixage se font dans un moteur neuf (site_web._moteur_neuf), puis un moteur ordinaire reprend.
  // Les lectures (GET) restées sans réponse sont redemandées au nouveau ; un envoi ne l'est pas, il a pu être fait.
  async function renouvelle(chant) {
    if (chant && new URL(ICI).pathname.startsWith('/chanter/')) return pageNeuve();  // pas sur le serveur de développement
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
    await new Promise((ok) => setTimeout(ok, 3000));  // Safari rend la mémoire de l'ancien avec retard
    lanceWorker(chant);
    return undefined;
  }

  function lanceWorker(chant = suiteDuChant && !!memo(CHANT)) {
    memo(CHANT, null);  // page tombée ensuite : la suivante s'ouvre comme d'habitude
    const requete = new URLSearchParams(location.search);
    // iPad qui se présente comme un Mac : un Worker ne voit pas l'écran tactile (memoire_wasm.mjs)
    if (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1) requete.set('ios', 1);
    if (chant) requete.set('chant', '1');
    if (!q.get('ep') && vitesse?.ep) requete.set('ep', vitesse.ep);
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
      if (m.type === 'pistes') { apprend(); dispatchEvent(new CustomEvent('chorus:pistes', { detail: { n: m.n } })); return undefined; }
      const p = attente.get(m.id);
      attente.delete(m.id);
      p?.ok(m);
      return undefined;
    };
    w.onerror = (e) => rejettePret(new Error(e.message ?? 'Le moteur du site s\'est arrêté.'));
  }

  // ---- essai de vitesse (rapport 31) : carte graphique ou processeur, le plus rapide sur cet appareil ----
  // Une carte graphique n'est pas toujours la plus rapide (Pixel 10 : deux fois plus lente que le processeur). Essai d'une dizaine
  // de secondes au plus sur un appareil ordinaire, avant le premier chant, gardé tant que le navigateur ne change pas. L'iPhone
  // garde la carte graphique (rapport 29). Une page tombée pendant l'essai de la carte graphique ne la reprend plus.
  const VITESSE = 'chorus-vitesse', ESSAI = 'chorus-vitesse-essai';
  let vitesse = memo(VITESSE);
  if (vitesse?.v !== 1 || vitesse.ua !== navigator.userAgent) vitesse = null;
  const essaiTombe = memo(ESSAI);
  memo(ESSAI, null);
  if (essaiTombe && !vitesse) garde(essaiTombe, null);
  function garde(wasm, webgpu) {
    const total = (x) => (x?.final ? 8 * x.pass + x.base + x.final : Infinity);
    const ep = !wasm ? null : total(webgpu) < total(wasm) ? 'webgpu' : 'wasm';
    vitesse = { v: 1, ua: navigator.userAgent, wasm, webgpu, ep, correction: {} };
    memo(VITESSE, vitesse);
  }
  addEventListener('pagehide', () => memo(ESSAI, null));
  const unEssai = (ep, limite) => new Promise((ok) => {
    const p = new URLSearchParams({ ep, limite, fils: q.get('fils') ?? 4 });
    const e = new Worker(`${new URL('essai_vitesse.mjs', ICI).pathname}?${p}`, { type: 'module' });
    const fin = (r) => { clearTimeout(delai); e.terminate(); if (r.erreur) console.warn('essai de vitesse', ep, r.erreur); ok(r.erreur ? null : r); };
    const delai = setTimeout(() => fin({ erreur: 'trop long' }), 90_000);
    e.onmessage = ({ data }) => fin(data);
    e.onerror = (x) => fin({ erreur: x.message ?? 'arrêté' });
  });
  let essai = null;
  window.CHORUS_SITE.essaiVitesse = () => (essai ??= (async () => {
    await moteurPret;
    const s = window.CHORUS_SITE.stats;
    if (q.get('ep')) return;
    if (s.peu_de_memoire) {  // pas d'essai : iPhone 17 mesuré le 2026-12-27 (rapport 31) ; la durée réelle des chants corrige ensuite
      vitesse ??= { v: 1, ua: navigator.userAgent, wasm: null, webgpu: { pass: .0072, base: .032, final: .229 }, ep: null, correction: {} };
      return;
    }
    if (!vitesse) {
      const wasm = await unEssai('wasm', 0);
      let webgpu = null;
      if (wasm && s.ep === 'webgpu') {
        memo(ESSAI, wasm);
        webgpu = await unEssai('webgpu', wasm.pass * 1.5);
        memo(ESSAI, null);
      }
      if (!wasm) return;  // essai impossible : rien ne change
      garde(wasm, webgpu);
    }
    if (vitesse.ep && vitesse.ep !== s.ep) {
      const r = await new Promise((ok) => {
        const id = ++suivant;
        attente.set(id, { m: {}, ok });
        w.postMessage({ id, type: 'calcul', ep: vitesse.ep });
      });
      if (r.fait) s.ep = vitesse.ep;
    }
  })().catch((e) => console.warn('essai de vitesse', e)));

  // durée réelle d'un chant contre la durée annoncée : la suivante en tient compte (chaleur, longueur des phrases…)
  let chrono = suiteDuChant ? enChant.chrono ?? null : null;
  document.addEventListener('visibilitychange', () => { if (document.hidden) chrono = null; });  // écran éteint : temps faussé
  function apprend() {
    const c = chrono;
    chrono = null;
    if (!c || !vitesse || c.secondes < 60) return;
    const k = vitesse.correction[c.cle] ?? 1;
    vitesse.correction[c.cle] = +Math.min(4, Math.max(.3, k * ((Date.now() - c.debut) / 1000 / c.secondes) ** .7)).toFixed(3);
    memo(VITESSE, vitesse);
  }

  async function auMoteur(m) {
    if (m.methode === 'POST' && /\/generer$/.test(m.chemin)) {
      await window.CHORUS_SITE.essaiVitesse();
      if (chrono) chrono.debut = Date.now();
    }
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

  // Durée annoncée avant de chanter (rapport 31) : comptes de GET /api/projets/<id>/estimation (api.estimation : phrases à
  // chanter, secondes chantées, musique × fichiers à mixer), essai de vitesse de l'appareil, puis durées réelles de ses chants
  // d'avant (correction). Seules les passes suivent la qualité : l'étape finale prend toujours le même temps. Étalonnée le 2026-12-27
  // sur 9 générations du portable (site/essais/duree_chant.mjs, puis etalonne_duree.mjs qui relit cette fonction).
  // --- durée (début)
  function secondesChant(c, ep, vitesse, ensemble = 1) {
    // l'essai de vitesse sur ce portable : sert là où il n'est pas fait (iPhone)
    const REFERENCE = { webgpu: { pass: 0.0071, base: 0.032, final: 0.138 }, wasm: { pass: 0.037, base: 0.023, final: 0.545 } };
    const HAUTEUR = { webgpu: 0.045, wasm: 0.12 };  // courbe de hauteur et paroles : suit la vitesse d'une passe
    const REEL = { webgpu: 1.1, wasm: 1 };  // calcul d'un vrai chant contre celui de l'essai
    const cout = (x, e, q) => q * x.pass + x.base + x.final + HAUTEUR[e] * x.pass / REFERENCE[e].pass;
    const x = vitesse?.[ep]?.final ? vitesse[ep] : REFERENCE[ep];
    const reste = vitesse?.wasm?.final ? vitesse.wasm.final / REFERENCE.wasm.final : 1;  // mixage : toujours sur le processeur
    const chant = REEL[ep] * cout(x, ep, c.qualite || 20) * c.secondes_chantees + 0.1 * reste * c.phrases;
    // MP3 : un cinquième du temps à mélanger, le reste à encoder, plusieurs fichiers à la fois (mp3_lot.mjs)
    const assemblage = 0.0165 * (0.2 + 0.8 / ensemble) * reste * c.duree_musique * c.fichiers;
    return { tout: 2 * reste + chant + assemblage, assemblage };
  }
  // --- durée (fin)
  window.CHORUS_SITE.estimeGeneration = (c) => {
    const s = window.CHORUS_SITE.stats;
    if (!c || !s) return null;
    const ep = s.ep === 'webgpu' ? 'webgpu' : 'wasm';
    const cle = `${ep} ${c.qualite || 20}`;
    const d = secondesChant(c, ep, vitesse, window.CHORUS_SITE.stats.mp3_ensemble);
    const correction = c.lignes ? vitesse?.correction[cle] ?? 1 : 1;
    const secondes = d.tout * correction;
    const min = secondes / 60;
    const duree = min < 1.5 ? 'moins de 2 min' : min < 10 ? `environ ${Math.round(min)} min`
      : min < 60 ? `environ ${Math.round(min / 5) * 5} min` : `environ ${Math.floor(min / 60)} h ${String(Math.round(min % 60 / 5) * 5).padStart(2, '0')}`;
    const repris = c.lignes_reprises ? ` (${c.lignes_reprises} déjà chantée${c.lignes_reprises > 1 ? 's' : ''}, reprise${c.lignes_reprises > 1 ? 's' : ''})` : '';
    return { secondes: Math.round(secondes), assemblage: d.assemblage * correction, cle, ep, lent: ep === 'wasm', duree,
             texte: `Durée estimée : ${duree} pour ${c.lignes} ligne${c.lignes > 1 ? 's' : ''} à chanter${repris}.` };
  };

  demarreMoteur();
  moteurPret.catch((e) => dit(e.message));
  window.CHORUS_SITE.pret = moteurPret;
  if (q.get('ep')) window.CHORUS_SITE.ep = q.get('ep');
})();
