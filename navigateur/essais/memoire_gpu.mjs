// Mémoire du processus GPU de Chrome pendant un essai WebGPU (chantier 07b) : comme faisabilite/pilote.mjs (Chrome
// sans tête, profil jetable, attend window.__resultat), mais la mémoire privée du processus GPU est relevée toutes
// les 200 ms par un seul PowerShell qui tourne tout l'essai (pilote.mjs : toutes les 5 s, un PowerShell par relevé,
// ce qui manque les pics brefs). La page peut lire et remettre à zéro le pic : await window.memoireGpu() ->
// {actuel_mo, pic_mo} (pic depuis l'appel précédent). Le relevé complet (t en s, Mo) est rendu dans « chrono ».
//   node navigateur/essais/memoire_gpu.mjs "<url>" [--sortie f.json] [--delai s]
import puppeteer from 'puppeteer-core';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const arg = (nom) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : null);
const url = process.argv[2];
const sortie = arg('--sortie');
const delai = Number(arg('--delai') ?? 1800) * 1000;
const libre = os.freemem() / 2 ** 30;
if (libre < 6) {
  console.error(`Refusé : ${libre.toFixed(1)} Go libres (il en faut 6).`);
  process.exit(2);
}
const PROFILS = process.env.PROFILS ?? os.tmpdir();
const PROFIL = fs.mkdtempSync(path.join(PROFILS, 'chrome-07b-'));
const args = ['--no-first-run', '--no-default-browser-check', '--enable-unsafe-webgpu',
              '--enable-features=Vulkan,WebGPUDeveloperFeatures', '--js-flags=--max-old-space-size=1024',
              ...(process.env.CHROME_ARGS ? process.env.CHROME_ARGS.split(' ') : [])];
const navigateur = await puppeteer.launch({ executablePath: CHROME, headless: 'new', args, userDataDir: PROFIL,
                                            protocolTimeout: 3600_000 });
const t0 = performance.now();
const chrono = [];
let actuel = 0, pic = 0, picTotal = 0;
const nomProfil = path.basename(PROFIL);
const SCRIPT = `$id = $null; while ($true) { if (-not $id -or -not (Get-Process -Id $id -ErrorAction SilentlyContinue)) { `
  + `$id = (Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*${nomProfil}*' -and $_.CommandLine -like '*--type=gpu-process*' } | Select-Object -First 1).ProcessId }; `
  + `if ($id) { $p = Get-Process -Id $id -ErrorAction SilentlyContinue; if ($p) { [Console]::Out.WriteLine($p.PrivateMemorySize64); [Console]::Out.Flush() } }; `
  + `Start-Sleep -Milliseconds 200 }`;
const sonde = spawn('powershell', ['-NoProfile', '-Command', SCRIPT], { stdio: ['ignore', 'pipe', 'ignore'] });
let reste = '';
sonde.stdout.on('data', (d) => {
  const l = (reste + d).split(/\r?\n/);
  reste = l.pop();
  for (const x of l) {
    const mo = Math.round(Number(x) / 1e6);
    if (!Number.isFinite(mo)) continue;
    actuel = mo;
    pic = Math.max(pic, mo);
    picTotal = Math.max(picTotal, mo);
    chrono.push([+((performance.now() - t0) / 1000).toFixed(1), mo]);
  }
});

let ferme = false;
async function fermer() {
  if (ferme) return;
  ferme = true;
  sonde.kill();
  try { await navigateur.close(); } catch { navigateur.process()?.kill('SIGKILL'); }
  try { fs.rmSync(PROFIL, { recursive: true, force: true, maxRetries: 20, retryDelay: 500 }); } catch { /* */ }
}
for (const s of ['SIGINT', 'SIGTERM', 'SIGBREAK']) process.on(s, () => fermer().finally(() => process.exit(130)));
process.on('exit', () => { if (!ferme) { sonde.kill(); navigateur.process()?.kill('SIGKILL'); } });

async function essai() {
  const page = await navigateur.newPage();
  page.on('console', (m) => console.log(`[page ${((performance.now() - t0) / 1000).toFixed(1)} s, GPU ${actuel} Mo]`, m.text()));
  page.on('pageerror', (e) => console.log('[erreur page]', e.message));
  // attend un relevé neuf (200 ms) pour que le pic couvre bien tout ce qui précède l'appel
  await page.exposeFunction('memoireGpu', async () => {
    await new Promise((ok) => setTimeout(ok, 450));
    const r = { actuel_mo: actuel, pic_mo: pic };
    pic = actuel;
    return r;
  });
  await page.goto(url, { timeout: 0 });
  await page.waitForFunction('window.__resultat !== undefined', { timeout: 0, polling: 1000 });
  const res = await page.evaluate('window.__resultat');
  res.gpu_pic_mo = picTotal;
  res.chrono = chrono;
  res.navigateur = await navigateur.version();
  const { chrono: _, ...court } = res;
  console.log(JSON.stringify(court, null, 1));
  if (sortie) fs.writeFileSync(sortie, JSON.stringify(res, null, 1));
}

let code = 0;
const minuterie = setTimeout(() => { console.error('Délai dépassé'); fermer().finally(() => process.exit(3)); }, delai);
try {
  await essai();
} catch (e) {
  console.error(String(e && e.message || e));
  code = 3;
} finally {
  clearTimeout(minuterie);
  await fermer();
}
process.exit(code);
