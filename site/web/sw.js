// Service worker du site public de Chorus ex machina (servi à /sw.js ; VERSION est écrite par site/assemble.mjs).
// Il garde le site dans le navigateur pour qu'il marche hors ligne après la première visite :
// - « coquille » (pages, styles, scripts du site, polices, icônes : ~2 Mo) : mise en cache à l'installation, un cache
//   par version, l'ancien est effacé à l'activation ;
// - fichiers « lourds » (Pyodide, roues Python, moteur, onnxruntime, espeak-ng, voix et modèles) : mis en cache au
//   premier passage, par la page (site.mjs, pret()) qui affiche la progression ; chaque entrée porte l'empreinte de
//   son contenu (en-tête x-empreinte) : une mise à jour ne retélécharge que ce qui a changé ;
// - un fichier de plus de 20 Mio est servi en morceaux (limite de 25 Mio par fichier de Cloudflare Pages) : le SW
//   garde les morceaux un à un (reprise après coupure), puis les recolle et range le fichier entier à son adresse
//   d'origine (les modèles dans le cache que lit navigateur/synthese.mjs) ;
// - fichiers « à la demande » (lecture des scans : paquets Python et modèles de homr, ~160 Mo) : comme les lourds,
//   mais seulement quand le moteur les demande (premier scan) ; les modèles vont dans le cache que lit
//   navigateur/homr_page.mjs (cacheHomr, versionné : un ancien cache de homr est effacé à l'activation) ;
// - « <dossier>/?liste » (listes de fichiers que demande synthese.mjs au serveur de développement) : répondu
//   d'après le manifeste, car un hébergeur de fichiers statiques ne sait pas lister un dossier.
// /compte (compteur), /partage (chants partagés) et les autres origines ne passent jamais par les caches.
const VERSION = '%%VERSION%%';
const COQUILLE = 'chorus-coquille-' + VERSION;
const MANIFESTE = '/site/fichiers.json';
let manifesteP = null;
const enCours = new Map();

function indexe(m) {
  const index = new Map();
  for (const f of m.coquille) index.set(f.url, { genre: 'coquille', f });
  for (const f of [...m.lourds, ...(m.demande ?? [])]) {
    index.set(f.url, { genre: 'lourd', f });
    for (const x of f.morceaux ?? []) index.set(x.url, { genre: 'morceau', f: x });
  }
  return { ...m, index };
}

function manifeste() {
  manifesteP ??= (async () => {
    const r = await (await caches.open(COQUILLE)).match(MANIFESTE) ?? await fetch(MANIFESTE, { cache: 'no-store' });
    return indexe(await r.json());
  })();
  return manifesteP;
}

const reseau = async (url) => {
  const r = await fetch(url, { cache: 'no-store' });
  if (!r.ok || r.redirected) throw new Error(`${url} : ${r.status}${r.redirected ? ' (redirigé)' : ''}`);
  return r;
};

// en-têtes d'une réponse du réseau, sans ceux du transport (le corps est déjà décompressé), plus l'empreinte
function entetes(r, empreinte) {
  const h = new Headers(r.headers);
  for (const k of ['content-encoding', 'content-length', 'transfer-encoding', 'set-cookie']) h.delete(k);
  if (empreinte) h.set('x-empreinte', empreinte);
  return h;
}

self.addEventListener('install', (ev) => {
  ev.waitUntil((async () => {
    const r = await reseau(MANIFESTE + '?v=' + VERSION);
    const m = await r.clone().json();
    if (m.version !== VERSION) throw new Error(`manifeste ${m.version} ≠ ${VERSION} (déploiement en cours ?)`);
    const c = await caches.open(COQUILLE);
    // stockage plein : la version s'installe quand même (sinon le navigateur resterait sur l'ancienne pour toujours) ;
    // repond() demande au réseau ce qui n'a pas pu être gardé
    const range = (url, rep) => c.put(url, rep).catch((e) => {
      if (e?.name !== 'QuotaExceededError') throw e;
      console.warn('chorus sw : stockage plein', url);
    });
    await range(MANIFESTE, new Response(await r.blob(), { headers: entetes(r) }));
    await Promise.all(m.coquille.map(async (f) => {
      const x = await reseau(f.url);
      await range(f.url, new Response(await x.blob(), { status: 200, headers: entetes(x, f.empreinte) }));
    }));
    manifesteP = Promise.resolve(indexe(m));
  })());
});

self.addEventListener('activate', (ev) => {
  ev.waitUntil((async () => {
    const m = await manifeste();
    for (const nom of await caches.keys()) {
      const vieux = (nom.startsWith('chorus-coquille-') && nom !== COQUILLE)
        || (nom.startsWith('chorus-modeles-') && nom !== m.cacheModeles)
        || (nom.startsWith('chorus-homr-') && nom !== m.cacheHomr);
      if (vieux) await caches.delete(nom);
    }
    // entrées lourdes d'une ancienne version : effacées (les nouvelles se téléchargent au prochain passage)
    for (const nom of [m.cacheLourd, m.cacheModeles, m.cacheMorceaux, ...(m.cacheHomr ? [m.cacheHomr] : [])]) {
      const c = await caches.open(nom);
      for (const req of await c.keys()) {
        const e = m.index.get(new URL(req.url).pathname);
        const r = nom === m.cacheMorceaux ? null : await c.match(req);
        const garde = e && (nom === m.cacheMorceaux ? e.genre === 'morceau' : r?.headers.get('x-empreinte') === e.f.empreinte);
        if (!garde) await c.delete(req);
      }
    }
    await self.clients.claim();
  })());
});

