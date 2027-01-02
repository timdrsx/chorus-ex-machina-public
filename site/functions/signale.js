// « Signaler un problème » (Cloudflare Pages Function, route /signale ; base D1 « DB », rangement R2 « PARTAGES »).
// Le signalement part au premier appui, sans rien demander : où en est la personne (site/web/signale.mjs). Le détail écrit et la
// partition sont facultatifs et viennent après. Rien ne se relit par ici (aucun GET) : seulement avec site/signalements.mjs, qui passe
// par le compte Cloudflare. Ni adresse IP, ni en-tête gardés. L'identifiant, tiré au hasard, n'est connu que de la page qui l'a reçu.
//   POST /signale                      corps = où en est la personne (JSON)  ->  201 { id }
//   PUT /signale?id=<id>               corps = { texte }                     ->  204
//   PUT /signale?id=<id>&type=<.pdf>   corps = la partition (une seule)      ->  204
// Limites : avec celles de partage.js, elles tiennent dans l'offre gratuite de R2, que rien d'autre ne protège.
export const ETAT_MAX = 20_000, TEXTE_MAX = 4_000;  // octets ; caractères
export const FICHIER_MAX = 60e6;
export const FICHIERS_MAX = 0.5e9;                  // toutes les partitions reçues
export const FICHIERS_PAR_JOUR = 50, SIGNALEMENTS_PAR_JOUR = 200;
export const JOURS = 92;                            // trois mois
const PLEIN = 'Nous avons déjà reçu beaucoup de partitions aujourd’hui. Votre signalement, lui, est bien arrivé.';
const ID = /^[A-Za-z0-9_-]{22}$/, TYPE = /^\.(chorus|pdf|musicxml|xml|mxl|mscz|mscx|png|jpe?g|tiff?)$/;
const SANS = { 'Cache-Control': 'no-store', 'Cross-Origin-Resource-Policy': 'same-origin', 'X-Content-Type-Options': 'nosniff' };

const rend = (statut, objet = null, h = {}) => new Response(objet && JSON.stringify(objet),
  { status: statut, headers: { ...SANS, ...(objet ? { 'Content-Type': 'application/json' } : {}), ...h } });
const refuse = (statut, detail) => rend(statut, { detail });
const jour = (decalage = 0) => new Date(Date.now() + decalage * 864e5).toISOString().slice(0, 10);
const premiere = async (requete) => (await requete.all()).results[0];
// compteur du jour, jamais diminué ; faux quand la limite est atteinte
const compte = (env, evenement, max) => premiere(env.DB.prepare('INSERT INTO totaux (jour, evenement, total) VALUES (?1, ?2, 1) '
  + 'ON CONFLICT (jour, evenement) DO UPDATE SET total = total + 1 WHERE total < ?3 RETURNING total').bind(jour(), evenement, max));

// signalements de plus de trois mois, avec leur partition (aussi à chaque visite, compte.js : sinon ils resteraient jusqu'au suivant)
export async function efface(env) {
  const vieux = (await env.DB.prepare('SELECT id, type FROM signalements WHERE fin < ?1 LIMIT 20').bind(jour()).all()).results;
  for (const { id, type } of vieux) {
    if (type) await env.PARTAGES.delete(`signalement-${id}`);  // le contenu d'abord : s'il résiste, la ligne reste et il sera retenté
    await env.DB.prepare('DELETE FROM signalements WHERE id = ?1').bind(id).run();
  }
}

async function signale(request, env) {
  const etat = await request.text();
  if (etat.length > ETAT_MAX) return refuse(413, 'Signalement trop long.');
  try { if (typeof JSON.parse(etat) !== 'object') throw 0; } catch { return refuse(400, 'Signalement incomplet.'); }
  await efface(env).catch((e) => console.error('signale, effacement', String(e)));  // ne doit jamais perdre un nouveau signalement
  if (!await compte(env, 'signalement', SIGNALEMENTS_PAR_JOUR)) return refuse(503, 'Nous avons reçu trop de signalements aujourd’hui. Réessayez demain.');
  const id = btoa(String.fromCharCode(...crypto.getRandomValues(new Uint8Array(16)))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  await env.DB.prepare('INSERT INTO signalements (id, recu, fin, etat) VALUES (?1, ?2, ?3, ?4)')
    .bind(id, new Date().toISOString().slice(0, 16), jour(JOURS), etat).run();
  return rend(201, { id });
}

async function ecrit(request, env, id) {
  let texte;
  try { ({ texte } = JSON.parse(await request.text())); } catch { /* refusé juste après */ }
  if (typeof texte !== 'string' || !texte.trim()) return refuse(400, 'Message vide.');
  await env.DB.prepare('UPDATE signalements SET texte = ?2 WHERE id = ?1').bind(id, texte.trim().slice(0, TEXTE_MAX)).run();
  return rend(204);
}

async function range(request, env, id, type) {
  const taille = Number(request.headers.get('content-length'));
  if (!TYPE.test(type) || !(taille > 0)) return refuse(400, 'Ce fichier n’est pas une partition.');
  if (taille > FICHIER_MAX) return refuse(413, `Ce fichier est trop lourd (${Math.round(FICHIER_MAX / 1e6)} Mo au plus).`);
  if (!await compte(env, 'signalement-fichier', FICHIERS_PAR_JOUR)) return refuse(503, PLEIN);
  // place réservée avant l'envoi, en une seule requête ; une seule partition par signalement
  if (!await premiere(env.DB.prepare('UPDATE signalements SET type = ?2, octets = ?3 WHERE id = ?1 AND type IS NULL '
    + 'AND (SELECT COALESCE(SUM(octets), 0) FROM signalements) + ?3 <= ?4 RETURNING id').bind(id, type, taille, FICHIERS_MAX))) {
    const deja = (await premiere(env.DB.prepare('SELECT type FROM signalements WHERE id = ?1').bind(id)))?.type;
    return deja ? refuse(409, 'Une partition est déjà jointe à ce signalement.') : refuse(503, PLEIN);
  }
  try {
    const objet = await env.PARTAGES.put(`signalement-${id}`, request.body);
    if (objet.size !== taille) throw new Error(`${objet.size} octets reçus au lieu de ${taille}`);
  } catch (e) {
    await env.PARTAGES.delete(`signalement-${id}`);
    await env.DB.prepare('UPDATE signalements SET type = NULL, octets = 0 WHERE id = ?1').bind(id).run();
    throw e;
  }
  return rend(204);
}

export async function onRequest({ request, env }) {
  const u = new URL(request.url), id = u.searchParams.get('id') ?? '', type = u.searchParams.get('type');
  try {
    if (!['POST', 'PUT'].includes(request.method)) return rend(405, null, { Allow: 'POST, PUT' });
    const origine = request.headers.get('origin');
    if (origine && origine !== u.origin) return refuse(403, 'Demande refusée.');
    if (request.method === 'POST') return await signale(request, env);
    if (!ID.test(id) || !await premiere(env.DB.prepare('SELECT id FROM signalements WHERE id = ?1').bind(id))) return refuse(404, 'Ce signalement n’existe plus.');
    return await (type === null ? ecrit(request, env, id) : range(request, env, id, type.toLowerCase()));
  } catch (e) {
    console.error('signale', request.method, String(e));
    return refuse(503, 'L’envoi n’a pas marché. Réessayez dans quelques minutes.');
  }
}
