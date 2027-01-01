// Boutons de téléchargement dans Chrome (sans tête, profil jetable), ~1 min : un petit chant est généré, puis chaque bouton est
// vraiment cliqué et le fichier reçu relu sur le disque. Lire l'adresse du bouton par fetch ne prouve rien : Chrome ne fait pas passer
// un lien « download » par le service worker, le clic recevait la page 404 du site (« Fichier non disponible sur le site »).
//   node site/essais/telecharge_site.mjs [--dossier site/dist] [--port 8679] [--url <site en ligne>/chanter/] [--donnees <racine>]
// Code de sortie : 0 tout juste, 1 un critère manqué, 3 erreur.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, defaut) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : defaut);
const puppeteer = createRequire(path.join(path.resolve(arg('--donnees', '.')), 'navigateur', 'package.json'))('puppeteer-core');
const TMP = fs.mkdtempSync(path.join(os.tmpdir(), 'telecharge-'));
const RECUS = path.join(TMP, 'recus');
fs.mkdirSync(RECUS);
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = null) => {
  if (!ok) code = 1;
  dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom}${detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 400)}`);
};
const TITRE = 'chant à télécharger';  // un accent et des espaces dans les noms de fichiers
const note = (pas) => `<note><pitch><step>${pas}</step><octave>4</octave></pitch><duration>1</duration><type>quarter</type>`
  + '<lyric number="1"><syllabic>single</syllabic><text>la</text></lyric></note>';
const partie = (id) => `<part id="${id}">${[1, 2].map((n) => `<measure number="${n}">${n > 1 ? '' : '<attributes><divisions>1</divisions><key><fifths>0</fifths></key>'
  + '<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>'}${['C', 'D', 'E', 'C'].map(note).join('')}</measure>`).join('')}</part>`;
const PARTITION = path.join(TMP, `${TITRE}.musicxml`);
fs.writeFileSync(PARTITION, '<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>'
  + '<score-part id="P1"><part-name>Soprano</part-name></score-part><score-part id="P2"><part-name>Alto</part-name></score-part></part-list>'
  + partie('P1') + partie('P2') + '</score-partwise>');

const local = arg('--url', null);
const serveur = local ? null : await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8679)), base: path.join(TMP, 'p.sqlite') });
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: path.join(TMP, 'profil'), protocolTimeout: 600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--disable-sync', '--enable-unsafe-webgpu', '--enable-features=Vulkan'] });
const fin = async (c) => { await navigateur.close().catch(() => {}); await serveur?.ferme().catch(() => {}); process.exit(c); };
setTimeout(() => { dit('ÉCHEC  délai de 9 min dépassé'); fin(3); }, 540_000);

try {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 1366, height: 900 });
  page.on('pageerror', (e) => critere('erreur de la page', false, e.message));
  page.on('console', (m) => { if (/Content Security Policy/.test(m.text())) critere('CSP', false, m.text()); });
  const cdp = await navigateur.target().createCDPSession();
  await cdp.send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: RECUS, eventsEnabled: true });
  const recus = new Map();
  cdp.on('Browser.downloadWillBegin', (e) => recus.set(e.guid, { nom: e.suggestedFilename, etat: 'inProgress' }));
  cdp.on('Browser.downloadProgress', (e) => { const r = recus.get(e.guid); if (r) r.etat = e.state; });

  // clique pour de bon, attend la fin du téléchargement, relit le fichier : nom attendu et premiers octets
  async function telecharge(quoi, selecteur, nomAttendu, debut) {
    recus.clear();
    for (const f of fs.readdirSync(RECUS)) fs.rmSync(path.join(RECUS, f));
    await page.waitForSelector(selecteur, { timeout: 15_000 });
    await page.$eval(selecteur, (x) => x.scrollIntoView({ block: 'center' }));
    await page.click(selecteur);
    for (const f = Date.now() + 30_000; Date.now() < f && ![...recus.values()].some((r) => r.etat !== 'inProgress');) await dort(200);
    const r = [...recus.values()];
    const fichiers = fs.readdirSync(RECUS).map((n) => ({ n, b: fs.readFileSync(path.join(RECUS, n)) }));
    critere(quoi, r.length === 1 && r[0].etat === 'completed' && nomAttendu.test(r[0].nom.normalize('NFC')) && fichiers.length === 1
      && fichiers[0].b.length > 300 && fichiers[0].b.subarray(0, 200).toString('latin1').includes(debut),
      { recus: r, octets: fichiers.map((x) => x.b.length) });
  }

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
  const musicxml = await page.evaluate(() => [...document.querySelectorAll('a[href$=".musicxml"]')].map((a) => a.getAttribute('href')));
  dit(`Liens MusicXML : ${JSON.stringify(musicxml)}`);
  for (const h of musicxml) await telecharge(`partition lue (${h.split('/').pop()})`, `a[href="${h}"]`, /\.musicxml$/, '<?xml');
  await telecharge('projet (.chorus)', 'a[href$="/projet.chorus"]', /\.chorus$/, 'PK');
  await page.evaluate((i) => { location.hash = `#/p/${i}/4`; }, id);
  await page.waitForSelector('#gen');
  await page.click('#gen');
  await page.waitForSelector('.piste a', { timeout: 400_000 });
  await dort(1500);
  await telecharge('une voix (MP3)', '.piste a', /^chant à télécharger.*\.mp3$/, 'ID3');
  await telecharge('toutes les voix (.zip)', '#pistes a.principal[href$=".zip"]', /\.zip$/, 'PK');
  critere('la page est restée en place', await page.evaluate((i) => location.hash === `#/p/${i}/4` && !!document.querySelector('.piste'), id));
  if (serveur) critere('rien demandé au réseau sous /api/', !serveur.journal.some((x) => x.chemin.startsWith('/api/')), serveur.journal.filter((x) => x.chemin.startsWith('/api/')).slice(0, 3));
} catch (e) {
  dit('ERREUR ' + (e.stack ?? e)); code = 3;
}
await fin(code);
