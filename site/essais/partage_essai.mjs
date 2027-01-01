// Essai rapide du partage (site/functions/partage.js) et du chiffrement (site/web/partage.mjs), ~1 s, sans navigateur.
// Lancer depuis la racine, après node site/assemble.mjs : node site/essais/partage_essai.mjs [--dossier site/dist]
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { demarre } from './serveur_site.mjs';
import { chiffre, deB64, deballe, dechiffre, emballe, enB64, lisAdresse } from '../web/partage.mjs';
import { onRequest, PAR_JOUR, TAILLE_MAX, TOTAL_MAX } from '../functions/partage.js';

const dossier = process.argv.includes('--dossier') ? process.argv[process.argv.indexOf('--dossier') + 1] : 'site/dist';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'partage-'));
const s = await demarre({ dossier, port: 0, base: path.join(tmp, 'p.sqlite') });
const CODE = 'code-de-suppression', EMPREINTE = createHash('sha256').update(CODE).digest('hex');
const A = `${s.url}/partage`;
const depose = (body, h = {}) => fetch(A, { method: 'POST', body, headers: { 'x-suppression': EMPREINTE, ...h } });
const lignes = () => s.base.prepare('SELECT * FROM partages').all();
const vide = () => { s.base.exec('DELETE FROM partages; DELETE FROM totaux'); s.objets.clear(); };
const dansJours = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
try {
  // paquet et chiffrement : aller-retour, mauvaise clé refusée, contenu altéré refusé
  const fichiers = [{ nom: 'repere.json', octets: new TextEncoder().encode('{"é":1}') }, { nom: 'vide', octets: new Uint8Array(0) },
    { nom: 'voix-1.mp3', octets: crypto.getRandomValues(new Uint8Array(50_000)) }];
  const cle = crypto.getRandomValues(new Uint8Array(32));
  const secret = new Uint8Array(await (await chiffre(emballe('Chant d’essai', fichiers), cle)).arrayBuffer());
  const rendu = deballe(await dechiffre(secret, deB64(enB64(cle))));
  assert.equal(rendu.titre, 'Chant d’essai');
  for (const f of fichiers) assert.deepEqual(rendu.fichiers.get(f.nom), f.octets);
  assert.ok(!Buffer.from(secret).includes('Chant') && !Buffer.from(secret).includes('repere'));
  await assert.rejects(dechiffre(secret, crypto.getRandomValues(new Uint8Array(32))));
  const abime = secret.slice(); abime[1000] ^= 1;
  await assert.rejects(dechiffre(abime, cle));

  // dépôt, lecture, relecture sans retélécharger
  let r = await depose(secret);
  assert.equal(r.status, 201);
  const { id, fin } = await r.json();
  assert.equal(fin, dansJours(183));
  assert.deepEqual(lisAdresse(`#${id}.${enB64(cle)}`), { id, cle: enB64(cle) });
  for (const faux of ['', '#', `#${id}`, `#${id}.abc`, `#${id}.${enB64(cle)}x`]) assert.equal(lisAdresse(faux), null);
  r = await fetch(`${A}?id=${id}`);
  assert.equal(r.status, 200);
  assert.deepEqual(new Uint8Array(await r.arrayBuffer()), secret);
  assert.equal((await fetch(`${A}?id=${id}`, { headers: { 'if-none-match': r.headers.get('etag') } })).status, 304);
  assert.deepEqual(Object.keys(lignes()[0]), ['id', 'octets', 'cree', 'fin', 'suppression']);

  // suppression : seulement avec le code ; ensuite le lien ne marche plus, même pour qui l'avait déjà ouvert
  const efface = (code) => fetch(`${A}?id=${id}`, { method: 'DELETE', headers: { 'x-suppression': code } });
  assert.equal((await efface('autre')).status, 403);
  assert.equal((await efface(EMPREINTE)).status, 403);
  assert.equal((await fetch(`${A}?id=${id}`)).status, 200);
  assert.equal((await efface(CODE)).status, 204);
  assert.equal((await fetch(`${A}?id=${id}`, { headers: { 'if-none-match': `"${id}"` } })).status, 404);
  assert.equal(s.objets.size + lignes().length, 0);

  // six mois passés : plus lisible, et effacé ; un autre dépôt efface aussi les liens finis
  for (const suite of [(i) => fetch(`${A}?id=${i}`), () => depose('abc')]) {
    const { id: vieux } = await (await depose('abc')).json();
    s.base.prepare('UPDATE partages SET fin = ? WHERE id = ?').run(dansJours(-1), vieux);
    await suite(vieux);
    assert.ok(!s.objets.has(vieux) && !lignes().some((l) => l.id === vieux));
  }
  vide();

  // refus : corps vide, code absent, autre site, méthode, identifiant faux, trop lourd, plus de place, trop dans la journée
  assert.equal((await depose('')).status, 400);
  assert.equal((await depose('abc', { 'x-suppression': 'x' })).status, 400);
  assert.equal((await depose('abc', { origin: 'https://ailleurs.example' })).status, 403);
  assert.equal((await fetch(A, { method: 'PUT', body: 'abc' })).status, 405);
  assert.equal((await fetch(`${A}?id=../../x`)).status, 404);
  const lourd = await onRequest({ request: new Request(A, { method: 'POST', body: 'abc', headers: { 'x-suppression': EMPREINTE, 'content-length': String(TAILLE_MAX + 1) } }),
    env: { DB: {}, PARTAGES: {} } });
  assert.equal(lourd.status, 413);
  const remplit = s.base.prepare('INSERT INTO partages VALUES (?, ?, ?, ?, ?)');
  remplit.run('plein', TOTAL_MAX - 2, dansJours(-3), dansJours(9), 'x');
  assert.equal((await depose('abc')).status, 503);
  assert.equal((await depose('ab')).status, 201);
  vide();
  // déposer puis supprimer en boucle : la limite du jour tient quand même
  let faits = 0;
  for (; faits <= PAR_JOUR; faits++) {
    const x = await depose('abc');
    if (x.status === 503) break;
    await fetch(`${A}?id=${(await x.json()).id}`, { method: 'DELETE', headers: { 'x-suppression': CODE } });
  }
  assert.equal(faits, PAR_JOUR);
  assert.equal(s.objets.size + lignes().length, 0);
  // un dépôt raté compte aussi, et plusieurs dépôts ensemble ne passent pas la limite
  vide();
  const DB = { prepare: (sql) => { let a = []; const q = { bind: (...x) => { a = x; return q; }, run: async () => s.base.prepare(sql).run(...a), all: async () => ({ results: s.base.prepare(sql).all(...a) }) }; return q; } };
  let ecritures = 0;
  const casse = { put: async () => { ecritures++; throw new Error('R2 en panne'); }, delete: async () => {} };
  const direct = () => onRequest({ request: new Request(A, { method: 'POST', body: 'abc', headers: { 'x-suppression': EMPREINTE, 'content-length': '3' } }), env: { DB, PARTAGES: casse } });
  const erreur = console.error; console.error = () => {};
  await Promise.all(Array.from({ length: PAR_JOUR + 50 }, direct));
  console.error = erreur;
  assert.equal(ecritures, PAR_JOUR);
  assert.equal(lignes().length, 0);
  console.log('Partage : OK');
} finally {
  await s.ferme();
  s.base.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
