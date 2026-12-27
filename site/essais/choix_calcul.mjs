// Choix entre carte graphique et processeur (rapport 31) sur le site assemblé, ~1 min 30 :
//   node site/essais/choix_calcul.mjs --donnees <racine des données> --dossier <site assemblé> [--port 8676]
// 1. carte graphique lente (l'essai de vitesse est servi avec un résultat truqué, comme sur un Pixel) : le site passe au processeur,
//    même si l'on appuie sur « Générer » avant la fin de l'essai, et le chant va au bout ;
// 2. page rouverte : le choix est gardé, aucun nouvel essai ;
// 3. page tombée pendant l'essai de la carte graphique : elle n'est pas reprise.
// Code de sortie : 0 tout juste, 1 un écart.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, d) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const puppeteer = createRequire(path.resolve(arg('--donnees', '.'), 'navigateur/package.json'))('puppeteer-core');
const TRUQUE = `if (new URLSearchParams(location.search).get('ep') === 'webgpu') { postMessage({ pass: .4, base: .1, final: null }); }
else setTimeout(() => postMessage({ pass: .07, base: .03, final: 1.4 }), 4000);`;
const serveur = await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8676)),
  transforme: (chemin, octets) => (chemin.endsWith('/essai_vitesse.mjs') ? Buffer.from(TRUQUE) : octets) });
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-choix-'));
const nav = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: profil, protocolTimeout: 600_000,
  args: ['--no-first-run', '--disable-sync', '--disable-background-networking', '--enable-unsafe-webgpu'] });
let code = 0;
const verifie = (nom, ok, x = '') => { console.log(`${ok ? 'ok   ' : 'ÉCHEC'} ${nom} ${x}`); if (!ok) code = 1; };
try {
  const page = await nav.newPage();
  const essais = [];
  page.on('workercreated', (w) => { if (w.url().includes('essai_vitesse')) essais.push(w.url()); });
  page.on('dialog', (d) => d.accept());
  const pret = () => page.waitForFunction(() => window.CHORUS_SITE?.stats && !document.querySelector('.prep-site'), { timeout: 300_000, polling: 300 });
  const ep = () => page.evaluate(() => window.CHORUS_SITE.stats.ep);
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 120_000 });
  await page.click('.prep-site button');
  await pret();
  verifie('au départ, la carte graphique', await ep() === 'webgpu', await ep());
  await (await page.$('#fichier')).uploadFile(path.resolve('site/essais/essai.musicxml'));
  await page.waitForFunction(() => /^#\/p\/[^/]+\/[2-9]/.test(location.hash), { timeout: 120_000 });
  const id = await page.evaluate(() => location.hash.split('/')[2]);
  for (;;) {
    if (await page.evaluate(async (i) => (await (await fetch(`/api/projets/${i}`)).json()).statut, id) === 'pret') break;
    await new Promise((ok) => setTimeout(ok, 500));
  }
  await page.evaluate((i) => { location.hash = `#/p/${i}/3`; }, id);
  await page.waitForSelector('#lancer');
  await page.waitForFunction(() => /vitesse/.test(document.getElementById('estimation')?.textContent), { timeout: 10_000 }).catch(() => {});
  verifie("l'essai est annoncé", /vitesse/.test(await page.$eval('#estimation', (x) => x.textContent)));
  await page.click('#lancer');  // avant la fin de l'essai
  await page.waitForFunction(() => /fichiers prêts|a échoué/.test(document.getElementById('pistes')?.textContent ?? ''), { timeout: 400_000, polling: 500 });
  verifie('pistes faites', /fichiers prêts/.test(await page.$eval('#pistes', (x) => x.textContent)));
  const d = await page.evaluate(() => window.CHORUS_SITE.diag());
  verifie('chant sur le processeur', await ep() === 'wasm' && d.stats.ep === 'wasm' && d.stats.appels.acoustique > 0, JSON.stringify(d.stats.appels));
  verifie('deux essais', essais.length === 2, essais.length);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await pret();
  await page.evaluate(() => window.CHORUS_SITE.essaiVitesse());
  verifie('rouverte : choix gardé, sans nouvel essai', await ep() === 'wasm' && essais.length === 2, `${await ep()} ${essais.length}`);
  await page.evaluate(() => { localStorage.removeItem('chorus-vitesse');
    addEventListener('pagehide', () => localStorage.setItem('chorus-vitesse-essai', JSON.stringify({ pass: .07, base: .03, final: 1.4 }))); });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await pret();
  await page.evaluate(() => window.CHORUS_SITE.essaiVitesse());
  verifie("tombée pendant l'essai : processeur, sans nouvel essai", await ep() === 'wasm' && essais.length === 2, `${await ep()} ${essais.length}`);
} catch (e) { console.error(e); code = 1; } finally {
  await nav.close().catch(() => {});
  await serveur.ferme().catch(() => {});
  try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 }); } catch { /* profil gardé */ }
}
process.exit(code);
