// Vérification sur téléphone : seulement les mesures à relire (Chrome sans tête, 390 × 760, ~1 min par partition) :
//   node site/essais/relecture_mobile.mjs --donnees <racine> --pdf <partition> [--rien] [--dossier site/dist-relecture | --url https://…]
// Sans --rien : l'écran s'ouvre sur la première mesure douteuse ; les flèches et le glissement ne passent que par elles ;
//   « ✓ Juste » en retire une ; « Toutes » rend la mesure voisine ; tout marqué juste, l'écran dit « Tout est relu ».
// Avec --rien : aucune mesure douteuse, l'écran le dit tout de suite, et « Toutes » les montre quand même.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, d) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const DONNEES = path.resolve(arg('--donnees', '.'));
const RIEN = process.argv.includes('--rien');
const SORTIE = arg('--sortie', 'livraisons/relecture');
fs.mkdirSync(SORTIE, { recursive: true });
const puppeteer = createRequire(path.join(DONNEES, 'navigateur', 'package.json'))('puppeteer-core');
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = null) => { if (!ok) code = 1; dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom}${detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 400)}`); };
const url = arg('--url', null);
const serveur = url ? { url, ferme: async () => {} } : await demarre({ dossier: arg('--dossier', 'site/dist-relecture'), port: Number(arg('--port', 8673)) });
const nav = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: 'new', protocolTimeout: 600_000,
  userDataDir: arg('--profil', null) ?? fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-relecture-')), args: ['--no-first-run', '--no-default-browser-check', '--disable-sync'] });
try {
  const page = await nav.newPage();
  await page.setViewport({ width: 390, height: 760, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  page.on('pageerror', (e) => critere('page_sans_erreur', false, e.message));
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled]), #fichier', { timeout: 60_000 });
  if (await page.$('.prep-site button')) await page.click('.prep-site button');
  await page.waitForSelector('#fichier', { timeout: 300_000 });
  await dort(1500);
  // --profil <dossier> : la partition déjà lue dans ce profil est rouverte (un scan ne se relit pas à chaque essai)
  if (await page.$('.liste-projets a')) await page.evaluate(() => { location.hash = document.querySelector('.liste-projets a').getAttribute('href').replace(/\d$/, '2'); });
  else await (await page.$('#fichier')).uploadFile(arg('--pdf'));
  await page.waitForFunction(() => document.querySelector('#as-lire') || /^#\/p\/[^/]+\/2/.test(location.hash), { timeout: 120_000 });
  if (await page.$('#as-lire')) await page.click('#as-lire');
  await page.waitForFunction(() => ed?.placesLues && document.querySelector('#dp-toutes'), { timeout: 240_000, polling: 500 });
  await dort(1500);
  const capture = (n) => page.screenshot({ path: path.join(SORTIE, `${RIEN ? 'rien' : 'doutes'}-${n}.png`) });
  const vue = () => page.evaluate(() => { const r = (s) => document.querySelector(s)?.getBoundingClientRect();
    return { mesure: rangCourant(), titre: document.querySelector('#dp-aller')?.selectedOptions[0].textContent ?? null, rien: document.querySelector('.dp-rien')?.innerText ?? null,
      doutes: mesuresDouteuses().map(([m]) => m), pastille: document.querySelector('#pastille-doutes').innerText, avant: document.querySelector('#dp-avant')?.disabled, apres: document.querySelector('#dp-apres')?.disabled,
      // notes douteuses de la mesure : désignées par le moteur, et entourées en rouge (anneau centré sur la note)
      designees: doutesVus().filter(d => d.rang === rangCourant()).flatMap(d => d.notes || []).length,
      entourees: doutesVus().filter(d => d.rang === rangCourant()).flatMap(d => d.notes || []).filter(id => { const g = document.querySelector(`#dp-lu [data-id="${CSS.escape(id)}"]`), t = g && (g.querySelector(':scope > .notehead') || g); if (!t) return false;
        const b = t.getBoundingClientRect(), x = b.left + b.width / 2, y = b.top + b.height / 2;
        return [...document.querySelectorAll('#dp-lu > .anneau.doute')].some(a => { const c = a.getBoundingClientRect(); return Math.abs(c.left + c.width / 2 - x) < 3 && Math.abs(c.top + c.height / 2 - y) < 3; }); }).length,
      ensemble: !r('.dp-vues') || (r('.dp-vues').top >= r('.barre').bottom - 1 && r('.dp-vues').bottom <= r('.actions.suite').top + 1), large: document.documentElement.scrollWidth - innerWidth }; });
  // comme un doigt : un bouton caché par la barre du bas est d'abord amené à l'écran
  const montre = (s) => page.evaluate((s) => { const b = document.querySelector(s), r = b.getBoundingClientRect();
    if (!b.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2))) b.scrollIntoView({ block: 'center' }); }, s);
  const tape = async (s) => { await montre(s); await page.tap(s); await dort(900); return vue(); };
  let v = await vue();
  await capture('ouverture');
  dit(JSON.stringify(v));
  critere('pas_de_debordement', v.large <= 0);
  if (RIEN) {
    critere('dit_rien_a_relire', !v.doutes.length && /Rien à relire/.test(v.rien) && /aucune mesure/.test(v.pastille));
    v = await tape('#dp-toutes');
    critere('toutes_les_mesures', !v.rien && v.mesure === 0 && v.ensemble, v);
    v = await tape('#dp-apres');
    critere('mesure_voisine', v.mesure === 1, v.titre);
    v = await tape('#dp-relire');
    critere('retour', /Rien à relire/.test(v.rien));
  } else {
    const D = v.doutes;
    if (await page.$('#ar-ouvre')) {  // scan : le bouton du rappel ouvre la première, pas la deuxième
      await montre('#ar-ouvre'); await page.tap('#ar-ouvre'); await dort(1500); v = await vue();
    }
    critere('ouvre_sur_la_premiere_douteuse', D.length > 2 && v.mesure === D[0] && v.avant && new RegExp(`1 sur ${D.length}$`).test(v.titre), v.titre);
    const vus = [v.mesure];
    let ensemble = v.ensemble;
    const anneaux = [[v.mesure, v.designees, v.entourees]];
    while (!v.apres && vus.length <= D.length) { v = await tape('#dp-apres'); vus.push(v.mesure); ensemble &&= v.ensemble; anneaux.push([v.mesure, v.designees, v.entourees]); }
    critere('les_fleches_ne_passent_que_par_elles', JSON.stringify(vus) === JSON.stringify(D), vus);
    critere('original_et_lecture_ensemble', ensemble);
    critere('notes_douteuses_entourees', anneaux.every(([, d, e]) => d > 0 && e === d), anneaux);
    v = await tape('#dp-avant');
    critere('retour_a_la_precedente', v.mesure === D.at(-2));
    const c = await page.evaluate(() => { const r = document.querySelector('.dp-vues').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; });
    await page.touchscreen.touchStart(c.x, c.y);
    for (let d = 15; d <= 105; d += 15) await page.touchscreen.touchMove(c.x + d, c.y);
    await page.touchscreen.touchEnd(); await dort(900);
    v = await vue();
    critere('glissement', v.mesure === D.at(-3), v.titre);
    v = await tape('#dp-toutes');
    critere('toutes_garde_la_mesure', v.mesure === D.at(-3), v.titre);
    v = await tape('#dp-apres');
    critere('toutes_mesure_voisine', v.mesure === D.at(-3) + 1, v.titre);
    v = await tape('#dp-relire');
    critere('retour_aux_douteuses', D.includes(v.mesure), v.titre);
    await capture('douteuse');
    for (let k = 0; k <= D.length && !v.rien; k++) {
      const m = v.mesure, n = v.doutes.length;
      await montre('#dp-juste'); await page.tap('#dp-juste');
      await page.waitForFunction((n) => mesuresDouteuses().length < n, { timeout: 30_000 }, n);
      await dort(700); v = await vue();
      if (k === 0) critere('juste_passe_a_une_autre_douteuse', !v.doutes.includes(m) && v.doutes.includes(v.mesure), v.titre);
    }
    critere('tout_est_relu', /Tout est relu/.test(v.rien) && /aucune mesure/.test(v.pastille));
  }
  await capture('fin');
} catch (e) { console.error(e); code = 3; }
await nav.close().catch(() => {}); await serveur.ferme();
dit(code ? 'ÉCHEC' : 'tout juste');
process.exit(code);
