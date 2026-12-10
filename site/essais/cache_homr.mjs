// Passage au nouveau cache des modèles de homr (chantier 07v), en une commande (Chrome sans tête, profil jetable) :
//   node site/essais/cache_homr.mjs [--dossier site/dist-scans] [--port 8658]
// Simule un visiteur venu avant le modèle 617 : avant la première visite de /chanter/, le profil reçoit un cache
// « chorus-homr-v1 » (ancien homr 0.7.0) et une entrée périmée dans le cache courant ; puis /chanter/ est ouvert.
// Attendu : à son activation, le service worker efface l'ancien cache et l'entrée périmée (site/web/sw.js), garde
// le cache courant (celui que nomme navigateur/homr_page.mjs) ; le site annonce alors tout le téléchargement.
// Le site doit déjà être assemblé (scans_site.mjs ou site/assemble.mjs --appli web). Code de sortie : 0 juste,
// 1 un critère manqué, 2 impossible ici (autre Chrome d'essai), 3 erreur.
import { execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const DOSSIER = arg('--dossier', 'site/dist-scans');
const PORT = Number(arg('--port', 8658));
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const autres = execSync('powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \\"Name=\'chrome.exe\'\\" '
  + '| Where-Object { $_.CommandLine -like \'*chrome-04-*\' }).Count"', { encoding: 'utf8' }).trim();
if (Number(autres) > 0) { console.error(`Refusé : un autre Chrome d'essai tourne (${autres} processus chrome-04-*).`); process.exit(2); }

const COURANT = fs.readFileSync('navigateur/homr_page.mjs', 'utf8').match(/const CACHE = '([^']+)'/)[1];
const PROFIL = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-07v-cache-'));
const serveur = await demarre({ dossier: DOSSIER, port: PORT });
const navigateur = await puppeteer.launch({ executablePath: CHROME, headless: 'new', userDataDir: PROFIL,
  args: ['--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-component-update'] });
const res = { cache_courant: COURANT, criteres: {} };
let code = 0;
try {
  const page = await navigateur.newPage();
  // une page du même site qui n'enregistre pas le service worker : y ranger l'état d'un ancien visiteur
  await page.goto(serveur.url + '/robots.txt');
  res.avant = await page.evaluate(async (courant) => {
    const v1 = await caches.open('chorus-homr-v1');
    await v1.put('/appli/outils/homr/Lib/site-packages/homr/transformer/ancien.onnx', new Response(new Uint8Array(1000)));
    const c = await caches.open(courant);  // entrée sans empreinte (ou d'un ancien fichier) : à effacer
    await c.put('/appli/outils/homr617/perime.onnx', new Response(new Uint8Array(10)));
    return { caches: await caches.keys(), sw: !!navigator.serviceWorker.controller };
  }, COURANT);
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  await page.waitForFunction(() => navigator.serviceWorker.controller, { timeout: 120_000, polling: 500 });
  await new Promise((ok) => setTimeout(ok, 3000));
  res.apres = await page.evaluate(async (courant) => ({
    caches: await caches.keys(),
    entrees_courant: (await (await caches.open(courant)).keys()).map((r) => new URL(r.url).pathname),
  }), COURANT);
  const ok = (nom, v, d) => { res.criteres[nom] = { ok: !!v, detail: d }; if (!v) code = 1; };
  ok('ancien_cache_efface', !res.apres.caches.includes('chorus-homr-v1'), res.apres.caches);
  ok('entree_perimee_effacee', !res.apres.entrees_courant.includes('/appli/outils/homr617/perime.onnx'), res.apres.entrees_courant);
  ok('avant_bien_prepare', res.avant.caches.includes('chorus-homr-v1') && !res.avant.sw, res.avant);
} catch (e) {
  res.erreur = String(e?.stack ?? e);
  code = 3;
} finally {
  await navigateur.close().catch(() => {});
  await serveur.ferme().catch(() => {});
  fs.rmSync(PROFIL, { recursive: true, force: true });
}
console.log(JSON.stringify(res, null, 1));
process.exit(code);
