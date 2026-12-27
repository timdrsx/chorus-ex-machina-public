// Page tombée pendant le chant, puis rouverte, dans Chrome (~1 min 30) :
//   node site/essais/reprise_chant.mjs [--dossier site/dist] [--donnees <racine des données>] [--port 8676]
// 1. appareil qui refuse la mémoire partagée de 4 Go (iPhone) : le chant repart seul à la phrase en cours, sur la carte
//    graphique, et mène aux pistes ;
// 2. ordinateur : le chant repart seul une fois ; retombé sans une ligne de plus, il ne repart plus.
// Code de sortie : 0 tout juste, 1 un critère manqué.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const puppeteer = createRequire(path.resolve(arg('--donnees', '.'), 'navigateur/package.json'))('puppeteer-core');
const REFUS = `const O = WebAssembly.Memory;
WebAssembly.Memory = new Proxy(O, { construct(c, a) {
  if (a[0]?.shared && a[0].maximum > 16384) throw new RangeError('Out of memory');
  return new c(...a);
} });`;
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let manques = 0;
const critere = (nom, ok, detail = '') => { if (!ok) manques += 1; console.log(`${ok ? 'juste ' : 'ÉCHEC '} ${nom} ${ok ? '' : JSON.stringify(detail)}`); };
const dossier = arg('--dossier', 'site/dist');
const refus = path.join(dossier, 'public', 'chanter', 'refus_iphone.mjs');

async function essai(iphone, scenario) {
  const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-reprise-chant-'));
  if (iphone) fs.writeFileSync(refus, REFUS);
  const serveur = await demarre({ dossier, port: Number(arg('--port', 8676)), base: path.join(profil, 'compteur.sqlite'),
    transforme: (c, b) => (iphone && c === '/chanter/synthese.mjs' ? Buffer.concat([Buffer.from("import '/chanter/refus_iphone.mjs';\n"), b]) : b) });
  const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
    headless: 'new', userDataDir: path.join(profil, 'chrome'), protocolTimeout: 300_000,
    args: ['--no-first-run', '--no-default-browser-check', '--enable-unsafe-webgpu', '--enable-features=Vulkan'] });
  const ouvre = async (hash = '') => {
    const page = await navigateur.newPage();
    await page.goto(`${serveur.url}/chanter/${hash}`, { waitUntil: 'domcontentloaded' });
    for (const f = Date.now() + 120_000; Date.now() < f && !await page.evaluate(() => !!window.CHORUS_SITE?.stats).catch(() => false); await dort(300)) {
      await page.evaluate(() => document.querySelector('.prep-site button:not([disabled])')?.click()).catch(() => {});
    }
    return page;
  };
  // la page change au départ du chant sur iPhone (/neuve/) : redemandé à la suivante
  const travail = async (page, id) => {
    for (let n = 0; ; n++) {
      try { return await page.evaluate(async (i) => { await window.CHORUS_SITE.pret; return (await fetch(`/api/projets/${i}/travail`)).json(); }, id); }
      catch (e) { if (n > 60) throw e; await dort(500); }
    }
  };
  // coupe : page fermée pendant la première ligne ; ce qui a été demandé est déjà dans l'OPFS
  const coupe = async (page, id) => {
    for (const f = Date.now() + 90_000; Date.now() < f;) {
      const t = await travail(page, id);
      if (t.etat === 'en cours' && (await page.evaluate(() => window.CHORUS_SITE.diag()).catch(() => null))?.stats?.appels.hauteur) break;
      await dort(50);
    }
    // comme iOS : la page est tuée, elle n'est pas prévenue (pas de « pagehide »)
    page.createCDPSession().then((c) => c.send('Page.crash')).catch(() => {});
    await dort(1000);
    await Promise.race([page.close().catch(() => {}), dort(3000)]);
    await dort(1500);
  };
  try {
    const page = await ouvre();
    await (await page.waitForSelector('#fichier', { timeout: 60_000 })).uploadFile(path.resolve('site/essais/essai.musicxml'));
    await page.waitForSelector('#structure', { timeout: 120_000 });
    const id = await page.evaluate(() => decodeURIComponent(location.hash.match(/^#\/p\/([^/]+)/)[1]));
    await page.evaluate(async (i) => fetch(`/api/projets/${i}/generer`, { method: 'POST', body: '{}' }), id);
    await coupe(page, id);
    await scenario({ id, ouvre, travail, coupe });
  } catch (e) { critere('scénario mené au bout', false, String(e.stack ?? e)); } finally {
    await navigateur.close().catch(() => {});
    await serveur.ferme();
    fs.rmSync(refus, { force: true });
    try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 }); } catch { /* Chrome le tient encore */ }
  }
}

await essai(true, async ({ id, ouvre, travail }) => {
  const page = await ouvre();
  critere('iPhone : le chant repart seul', (await travail(page, id)).etat === 'en cours');
  let ep = null, t = null;
  for (const f = Date.now() + 150_000; Date.now() < f; await dort(300)) {
    ep = (await page.evaluate(() => JSON.parse(localStorage.getItem('chorus-trace'))?.calcul ?? null).catch(() => null)) ?? ep;
    t = await travail(page, id);
    if (t.etat !== 'en cours') break;
  }
  critere('iPhone : toujours sur la carte graphique', ep === 'webgpu', ep);
  critere('iPhone : et mène aux pistes', t.etat === 'fini' && t.fichiers.length > 0, t);
  const trace = await page.evaluate((i) => window.CHORUS_SITE.trace(i), id);
  critere('iPhone : la chute reste notée (voix, étape, mémoire)', /webgpu/.test(trace) && /"voix":"[^"]+"/.test(trace) && /moteur_s/.test(trace), trace);
  // partition lisible en thème sombre (papier blanc, encre noire)
  await page.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: 'dark' }]);
  await page.setViewport({ width: 402, height: 874, deviceScaleFactor: 2 });
  await page.evaluate((i) => { location.hash = `#/p/${i}/4`; }, id);
  await page.waitForSelector('#rep-partition svg g.note', { timeout: 60_000 });
  await dort(1500);
  const encre = await page.evaluate(() => { const s = document.querySelector('#rep-partition svg'), n = s.querySelector('g.note use, g.note path');
    return [getComputedStyle(s).filter, getComputedStyle(n).fill, getComputedStyle(s.parentElement).color]; });
  critere('thème sombre : partition en noir sur blanc', encre[0] === 'none' && encre[1] === 'rgb(0, 0, 0)', encre);
  critere('la chute est dite sur la page des pistes', !!await page.$('#gen-chutes'));
  if (arg('--capture')) { await (await page.$('#rep-partition')).scrollIntoView(); await page.screenshot({ path: arg('--capture') }); }
  await page.evaluate(() => window.CHORUS_SITE.nouveauChant());
  critere('une nouvelle génération oublie les chutes d’avant', await page.evaluate(() => !Object.keys(localStorage).some((k) => /chutes/.test(k))));
});
await essai(false, async ({ id, ouvre, travail, coupe }) => {
  const page = await ouvre();
  critere('ordinateur : le chant repart seul', (await travail(page, id)).etat === 'en cours');
  await coupe(page, id);
  const page2 = await ouvre();
  const t = await travail(page2, id);
  critere('ordinateur : retombé au même point, il ne repart plus', t.etat === 'erreur' && t.coupee, t);
});
console.log(manques ? `${manques} critère(s) manqué(s)` : 'Tout est juste.');
process.exit(manques ? 1 : 0);
