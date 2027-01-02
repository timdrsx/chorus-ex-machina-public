// Partage d'un chant par lien (Cloudflare Pages Function, route /partage ; rangement R2 « PARTAGES », base D1 « DB »).
// Le contenu arrive déjà chiffré par le navigateur (site/web/partage.js) ; la clé reste dans le lien, après le « # », et
// n'est jamais envoyée ici. On garde : le contenu chiffré, sa taille, le jour de fin, et l'empreinte du code de suppression.
// Ni adresse IP, ni en-tête, ni titre, ni heure.
//   POST /partage            corps = contenu chiffré, en-tête x-suppression = empreinte du code  ->  201 { id, fin }
//   GET /partage?id=<id>     ->  200 contenu chiffré | 304 | 404
//   DELETE /partage?id=<id>  en-tête x-suppression = code  ->  204 | 403
// Limites : au-delà, l'offre gratuite de R2 (10 Go, 1 million d'écritures par mois) serait dépassée, et facturée. Aucun plafond de
// dépense de Cloudflare ne couvre R2 : ce sont elles qui protègent.
export const TAILLE_MAX = 60e6;       // un chant (8 voix, 6 minutes : ~35 Mo)
export const TOTAL_MAX = 8.5e9;       // tous les partages en cours (9 Go avec les partitions de signale.js)
export const PAR_JOUR = 250;          // (300 avec signale.js) dépôts par jour, tout le site, même supprimés ou ratés ensuite (chaque écriture dans R2 compte)
export const JOURS = 183;             // six mois
const PLEIN = 'Il n’y a plus de place pour de nouveaux partages en ce moment. Réessayez demain, ou envoyez les MP3.';
const ID = /^[A-Za-z0-9_-]{22}$/, EMPREINTE = /^[0-9a-f]{64}$/;
const SANS = { 'Cache-Control': 'no-store', 'Cross-Origin-Resource-Policy': 'same-origin', 'X-Content-Type-Options': 'nosniff' };

const rend = (statut, objet = null, h = {}) => new Response(objet && JSON.stringify(objet),
  { status: statut, headers: { ...SANS, ...(objet ? { 'Content-Type': 'application/json' } : {}), ...h } });
const refuse = (statut, detail) => rend(statut, { detail });
const jour = (decalage = 0) => new Date(Date.now() + decalage * 864e5).toISOString().slice(0, 10);
const empreinte = async (texte) => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(texte)))]
  .map((x) => x.toString(16).padStart(2, '0')).join('');
const premiere = async (requete) => (await requete.all()).results[0];

// partages finis : effacés à chaque dépôt et à chaque lecture d'un lien fini (R2 a aussi sa propre règle de fin)
async function efface(env, lignes) {
  for (const { id } of lignes) {
    await env.PARTAGES.delete(id);  // le contenu d'abord : s'il résiste, la ligne reste et il sera retenté
    await env.DB.prepare('DELETE FROM partages WHERE id = ?1').bind(id).run();
  }
}

async function depose(request, env) {
  const origine = request.headers.get('origin');
  if (origine && origine !== new URL(request.url).origin) return refuse(403, 'Demande refusée.');
  const code = request.headers.get('x-suppression') ?? '';
  const taille = Number(request.headers.get('content-length'));
  if (!EMPREINTE.test(code) || !(taille > 0)) return refuse(400, 'Demande incomplète.');
  if (taille > TAILLE_MAX) return refuse(413, `Ce chant est trop lourd pour être partagé (${Math.round(TAILLE_MAX / 1e6)} Mo au plus).`);
  await efface(env, (await env.DB.prepare('SELECT id FROM partages WHERE fin < ?1 LIMIT 20').bind(jour()).all()).results);
  const id = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16)))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const fin = jour(JOURS);
  // place réservée avant l'envoi, en une seule requête : deux dépôts en même temps ne dépassent pas les limites ensemble
  await env.DB.prepare('INSERT INTO partages (id, octets, cree, fin, suppression) SELECT ?1, ?2, ?3, ?4, ?5 '
    + 'WHERE (SELECT COALESCE(SUM(octets), 0) FROM partages) + ?2 <= ?6').bind(id, taille, jour(), fin, code, TOTAL_MAX).run();
  if (!await premiere(env.DB.prepare('SELECT id FROM partages WHERE id = ?1').bind(id))) {
    return refuse(503, PLEIN);
  }
  // compteur du jour, jamais diminué : déposer puis supprimer en boucle ne le remet pas à zéro. Une seule requête, qui ne rend
  // une ligne que si elle a compté.
  if (!await premiere(env.DB.prepare("INSERT INTO totaux (jour, evenement, total) VALUES (?1, 'depot', 1) "
    + 'ON CONFLICT (jour, evenement) DO UPDATE SET total = total + 1 WHERE total < ?2 RETURNING total').bind(jour(), PAR_JOUR))) {
    await env.DB.prepare('DELETE FROM partages WHERE id = ?1').bind(id).run();
    return refuse(503, PLEIN);
  }
  try {
    const objet = await env.PARTAGES.put(id, request.body);
    if (objet.size !== taille) throw new Error(`${objet.size} octets reçus au lieu de ${taille}`);
  } catch (e) {
    await efface(env, [{ id }]);
    throw e;
  }
  return rend(201, { id, fin });
}

async function lit(request, env, id) {
  const ligne = await premiere(env.DB.prepare('SELECT id, fin FROM partages WHERE id = ?1').bind(id));
  if (ligne && ligne.fin < jour()) await efface(env, [ligne]);
  const objet = ligne && ligne.fin >= jour() ? await env.PARTAGES.get(id) : null;
  if (!objet) return refuse(404, 'Ce lien ne marche plus : le partage a été supprimé, ou ses six mois sont passés.');
  // gardé par le navigateur, mais redemandé à chaque fois : 304 tant que le partage existe, 404 dès qu'il est supprimé
  const h = { 'Cache-Control': 'private, no-cache', ETag: `"${id}"` };
  if ((request.headers.get('if-none-match') ?? '').includes(id)) { await objet.body?.cancel(); return rend(304, null, h); }
  return new Response(objet.body, { headers: { ...SANS, ...h, 'Content-Type': 'application/octet-stream', 'Content-Length': String(objet.size) } });
}

async function supprime(request, env, id) {
  const ligne = await premiere(env.DB.prepare('SELECT suppression FROM partages WHERE id = ?1').bind(id));
  if (!ligne) return rend(204);  // déjà supprimé, ou fini
  if (await empreinte(request.headers.get('x-suppression') ?? '') !== ligne.suppression) return refuse(403, 'Ce partage ne peut être supprimé que depuis le navigateur qui l’a créé.');
  await efface(env, [{ id }]);
  return rend(204);
}

export async function onRequest({ request, env }) {
  const id = new URL(request.url).searchParams.get('id') ?? '';
  try {
    if (!env.PARTAGES || !env.DB) return refuse(503, 'Le partage n’est pas disponible en ce moment.');
    if (request.method === 'POST') return await depose(request, env);
    if (!['GET', 'DELETE'].includes(request.method)) return rend(405, null, { Allow: 'GET, POST, DELETE' });
    if (!ID.test(id)) return refuse(404, 'Ce lien est incomplet : recopiez-le en entier.');
    return await (request.method === 'GET' ? lit : supprime)(request, env, id);
  } catch (e) {
    console.error('partage', request.method, String(e));
    return refuse(503, 'Le partage n’est pas disponible en ce moment. Réessayez dans quelques minutes.');
  }
}
