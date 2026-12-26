// Dépôt d'un fichier sur le site assemblé, dans Chrome (~20 s) :
//   node site/essais/depot_fichier.mjs [--dossier site/dist] [--url <site>] [--pdf <partition>] [--port 8673]
// Safari (iPhone) vide le corps d'un envoi FormData avec un fichier quand un Service Worker le relaie. Sur le site local, sw.js
// est servi avec ce défaut simulé : le dépôt doit réussir quand même (le fichier ne passe pas par le Service Worker).
// Code de sortie : 0 partition ouverte, 1 dépôt refusé.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-depot-'));
const LIT = 'await r.arrayBuffer()';
const commeSafari = (chemin, b) => {
  if (chemin !== '/sw.js') return b;
  const t = b.toString('utf8');
  if (!t.includes(LIT)) throw new Error('sw.js ne lit plus le corps des requêtes : revoir cet essai');
  return Buffer.from(t.replace(LIT, "((r.headers.get('content-type') ?? '').startsWith('multipart/') ? new ArrayBuffer(0) : await r.arrayBuffer())"));
};
const serveur = arg('--url') ? null : await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8673)),
  base: path.join(profil, 'compteur.sqlite'), transforme: commeSafari });
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: path.join(profil, 'chrome'), protocolTimeout: 300_000, args: ['--no-first-run', '--no-default-browser-check'] });
let code = 1;
try {
  const page = await navigateur.newPage();
  await page.goto((arg('--url') ?? serveur.url).replace(/\/$/, '') + '/chanter/', { waitUntil: 'domcontentloaded' });
  for (const f = Date.now() + 600_000; Date.now() < f && !await page.$('#fichier').catch(() => null);) {
    await page.evaluate(() => document.querySelector('.prep-site button:not([disabled])')?.click()).catch(() => {});
    await new Promise((ok) => setTimeout(ok, 300));
  }
  const nom = path.join(profil, 'Été à deux voix' + path.extname(arg('--pdf', 'x.musicxml')));  // nom accentué : gardé tel quel
  fs.copyFileSync(arg('--pdf', 'site/essais/essai.musicxml'), nom);
  await (await page.$('#fichier')).uploadFile(nom);
  await page.waitForFunction(() => document.querySelector('#structure, .erreur'), { timeout: 240_000 });
  const r = await page.evaluate(async () => ({ ouverte: !!document.querySelector('#structure'), texte: document.querySelector('.erreur')?.innerText,
    projets: await (await fetch('/api/projets')).text() }));
  const nomGarde = r.projets.normalize('NFC').includes('Été à deux voix');
  code = r.ouverte && nomGarde ? 0 : 1;
  console.log(code ? 'ÉCHEC' : 'juste', r.ouverte ? 'partition ouverte' : r.texte, nomGarde ? '' : r.projets.slice(0, 300));
} catch (e) { console.log('ÉCHEC', e.message); } finally {
  await navigateur.close();
  await serveur?.ferme();
}
process.exit(code);
