// Ouvre une page d'essai dans Chrome sans tête et rend son résultat (window.__resultat).
// node navigateur/faisabilite/pilote.mjs "<url>" [--sortie fichier.json] [--delai secondes]
// Profil Chrome jetable dans le dossier temporaire (variable PROFILS),
// effacé après l'essai. CHROME : autre navigateur Chromium (Edge).
// Mémoire de la machine partagée : un seul navigateur d'essai à la fois. Le lancement est refusé s'il reste moins de
// 6 Go libres ou si un autre Chrome d'essai (profil chrome-04-*) tourne encore ; le navigateur est toujours fermé
// (fin, erreur, délai dépassé — 30 min par défaut —, Ctrl+C ou arrêt du processus).
import puppeteer from 'puppeteer-core';
import { execFile, execSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const LIBRE_MIN_GO = 6;
const arg = (nom) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : null);
const url = process.argv[2];
const sortie = arg('--sortie');
const delai = Number(arg('--delai') ?? 1800) * 1000;

const libre = os.freemem() / 2 ** 30;
if (libre < LIBRE_MIN_GO) {
  console.error(`Refusé : ${libre.toFixed(1)} Go libres (il en faut ${LIBRE_MIN_GO}).`);
  process.exit(2);
}
const autres = execSync('powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \\"Name=\'' + path.basename(CHROME) + '\'\\" '
  + '| Where-Object { $_.CommandLine -like \'*chrome-04-*\' }).Count"', { encoding: 'utf8' }).trim();
if (Number(autres) > 0) {
  console.error(`Refusé : un autre Chrome d'essai tourne encore (${autres} processus chrome-04-*).`);
  process.exit(2);
}

const PROFILS = process.env.PROFILS ?? os.tmpdir();
// --profil <dossier> : profil gardé d'un essai à l'autre (cache des voix : démarrage « déjà venu ») ; son nom doit
// contenir « chrome-04- » pour le relevé de mémoire et le contrôle des Chrome d'essai.
const PROFIL_GARDE = arg('--profil');
const PROFIL = PROFIL_GARDE ? (fs.mkdirSync(PROFIL_GARDE, { recursive: true }), path.resolve(PROFIL_GARDE))
  : fs.mkdtempSync(path.join(PROFILS, 'chrome-04-'));
const args = ['--no-first-run', '--no-default-browser-check', '--enable-unsafe-webgpu',
              '--enable-features=Vulkan,WebGPUDeveloperFeatures', '--js-flags=--max-old-space-size=1024'];
// Edge (msedge.exe) se relance lui-même dans un processus enfant et son lanceur sort aussitôt, ce que puppeteer prend
// pour un échec : on le lance directement, puis on s'y connecte par son port de débogage. Arrêt de secours : tous
// les processus dont la ligne de commande porte le profil jetable.
const EDGE = /msedge\.exe$/i.test(CHROME);
const tueProfil = () => {
  try {
    execSync('powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '
      + `'*${path.basename(PROFIL)}*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"`);
  } catch { /* déjà fermé */ }
};
async function lanceEdge() {
  const port = 9300 + Math.floor(Math.random() * 600);
  spawn(CHROME, ['--headless=new', `--user-data-dir=${PROFIL}`, `--remote-debugging-port=${port}`, ...args, 'about:blank'],
    { detached: true, stdio: 'ignore' }).unref();
  for (let i = 0; i < 60; i++) {
    await new Promise((ok) => setTimeout(ok, 500));
    try {
      return await puppeteer.connect({ browserURL: `http://127.0.0.1:${port}`, protocolTimeout: 3600_000 });
    } catch { /* pas encore prêt */ }
  }
  tueProfil();
  throw new Error('Edge ne répond pas sur son port de débogage');
}
const navigateur = EDGE ? await lanceEdge()
  : await puppeteer.launch({ executablePath: CHROME, headless: 'new', args, userDataDir: PROFIL, protocolTimeout: 3600_000 });
