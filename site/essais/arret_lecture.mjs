// Dans Chrome (sans tête, profil jetable), ~1 min 30 par cas, avec un site assemblé ici :
//   node site/essais/arret_lecture.mjs arret|plein --donnees <racine> [--avant site/dist-prod] [--dossier site/dist-arret] [--port 8671]
// arret : un scan de 3 pages en cours de lecture est supprimé ; il disparaît, la lecture s'arrête (délai mesuré), le même
//   fichier redéposé est lu à neuf, et rien ne repart à la réouverture du site.
// plein : le site passe d'une ancienne version (--avant) à la nouvelle, stockage du navigateur plein : il doit démarrer,
//   en le disant, sans retélécharger sans fin les fichiers changés.
// Code de sortie : 0 tout juste, 1 un critère manqué, 3 erreur.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, defaut) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : defaut);
const CAS = process.argv[2];
const DONNEES = path.resolve(arg('--donnees', '.'));
const DOSSIER = arg('--dossier', 'site/dist-arret');
const AVANT = arg('--avant', 'site/dist-prod');
const PORT = Number(arg('--port', 8671));
const PDF = arg('--pdf', 'livraisons/reprise-042.pdf');  // fait par reprise_scan.mjs
const puppeteer = createRequire(path.join(DONNEES, 'navigateur', 'package.json'))('puppeteer-core');
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = null) => {
  if (!ok) code = 1;
  dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom}${detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 400)}`);
};
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-arret-')),
  args: ['--no-first-run', '--no-default-browser-check', '--disable-sync'] });
const fin = async (c) => { await navigateur.close().catch(() => {}); process.exit(c); };
setTimeout(() => { dit('ÉCHEC  délai de 6 min dépassé'); fin(3); }, 360_000);

// ouvre le site et attend le moteur (faux si le délai passe) ; plein : octets libres laissés au navigateur
async function ouvre(url, { limite = 120_000, plein = null } = {}) {
  const page = await navigateur.newPage();
  await page.goto(url + '/chanter/', { waitUntil: 'domcontentloaded' });
  if (plein != null) {
    const usage = await page.evaluate(async () => (await navigator.storage.estimate()).usage);
    await (await page.createCDPSession()).send('Storage.overrideQuotaForOrigin', { origin: url, quotaSize: Math.max(1, usage + plein) });
  }
  let vu = '';
  for (const f = Date.now() + limite; Date.now() < f; await dort(200)) {
    const x = await page.evaluate(() => {
      const b = document.querySelector('.prep-site button:not([disabled])');
      if (b) b.click();
      return { pret: !!document.querySelector('#fichier'), panne: document.querySelector('#recharge')?.closest('.carte')?.innerText,
        texte: document.querySelector('.prep-etat')?.textContent ?? '' };
    }).catch(() => ({}));  // page rechargée par la mise à jour
    if (x.texte) vu = x.texte;
    if (x.pret || x.panne) return { page, pret: x.pret, panne: x.panne, vu };
  }
  return { page, pret: false, vu };
}

async function arret() {
  const s = await demarre({ dossier: DOSSIER, port: PORT });
  let { page } = await ouvre(s.url);
  dit('Site prêt.');
  page.on('dialog', (d) => { dit('question : ' + d.message()); d.accept(); });
  const depose = async () => {
    await page.waitForSelector('#fichier', { timeout: 30_000 });
    await (await page.$('#fichier')).uploadFile(PDF);
    await page.waitForSelector('#as-lire', { timeout: 60_000 });
    await page.click('#as-lire');
    await page.waitForFunction(() => /^#\/p\//.test(location.hash), { timeout: 30_000 });
    return page.evaluate(() => location.hash.split('/')[2]);
  };
  const progres = () => page.evaluate(() => (etat.P?.id === etat.id && etat.P.statut === 'lecture' && etat.P.progres) || '');
  const attend = async (re, ms) => {
    for (const f = Date.now() + ms; Date.now() < f; await dort(200)) if (re.test(await progres())) return true;
    return false;
  };
  const a = await depose();
  critere('lecture_en_cours', await attend(/Lecture du scan : page 1/, 90_000), await progres());
  await dort(4000);
  await page.waitForSelector('#supprimer', { timeout: 5000 });
  await page.screenshot({ path: path.join('livraisons', 'arret_lecture.png') });
  await page.evaluate(() => document.querySelector('#supprimer').click());
  await page.waitForSelector('#fichier', { timeout: 15_000 });
  const t = Date.now();
  const liste = await page.evaluate(async () => (await fetch('/api/projets')).json());
  critere('disparue_tout_de_suite', liste.length === 0, { s: (Date.now() - t) / 1000 });
  const b = await depose();
  critere('relue_a_neuf', b !== a && await attend(/^(Préparation des pages|Lecture du scan)/, 60_000), { s: (Date.now() - t) / 1000, progres: await progres() });
  await page.waitForSelector('#supprimer', { timeout: 5000 });
  await page.evaluate(() => document.querySelector('#supprimer').click());
  await page.waitForSelector('#fichier', { timeout: 15_000 });
  await dort(1500);
  await page.close();  // site fermé juste après la suppression
  ({ page } = await ouvre(s.url));
  await dort(3000);
  const apres = await page.evaluate(async () => {
    const noms = [];
    try {
      const d = await (await navigator.storage.getDirectory()).getDirectoryHandle('chorus-projets');
      for await (const [n, h] of d.entries()) if (h.kind === 'directory') noms.push(n);
    } catch { /* rien */ }
    return { liste: await (await fetch('/api/projets')).json(), noms };
  });
  critere('rien_ne_repart', !apres.liste.length && !apres.noms.length, apres);
  await s.ferme();
}

async function plein() {
  const libre = Number(arg('--libre', -5e6));  // négatif : le quota est déjà dépassé
  let s = await demarre({ dossier: AVANT, port: PORT });
  let v = await ouvre(s.url);
  critere('ancienne_version_prete', v.pret);
  await v.page.close();
  await s.ferme();
  s = await demarre({ dossier: DOSSIER, port: PORT });
  for (const [nom, attente] of [['mise_a_jour', 6000], ['visite_suivante', 2000], ['encore', 1000]]) {
    const debut = s.journal.length;
    v = await ouvre(s.url, { limite: 45_000, plein: libre });
    await dort(attente);
    const lus = s.journal.slice(debut).filter((x) => x.octets);
    const fois = Math.max(0, ...Object.values(Object.groupBy(lus, (x) => x.chemin)).map((l) => l.length));
    const x = await v.page.evaluate(async () => ({ bandeau: document.querySelector('.bandeau-site')?.innerText,
      caches: (await caches.keys()).filter((n) => /coquille/.test(n)) })).catch(() => null);
    critere(nom, v.pret && fois <= 4, { pret: v.pret, panne: v.panne, vu: v.vu, reseau_mo: +(lus.reduce((n, l) => n + l.octets, 0) / 1e6).toFixed(1), meme_fichier: fois, ...x });
    if (nom === 'encore') critere('nouvelle_version_servie', await v.page.evaluate(async (ver) => (await (await fetch('/site/fichiers.json')).json()).version === ver,
      JSON.parse(fs.readFileSync(path.join(DOSSIER, 'public/site/fichiers.json'), 'utf8')).version));
    await v.page.close();
  }
  await s.ferme();
}

try { await { arret, plein }[CAS](); } catch (e) { console.error(e); code = 3; }
dit(code ? 'ÉCHEC' : 'tout juste');
await fin(code);
