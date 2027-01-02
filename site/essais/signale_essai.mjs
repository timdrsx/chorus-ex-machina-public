// Essai rapide de « Signaler un problème », côté serveur (site/functions/signale.js), ~1 s, sans navigateur.
// Lancer depuis la racine, après node site/assemble.mjs : node site/essais/signale_essai.mjs [--dossier site/dist]
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { demarre } from './serveur_site.mjs';
import * as partage from '../functions/partage.js';
import { ETAT_MAX, FICHIER_MAX, FICHIERS_MAX, FICHIERS_PAR_JOUR, JOURS, onRequest, SIGNALEMENTS_PAR_JOUR, TEXTE_MAX } from '../functions/signale.js';

const dossier = process.argv.includes('--dossier') ? process.argv[process.argv.indexOf('--dossier') + 1] : 'site/dist';
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'signale-'));
const s = await demarre({ dossier, port: 0, base: path.join(tmp, 's.sqlite') });
const A = `${s.url}/signale`, ETAT = '{"page":"/chanter/","etape":2}';
const signale = (body = ETAT, h = {}) => fetch(A, { method: 'POST', body, headers: h });
const ajoute = (id, body, type = null, h = {}) => fetch(`${A}?id=${id}${type === null ? '' : `&type=${type}`}`, { method: 'PUT', body, headers: h });
const lignes = () => s.base.prepare('SELECT * FROM signalements').all();
const vide = () => { s.base.exec('DELETE FROM signalements; DELETE FROM totaux'); s.objets.clear(); };
const dansJours = (n) => new Date(Date.now() + n * 864e5).toISOString().slice(0, 10);
try {
  // l'offre gratuite de R2 (10 Go) tient, et les limites d'ensemble ne dépassent pas celles d'avant (9 Go, 300 dépôts par jour)
  assert.ok(partage.TOTAL_MAX + FICHIERS_MAX <= 9e9 && partage.PAR_JOUR + FICHIERS_PAR_JOUR <= 300);

  // signalement seul, puis détail, puis partition
  let r = await signale();
  assert.equal(r.status, 201);
  const { id } = await r.json();
  let [l] = lignes();
  assert.deepEqual(Object.keys(l), ['id', 'recu', 'fin', 'etat', 'texte', 'type', 'octets']);  // rien d'autre n'est gardé
  assert.deepEqual([l.id, l.fin, l.etat, l.texte, l.type], [id, dansJours(JOURS), ETAT, null, null]);
  assert.equal((await ajoute(id, '{"texte":" Rien ne se passe. "}')).status, 204);
  assert.equal(lignes()[0].texte, 'Rien ne se passe.');
  assert.equal((await ajoute(id, JSON.stringify({ texte: 'é'.repeat(TEXTE_MAX + 5) }))).status, 204);
  assert.equal(lignes()[0].texte.length, TEXTE_MAX);
  assert.equal((await ajoute(id, 'partition', '.PDF')).status, 204);
  [l] = lignes();
  assert.deepEqual([l.type, l.octets, s.objets.get(`signalement-${id}`).toString()], ['.pdf', 9, 'partition']);
  assert.equal((await ajoute(id, 'autre', '.pdf')).status, 409);  // une seule
  assert.equal(s.objets.size, 1);

  // personne ne relit un signalement ni sa partition depuis internet, par /partage non plus
  assert.equal((await fetch(`${A}?id=${id}`)).status, 405);
  assert.equal((await fetch(`${s.url}/partage?id=signalement-${id}`)).status, 404);

  // refus
  assert.equal((await signale('pas du JSON')).status, 400);
  assert.equal((await signale('x'.repeat(ETAT_MAX + 1))).status, 413);
  assert.equal((await signale(ETAT, { origin: 'https://ailleurs.example' })).status, 403);
  assert.equal((await ajoute('A'.repeat(22), '{"texte":"x"}')).status, 404);
  assert.equal((await ajoute('../x', '{"texte":"x"}')).status, 404);
  const { id: b } = await (await signale()).json();
  assert.equal((await ajoute(b, '{"texte":"  "}')).status, 400);
  assert.equal((await ajoute(b, 'abc', '.exe')).status, 400);
  assert.equal((await ajoute(b, '', '.pdf')).status, 400);
  const DB = { prepare: (sql) => { let a = []; const q = { bind: (...x) => { a = x; return q; }, run: async () => s.base.prepare(sql).run(...a), all: async () => ({ results: s.base.prepare(sql).all(...a) }) }; return q; } };
  const direct = (i, PARTAGES, taille = 3) => onRequest({ request: new Request(`${A}?id=${i}&type=.pdf`, { method: 'PUT', body: 'abc', headers: { 'content-length': String(taille) } }), env: { DB, PARTAGES } });
  assert.equal((await direct(b, {}, FICHIER_MAX + 1)).status, 413);
  s.base.prepare('UPDATE signalements SET octets = ? WHERE id = ?').run(FICHIERS_MAX - 2, id);
  assert.equal((await ajoute(b, 'abc', '.pdf')).status, 503);  // plus de place

  // trois mois passés : effacés avec leur partition, par un autre signalement comme par une simple visite
  for (const suite of [() => signale(), () => fetch(`${s.url}/compte?e=visite`, { method: 'POST' })]) {
    vide();
    const { id: vieux } = await (await signale()).json();
    await ajoute(vieux, 'abc', '.pdf');
    s.base.prepare('UPDATE signalements SET fin = ?').run(dansJours(-1));
    await suite();
    assert.ok(!s.objets.size && !lignes().some((x) => x.id === vieux));
  }

  // limites du jour : partitions ratées comptées, envois simultanés compris ; un signalement reste possible sans partition
  vide();
  let ecritures = 0;
  const casse = { put: async () => { ecritures++; throw new Error('R2 en panne'); }, delete: async () => {} };
  const { id: c } = await (await signale()).json();
  const erreur = console.error; console.error = () => {};
  for (let i = 0; i < FICHIERS_PAR_JOUR + 5; i++) await direct(c, casse);
  console.error = erreur;
  assert.equal(ecritures, FICHIERS_PAR_JOUR);
  assert.deepEqual([lignes()[0].type, lignes()[0].octets], [null, 0]);
  const statuts = (await Promise.all(Array.from({ length: SIGNALEMENTS_PAR_JOUR + 9 }, () => signale()))).map((x) => x.status);
  assert.equal(statuts.filter((x) => x === 201).length, SIGNALEMENTS_PAR_JOUR - 1);
  console.log('Signalements : OK');
} finally {
  await s.ferme();
  s.base.close();
  fs.rmSync(tmp, { recursive: true, force: true });
}
