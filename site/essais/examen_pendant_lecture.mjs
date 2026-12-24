// Déposer un fichier pendant qu'une lecture coupée repart seule, dans Chrome (sans tête, écran de téléphone, profil
// jetable ; ~5 min sur le portable) :
//   node site/essais/examen_pendant_lecture.mjs [--donnees <racine des données>] [--dossier site/dist-reprise]
//        [--url https://… (site en ligne)] [--sans-assembler] [--max 10] [--sortie livraisons/examen.json]
// 1. un faux scan de 3 pages, onglet fermé pendant la page 1, accueil rouvert : la lecture repart seule ;
// 2. « Examen du fichier… » doit alors répondre en moins de --max secondes (4 fois) ;
// 3. le même fichier redéposé rouvre la lecture en cours ; un autre attend, et la page dit derrière quelle partition ;
// 4. les deux lectures vont au bout, avec les mêmes notes.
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
const SORTIE = path.resolve(arg('--sortie', 'livraisons/examen.json'));
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PYTHON = path.join(DONNEES, '.venv/Scripts/python.exe');
const puppeteer = createRequire(path.join(DONNEES, 'navigateur', 'package.json'))('puppeteer-core');
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);

if (os.freemem() / 2 ** 30 < 4) { console.error('Refusé : moins de 4 Go libres.'); process.exit(2); }
const pages = [1, 2, 3].map((k) => path.join(DONNEES, `essais/banc_scans_travail/${CHANT}/p${k}/scan.png`));
if (!pages.every((p) => fs.existsSync(p))) { console.error(`Pages du faux scan ${CHANT} introuvables.`); process.exit(2); }
fs.mkdirSync(path.dirname(SORTIE), { recursive: true });
const PDF = path.join(path.dirname(SORTIE), `examen-${CHANT}.pdf`);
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

// examen d'un fichier : secondes entre le dépôt et l'annonce (ou la vue suivante, pour un PDF numérique)
async function examen(page, fichier) {
  // l'annonce d'un scan s'affiche à l'adresse de l'accueil : on en sort par son bouton
  await page.evaluate(() => { const b = document.querySelector('#as-autre'); if (b) b.click(); else location.hash = '#/'; });
  await page.waitForSelector('#fichier', { timeout: 60_000 });
  const t = Date.now();
  await (await page.$('#fichier')).uploadFile(fichier);
  await page.waitForFunction(() => document.querySelector('#as-lire') || /#\/p\//.test(location.hash), { timeout: 600_000, polling: 200 });
  return (Date.now() - t) / 1000;
}

try {
  let page = await ouvre(serveur.url + '/chanter/');
  res.etapes.examen_calme_s = await examen(page, PDF);
  dit(`Examen, moteur libre : ${res.etapes.examen_calme_s} s.`);
  await page.evaluate(() => { etat.P = null; });
  await page.click('#as-lire');
  await suit(page, (p) => /page 1 sur 3/.test(p));
  await page.close();
  dit('Onglet fermé pendant la page 1 ; accueil rouvert, la lecture repart seule.');
  page = await ouvre(serveur.url + '/chanter/');
  res.etapes.examens_occupes_s = [];
  for (let k = 0; k < 4; k++) {
    await new Promise((ok) => setTimeout(ok, 4000));
    const s = await examen(page, PDF);
    res.etapes.examens_occupes_s.push(s);
    dit(`Examen pendant une lecture : ${s} s ; ${JSON.stringify(await page.evaluate(() => window.CHORUS_SITE.diag()))}`);
  }
  critere('examen_pendant_lecture', Math.max(...res.etapes.examens_occupes_s) < Number(arg('--max', 10)), res.etapes.examens_occupes_s);
  const ident = () => page.evaluate(() => location.hash.split('/')[2]);
  const lire = async () => {
    await page.evaluate(() => { etat.P = null; });
    await page.click('#as-lire');
    await page.waitForFunction(() => /#\/p\//.test(location.hash), { timeout: 60_000, polling: 200 });
  };
  await lire();
  const premier = await ident();
  const n = await page.evaluate(async () => (await (await fetch('/api/projets')).json()).length);
  critere('meme_fichier_rouvre_sa_lecture', n === 1, { projets: n });
  const AUTRE = PDF.replace(/\.pdf$/, '-autre.pdf');
  fs.writeFileSync(AUTRE, Buffer.concat([fs.readFileSync(PDF), Buffer.from('\n% autre\n')]));
  await examen(page, AUTRE);
  await lire();
  const attente = await suit(page, (p) => /^En attente/.test(p));
  critere('attente_nomme_la_partition', /la lecture de « examen-042 » doit finir/.test(attente.at(-1)), attente.at(-1));
  await page.screenshot({ path: SORTIE.replace(/\.json$/, '.png') });
  await suit(page);
  const deux = await partition(page);
  const un = await page.evaluate(async (id) => {
    const i = await (await fetch(`/api/projets/${id}/edition/index`)).json();
    return JSON.stringify(i.portees);
  }, premier);
  critere('memes_notes', deux.notes > 0 && un === deux.index, { notes: deux.notes });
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
