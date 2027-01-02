// Parcours d'un débutant sur le site, sans rien savoir : il ne suit que l'aide et les boutons rouges (~1 min 30 ; ~3 min avec le chant) :
//   node site/essais/parcours_debutant.mjs [--dossier site/dist] [--sortie <dossier>] [--largeur 1280 --hauteur 800] [--chant] [--images]
// Contrôles : à chaque écran, le cadre « que faire ici » et le bouton « Aide » sont là, et le bouton de la suite est visible ; chaque
// bouton nommé entre « … » par l'aide existe à l'écran avec ce nom ; le chant d'exemple et un PDF se lisent ; un PDF ouvre la page de
// vérification, jamais l'éditeur en plein écran ; l'aide s'ouvre et se ferme ; un cadre replié le reste ; rien ne déborde.
// --images : refait les captures du mode d'emploi (site/web/aide/*.webp). Le site doit être assemblé. Code 0 : tout juste.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const SORTIE = path.resolve(arg('--sortie', 'site/captures'));
const IMAGES = process.argv.includes('--images') && path.resolve('site/web/aide');
const CHANT = process.argv.includes('--chant') || IMAGES;
const width = Number(arg('--largeur', IMAGES ? 1100 : 1280)), height = Number(arg('--hauteur', 800)), mobile = width < 768;
for (const d of [SORTIE, IMAGES]) if (d) fs.mkdirSync(d, { recursive: true });
const t0 = Date.now(), dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = null) => {
  if (!ok) code = 1;
  console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(3)} s] ${ok ? 'juste ' : 'ÉCHEC '} ${nom}${ok || detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 400)}`);
};
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-debutant-'));
const serveur = await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8683)), base: path.join(profil, 'compteur.sqlite') });
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: profil, protocolTimeout: 600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--enable-unsafe-webgpu', '--autoplay-policy=no-user-gesture-required'] });
try {
  const page = await navigateur.newPage();
  await page.setViewport({ width, height, deviceScaleFactor: mobile ? 2 : 1, isMobile: mobile, hasTouch: mobile });
  await page.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: 'light' }]);
  page.on('pageerror', (e) => { critere('erreur dans la page', false, e.message); setTimeout(() => navigateur.close().catch(() => {}), 2000); });  // inutile d'attendre la suite
  page.on('console', (m) => { if (/Content Security Policy/.test(m.text())) critere('CSP', false, m.text()); });
  let k = 0;
  const capture = async (nom, fullPage = true) => {
    await dort(400);
    await page.screenshot({ path: path.join(SORTIE, `${String(++k).padStart(2, '0')}-${nom}.png`), fullPage });
    critere(`${nom} : rien ne déborde`, await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  };
  // ce que montre la fenêtre, à l'endroit où la page est défilée ; « montre » : ce que l'image doit contenir
  const image = async (nom, h, montre) => {
    if (!IMAGES) return;
    await page.setViewport({ width, height: h });
    await dort(900);
    critere(`image ${nom} : montre ${montre}`, await page.evaluate((s) => { const r = document.querySelector(s)?.getBoundingClientRect(); return !!r?.height && r.top >= 0 && r.bottom <= innerHeight; }, montre));
    await page.screenshot({ path: path.join(IMAGES, `${nom}.webp`), type: 'webp', quality: 80, captureBeyondViewport: false });
    await page.setViewport({ width, height });
  };
  // le cadre d'aide est ouvert, et les boutons qu'il nomme (« … ») sont écrits pareil à l'écran ; « absents » : ceux d'un autre moment
  const aide = async (nom, absents = []) => {
    const r = await page.evaluate((absents) => {
      const a = document.querySelector('.aide-etape'), reste = document.querySelector('main').cloneNode(true);
      reste.querySelectorAll('.aide-etape').forEach((x) => x.remove());
      const net = (s) => s.replace(/\s+/g, ' ');
      return { ouvert: !!a?.open && a.offsetHeight > 0, bouton: !!document.querySelector('.aide-bouton')?.offsetHeight,
        manque: [...(a?.textContent ?? '').matchAll(/«\s*([^»]+?)\s*»/g)].map((x) => net(x[1])).filter((x) => !absents.includes(x) && !net(reste.textContent).includes(x)) };
    }, absents);
    critere(`${nom} : aide affichée, boutons nommés présents`, r.ouvert && r.bouton && !r.manque.length, r);
  };
  const visible = async (nom, sel) => critere(`${nom} : suite visible (${sel})`, await page.evaluate((s) => { const e = document.querySelector(s), r = e?.getBoundingClientRect();
    return !!r?.height && e.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }, sel));
  const verification = () => page.waitForFunction(() => document.querySelector('#a-relire:not(.attend)') && document.querySelector('#onglet g.note'), { timeout: 60_000, polling: 200 });

  await page.goto(serveur.url + '/', { waitUntil: 'networkidle0' });
  await capture('accueil');
  await page.click('.une .bouton');
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 60_000 });
  await capture('premiere-visite');
  await image('telechargement', 500, '.prep-site button');
  await page.click('.prep-site button');
  await page.waitForSelector('#fichier', { timeout: 60_000 });
  await dort(600);
  await capture('partition');
  await image('partition', 700, '#exemple');
  await visible('partition', '.depot-bouton');
  await aide('partition', ['Créer les pistes']);

  // l'aide : ouverte par le bouton, une question dépliée, fermée par Échap
  await page.click('.aide-bouton');
  await page.waitForSelector('dialog.aide[open]');
  await page.click('dialog.aide [data-question=fichier] summary');
  await capture('aide', false);
  critere('aide : réponse lisible', await page.$eval('dialog.aide [data-question=fichier]', (d) => d.open && d.offsetHeight > 100));
  await page.keyboard.press('Escape');
  await dort(200);
  critere('aide : fermée par Échap', !(await page.$('dialog.aide')));

  // le chant d'exemple
  await page.click('#exemple');
  await verification();
  await capture('verification-exemple');
  await aide('vérification', ['Relire', '✓ Juste']);
  critere('exemple : rien à relire, quatre voix', await page.evaluate(() => document.querySelector('#a-relire').className.includes('fini') && Object.keys(etat.P.lignes).length === 4),
    await page.evaluate(() => [document.querySelector('#a-relire').innerText, Object.keys(etat.P.lignes)]));
  await page.click('.aide-etape summary');
  await page.click(mobile ? '#vers3' : '#ar-suite');
  await page.waitForSelector('#lancer');
  await page.waitForFunction(() => /Durée/.test(document.querySelector('#estimation')?.textContent ?? ''), { timeout: 120_000 });
  await capture('reglages');
  await image('reglages', 700, '.v-ecoute');
  await aide('réglages');
  await page.evaluate(() => document.querySelector('#lancer').scrollIntoView({ block: 'center' }));
  await visible('réglages', '#lancer');
  await page.goBack();
  await verification();
  critere('aide repliée : elle le reste', await page.$eval('.aide-etape', (a) => !a.open));
  await page.click('.aide-etape summary');

  // un PDF : le chant d'exemple imprimé par Chrome ; la page de vérification s'ouvre, pas l'éditeur en plein écran
  const svg = await page.evaluate(async () => { const t = await verovioPret();
    t.setOptions({ pageWidth: 2100, pageHeight: 2970, scale: 40, adjustPageHeight: false, header: 'auto', footer: 'none', breaks: 'auto', svgHtml5: false });
    t.loadData(await (await fetch('exemple.musicxml')).text()); return t.renderToSVG(1); });
  const feuille = await navigateur.newPage();
  await feuille.setContent(`<style>@page{size:A4;margin:0}body{margin:0}svg{width:210mm;height:296mm;display:block}</style>${svg}`);
  const pdf = path.join(SORTIE, 'Au clair de la lune.pdf');
  await feuille.pdf({ path: pdf, format: 'A4', printBackground: true });
  await feuille.close();
  await page.evaluate(() => { location.hash = '#/'; });
  await page.waitForSelector('#fichier');
  await (await page.$('#fichier')).uploadFile(pdf);
  await page.waitForFunction(() => document.querySelector('#as-lire, #a-relire:not(.attend), .erreur'), { timeout: 60_000, polling: 200 });
  const scan = !!(await page.$('#as-lire'));
  critere('PDF : lu sans passer pour un scan', !scan);
  if (!scan) {
    await verification();
    critere('PDF : page de vérification, pas le plein écran', await page.evaluate(() => !document.body.classList.contains('atelier-ouvert') && scrollY === 0));
    await visible('PDF', mobile ? '#vers3' : '#a-relire button');
    await capture('verification-pdf');
    // deux doutes ajoutés à la main (la lecture est juste) : le cadre orange, puis la mesure ouverte par son bouton
    await page.evaluate(() => { for (const rang of [2, 5]) { const n = ed.index.portees[0].filter((x) => x.mesure === rang);
      ed.index.doutes.push({ rang, part: 0, staff: 1, indice: 0.9, raisons: ['une note paraît trop haute'], notes: [n[1].id] }); } barreDoutes(); });
    await aide('vérification, cadre orange', ['✓ Juste']);  // « Juste » : une fois la mesure ouverte
    await capture('verification-orange');
    await image('verification', 700, '#ar-ouvre');
    await page.click('#ar-ouvre');
    await page.waitForSelector('#dp-lu svg', { timeout: 30_000 });
    await dort(1500);
    critere('relire : consigne et bouton « Juste »', await page.evaluate(() => /Juste/.test(document.querySelector('.dp-consigne, .dp-info')?.textContent ?? '') && !!document.querySelector('#dp-juste')));
    await capture('mesure', false);
    await image('correction', 700, '#dp-juste');
  }

  if (CHANT) {
    await page.evaluate(() => { location.hash = '#/'; });
    await page.waitForSelector('.liste-projets a');
    await page.evaluate(() => [...document.querySelectorAll('.liste-projets a')].find((a) => /exemple/.test(a.textContent)).click());
    await verification();
    await page.click('#vers3');
    await page.waitForSelector('#r-qualite');
    await page.evaluate(() => { const q = document.querySelector('#r-qualite'); q.value = '8'; q.dispatchEvent(new Event('change')); document.querySelector('#lancer').click(); });
    await page.waitForSelector('#gen-suivi');
    await capture('creation');
    await page.waitForFunction(() => /fichiers prêts|a échoué/.test(document.querySelector('#pistes')?.textContent ?? ''), { timeout: 400_000, polling: 500 });
    await page.waitForSelector('#rep-partition svg', { timeout: 60_000 });
    await dort(1500);
    await capture('pistes');
    await aide('pistes', ['Téléchargements']);
    await image('pistes', 700, '#rep-jouer');
  }
  await page.goto(serveur.url + '/aide/', { waitUntil: 'networkidle0' });
  await page.evaluate(async () => { for (const i of document.images) { i.loading = 'eager'; await i.decode().catch(() => {}); } });
  const images = await page.evaluate(() => [...document.images].map((i) => [i.src.split('/').pop(), i.naturalWidth, i.naturalHeight, +i.getAttribute('width'), +i.getAttribute('height')]));
  if (!IMAGES) critere('mode d’emploi : images présentes, aux dimensions annoncées', images.length >= 6 && images.every(([, l, h, a, b]) => l === a && h === b), images);
  await capture('mode-emploi');
  await page.goto(serveur.url + '/ecoute/', { waitUntil: 'networkidle0' });
  critere('écoute : aide du choriste', await page.$eval('#aide-ecoute', (a) => a.open));
  await capture('ecoute-sans-lien');
} catch (e) {
  critere('parcours', false, String(e.stack ?? e));
} finally {
  await navigateur.close();
  await serveur.ferme();
  try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 }); } catch { /* Chrome tient encore son profil jetable */ }
}
console.log(code ? 'Des contrôles ont échoué.' : 'Tout est juste.');
process.exit(code);
