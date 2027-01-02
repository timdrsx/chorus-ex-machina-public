// Service Worker du site : toute requête vers /api/… (fetch d'app.js, images des pages, téléchargements) est passée
// à la page qui l'a faite (api.js), qui la confie au moteur (Worker travail_site.mjs) ; rien ne part sur le réseau.
// Ainsi app.js garde ses adresses /api/… telles quelles, comme avec l'appli locale.
// (La mise en cache du site et des modèles pour le hors-ligne viendra ici avec le chantier 07c.)
const INDISPONIBLE = "Le moteur du site n'est pas chargé : rechargez la page (F5).";

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (u.origin !== self.location.origin || !u.pathname.startsWith('/api/')) return;
  e.respondWith(relaie(e).catch((err) => {
    // jamais d'échec réseau muet (net::ERR_FAILED) : app.js montre le message, le banc voit la cause
    console.error('sw', err);
    return new Response(JSON.stringify({ detail: INDISPONIBLE, detail_technique: `sw : ${err?.message ?? err}` }),
      { status: 503, headers: { 'content-type': 'application/json' } });
  }));
});

async function client(e) {
  const c = e.clientId ? await self.clients.get(e.clientId) : null;
  if (c) return c;
  // téléchargement (navigation) : la fenêtre du site qui a le moteur
  const fenetres = await self.clients.matchAll({ type: 'window' });
  return fenetres.find((f) => f.focused) ?? fenetres[0] ?? null;
}

async function relaie(e) {
  const c = await client(e);
  const json = (statut, detail) => new Response(JSON.stringify({ detail }),
    { status: statut, headers: { 'content-type': 'application/json' } });
  if (!c) return json(503, INDISPONIBLE);
  const r = e.request;
  const corps = ['GET', 'HEAD'].includes(r.method) ? null : await r.arrayBuffer();
  const { port1, port2 } = new MessageChannel();
  const reponse = new Promise((ok) => { port1.onmessage = (m) => ok(m.data); });
  c.postMessage({ chorus: 'api', methode: r.method, url: r.url, contenu: r.headers.get('content-type'), corps },
    [port2, ...(corps ? [corps] : [])]);
  const x = await reponse;
  if (!x) return json(503, INDISPONIBLE);
  return new Response(x.corps, { status: x.statut, headers: x.entetes });
}
