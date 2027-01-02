// Essai rapide du compteur (site/functions/compte.js) avec la fausse base D1 de serveur_site.mjs (~1 s).
// Lancer depuis la racine, après node site/assemble.mjs : node site/essais/compteur_essai.mjs [--dossier site/dist]
// Vérifie : seuls « visite » et « pistes » (1 à 32) sont comptés ; tout le reste (autres événements, autres
// paramètres, corps, cookie, adresse IP, GET) ne laisse aucune trace ; la base ne contient que (jour, evenement, total).
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { demarre } from './serveur_site.mjs';

const base = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'compteur-')), 'c.sqlite');
const dossier = process.argv.includes('--dossier') ? process.argv[process.argv.indexOf('--dossier') + 1] : 'site/dist';
const s = await demarre({ dossier, port: 0, base });
const envoie = (q, o = {}) => fetch(`${s.url}/compte${q}`, { method: 'POST', ...o });
try {
  assert.equal((await envoie('?e=visite')).status, 204);
  await envoie('?e=visite', { headers: { cookie: 'a=b', 'x-forwarded-for': '203.0.113.7', 'user-agent': 'essai' }, body: 'partition secrète' });
  await envoie('?e=pistes&n=12');
  await envoie('?e=pistes&n=33');             // hors bornes
  await envoie('?e=pistes&n=2.5');            // pas un entier
  await envoie('?e=paroles&n=1');             // événement inconnu
  await envoie('?e=visite&titre=Ave%20Maria'); // paramètre de trop : ignoré, la visite compte
  assert.equal((await fetch(`${s.url}/compte?e=visite`)).status, 405);
  const r = await envoie('?e=visite');
  assert.equal(r.headers.get('set-cookie'), null);
  assert.equal((await r.arrayBuffer()).byteLength, 0);

  const tables = s.base.prepare("SELECT name FROM sqlite_master WHERE type IN ('table', 'index')").all().map((x) => x.name);
  assert.deepEqual(tables.filter((t) => !t.startsWith('sqlite_')).sort(), ['partages', 'signalements', 'totaux']);
  const colonnes = s.base.prepare('PRAGMA table_info(totaux)').all().map((x) => x.name);
  assert.deepEqual(colonnes, ['jour', 'evenement', 'total']);
  const lignes = s.base.prepare('SELECT * FROM totaux ORDER BY evenement').all().map((x) => ({ ...x }));
  const jour = new Date().toISOString().slice(0, 10);
  assert.deepEqual(lignes, [{ jour, evenement: 'pistes', total: 12 }, { jour, evenement: 'visite', total: 4 }]);
  const brut = fs.readFileSync(base).toString('latin1');
  for (const mot of ['203.0.113', 'secr', 'Ave', 'essai', 'a=b']) assert.ok(!brut.includes(mot), `trace de « ${mot} » dans la base`);
  console.log('Compteur : OK', JSON.stringify(lignes));
} finally {
  await s.ferme();
  s.base.close();
  fs.rmSync(path.dirname(base), { recursive: true, force: true });
}