self.addEventListener('message', (ev) => {
  if (ev.data === 'activer') self.skipWaiting();
  if (ev.data === 'prendre') ev.waitUntil(self.clients.claim());
});

async function garde(ev, url, nomCache, empreinte) {
  const r = await reseau(url);
  const h = entetes(r, empreinte);
  const [a, b] = r.body.tee();
  const c = await caches.open(nomCache);
  ev.waitUntil(c.put(url, new Response(a, { status: 200, headers: h })).catch(() => {}));
  return new Response(b, { status: 200, headers: h });
}

const cacheDe = (m, f) => (f.homr ? m.cacheHomr : f.modele ? m.cacheModeles : m.cacheLourd);

async function recolle(m, f) {
  const cm = await caches.open(m.cacheMorceaux);
  const parts = [];
  for (const x of f.morceaux) {
    let r = await cm.match(x.url);
    if (!r) {
      const n = await reseau(x.url);
      await cm.put(x.url, new Response(await n.blob(), { status: 200, headers: entetes(n) }));
      r = await cm.match(x.url);
    }
    parts.push(await r.blob());
  }
  const blob = new Blob(parts, { type: f.type });
  if (blob.size !== f.taille) throw new Error(`${f.url} : ${blob.size} octets au lieu de ${f.taille}`);
  const h = { 'Content-Type': f.type, 'x-empreinte': f.empreinte, 'Cross-Origin-Resource-Policy': 'same-origin' };
  const dest = await caches.open(cacheDe(m, f));
  await dest.put(f.url, new Response(blob, { status: 200, headers: h }));
  for (const x of f.morceaux) await cm.delete(x.url);
}

async function repond(ev, u) {
  const m = await manifeste();
  if (u.search === '?liste') {
    const l = m.listes[u.pathname];
    return l ? new Response(JSON.stringify(l), { headers: { 'Content-Type': 'application/json' } })
      : new Response('[]', { status: 404, headers: { 'Content-Type': 'application/json' } });
  }
  const e = m.index.get(u.pathname);
  const ici = await caches.match(e ? e.f.url : u.pathname, { ignoreSearch: true });
  if (ici && (!e || e.genre === 'morceau' || ici.headers.get('x-empreinte') === e.f.empreinte)) return ici;
  if (!e) {
    try {
      return await fetch(ev.request);
    } catch (err) {
      // hors ligne, page inconnue : l'accueil gardé
      if (ev.request.mode === 'navigate') return (await caches.match('/')) ?? Response.error();
      throw err;
    }
  }
  if (e.genre === 'coquille') return garde(ev, e.f.url, COQUILLE, e.f.empreinte);
  if (e.genre === 'morceau') return garde(ev, e.f.url, m.cacheMorceaux, null);
  if (e.f.morceaux) {
    if (!enCours.has(e.f.url)) enCours.set(e.f.url, recolle(m, e.f).finally(() => enCours.delete(e.f.url)));
    await enCours.get(e.f.url);
    return caches.match(e.f.url);
  }
  return garde(ev, e.f.url, cacheDe(m, e.f), e.f.empreinte);
}

// ---- /api/… : les routes de l'appli, servies par le moteur de la page (interface de 07a) ----
// Même relais que navigateur/site/sw.js (serveur de développement) : la requête va à la page qui l'a faite
// (navigator.serviceWorker, api.js), qui la confie à son Worker ; rien ne part sur le réseau.
const SANS_MOTEUR = "Le moteur du site n'est pas chargé : rechargez la page (F5).";
const enJson = (statut, detail) => new Response(JSON.stringify({ detail }),
  { status: statut, headers: { 'content-type': 'application/json' } });

async function pageDe(ev) {
  const c = ev.clientId ? await self.clients.get(ev.clientId) : null;
  if (c) return c;
  const fenetres = await self.clients.matchAll({ type: 'window' });  // téléchargement : la fenêtre du site
  return fenetres.find((f) => f.focused) ?? fenetres[0] ?? null;
}

async function relaieApi(ev) {
  const c = await pageDe(ev);
  if (!c) return enJson(503, SANS_MOTEUR);
  const r = ev.request;
  const corps = ['GET', 'HEAD'].includes(r.method) ? null : await r.arrayBuffer();
  const { port1, port2 } = new MessageChannel();
  const reponse = new Promise((ok) => { port1.onmessage = (m) => ok(m.data); });
  c.postMessage({ chorus: 'api', methode: r.method, url: r.url, contenu: r.headers.get('content-type'), corps },
    [port2, ...(corps ? [corps] : [])]);
  // page fermée ou rechargée avant la réponse : on n'attend plus, sinon cette requête retient l'ancienne version du site
  let fini = false;
  const partie = (async () => {
    while (!fini) {
      await new Promise((ok) => setTimeout(ok, 1000));
      if (!(await self.clients.get(c.id))) return null;
    }
    return null;
  })();
  const x = await Promise.race([reponse, partie]);
  fini = true;
  if (!x) return enJson(503, SANS_MOTEUR);
  return new Response(x.corps, { status: x.statut, headers: x.entetes });
}

self.addEventListener('fetch', (ev) => {
  const u = new URL(ev.request.url);
  if (u.origin === self.location.origin && u.pathname.startsWith('/api/')) {
    ev.respondWith(relaieApi(ev).catch((e) => enJson(503, `${SANS_MOTEUR} (sw : ${e?.message ?? e})`)));
    return;
  }
  if (ev.request.method !== 'GET' || u.origin !== self.location.origin || u.pathname === '/compte' || u.pathname === '/partage' || u.pathname === '/signale' || u.pathname === '/sw.js') return;
  ev.respondWith(repond(ev, u).catch((e) => { console.error('chorus sw', u.pathname, String(e)); throw e; }));
});
