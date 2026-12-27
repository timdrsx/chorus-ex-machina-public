// Chant sur un appareil qui refuse à onnxruntime-web sa mémoire partagée de 4 Go, comme un iPhone (~2 à 4 min) :
//   node site/essais/chant_iphone.mjs [--dossier site/dist] [--pdf <partition>] [--limite-mo 1024] [--requete "vocmax=…"]
//        [--sans-webgpu] [--garde <dossier>] [--sortie f.json] [--port 8674]
// Le script du moteur est servi avec ce refus simulé : toute mémoire partagée de plus de --limite-mo est refusée par la même
// erreur (« RangeError: Out of memory ») ; 0 : rien n'est refusé. Chrome se présente aussi comme un iPhone (chemins de Pyodide
// pour iOS). Le chant doit aller jusqu'au bout. Ce n'est pas Safari : la mémoire qu'iOS accorde à une page n'est pas simulée ;
// la mémoire du moteur et des processus de Chrome (la page, la carte graphique) est relevée pour en juger.
// --arret-s <s> : s'arrête en plein chant (mémoire seulement ; code 1). --garde : MP3 recopiés dans ce dossier (comparer deux passes). Code de sortie : 0 pistes faites en méthode rapide (réglage par défaut), 1 échec.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const puppeteer = createRequire(path.resolve(arg('--donnees', '.'), 'navigateur/package.json'))('puppeteer-core');
const LIMITE = Number(arg('--limite-mo', 1024));
const SANS_WEBGPU = process.argv.includes('--sans-webgpu');
const GARDE = arg('--garde');
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1';
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const REFUS = `import '/chanter/refus_iphone.mjs';\n`;
const REFUS_MODULE = `const O = WebAssembly.Memory;
WebAssembly.Memory = new Proxy(O, { construct(c, a) {
  if (a[0]?.shared && a[0].maximum > ${LIMITE * 16}) throw new RangeError('Out of memory');
  return new c(...a);
} });`;
// module à part, importé en premier : il passe avant tout le reste du moteur
let rapide = false;  // modèle de la méthode rapide servi au moteur
const commeIphone = (chemin, b) => (/diffusion_rapide/.test(chemin) && (rapide = true), LIMITE && chemin === '/chanter/synthese.mjs' ? Buffer.concat([Buffer.from(REFUS), b]) : b);
const profil = fs.mkdtempSync(path.join(process.env.PROFILS ?? os.tmpdir(), 'chrome-04-iphone-'));
const dossier = arg('--dossier', 'site/dist');
if (LIMITE) fs.writeFileSync(path.join(dossier, 'public', 'chanter', 'refus_iphone.mjs'), REFUS_MODULE);
const serveur = await demarre({ dossier, port: Number(arg('--port', 8674)), base: path.join(profil, 'compteur.sqlite'), transforme: commeIphone });
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: path.join(profil, 'chrome'), protocolTimeout: 1800_000,
  args: ['--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-component-update', '--disable-sync',
         `--user-agent=${IPHONE}`,
         SANS_WEBGPU ? '--disable-features=AutofillServerCommunication,WebGPUService,WebGPU' : '--disable-features=AutofillServerCommunication',
         ...(SANS_WEBGPU ? [] : ['--enable-unsafe-webgpu', '--enable-features=Vulkan'])] });

// mémoire privée (Mo) de la page et du processus de la carte graphique, relevée deux fois par seconde
const pics = { page_mo: 0, gpu_mo: 0 };
const courbe = [];  // [s, page, carte graphique] toutes les 5 s
const parPhase = {};  // pics par étape de la génération
let phase = 'lecture';
const sonde = spawn('powershell', ['-NoProfile', '-Command', `while ($true) { $l = Get-CimInstance Win32_Process -Filter "Name='chrome.exe'" | `
  + `Where-Object { $_.CommandLine -like '*${path.basename(profil)}*' }; foreach ($p in $l) { $g = if ($p.CommandLine -like '*--type=gpu-process*') { 'gpu' } `
  + `elseif ($p.CommandLine -like '*--type=renderer*') { 'page' } else { 'x' }; [Console]::Out.WriteLine("$g $([long]$p.PrivatePageCount)") }; `
  + `[Console]::Out.Flush(); Start-Sleep -Milliseconds 500 }`], { stdio: ['ignore', 'pipe', 'ignore'] });
let reste = '';
sonde.stdout.on('data', (d) => {
  const l = (reste + d).split(/\r?\n/);
  reste = l.pop();
  for (const x of l) {
    const [g, n] = x.split(' ');
    if (!(`${g}_mo` in pics)) continue;
    const mo = Math.round(Number(n) / 2 ** 20);
    pics[`${g}_mo`] = Math.max(pics[`${g}_mo`], mo);
    const s5 = Math.floor((Date.now() - t0) / 5000) * 5;
    if (courbe.at(-1)?.[0] !== s5) courbe.push([s5, 0, 0]);
    const c = courbe.at(-1), k = g === 'page' ? 1 : 2;
    c[k] = Math.max(c[k], mo);
    const ph = parPhase[phase] ??= { page_mo: 0, gpu_mo: 0 };
    ph[`${g}_mo`] = Math.max(ph[`${g}_mo`], mo);
  }
});

