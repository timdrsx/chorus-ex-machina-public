// Étape 2 quittée pendant que « Écouter chaque voix » ou « Corriger la lecture » se charge, dans Chrome (~20 s) :
//   node site/essais/quitte_onglet.mjs [--dossier site/dist] [--port 8672]
// Les réponses du moteur sont retardées, l'écran (ou l'onglet) est quitté avant : aucune erreur, aucun message, et
// l'onglet ouvert ensuite se charge normalement. Code de sortie : 0 tout juste, 1 un critère manqué.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-onglet-'));
const serveur = await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8672)), base: path.join(profil, 'compteur.sqlite') });
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: path.join(profil, 'chrome'), protocolTimeout: 120_000, args: ['--no-first-run', '--no-default-browser-check'] });
let manques = 0;
const critere = (nom, ok, detail = '') => { if (!ok) manques += 1; console.log(`${ok ? 'juste ' : 'ÉCHEC '} ${nom} ${ok ? '' : JSON.stringify(detail)}`); };
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
try {
  const page = await navigateur.newPage();
  let erreurs = [];
  page.on('pageerror', (e) => erreurs.push(e.stack ?? e.message));
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  for (const f = Date.now() + 75_000; Date.now() < f && !await page.$('#fichier').catch(() => null); await dort(300)) {
    await page.evaluate(() => document.querySelector('.prep-site button:not([disabled])')?.click()).catch(() => {});
  }
  if (!await page.$('#fichier')) throw new Error('site pas prêt : ' + await page.evaluate(() => document.body.innerText.slice(0, 900)));
  await (await page.$('#fichier')).uploadFile(path.resolve('site/essais/essai.musicxml'));
  await page.waitForSelector('#score svg', { timeout: 60_000 });
  const verif = await page.evaluate(() => location.hash);
  // chaque réponse de ces adresses arrive avec 1 s de retard ; `demandes` : celles déjà parties
  await page.evaluate(() => {
    window.demandes = 0;
    for (const f of ['get', 'texte']) { const vrai = api[f]; api[f] = async (u) => {
      if (!/controle\.musicxml|edition/.test(u)) return vrai(u);
      window.demandes += 1; const r = await vrai(u); await new Promise((ok) => setTimeout(ok, 1000)); return r; }; }
  });
  const va = async (hash) => { await page.evaluate((h) => { location.hash = h; }, hash); await page.waitForSelector(hash === '#/' ? '#fichier' : '.onglets', { timeout: 20_000 }); };
  const onglet = async (o) => { await page.evaluate((x) => { window.demandes = 0; document.querySelector(`.onglets [data-o=${x}]`).click(); }, o); await page.waitForFunction(() => window.demandes > 0, { timeout: 20_000 }); };
  const propre = async (nom) => {
    await dort(2600);  // les réponses en retard (deux à la suite pour l'éditeur) sont arrivées
    const message = await page.evaluate(() => (document.querySelector('#toast.vu') ? document.querySelector('#toast').textContent : ''));
    critere(nom, !erreurs.length && !message, { erreurs, message });
    erreurs = [];
  };
  for (const [o, nom] of [['lignes', 'Écouter chaque voix'], ['correction', 'Corriger la lecture']]) {
    await va(verif); await dort(1500); erreurs = [];
    await onglet(o);
    await va('#/');
    await propre(`« ${nom} » quitté pour l'accueil`);
  }
  await va(verif); await dort(1500); erreurs = [];
  await onglet('correction'); await onglet('lignes');
  await propre('« Corriger la lecture » puis « Écouter chaque voix »');
  critere('« Écouter chaque voix » affiché', !!await page.$('#score svg'));
  await onglet('lignes'); await onglet('correction');
  await propre('« Écouter chaque voix » puis « Corriger la lecture »');
  critere('« Corriger la lecture » affiché', !!await page.$('#v-lu g.note'));
} catch (e) {
  critere('scénario mené au bout', false, String(e.stack ?? e));
} finally {
  await navigateur.close();
  await serveur.ferme();
  try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 }); } catch { /* Chrome le tient encore */ }
}
console.log(manques ? `${manques} critère(s) manqué(s)` : 'Tout est juste.');
process.exit(manques ? 1 : 0);
