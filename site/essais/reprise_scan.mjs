// Lecture d'un scan coupée puis reprise, dans Chrome (sans tête, écran de téléphone, profil jetable) :
//   node site/essais/reprise_scan.mjs [--donnees <racine des données>] [--dossier site/dist-reprise] [--port 8661]
//                                     [--url https://… (site en ligne, au lieu d'un site assemblé ici)] [--chant 042] [--sortie livraisons/reprise_scan.json] [--sans-assembler]
// 1. lecture d'une traite d'un faux scan de 3 pages (la référence) ;
// 2. le même scan, onglet fermé pendant la page 2, puis rouvert : la lecture doit repartir seule, sans repasser par la
//    page 1, et rendre la même partition ;
// 3. l'écran est demandé allumé pendant la lecture et rendu à la fin ; une seule progression, sans « Seconde lecture ».
// Code de sortie : 0 tout juste, 1 un critère manqué, 2 impossible ici, 3 erreur.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, defaut) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : defaut);
const DONNEES = path.resolve(arg('--donnees', '.'));
const DOSSIER = arg('--dossier', 'site/dist-reprise');
const CHANT = arg('--chant', '042');
const SORTIE = path.resolve(arg('--sortie', 'livraisons/reprise_scan.json'));
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PYTHON = path.join(DONNEES, '.venv/Scripts/python.exe');
const puppeteer = createRequire(path.join(DONNEES, 'navigateur', 'package.json'))('puppeteer-core');
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);

if (os.freemem() / 2 ** 30 < 4) { console.error('Refusé : moins de 4 Go libres.'); process.exit(2); }
const pages = [1, 2, 3].map((k) => path.join(DONNEES, `essais/banc_scans_travail/${CHANT}/p${k}/scan.png`));
if (!pages.every((p) => fs.existsSync(p))) { console.error(`Pages du faux scan ${CHANT} introuvables.`); process.exit(2); }
fs.mkdirSync(path.dirname(SORTIE), { recursive: true });
const PDF = path.join(path.dirname(SORTIE), `reprise-${CHANT}.pdf`);
execFileSync(PYTHON, ['-X', 'utf8', '-c', `
import sys, pymupdf
from PIL import Image
doc = pymupdf.open()
for f in sys.argv[2:]:
    im = Image.open(f)
    dpi = im.info.get('dpi', (200,))[0]
    page = doc.new_page(width=im.width * 72 / dpi, height=im.height * 72 / dpi)
    page.insert_image(page.rect, filename=f)
doc.save(sys.argv[1])`, PDF, ...pages], { stdio: ['ignore', 'ignore', 'inherit'] });
const URL_SITE = arg('--url', null);
if (!URL_SITE && !process.argv.includes('--sans-assembler')) {
  dit('Assemblage du site…');
  execFileSync(process.execPath, ['site/assemble.mjs', '--sortie', DOSSIER, '--donnees', DONNEES, '--sans-compteur'],
    { stdio: ['ignore', 'ignore', 'inherit'] });
}

const PROFIL = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-reprise-'));
const serveur = URL_SITE ? { url: URL_SITE.replace(/\/$/, ''), ferme: async () => {} } : await demarre({ dossier: DOSSIER, port: Number(arg('--port', 8661)) });
const navigateur = await puppeteer.launch({ executablePath: CHROME, headless: 'new', userDataDir: PROFIL,
  protocolTimeout: 3600_000, args: ['--no-first-run', '--no-default-browser-check', '--disable-sync'] });
