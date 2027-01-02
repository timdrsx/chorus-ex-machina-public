// Mise à jour du site dans un navigateur qui a déjà une version (~1 min, Chrome sans tête, sans moteur ni modèles) :
//   node site/essais/maj_site.mjs [--dossier site/dist] [--port 8659] [--travail <dossier>] [--captures <dossier>]
// Une copie légère du site assemblé (dans --travail, par défaut le dossier temporaire ; elle y reste, ~3 Mo et le
// profil de Chrome) est servie ; « publier » y change le numéro de version. Cas :
//   simple     : une version publiée page ouverte, puis « Recharger » ;
//   double     : deux versions publiées de suite, page ouverte : un seul bandeau, et la dernière version au bout ;
//   suspens    : un autre onglet a été fermé pendant une requête /api/ sans réponse (moteur en cours de démarrage) :
//                Chrome attend la fin de cette requête (5 min au plus) avant de laisser la place à la nouvelle version ;
//   ouverture  : version déjà en attente quand on ouvre la page.
// Critère : la page est rechargée et tenue par la nouvelle version en moins de 10 s. Code 0 : tout juste, 1 sinon.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const DOSSIER = path.resolve(arg('--dossier', 'site/dist'));
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const CAPTURES = arg('--captures');
if (CAPTURES) fs.mkdirSync(CAPTURES, { recursive: true });
const travail = fs.mkdtempSync(path.join(path.resolve(arg('--travail', os.tmpdir())), 'chorus-maj-'));
const copie = path.join(travail, 'dist');
const lourd = /[\\/]public[\\/](livraisons|voix|modules|paquets|appli[\\/]outils)([\\/]|$)/;
fs.cpSync(DOSSIER, copie, { recursive: true, filter: (f) => !lourd.test(f) && !f.endsWith('.sqlite') });
const pub = path.join(copie, 'public');
const manifeste = path.join(pub, 'site', 'fichiers.json');
let version = JSON.parse(fs.readFileSync(manifeste, 'utf8')).version;
let n = 0;
const publie = () => {
  const neuve = 'essai' + String(++n).padStart(7, '0');
  for (const f of [manifeste, path.join(pub, 'sw.js')]) fs.writeFileSync(f, fs.readFileSync(f, 'utf8').replaceAll(version, neuve));
  version = neuve;
};
const attends = (ms) => new Promise((ok) => setTimeout(ok, ms));
const serveur = await demarre({ dossier: copie, port: Number(arg('--port', 8659)), base: path.join(travail, 'c.sqlite') });
const navigateur = await puppeteer.launch({ executablePath: CHROME, headless: 'new', userDataDir: path.join(travail, 'profil'),
  args: ['--no-first-run', '--no-default-browser-check'] });
let echecs = 0;

async function cas(nom, prepare, { clique = true } = {}) {
  const ctx = await navigateur.createBrowserContext();
  const page = await ctx.newPage();
  await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  await page.goto(serveur.url + '/', { waitUntil: 'load' });
  await page.waitForFunction(async () => { await navigator.serviceWorker.ready; return !!navigator.serviceWorker.controller; }, { timeout: 20_000 });
  await page.reload({ waitUntil: 'load' });
  const maj = () => page.evaluate(async () => { const r = await navigator.serviceWorker.getRegistration(); await r.update(); });
  const attente = () => page.waitForFunction(async () => { const r = await navigator.serviceWorker.getRegistration(); return r.waiting && !r.installing; }, { timeout: 20_000, polling: 100 });
  await prepare({ ctx, page, maj, attente });
  let bandeaux = null;
  if (clique) {
    await page.waitForSelector('.bandeau-site button', { timeout: 10_000 });
    await attends(300);
    bandeaux = (await page.$$('.bandeau-site')).length;
    if (CAPTURES) await page.screenshot({ path: path.join(CAPTURES, `maj-${nom}.png`) });
  }
  const t = Date.now();
  const origine = await page.evaluate(() => performance.timeOrigin).catch(() => 0);  // « ouverture » : la page peut se recharger à cet instant
  if (clique) await (await page.$$('.bandeau-site button')).at(-1).click();
  let ok = false;
  while (!ok && Date.now() - t < 10_000) {
    await attends(200);
    // rechargée (ou ouverte), et tenue par la version publiée
    ok = await page.evaluate(async (o, v, c) => {
      if (c && performance.timeOrigin === o) return false;
      const r = await navigator.serviceWorker.getRegistration();
      return !!navigator.serviceWorker.controller && !r.waiting && !r.installing && r.active.state === 'activated'
        && (await caches.keys()).includes('chorus-coquille-' + v) && !document.querySelector('.bandeau-site');
    }, origine, version, clique).catch(() => false);
  }
  const s = ((Date.now() - t) / 1000).toFixed(1);
  const juste = ok && !(bandeaux > 1);
  if (!juste) echecs++;
  console.log(`${juste ? 'juste ' : 'MANQUÉ'} ${nom.padEnd(10)} ${ok ? `à jour en ${s} s` : 'toujours l\'ancienne version après 10 s'}${bandeaux ? `, ${bandeaux} bandeau(x)` : ''}`);
  await ctx.close();
}

try {
  await cas('simple', async ({ maj, attente }) => { publie(); await maj(); await attente(); });
  await cas('double', async ({ page, maj, attente }) => {
    publie(); await maj(); await attente(); await page.waitForSelector('.bandeau-site');
    publie(); await maj(); await attends(1500); await attente();
  });
  await cas('suspens', async ({ ctx, maj, attente }) => {
    const autre = await ctx.newPage();
    await autre.goto(serveur.url + '/credits/', { waitUntil: 'load' });
    await autre.evaluate(() => { fetch('/api/projets').catch(() => {}); });
    await attends(500);
    await autre.close();
    publie(); await maj(); await attente();
  });
  await cas('ouverture', async ({ page, maj, attente }) => { publie(); await maj(); await attente(); await page.reload({ waitUntil: 'load' }).catch(() => {}); }, { clique: false });
} catch (e) {
  echecs++;
  console.log('ERREUR', e.stack ?? e);
} finally {
  await navigateur.close();
  await serveur.ferme();
}
process.exit(echecs ? 1 : 0);
