// Annuler la génération des pistes, dans Chrome (sans tête, profil jetable, taille d'un téléphone), ~2 min :
//   node site/essais/annule_generation.mjs [--dossier site/dist] [--port 8672] [--url http://127.0.0.1:8643/] [--sortie <dossier>]
// --url : l'appli locale déjà lancée, ou le site en ligne (…/chanter/), au lieu du site assemblé. Critères : un appui seul n'arrête rien, « Non, continuer »
// continue, « Oui, arrêter » arrête (délai mesuré), rien ne repart en rouvrant la page, et une nouvelle génération finit.
// Sur le site : écran gardé allumé pendant la génération, même en allant voir une autre étape, puis rendu ; de même pendant l'écoute des pistes.
// Code de sortie : 0 tout juste, 1 un critère manqué, 3 erreur.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, defaut) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : defaut);
const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const SORTIE = arg('--sortie', 'livraisons/annule_generation');
fs.mkdirSync(SORTIE, { recursive: true });
// la partition d'essai, chantée en quelques secondes, est répétée pour qu'on ait le temps de changer d'étape
const PARTITION = path.join(SORTIE, 'essai_long.musicxml');
fs.writeFileSync(PARTITION, fs.readFileSync(arg('--partition', 'site/essais/essai.musicxml'), 'utf8').replace(/(<part id=[^>]*>)([\s\S]*?)(<\/part>)/g,
  (_, debut, mesures, bout) => { let n = 0; return debut + mesures.repeat(Number(arg('--fois', 5))).replace(/(<measure[^>]*number=")[^"]*/g, (_m, a) => a + ++n) + bout; }));
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = null) => {
  if (!ok) code = 1;
  dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom}${detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 300)}`);
};
const local = arg('--url', null);
const serveur = local ? null : await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8672)) });
const url = local ?? serveur.url + '/chanter/';
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-annule-')), protocolTimeout: 600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--disable-sync', '--enable-unsafe-webgpu', '--enable-features=Vulkan'] });
const fin = async (c) => { await navigateur.close().catch(() => {}); await serveur?.ferme().catch(() => {}); process.exit(c); };
setTimeout(() => { dit('ÉCHEC  délai de 14 min dépassé'); fin(3); }, 840_000);

async function ouvre(ancre = '#/') {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 390, height: 760, isMobile: true, hasTouch: true });
  await page.evaluateOnNewDocument(() => {  // écran : demandes et rendus comptés, sans dépendre de la machine d'essai
    window.ecranVu = { demandes: 0, rendus: 0 };
    Object.defineProperty(navigator, 'wakeLock', { configurable: true, value: { request: async () => {
      window.ecranVu.demandes++;
      return { released: false, async release() { this.released = true; window.ecranVu.rendus++; } };
    } } });
  });
  page.on('pageerror', (e) => critere('erreur de la page', false, e.message));
  await page.goto(url + ancre, { waitUntil: 'domcontentloaded' });
  if (url.includes('/chanter/')) {  // site : premier chargement
    for (const f = Date.now() + 300_000; Date.now() < f; await dort(300)) {
      if (await page.evaluate(() => {
        document.querySelector('.prep-site button:not([disabled])')?.click();
        return !!window.CHORUS_SITE?.stats && !document.querySelector('.prep-site');
      }).catch(() => false)) break;
    }
  }
  return page;
}

const allume = (page) => page.evaluate(() => window.ecranVu.demandes - window.ecranVu.rendus);
const SITE = url.includes('/chanter/');  // l'appli locale calcule sur le serveur : l'écran n'y est pas gardé
const ecran = async (page, nom, voulu) => { if (SITE) { const n = await allume(page); critere(nom, n === voulu, { n }); } };

try {
  let page = await ouvre();
  await page.waitForSelector('#fichier', { timeout: 120_000 });
  dit('Prêt.');
  await (await page.$('#fichier')).uploadFile(path.resolve(PARTITION));
  await page.waitForFunction(() => /^#\/p\//.test(location.hash), { timeout: 60_000 });
  const id = await page.evaluate(() => location.hash.split('/')[2]);
  const api = (m, u) => page.evaluate(async (m_, u_) => (await fetch(`/api/projets/${u_}`, { method: m_ })).json(), m, u);
  while ((await api('GET', id)).statut === 'lecture') await dort(500);
  const travail = () => api('GET', `${id}/travail`);
  await page.evaluate((i) => { location.hash = `#/p/${i}/4`; }, id);
  await page.waitForSelector('#gen');
  await ecran(page, 'écran libre avant la génération', 0);
  await page.tap('#gen');
  await page.waitForSelector('#gen-annule', { timeout: 60_000 });
  await dort(2500);
  await page.screenshot({ path: path.join(SORTIE, '1-bouton.png') });
  await ecran(page, 'écran gardé pendant la génération', 1);
  await page.evaluate((i) => { location.hash = `#/p/${i}/2`; }, id);
  await dort(5000);
  if ((await travail()).etat === 'en cours') await ecran(page, 'écran gardé depuis une autre étape', 1);
  else critere('génération encore en cours après le détour', false);
  await page.evaluate((i) => { location.hash = `#/p/${i}/4`; }, id);
  await page.waitForSelector('#gen-annule', { timeout: 60_000 });
  await page.tap('#gen-annule');
  await dort(2500);  // la question reste malgré la progression redessinée chaque seconde
  await page.screenshot({ path: path.join(SORTIE, '2-question.png') });
  critere('la question reste affichée', !!await page.$('#gen-arrete'));
  critere('un appui seul n’arrête rien', (await travail()).etat === 'en cours' && !(await travail()).annule);
  await page.tap('#gen-continue');
  critere('« Non, continuer » continue', (await travail()).etat === 'en cours' && !!await page.$('#gen-annule'));
  await page.tap('#gen-annule');
  await page.waitForSelector('#gen-arrete');
  const t = Date.now();
  await page.tap('#gen-arrete');
  await page.waitForSelector('#gen', { timeout: 180_000 });
  critere('arrêtée', (await travail()).etat === 'aucun', { s: (Date.now() - t) / 1000 });
  await page.screenshot({ path: path.join(SORTIE, '3-annulee.png') });
  await dort(5000);
  await ecran(page, 'écran rendu après l’annulation', 0);
  await page.close();
  page = await ouvre(`#/p/${id}/4`);
  await page.waitForSelector('#gen', { timeout: 120_000 }).catch(() => null);
  await dort(3000);
  critere('rien ne repart en rouvrant', (await travail()).etat === 'aucun');
  await page.tap('#gen');
  await page.waitForFunction(() => /fichiers prêts|a échoué/.test(document.querySelector('#pistes')?.textContent ?? ''), { timeout: 600_000, polling: 1000 });
  const j = await travail();
  critere('relancée jusqu’au bout', j.etat === 'fini', j.message);
  await dort(5000);
  await ecran(page, 'écran rendu à la fin', 0);
  // écoute, étape « Pistes » : le mélange des voix, puis un enregistrement
  await page.waitForFunction('repetition?.gMesures?.length', { timeout: 60_000 });
  const touche = async (s) => { await page.$eval(s, (e) => e.scrollIntoView({ block: 'center' })); await page.tap(s); };
  await touche('#rep-jouer');
  await page.waitForFunction('repetition.moteur.enMarche', { timeout: 60_000 });
  await ecran(page, 'écran gardé pendant l’écoute', 1);
  // l'écoute amène la partition à l'écran : toucher le bouton pendant ce défilement tombe à côté
  await page.waitForFunction(() => { const y = scrollY, fixe = y === window.yVu; window.yVu = y; return fixe; }, { polling: 250, timeout: 10_000 });
  await touche('#rep-jouer'); await dort(300);
  await ecran(page, 'écran rendu à la pause', 0);
  await page.evaluate(() => document.querySelector('.piste audio').play()); await dort(500);
  await ecran(page, 'écran gardé pendant un enregistrement', 1);
  await page.evaluate(() => { location.hash = '#/'; }); await dort(500);
  await ecran(page, 'écran rendu en quittant l’étape', 0);
  await api('DELETE', id);
} catch (e) { console.error(e); code = 3; }
dit(code ? 'ÉCHEC' : 'tout juste');
await fin(code);