let ferme = false;
async function fermer() {
  if (ferme) return;
  ferme = true;
  try { await navigateur.close(); } catch { navigateur.process()?.kill('SIGKILL'); }
  if (EDGE) {
    await new Promise((ok) => setTimeout(ok, 2000));
    tueProfil();
  }
  if (PROFIL_GARDE) return;
  try {
    fs.rmSync(PROFIL, { recursive: true, force: true, maxRetries: 20, retryDelay: 500 });
  } catch (e) { console.error(`Profil non effacé : ${PROFIL} (${e.code})`); }
}
for (const s of ['SIGINT', 'SIGTERM', 'SIGHUP', 'SIGBREAK']) {
  process.on(s, () => fermer().finally(() => process.exit(130)));
}
// dernier recours si Node s'arrête sans passer par fermer()
process.on('exit', () => { if (!ferme) navigateur.process()?.kill('SIGKILL'); });
let minuterie;
const delaiDepasse = new Promise((_, non) => {
  minuterie = setTimeout(() => non(new Error(`Délai dépassé (${delai / 1000} s) : navigateur fermé.`)), delai);
});

// Mémoire de tous les processus du navigateur d'essai (profil jetable), relevée toutes les 5 s : pic de la somme
// de la mémoire privée (commit) et de l'ensemble de travail. La carte graphique intégrée d'un portable prend sa
// mémoire dans la RAM : elle est comptée avec le processus GPU.
const memoire = { prive_max_mo: 0, travail_max_mo: 0, releves: 0, par_type_max_mo: {} };
const nomProfil = path.basename(PROFIL);
// une ligne par processus : type (--type=…, « browser » pour le processus principal), mémoire privée, travail
const SCRIPT_MEMOIRE = `Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*${nomProfil}*' } | ForEach-Object { `
  + "$t = if ($_.CommandLine -match '--type=([a-z-]+)') { $matches[1] } else { 'browser' }; "
  + "$p = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue; "
  + "if ($p) { '{0} {1} {2}' -f $t, $p.PrivateMemorySize64, $p.WorkingSet64 } }";
const releve = () => execFile('powershell', ['-NoProfile', '-Command', SCRIPT_MEMOIRE], (err, out) => {
  if (err) return;
  const lignes = out.trim().split(/\r?\n/).map((l) => l.trim().split(' ')).filter((l) => l.length === 3);
  if (!lignes.length) return;
  let a = 0, b = 0;
  const parType = {};
  for (const [t, p, w] of lignes) {
    a += Number(p);
    b += Number(w);
    parType[t] = (parType[t] ?? 0) + Number(p);
  }
  memoire.prive_max_mo = Math.max(memoire.prive_max_mo, Math.round(a / 1e6));
  memoire.travail_max_mo = Math.max(memoire.travail_max_mo, Math.round(b / 1e6));
  for (const [t, p] of Object.entries(parType)) {
    memoire.par_type_max_mo[t] = Math.max(memoire.par_type_max_mo[t] ?? 0, Math.round(p / 1e6));
  }
  memoire.releves += 1;
});
const sondeMemoire = setInterval(releve, 5000);

async function essai() {
  const page = await navigateur.newPage();
  page.on('console', (m) => console.log('[page]', m.text()));
  page.on('pageerror', (e) => console.log('[erreur page]', e.message));
  await page.goto(url, { timeout: 0 });
  await page.waitForFunction('window.__resultat !== undefined', { timeout: 0, polling: 1000 });
  const res = await page.evaluate('window.__resultat');
  const metr = await page.metrics();
  res.tas_js_mo = Math.round(metr.JSHeapUsedSize / 1e6);
  res.memoire_processus = memoire;
  res.navigateur = await navigateur.version();
  console.log(JSON.stringify(res, null, 1));
  if (sortie) fs.writeFileSync(sortie, JSON.stringify(res, null, 1));
}

let code = 0;
try {
  await Promise.race([essai(), delaiDepasse]);
} catch (e) {
  console.error(String(e && e.message || e));
  code = 3;
} finally {
  clearTimeout(minuterie);
  clearInterval(sondeMemoire);
  await fermer();
}
process.exit(code);
