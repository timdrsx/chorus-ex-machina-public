// Captures de l'interface du site à la taille d'un téléphone (et d'un ordinateur), écran par écran (~1 min 30) :
//   node site/essais/captures_mobile.mjs [--dossier site/dist] [--sortie <dossier>] [--pdf <partition.pdf>] [--port 8658]
//                                        [--largeur 390] [--hauteur 844] [--sombre]
// Le site doit être assemblé (site/assemble.mjs). Aucun chant : dépôt, lecture, vérification, réglages, pistes vides.
// Contrôles : tant que le site n'est pas prêt, aucun champ de dépôt n'existe ; aucun écran ne déborde en largeur ;
// aucune erreur dans la page. Code de sortie : 0 tout juste, 1 un contrôle manqué.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const DOSSIER = arg('--dossier', 'site/dist');
const SORTIE = path.resolve(arg('--sortie', 'site/captures'));
const PDF = path.resolve(arg('--pdf', 'base/un chant en espagnol/un chant en espagnol.pdf'));
const width = Number(arg('--largeur', 390));
const height = Number(arg('--hauteur', 844));
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
fs.mkdirSync(SORTIE, { recursive: true });
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-captures-'));
const serveur = await demarre({ dossier: DOSSIER, port: Number(arg('--port', 8658)), base: path.join(profil, 'compteur.sqlite') });
const navigateur = await puppeteer.launch({ executablePath: CHROME, headless: 'new', userDataDir: profil, protocolTimeout: 600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--enable-unsafe-webgpu'] });
const manques = [];
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(3)} s] ${s}`);
const manque = (s) => { manques.push(s); dit('MANQUÉ : ' + s); };
try {
  const page = await navigateur.newPage();
  const mobile = width < 768;
  await page.setViewport({ width, height, deviceScaleFactor: mobile ? 2 : 1, isMobile: mobile, hasTouch: mobile });
  if (mobile) await page.setUserAgent('Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36',
    { platform: 'Android', platformVersion: '14', architecture: '', model: 'Pixel 8', mobile: true });
  await page.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: process.argv.includes('--sombre') ? 'dark' : 'light' }]);
  page.on('pageerror', (e) => manque('erreur dans la page : ' + e.message));
  let k = 0;
  const capture = async (nom, fullPage = false) => {
    const f = `${String(++k).padStart(2, '0')}-${nom}.png`;
    await page.screenshot({ path: path.join(SORTIE, f), fullPage });
    const large = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    if (large > 0) manque(`${nom} déborde de ${large} px en largeur`);
    // un élément plus large que sa carte, même quand la page, elle, ne défile pas
    const sortis = await page.evaluate(() => [...document.querySelectorAll('.carte select, .carte input, .carte button')].filter((e) => {
      const r = e.getBoundingClientRect(), c = e.closest('.carte').getBoundingClientRect();
      return r.width && r.right > c.right + 1 && !e.closest('table, .volet, .atelier.plein');
    }).map((e) => e.id || e.className || e.tagName));
    if (sortis.length) manque(`${nom} : hors de sa carte : ${sortis.join(', ')}`);
    dit(f);
  };
  const sansDepot = async (quand) => { if (await page.$('#fichier')) manque(`dépôt possible ${quand}`); };

  await page.goto(serveur.url + '/', { waitUntil: 'networkidle0' });
  await capture('accueil', true);
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 60_000 });
  await sansDepot('avant le téléchargement');
  await capture('premier-chargement', true);
  await page.click('.prep-site button');
  await page.waitForFunction(() => parseFloat(document.querySelector('.prep-site .barre-prog > div')?.style.width) > 15, { timeout: 120_000, polling: 50 });
  await sansDepot('pendant le téléchargement');
  await capture('telechargement');
  await page.waitForFunction(() => !document.querySelector('.prep-site'), { timeout: 300_000, polling: 100 });
  await sansDepot('pendant le démarrage du moteur');
  await capture('demarrage');
  await page.waitForFunction(() => window.CHORUS_SITE?.stats, { timeout: 300_000, polling: 200 });
  await page.waitForSelector('#fichier', { timeout: 60_000 });
  await new Promise((ok) => setTimeout(ok, 800));
  await capture('pret', true);
  await (await page.$('#fichier')).uploadFile(PDF);
  // un scan est annoncé avant d'être lu : « lire quand même »
  await page.waitForFunction(() => document.querySelector('#as-lire') || /^#\/p\/[^/]+\/2/.test(location.hash), { timeout: 120_000, polling: 100 });
  if (await page.$('#as-lire')) { await capture('alerte-scan', true); await page.click('#as-lire'); }
  await page.waitForFunction(() => /^#\/p\/[^/]+\/2/.test(location.hash), { timeout: 120_000, polling: 100 });
  await new Promise((ok) => setTimeout(ok, 1200));
  await capture('lecture');
  await page.waitForSelector('#structure', { timeout: 600_000 });
  await page.waitForSelector('#onglet g.note', { timeout: 60_000 });
  await capture('verification-haut');
  await capture('verification', true);
  await page.evaluate(() => scrollTo(0, 500));
  await new Promise((ok) => setTimeout(ok, 300));
  await capture('verification-defilee');
  await page.evaluate(() => { document.querySelector('.onglets [data-o=correction]').click(); });
  await page.waitForSelector('#v-lu g.note', { timeout: 60_000 });
  await page.evaluate(() => document.querySelector('#onglet').scrollIntoView());
  await new Promise((ok) => setTimeout(ok, 1500));
  await capture('correction');
  if (mobile) {
    // la partition doit commencer dans la moitié haute de l'écran, et une note touchée ouvrir des outils qui ne la cachent pas
    const haut = await page.evaluate(() => document.querySelector('#v-lu').getBoundingClientRect().top - document.querySelector('#atelier').getBoundingClientRect().top);
    dit(`outils au-dessus de la partition : ${Math.round(haut)} px`);
    if (haut > 330) manque(`correction : ${Math.round(haut)} px d'outils avant la partition`);
    // une mesure à la fois : l'original et la lecture ensemble à l'écran, sans défiler, à chaque mesure
    await page.waitForFunction(() => ed.placesLues && document.querySelector('.atelier.seule #dp-toutes'), { timeout: 60_000 });
    await page.tap('#dp-toutes');  // au départ, seulement les mesures à relire (relecture_mobile.mjs)
    await page.evaluate(() => { const s = document.querySelector('#dp-aller'); s.value = '0'; s.dispatchEvent(new Event('change')); });
    await page.waitForSelector('.atelier.seule #dp-lu svg', { timeout: 60_000 });
    const etatMesure = () => page.evaluate(() => { const r = (s) => document.querySelector(s)?.getBoundingClientRect(), v = r('.dp-vues');
      return { mesure: +document.querySelector('#dp-aller').value, haut: Math.round(v.top - r('.barre').bottom), bas: Math.round(r('.actions.suite').top - v.bottom),
        scan: Math.round(r('.dp-scan')?.height ?? 0), lu: Math.round(r('#dp-lu svg').height), large: Math.round(Math.max(r('.dp-scan')?.right ?? 0, r('#dp-lu').right) - innerWidth),
        entiere: !!document.querySelector('#v-lu').offsetParent, outils: !document.querySelector('#palette').hidden }; });
    const juge = (nom, p, mesure) => { dit(`${nom} : ${JSON.stringify(p)}`);
      if (p.mesure !== mesure || p.haut < 0 || p.bas < 0 || p.scan < 80 || p.lu < 80 || p.large > 0 || p.entiere || p.outils) manque(`${nom} : mesure et original pas ensemble à l'écran`); };
    for (const k of [1, 2, 3]) {
      await page.tap('#dp-apres');
      await new Promise((ok) => setTimeout(ok, 700));
      juge(`mesure-${k + 1}`, await etatMesure(), k);
      if (k === 1) await capture('mesure-par-mesure');
    }
    // glisser du doigt, en partant d'une note : la mesure change, la note ne bouge pas
    const glisse = await page.evaluate(() => { const n = document.querySelector('#dp-lu g.note .notehead').getBoundingClientRect(); return { x: n.left + n.width / 2, y: n.top + n.height / 2 }; });
    const annulable = () => page.$eval('#ed-annule', (b) => !b.disabled);
    const avantGeste = await annulable();
    await page.touchscreen.touchStart(glisse.x, glisse.y);
    for (let d = 15; d <= 105; d += 15) await page.touchscreen.touchMove(glisse.x + (glisse.x > width / 2 ? -d : d), glisse.y + 3);
    await page.touchscreen.touchEnd();
    await new Promise((ok) => setTimeout(ok, 700));
    juge('glissement', await etatMesure(), glisse.x > width / 2 ? 4 : 2);
    if (await annulable() !== avantGeste) manque('glissement : une note a été déplacée');
    await page.evaluate(() => document.querySelector('#ed-options').scrollIntoView({ block: 'center' }));  // sorti de dessous la barre des étapes
    await page.click('#ed-options');
    await capture('correction-affichage');
    await page.click('#ed-vue-p');
    await page.click('#ed-options');
    const note = await page.evaluate(() => { document.querySelector('#v-lu').scrollIntoView({ block: 'start' }); scrollBy(0, -60);
      // la première note qu'un doigt atteint : la vue s'ouvre à la mesure en cours, le début peut être défilé hors de vue
      for (const n of document.querySelectorAll('#v-lu g.note .notehead')) {
        const r = n.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;
        if (document.elementFromPoint(x, y)?.closest('#v-lu')) return { x, y };
      }
      return null; });
    if (!note) throw new Error('correction : aucune note visible à toucher');
    await page.touchscreen.tap(note.x, note.y);
    await page.waitForSelector('#palette:not([hidden]) .pal-volets', { visible: true, timeout: 10_000 });
    for (const v of ['hauteur', 'duree', 'paroles', 'notes', 'mesure']) {
      await page.click(`.pal-volets [data-volet=${v}]`);
      const p = await page.evaluate(() => { const e = document.querySelector('#palette'), r = e.getBoundingClientRect();
        return { part: r.height / innerHeight, bas: r.bottom - innerHeight, large: e.scrollWidth - e.clientWidth,
          vus: [...e.querySelectorAll('[data-v]')].filter((g) => g.offsetParent).map((g) => g.dataset.v) }; });
      if (p.part > 0.51 || p.bas > 1 || p.large > 0 || !p.vus.length || p.vus.some((x) => x !== v)) manque(`palette ${v} : ${JSON.stringify(p)}`);
      await capture(`palette-${v}`);
    }
    // un vrai changement par la palette, puis son annulation
    const titre = () => page.$eval('.pal-tete b', (b) => b.textContent);
    const avant = await titre();
    await page.click('.pal-volets [data-volet=hauteur]');
    await page.click('[data-op=hauteur][data-pas="1"]');
    await page.waitForFunction((a) => document.querySelector('.pal-tete b')?.textContent !== a, { timeout: 20_000 }, avant);
    await page.waitForFunction(() => document.querySelector('#p-annule:not([disabled])'), { timeout: 20_000 });
    await page.click('#p-annule');
    await page.waitForFunction((a) => document.querySelector('.pal-tete b')?.textContent === a, { timeout: 20_000 }, avant);
    dit(`hauteur changée puis remise : ${avant}`);
    await page.click('#ed-paroles');
    await page.waitForSelector('#pa-ok', { timeout: 10_000 });
    await capture('paroles-passage');
    await page.click('#pa-ferme');
    // vue « relecture » d'une mesure
    await page.click('#ed-options'); await page.click('#ed-vue-r'); await page.click('#ed-options');
    await new Promise((ok) => setTimeout(ok, 1200));
    await capture('relecture');
    if (await page.$('#d-suiv:not([disabled])')) {
      // scan : la mesure douteuse ouverte (extrait et lecture) tient au-dessus de la palette, sous la barre des étapes
      for (const nom of ['douteuse-1', 'douteuse-2']) {
        await page.evaluate((s) => document.querySelector(s).click(), nom === 'douteuse-1' ? '#d-suiv' : '#dp-apres:not([disabled]), #dp-avant');
        await page.waitForSelector('#dp-lu svg', { timeout: 20_000 });
        await new Promise((ok) => setTimeout(ok, 1200));
        const p = await page.evaluate(() => { const r = (s) => document.querySelector(s)?.getBoundingClientRect();
          return { barre: Math.round(r('.barre').bottom), panneau: Math.round(r('#doute-panneau').top), scan: Math.round(r('.dp-scan')?.height ?? 0),
            lu: Math.round(r('#dp-lu svg').height), luBas: Math.round(r('#dp-lu').bottom), palette: Math.round(document.querySelector('#palette').hidden ? r('.actions.suite').top : r('#palette').top) }; });
        dit(`${nom} : ${JSON.stringify(p)}`);
        if (p.panneau < p.barre - 2 || p.luBas > p.palette + 2 || p.lu < 60) manque(`${nom} : mesure en grand cachée ou trop petite`);
        await capture(nom);
      }
    }
  }
  await page.evaluate(() => { location.hash = location.hash.replace(/\d$/, '3'); });
  await page.waitForSelector('#lancer', { timeout: 60_000 });
  await new Promise((ok) => setTimeout(ok, 1500));
  await capture('reglages-haut');
  await capture('reglages', true);
  await page.evaluate(() => { location.hash = location.hash.replace(/\d$/, '4'); });
  await page.waitForSelector('#gen', { timeout: 60_000 });
  await capture('pistes');
  await page.goto(serveur.url + '/chanter/?retour', { waitUntil: 'domcontentloaded' });
  await new Promise((ok) => setTimeout(ok, 700));
  await capture('retour-demarrage');
  await page.waitForSelector('#fichier', { timeout: 120_000 });
  await page.waitForSelector('.liste-projets a', { timeout: 60_000 });
  await capture('retour-pret', true);
} catch (e) {
  manque(String(e.stack ?? e));
} finally {
  await navigateur.close();
  await serveur.ferme();
  // Chrome peut tenir le profil encore un instant après sa fermeture
  try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 }); } catch (e) { dit('profil jetable laissé : ' + profil); }
}
console.log(manques.length ? `${manques.length} contrôle(s) manqué(s)` : 'Tout est juste.');
process.exit(manques.length ? 1 : 0);
