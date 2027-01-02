// Génération en cours montrée sur la page d'accueil, dans Chrome (sans tête, profil jetable, taille d'un téléphone), ~1 min :
//   node site/essais/accueil_generation.mjs [--dossier site/dist] [--port 8673] [--url http://127.0.0.1:8643/] [--sortie <dossier>]
// --url : l'appli locale déjà lancée, ou le site en ligne (…/chanter/), au lieu du site assemblé. Critères : revenir à
// l'accueil n'arrête pas la génération, son avancement est à côté du nom de la bonne partition et progresse, le lien mène
// aux pistes, un second chant lancé pendant ce temps attend puis part tout seul, et chaque fin est annoncée sans recharger la page.
// Code de sortie : 0 tout juste, 1 un critère manqué, 3 erreur.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, defaut) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : defaut);
const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const SORTIE = arg('--sortie', 'livraisons/accueil_generation');
fs.mkdirSync(SORTIE, { recursive: true });
// la partition d'essai, chantée en quelques secondes, est répétée pour qu'on ait le temps de changer de partition,
// avec un silence entre deux : l'avancement se compte en phrases
const SILENCE = '<measure number="0"><note><rest measure="yes"/><duration>4</duration></note></measure>';
const PARTITION = path.join(SORTIE, 'essai_long.musicxml');
fs.writeFileSync(PARTITION, fs.readFileSync(arg('--partition', 'site/essais/essai.musicxml'), 'utf8').replace(/(<part id=[^>]*>)([\s\S]*?)(<\/part>)/g,
  (_, debut, mesures, bout) => { let n = 0; return debut + (mesures + SILENCE).repeat(Number(arg('--fois', 8))).replace(/(<measure[^>]*number=")[^"]*/g, (_m, a) => a + ++n) + bout; }));
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = null) => {
  if (!ok) code = 1;
  dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom}${detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 300)}`);
};
const local = arg('--url', null);
const serveur = local ? null : await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8673)) });
const url = local ?? serveur.url + '/chanter/';
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-accueil-')), protocolTimeout: 600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--disable-sync', '--enable-unsafe-webgpu', '--enable-features=Vulkan'] });
const fin = async (c) => { await navigateur.close().catch(() => {}); await serveur?.ferme().catch(() => {}); process.exit(c); };
setTimeout(() => { dit('ÉCHEC  délai de 14 min dépassé'); fin(3); }, 840_000);

let derniere = null;  // page ouverte, pour le relevé en cas d'échec
async function ouvre(ancre = '#/') {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 390, height: 760, isMobile: true, hasTouch: true });
  derniere = page;
  page.on('console', (m) => { if (['error', 'warn'].includes(m.type())) dit(`console : ${m.text().slice(0, 600)}`); });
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

try {
  const page = await ouvre();
  await page.waitForSelector('#fichier', { timeout: 120_000 });
  dit('Prêt.');
  const api = (m, u) => page.evaluate(async (m_, u_) => (await fetch(`/api/${u_}`, { method: m_ })).json(), m, u);
  const depose = async () => {
    await page.evaluate(() => { location.hash = '#/'; });
    await page.waitForSelector('#fichier');
    await (await page.$('#fichier')).uploadFile(path.resolve(PARTITION));
    await page.waitForFunction(() => /^#\/p\//.test(location.hash), { timeout: 60_000 });
    const id = await page.evaluate(() => decodeURIComponent(location.hash.split('/')[2]));
    while ((await api('GET', `projets/${id}`)).statut === 'lecture') await dort(500);
    return id;
  };
  const accueil = async () => { await page.evaluate(() => { location.hash = '#/'; }); await page.waitForSelector('#liste a[data-id]'); };
  const etiquette = (id) => page.evaluate((i) => document.querySelector(`#liste a[data-id="${i}"] .gen-etat`)?.textContent ?? null, id);
  const lance = async (id) => {
    await page.evaluate((i) => { location.hash = `#/p/${i}/4`; }, id);
    await page.waitForSelector('#gen');
    await page.tap('#gen');
    await page.waitForSelector('#gen-annule', { timeout: 60_000 });
  };
  const attend = (id, motif, ms) => page.waitForFunction((i, m) => new RegExp(m).test(
    document.querySelector(`#liste a[data-id="${i}"] .gen-etat`)?.textContent ?? ''), { timeout: ms, polling: 200 }, id, motif)
    .then(() => true, () => false);

  const a = await depose();
  const b = await depose();
  await accueil();
  await dort(2500);
  critere('rien sans génération', (await etiquette(a)) === '' && (await etiquette(b)) === '');
  await lance(a);
  await accueil();
  critere('en cours, à côté du bon nom', await attend(a, 'création des pistes', 15_000) && (await etiquette(b)) === '', await etiquette(a));
  await page.screenshot({ path: path.join(SORTIE, '1-en-cours.png') });
  critere('le lien mène aux pistes', await page.evaluate((i) => document.querySelector(`#liste a[data-id="${i}"]`).getAttribute('href').endsWith('/4'), a));
  critere('l’écran ne déborde pas', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await lance(b);
  await accueil();
  await attend(b, '.', 15_000);
  critere('second chant lancé pendant le premier : il attend', /attente/.test(await etiquette(b)), { a: await etiquette(a), b: await etiquette(b) });
  await page.evaluate(() => document.querySelector('#recentes').scrollIntoView());
  await page.screenshot({ path: path.join(SORTIE, '2-deux.png') });
  // même moteur de calcul que le chant : les deux se croisent sans se gêner
  critere('extrait écouté pendant le chant', await page.evaluate(async (i) => {
    const P = await (await fetch(`/api/projets/${i}`)).json();
    const r = await fetch(`/api/projets/${i}/apercu`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ligne: Object.keys(P.lignes)[0], m1: 1, m2: 2 }) });
    return r.status === 200;
  }, b));
  const vus = new Set();
  const vusB = new Set();
  for (const f = Date.now() + 600_000; Date.now() < f; await dort(300)) {
    const [x, y] = [await etiquette(a), await etiquette(b)];
    vus.add(x);
    vusB.add(y);
    if (![x, y].some((e) => /création|assemblage|attente/.test(e))) break;
  }
  critere('l’avancement progresse', vus.size > 2, [...vus]);
  critere('le second part tout seul', [...vusB].some((e) => /création|assemblage/.test(e)), [...vusB]);
  critere('les deux fins annoncées', (await etiquette(a)) === 'pistes prêtes' && (await etiquette(b)) === 'pistes prêtes', { a: await etiquette(a), b: await etiquette(b) });
  await page.screenshot({ path: path.join(SORTIE, '3-finies.png') });
  for (const id of [a, b]) {
    const j = await api('GET', `projets/${id}/travail`);
    critere('pistes faites', j.etat === 'fini', j.message);
    await api('DELETE', `projets/${id}`);
  }
} catch (e) {
  console.error(e);
  code = 3;
  await derniere?.screenshot({ path: path.join(SORTIE, 'echec.png') }).catch(() => {});
  dit('état : ' + JSON.stringify(await derniere?.evaluate(async () => ({ ecran: document.querySelector('main')?.innerText.slice(0, 400),
    toast: document.querySelector('.toast, #toast')?.textContent, moteur: await Promise.race([window.CHORUS_SITE?.diag?.(), new Promise((ok) => setTimeout(() => ok('sans réponse'), 10_000))]) }))
    .catch((x) => String(x))));
}
dit(code ? 'ÉCHEC' : 'tout juste');
await fin(code);
