// Compteur de Chorus ex machina (Cloudflare Pages Function, route /compte ; base D1 liée sous le nom DB).
// Il ne garde que des totaux par jour : « visite » (ouvertures de page) et « pistes » (MP3 produits). Il ne lit ni
// n'enregistre l'adresse IP, les en-têtes, les cookies, le corps de la requête ni l'heure : seulement le nom de
// l'événement (liste fermée), un nombre borné et la date du jour (UTC). Tout le reste est ignoré.
// POST /compte?e=visite | POST /compte?e=pistes&n=<1..32>  ->  204 sans corps. Autre méthode : 405.
// Les totaux de plus de 25 mois sont effacés au passage, et les signalements de plus de trois mois (signale.js).
import { efface } from './signale.js';

const EVENEMENTS = { visite: 1, pistes: 32 };  // nombre maximal par requête

export async function onRequest({ request, env }) {
  const sans = { 'Cache-Control': 'no-store', 'Cross-Origin-Resource-Policy': 'same-origin' };
  if (request.method !== 'POST') return new Response(null, { status: 405, headers: { ...sans, Allow: 'POST' } });
  const q = new URL(request.url).searchParams;
  const e = q.get('e');
  const max = EVENEMENTS[e];
  const n = e === 'pistes' ? Number(q.get('n')) : 1;
  if (max && Number.isInteger(n) && n >= 1 && n <= max && env.DB) {
    const jour = new Date().toISOString().slice(0, 10);
    try {
      await env.DB.batch([
        env.DB.prepare('INSERT INTO totaux (jour, evenement, total) VALUES (?1, ?2, ?3) '
          + 'ON CONFLICT (jour, evenement) DO UPDATE SET total = total + ?3').bind(jour, e, n),
        env.DB.prepare("DELETE FROM totaux WHERE jour < date('now', '-25 months')"),
      ]);
      await efface(env);
    } catch { /* compteur indisponible : le site n'en dépend pas */ }
  }
  return new Response(null, { status: 204, headers: sans });
}
