// Vérification sur ordinateur : la mesure d'origine et la mesure lue côte à côte (Chrome sans tête, ~1 min) :
//   node site/essais/relecture_pc.mjs --pdf <partition numérique> [--dossier site/dist | --url https://… ou http://127.0.0.1:8643 --appli]
// À 1500 × 770, 1366 × 768 et 1000 × 720, en page et en plein écran, « Suivante » amène chaque mesure à relire : original à gauche, lecture à
//   droite, tous deux dans la fenêtre, jamais sous la palette ; place inconnue : la ligne voisine est montrée ; partition
//   entière : la mesure est encadrée sur l'original et visible des deux côtés. (Trois doutes sont posés à la main.)
// Code de sortie : 0 tout juste, 1 un contrôle manqué, 3 erreur.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, d) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const SORTIE = arg('--sortie', 'livraisons/relecture-pc');
fs.mkdirSync(SORTIE, { recursive: true });
const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = null) => { if (!ok) code = 1; dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom}${detail == null || ok ? '' : ' — ' + JSON.stringify(detail).slice(0, 500)}`); };
const url = arg('--url', null), APPLI = process.argv.includes('--appli');
const serveur = url ? { url, ferme: async () => {} } : await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8675)) });
const nav = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: 'new', protocolTimeout: 300_000,
  userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-relecture-pc-')), args: ['--no-first-run', '--no-default-browser-check', '--disable-sync'] });
try {
  const page = await nav.newPage();
  await page.setViewport({ width: 1500, height: 770 });
  page.on('pageerror', (e) => critere('page_sans_erreur', false, e.message));
  await page.goto(serveur.url + (APPLI ? '/' : '/chanter/'), { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled]), #fichier', { timeout: 60_000 });
  if (await page.$('.prep-site button')) await page.click('.prep-site button');
  await page.waitForSelector('#fichier', { timeout: 240_000 });
  await dort(1000);
  await (await page.$('#fichier')).uploadFile(path.resolve(arg('--pdf')));
  await page.waitForFunction(() => /^#\/p\/[^/]+\/2/.test(location.hash) && document.querySelector('.onglets button'), { timeout: 180_000, polling: 500 });
  await page.evaluate(() => { if (!document.querySelector('#v-lu')) [...document.querySelectorAll('.onglets button')].find((b) => b.dataset.o === 'correction').click(); });
  await page.waitForFunction(() => ed.placesLues && ed.index && document.querySelector('#v-lu svg'), { timeout: 120_000, polling: 300 });
  critere('place_de_chaque_mesure', await page.evaluate(() => listeMesures().every(([m]) => ed.places[m])));
  const DOUTES = await page.evaluate(() => { const n = listeMesures().length, r = [1, Math.floor(n / 2), n - 2], p = partiesVues().indexOf(true);
    ed.index.doutes = r.map((rang) => ({ rang, part: p, staff: 1, indice: 1, raisons: ['essai'] })); etat.P.alertes = []; barreDoutes(); marque(); return r; });
  // bandeau de la vérification, « Juste » en vert et plus grand que ses voisins, sortie de l'éditeur visible, puis retour par le bandeau
  await page.evaluate(() => { if (!document.querySelector('#atelier').classList.contains('plein')) document.querySelector('#ed-plein').click(); ouvreMesure(mesuresDouteuses()[1][0]); }); await dort(900);
  const b = await page.evaluate(() => { const r = (s) => { const e = document.querySelector(s), c = e.getBoundingClientRect(); return { h: c.height, l: c.width, vu: e.contains(document.elementFromPoint(c.x + c.width / 2, c.y + c.height / 2)), fond: getComputedStyle(e).backgroundColor }; };
    return { juste: r('#dp-juste'), voisin: r('#dp-ecoute'), sortie: r('#ed-plein'), annule: r('#ed-annule') }; });
  critere('juste_grand_et_vert', b.juste.vu && b.juste.h > 1.25 * b.voisin.h && b.juste.fond === 'rgb(47, 125, 79)', b);
  critere('sortie_visible', b.sortie.vu && b.sortie.h > 1.25 * b.annule.h, b);
  await page.click('#ed-plein'); await dort(700);
  const bandeau = await page.evaluate(() => { scrollTo(0, 0); return [document.querySelector('#a-relire').innerText, document.querySelector('#compte-relire').innerText, document.querySelector('#atelier').classList.contains('plein')]; });
  critere('bandeau_a_relire', /3 mesures à relire/.test(bandeau[0]) && bandeau[1] === '3' && !bandeau[2], bandeau);
  await page.click('#ar-ouvre'); await dort(900);
  critere('bandeau_rouvre_la_mesure_quittee', await page.evaluate(() => rangCourant()) === DOUTES[1]);
  const vue = () => page.evaluate(() => { const r = (s) => { const e = document.querySelector(s), b = e && e.getBoundingClientRect(); return b && b.width ? { g: b.left, h: b.top, d: b.right, b: b.bottom } : null; };
    return { mesure: rangCourant(), ou: document.querySelector('.dp-ou')?.innerText, scan: r('.dp-scan'), cadre: r('.dp-scan .dp-cadre'), lu: r('#dp-lu svg'), pal: r('#palette'), barre: document.querySelector('#atelier').classList.contains('plein') ? 0 : r('.barre').b, H: innerHeight, large: document.documentElement.scrollWidth - innerWidth }; });
  const croise = (a, b) => a && b && a.g < b.d - 1 && b.g < a.d - 1 && a.h < b.b - 1 && b.h < a.b - 1;
  const bon = (v) => v.scan && v.cadre && v.lu && v.scan.d <= v.lu.g && [v.scan, v.lu].every((x) => x.h >= v.barre - 1 && x.b <= v.H + 1 && x.b - x.h > 60) && !croise(v.scan, v.pal) && !croise(v.lu, v.pal) && v.large <= 0;
  for (const plein of [true, false]) {
    await page.evaluate((p) => { if (document.querySelector('#atelier').classList.contains('plein') !== p) document.querySelector('#ed-plein').click(); }, plein);
    for (const [width, height] of [[1500, 770], [1366, 768], [1000, 720]]) {
      await page.setViewport({ width, height }); await dort(900);
      await page.evaluate(() => { ed.sel = null; ed.mesure = null; ed.toutes = false; marque(); palette(); panneauDoute(); barreDoutes(); });
      const vus = [];
      for (let k = 0; k < DOUTES.length; k++) {
        await page.evaluate((s) => document.querySelector(s).click(), k ? '#dp-suiv' : '#d-suiv'); await dort(900);
        const v = await vue(); vus.push(v.mesure);
        critere(`cote_a_cote ${plein ? 'plein écran' : 'page'} ${width} mesure ${v.mesure + 1}`, bon(v) && v.ou.includes(`${k + 1} sur 3`), v);
      }
      critere('suivante_passe_par_les_douteuses', String(vus) === String(DOUTES), vus);
      await page.screenshot({ path: path.join(SORTIE, `${plein ? 'plein' : 'page'}-${width}.png`) });
    }
  }
  await page.setViewport({ width: 1500, height: 770 }); await dort(900);
  const m = DOUTES[1];
  await page.evaluate((m) => { document.querySelector('#dp-toutes').click(); ouvreMesure(m); document.querySelector('#dp-suiv').click(); }, m); await dort(900);
  critere('toutes_mesure_voisine', (await vue()).mesure === m + 1);
  await page.evaluate((m) => { ed.vraies = ed.places; ed.places = { ...ed.places }; delete ed.places[m]; ouvreMesure(m); }, m); await dort(900);
  let v = await vue();
  critere('place_inconnue_montre_la_ligne', v.scan && v.lu && !v.cadre && v.lu.b <= v.H + 1, v);
  await page.evaluate(() => { ed.places = ed.vraies; document.querySelector('#ed-vue-p').click(); });
  for (const mi of [...DOUTES].reverse()) {
    await page.evaluate((mi) => { ouvreMesure(mi); document.querySelector('.cote').scrollIntoView({ block: 'end' }); }, mi); await dort(1300);
    const p = await page.evaluate((mi) => { const b = (e) => { const r = e?.getBoundingClientRect(); return r && [r.top, r.bottom]; };
      return { cadre: b(document.querySelector('#v-orig > .dp-cadre')), orig: b(document.querySelector('#v-orig')), g: b(gMesure(mi)), lu: b(document.querySelector('#v-lu')) }; }, mi);
    const dedans = (a, r) => a && a[0] < r[1] - 40 && a[1] > r[0] + 40;
    critere(`partition_entiere mesure ${mi + 1} visible des deux côtés`, dedans(p.cadre, p.orig) && dedans(p.g, p.lu), p);
  }
  await page.screenshot({ path: path.join(SORTIE, 'partition.png') });
} catch (e) { console.error(e); code = 3; }
await nav.close().catch(() => {}); await serveur.ferme();
dit(code ? 'ÉCHEC' : 'tout juste');
process.exit(code);
