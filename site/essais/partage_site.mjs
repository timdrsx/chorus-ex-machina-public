// Partage par lien dans Chrome (sans tête, profils jetables), ~2 min : un petit chant est généré, son lien créé, ouvert dans un autre
// profil à la taille d'un téléphone, joué, puis supprimé.
//   node site/essais/partage_site.mjs [--dossier site/dist] [--port 8677] [--url <site en ligne>/chanter/] [--donnees <racine>] [--sortie <dossier>]
// Critères : rien n'est déposé avant le clic ; le serveur ne reçoit jamais la clé, et ne garde rien de lisible ; le téléphone ne
// charge ni moteur ni service worker ; le son sort et la partition suit ; le lien supprimé ne marche plus ; aucune erreur de page ni CSP.
// Code de sortie : 0 tout juste, 1 un critère manqué, 3 erreur.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, defaut) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : defaut);
const puppeteer = createRequire(path.join(path.resolve(arg('--donnees', '.')), 'navigateur', 'package.json'))('puppeteer-core');
const SORTIE = path.resolve(arg('--sortie', 'livraisons/partage_site'));
fs.mkdirSync(SORTIE, { recursive: true });
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = null) => {
  if (!ok) code = 1;
  dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom}${detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 400)}`);
};
const TITRE = 'chant-a-partager';
const note = (pas, octave) => `<note><pitch><step>${pas}</step><octave>${octave}</octave></pitch><duration>1</duration><type>quarter</type>`
  + '<lyric number="1"><syllabic>single</syllabic><text>la</text></lyric></note>';
const partie = (id, octave) => `<part id="${id}">${[1, 2, 3, 4, 5, 6].map((n) => `<measure number="${n}">${n > 1 ? '' : '<attributes><divisions>1</divisions><key><fifths>0</fifths></key>'
  + '<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>'}${['C', 'D', 'E', 'C'].map((p) => note(p, octave)).join('')}</measure>`).join('')}</part>`;
const PARTITION = path.join(SORTIE, `${TITRE}.musicxml`);
fs.writeFileSync(PARTITION, '<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>'
  + '<score-part id="P1"><part-name>Soprano</part-name></score-part><score-part id="P2"><part-name>Alto</part-name></score-part></part-list>'
  + partie('P1', 5) + partie('P2', 4) + '</score-partwise>');

const local = arg('--url', null);
const serveur = local ? null : await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8677)), base: path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'partage-')), 'p.sqlite') });
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-partage-')), protocolTimeout: 600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--disable-sync', '--enable-unsafe-webgpu', '--enable-features=Vulkan', '--autoplay-policy=no-user-gesture-required'] });
const fin = async (c) => { await navigateur.close().catch(() => {}); await serveur?.ferme().catch(() => {}); process.exit(c); };
setTimeout(() => { dit('ÉCHEC  délai de 9 min dépassé'); fin(3); }, 540_000);
const surveille = (page, nom) => {
  page.on('pageerror', (e) => critere(`erreur de la page (${nom})`, false, e.message));
  page.on('console', (m) => { if (/Content Security Policy/.test(m.text())) critere(`CSP (${nom})`, false, m.text()); });
  page.on('dialog', (d) => d.accept());
};

try {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 1366, height: 900 });
  surveille(page, 'PC');
  const envois = [];
  page.on('request', (r) => { if (new URL(r.url()).pathname === '/partage') envois.push(r.method()); });
  await page.goto(local ?? serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  for (const f = Date.now() + 300_000; Date.now() < f; await dort(300)) {
    if (await page.evaluate(() => {
      document.querySelector('.prep-site button:not([disabled])')?.click();
      return !!window.CHORUS_SITE?.stats && !document.querySelector('.prep-site');
    }).catch(() => false)) break;
  }
  await page.waitForSelector('#fichier', { timeout: 120_000 });
  dit('Prêt.');
  await (await page.$('#fichier')).uploadFile(PARTITION);
  await page.waitForFunction(() => /^#\/p\//.test(location.hash), { timeout: 60_000 });
  const id = await page.evaluate(() => location.hash.split('/')[2]);
  await page.waitForSelector('.onglets', { timeout: 120_000 });
  await page.evaluate((i) => { location.hash = `#/p/${i}/4`; }, id);
  await page.waitForSelector('#gen');
  await page.click('#gen');
  await page.waitForSelector('#part-cree', { timeout: 400_000 });
  await dort(1500);
  critere('rien n’est envoyé avant le clic', envois.length === 0, envois);
  await (await page.$('#partage')).screenshot({ path: path.join(SORTIE, 'pc-avant.png') });
  await page.click('#part-cree');
  await page.waitForSelector('#part-lien', { timeout: 60_000 });
  const lien = await page.$eval('#part-lien', (x) => x.value);
  await (await page.$('#partage')).screenshot({ path: path.join(SORTIE, 'pc-apres.png') });
  const [, ident, cle] = /#(.{22})\.(.{43})$/.exec(lien);
  if (serveur) {
    const garde = serveur.objets.get(ident), fiche = serveur.base.prepare('SELECT * FROM partages').all();
    critere('rien de lisible sur le serveur', !!garde && !['Soprano', 'score-partwise', 'ID3', TITRE].some((m) => garde.includes(m)), { octets: garde?.length, fiche });
    critere('le serveur ne reçoit pas la clé', !JSON.stringify([serveur.journal, fiche]).includes(cle));
  }
  await page.evaluate(() => { location.hash = '#/'; });
  await page.waitForSelector('#partages .partage-ligne', { timeout: 20_000 });
  critere('lien retrouvé sur l’accueil', await page.$eval('#partages', (x) => !x.hidden));

  // le téléphone d'un choriste : profil neuf, petit écran
  const autre = await navigateur.createBrowserContext(), tel = await autre.newPage();
  await tel.setViewport({ width: 390, height: 760, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  surveille(tel, 'téléphone');
  const demandes = [];
  tel.on('request', (r) => demandes.push(new URL(r.url()).pathname));
  await tel.evaluateOnNewDocument(() => {  // ce qui sort vers la carte son
    const c = AudioNode.prototype.connect;
    AudioNode.prototype.connect = function (d, ...a) {
      if (d instanceof AudioDestinationNode) { const n = window.sonde ??= this.context.createAnalyser(); c.call(this, n); }
      return c.call(this, d, ...a);
    };
    window.niveau = () => { const x = new Float32Array(window.sonde.fftSize); window.sonde.getFloatTimeDomainData(x); return Math.max(...x.map(Math.abs)); };
  });
  const debut = Date.now();
  await tel.goto(lien, { waitUntil: 'domcontentloaded' });
  await tel.waitForSelector('#rep-partition svg g.measure', { timeout: 20_000 });
  dit(`Partition affichée en ${Date.now() - debut} ms.`);
  critere('titre du chant', (await tel.$eval('#titre', (x) => x.textContent)).includes(TITRE.slice(0, 5)), await tel.$eval('#titre', (x) => x.textContent));
  critere('ni moteur ni service worker', !demandes.some((d) => /pyodide|onnx|voix\/|sw\.js|api\.js/.test(d))
    && !(await tel.evaluate(async () => (await navigator.serviceWorker.getRegistrations()).length)), demandes.length);
  critere('pas de débordement en largeur', await tel.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await tel.screenshot({ path: path.join(SORTIE, 'telephone.png'), fullPage: true });
  await tel.tap('#rep-jouer');
  await tel.waitForFunction(() => document.querySelector('.mesure-jouee') && !document.querySelector('.trait-lecture').hidden
    && /mesure [3-6]/.test(document.querySelector('#rep-ou').textContent), { timeout: 40_000 });
  const suite = [];
  for (let i = 0; i < 6; i++) { suite.push(await tel.evaluate(() => [niveau(), document.querySelector('.trait-lecture').style.transform, document.querySelector('#rep-ou').textContent])); await dort(250); }
  critere('le son sort', Math.max(...suite.map((x) => x[0])) > 0.01, suite.map((x) => +x[0].toFixed(3)));
  critere('le trait suit', new Set(suite.map((x) => x[1])).size >= 4, suite.at(-1)[2]);
  critere('pendant l’écoute, bouton Pause et partition à l’écran', await tel.evaluate(() => document.querySelector('#rep-jouer').getBoundingClientRect().top >= 0
    && document.querySelector('#rep-partition').getBoundingClientRect().bottom <= innerHeight + 8));
  await tel.screenshot({ path: path.join(SORTIE, 'telephone-joue.png') });
  await tel.select('#rep-ma', 'Alto');
  await tel.click('[data-mode="sans"]');
  critere('choix de la voix', await tel.$eval('[data-mode="sans"]', (b) => b.getAttribute('aria-pressed') === 'true'));
  await tel.$eval('#rep-tempo', (x) => { x.value = Math.round(x.max * 0.4); x.dispatchEvent(new Event('change')); });
  await dort(2500);
  critere('tempo changé, le son continue', await tel.evaluate(() => niveau() > 0.001 && /Pause/.test(document.querySelector('#rep-jouer').textContent)));

  await tel.goto('about:blank');
  await tel.goto(lien.slice(0, -4), { waitUntil: 'domcontentloaded' });
  await tel.waitForSelector('[role=alert]');
  critere('lien incomplet expliqué', /incomplet/.test(await tel.$eval('[role=alert]', (x) => x.textContent)));
  await tel.goto('about:blank');
  await tel.goto(lien.slice(0, -4) + (lien.endsWith('AAAA') ? 'BBBB' : 'AAAA'), { waitUntil: 'domcontentloaded' });
  await tel.waitForSelector('[role=alert]');
  critere('lien abîmé expliqué', /abîmé/.test(await tel.$eval('[role=alert]', (x) => x.textContent)));

  await page.click('#partages [data-efface]');
  await page.waitForFunction(() => document.querySelector('#partages').hidden, { timeout: 30_000 });
  await tel.goto('about:blank');
  await tel.goto(lien, { waitUntil: 'domcontentloaded' });
  await tel.waitForSelector('[role=alert]');
  critere('lien supprimé : ne marche plus', /ne marche plus/.test(await tel.$eval('[role=alert]', (x) => x.textContent)));
  if (serveur) critere('contenu effacé du serveur', serveur.objets.size === 0);
  await page.evaluate((i) => { location.hash = `#/p/${i}/4`; }, id);
  await page.waitForSelector('#part-cree', { timeout: 30_000 });
  critere('un nouveau lien peut être créé', true);
} catch (e) {
  dit('ERREUR ' + (e.stack ?? e)); code = 3;
}
await fin(code);