let code = 1;
try {
  const page = await navigateur.newPage();
  page.on('workercreated', (w) => w.on('console', (m) => { if (/Mémoire (partagée|du moteur)|rror/.test(m.text())) dit('[moteur] ' + m.text().slice(0, 300)); }));
  await page.goto(`${serveur.url}/chanter/?graine=1&${arg('--requete', '')}`, { waitUntil: 'domcontentloaded' });
  for (const f = Date.now() + 600_000; Date.now() < f && !await page.$('#fichier').catch(() => null);) {
    await page.evaluate(() => document.querySelector('.prep-site button:not([disabled])')?.click()).catch(() => {});
    await new Promise((ok) => setTimeout(ok, 300));
  }
  await (await page.$('#fichier')).uploadFile(path.resolve(arg('--pdf', 'site/essais/essai.musicxml')));
  await page.waitForFunction(() => document.querySelector('#structure, .erreur'), { timeout: 600_000 });
  const id = await page.evaluate(() => decodeURIComponent(location.hash.match(/^#\/p\/([^/]+)/)?.[1] ?? ''));
  dit('Partition lue, moteur ' + await page.evaluate(() => window.CHORUS_SITE.stats.ep));
  await page.evaluate((i) => { location.hash = `#/p/${i}/3`; }, id);
  await page.waitForSelector('#lancer', { timeout: 120_000 });
  // trace du moteur (api.js) : ce que Safari compte à la page, Python + onnxruntime + tampons de la carte graphique
  const neuves = [];  // le chant doit partir d'une page neuve (/neuve/), hors de l'isolement de l'appli
  page.on('framenavigated', (f) => { const p = new URL(f.url()).pathname; if (f === page.mainFrame() && (neuves.at(-1) ?? '/chanter/') !== p) neuves.push(p); });
  const compteur = () => { const vrai = Storage.prototype.setItem; window.compte = { total_mo: 0 };
    Storage.prototype.setItem = function (k, v) { if (k === 'chorus-trace') { const x = JSON.parse(v), s = x.python_mo + (x.onnx_mo ?? 0) + (x.gpu_mo ?? 0);
      if (s > window.compte.total_mo) window.compte = { total_mo: s, ...x }; } return vrai.call(this, k, v); }; };
  await page.evaluateOnNewDocument(compteur);
  await page.evaluate(compteur);
  await page.waitForFunction(() => document.querySelector('#estimation')?.textContent, { timeout: 60_000 });  // durée annoncée, gardée d'une page à l'autre
  dit(await page.evaluate(() => document.querySelector('#estimation').textContent));
  const t = Date.now();
  await page.click('#lancer');
  let tr;
  do {
    await new Promise((ok) => setTimeout(ok, 5000));
    try {  // la page change au départ du chant
      tr = await page.evaluate(async (i) => { await window.CHORUS_SITE.pret; return (await fetch(`/api/projets/${i}/travail`)).json(); }, id);
    } catch (e) { dit('page en cours de changement : ' + e.message.slice(0, 80)); tr = {}; continue; }
    const annonce = await page.evaluate(() => document.querySelector('#gen-suivi .doux')?.textContent.trim().split('\n')[0] ?? '').catch(() => '');
    if (annonce) dit(annonce);
    const n = Object.values(tr.lignes ?? {});
    if (n.length) dit(`${tr.message} ${n.map((x) => Math.round(x * 100)).join(' ')} — au plus haut ${JSON.stringify(await page.evaluate(() => window.compte))}`);
    if (tr.message) phase = tr.etat === 'en cours' ? tr.message : phase;
  } while (!['fini', 'erreur', 'annule'].includes(tr.etat) && Date.now() - t < Number(arg('--arret-s', 1800)) * 1000);
  const { stats, python_mo } = await page.evaluate(async () => { await window.CHORUS_SITE.pret; return Promise.race([window.CHORUS_SITE.diag(), new Promise((ok) => setTimeout(() => ok({}), 5000))]); });
  const qualite = await page.evaluate(async (i) => (await (await fetch(`/api/projets/${i}`)).json()).reglages?.qualite, id);
  const isolee = await page.evaluate(() => crossOriginIsolated);
  const res = { neuves, isolee, compte: await page.evaluate(() => window.compte), limite_mo: LIMITE, etat: tr.etat, message: tr.message, detail: tr.detail, mp3: tr.fichiers?.length ?? 0,
    generation_s: Math.round((Date.now() - t) / 1000), qualite, rapide, calcul_s: stats?.calcul_s, memoire_wasm: stats?.memoire_wasm, vocodeur_morceaux: stats?.vocodeur_morceaux, python_mo, ...pics, phases: parPhase };
  code = tr.etat === 'fini' && res.mp3 > 0 && qualite === 8 && rapide && isolee && neuves.join() === '/neuve/,/chanter/' ? 0 : 1;
  if (GARDE && !code) {
    fs.mkdirSync(GARDE, { recursive: true });
    for (const f of tr.fichiers) {
      const b = await page.evaluate(async (i, n) => { const u = new Uint8Array(await (await fetch(`/api/projets/${i}/pistes/${encodeURIComponent(n)}`)).arrayBuffer());
        let s = ''; for (let k = 0; k < u.length; k += 32768) s += String.fromCharCode(...u.subarray(k, k + 32768)); return btoa(s); }, id, f);
      fs.writeFileSync(path.join(GARDE, f), Buffer.from(b, 'base64'));
    }
  }
  if (arg('--sortie')) fs.writeFileSync(arg('--sortie'), JSON.stringify({ ...res, courbe }));
  dit((code ? 'ÉCHEC ' : 'juste ') + JSON.stringify(res));
} catch (e) { dit('ÉCHEC ' + e.message); } finally {
  sonde.kill();
  await navigateur.close().catch(() => {});
  await serveur.ferme();
  if (LIMITE) fs.rmSync(path.join(dossier, 'public', 'chanter', 'refus_iphone.mjs'), { force: true });
  try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 20, retryDelay: 500 }); } catch { /* profil encore tenu par Chrome */ }
}
process.exit(code);