const res = { criteres: {}, etapes: {} };
let code = 0;
const critere = (nom, ok, detail = null) => {
  res.criteres[nom] = { ok: !!ok, detail };
  if (!ok) code = 1;
  dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom}${detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 300)}`);
};

async function ouvre(adresse) {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 390, height: 844, isMobile: true, hasTouch: true });
  await page.evaluateOnNewDocument(() => {  // écran : demandes et rendus comptés, sans dépendre de la machine d'essai
    window.ecranVu = { demandes: 0, rendus: 0 };
    Object.defineProperty(navigator, 'wakeLock', { configurable: true, value: { request: async () => {
      window.ecranVu.demandes++;
      return { released: false, async release() { this.released = true; window.ecranVu.rendus++; } };
    } } });
  });
  page.on('pageerror', (e) => critere('page_sans_erreur', false, e.message));
  await page.goto(adresse, { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => document.querySelector('.prep-site button:not([disabled])') || document.querySelector('#fichier')
    || /#\/p\//.test(location.hash), { timeout: 120_000 });
  const b = await page.$('.prep-site button:not([disabled])');
  if (b) await b.click();
  await page.waitForFunction(() => window.CHORUS_SITE?.pret && !document.querySelector('.prep-site'), { timeout: 900_000, polling: 500 });
  await page.evaluate(() => window.CHORUS_SITE.pret);
  return page;
}
async function depose(page) {
  await page.waitForSelector('#fichier', { timeout: 60_000 });
  await (await page.$('#fichier')).uploadFile(PDF);
  await page.waitForSelector('#as-lire', { timeout: 120_000 });
  const annonce = await page.$eval('.alerte-scan', (e) => e.innerText);
  await page.evaluate(() => { etat.P = null; });  // l'état du scan précédent ne doit pas passer pour celui-ci
  await page.click('#as-lire');
  return annonce;
}
// textes de la vue de lecture, jusqu'à ce que fin(texte) soit vrai ; null : jusqu'à la fin de la lecture
async function suit(page, fin = null) {
  const vus = [];
  for (const limite = Date.now() + 1500_000; Date.now() < limite;) {
    const e = await page.evaluate(() => ({ statut: etat.P?.statut, progres: etat.P?.progres,
      texte: document.querySelector('.spinner')?.parentElement?.innerText ?? '' }));
    if (e.texte && vus.at(-1) !== e.texte) vus.push(e.texte);
    if (fin?.(e.progres ?? '')) return vus;
    if (e.statut === 'erreur') throw new Error('lecture en erreur');
    if (e.statut === 'pret') { if (fin) throw new Error('lecture finie avant la coupure'); return vus; }
    await new Promise((ok) => setTimeout(ok, 300));
  }
  throw new Error('délai dépassé');
}
// notes et syllabes lues, sans les identifiants
const partition = (page) => page.evaluate(async () => {
  const j = async (u) => (await fetch(u)).json();
  const i = await j(`/api/projets/${etat.id}/edition/index`);
  return { index: JSON.stringify(i.portees), notes: i.portees.flat().filter((x) => !x.silence).length };
});

try {
  let page = await ouvre(serveur.url + '/chanter/');
  dit('Site prêt.');
  let t = Date.now();
  await depose(page);
  const traite = await suit(page);
  res.etapes.traite_s = Math.round((Date.now() - t) / 1000);
  const ref = await partition(page);
  dit(`Lecture d'une traite : ${res.etapes.traite_s} s, ${ref.notes} notes.`);
  res.traite = traite;
  critere('une_seule_progression', !traite.some((x) => /Seconde lecture/.test(x)) && traite.some((x) => /page 3 sur 3/.test(x)));
  critere('consigne_affichee', traite.some((x) => /Gardez cette page à l'écran/.test(x)));
  critere('temps_mesure', traite.some((x) => /d'après la vitesse de cet appareil/.test(x)),
    await page.evaluate(() => localStorage.getItem('chorus-secondes-par-page')));
  await new Promise((ok) => setTimeout(ok, 500));
  const ecran = await page.evaluate(() => window.ecranVu);
  critere('ecran_allume_puis_rendu', ecran.demandes >= 1 && ecran.rendus === ecran.demandes, ecran);

  await page.evaluate(() => { location.hash = '#/'; });
  const annonce = await depose(page);
  critere('annonce_de_cet_appareil', /sur cet appareil/.test(annonce));
  await suit(page, (p) => /page 2 sur 3/.test(p));
  await new Promise((ok) => setTimeout(ok, 3000));
  await page.screenshot({ path: SORTIE.replace(/\.json$/, '.png') });
  const adresse = page.url();
  await page.close();
  dit('Onglet fermé pendant la page 2.');
  t = Date.now();
  page = await ouvre(adresse);
  const reprise = await suit(page);
  res.etapes.reprise_s = Math.round((Date.now() - t) / 1000);
  res.reprise = reprise;
  const lues = [...new Set(reprise.flatMap((x) => [...x.matchAll(/page (\d) sur 3/g)].map((m) => +m[1])))];
  critere('reprise_a_la_page_2', lues.join() === '2,3', lues);
  const deux = await partition(page);
  critere('meme_partition', ref.notes > 0 && deux.index === ref.index, { traite: ref.notes, reprise: deux.notes });
} catch (e) {
  res.erreur = String(e?.stack ?? e);
  console.error(res.erreur);
  code = 3;
} finally {
  await navigateur.close().catch(() => navigateur.process()?.kill('SIGKILL'));
  await serveur.ferme().catch(() => {});
}
fs.writeFileSync(SORTIE, JSON.stringify(res, null, 1));
dit(`Résultat : ${SORTIE} ; ${code ? 'ÉCHEC' : 'tout juste'}.`);
process.exit(code);
