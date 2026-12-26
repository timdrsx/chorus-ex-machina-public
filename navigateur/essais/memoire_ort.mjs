// Pilote de memoire_ort.html (~15 s par configuration), depuis la racine du dépôt :
//   node navigateur/essais/memoire_ort.mjs [--donnees <racine des données>] "ep=webgpu&leger=0" "ep=wasm&leger=1&morceau=256" …
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const args = process.argv.slice(2);
const k = args.indexOf('--donnees');
const D = path.resolve(k >= 0 ? args.splice(k, 2)[1] : '.');
const puppeteer = createRequire(path.join(D, 'navigateur/package.json'))('puppeteer-core');
const TYPES = { '.html': 'text/html', '.mjs': 'text/javascript', '.js': 'text/javascript', '.wasm': 'application/wasm', '.json': 'application/json' };
const serveur = http.createServer((req, res) => {
  const p = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  const f = p.startsWith('/node_modules/') ? path.join(D, 'navigateur', p) : p.startsWith('/livraisons/modeles/web/')
    ? path.join(D, 'livraisons/04/modeles/web', path.basename(p)) : p.startsWith('/banc/') ? path.join('navigateur/essais', path.basename(p)) : path.join('navigateur', p);
  if (!fs.existsSync(f)) { res.writeHead(404).end(); return; }
  res.writeHead(200, { 'content-type': TYPES[path.extname(f)] ?? 'application/octet-stream', 'cross-origin-opener-policy': 'same-origin', 'cross-origin-embedder-policy': 'require-corp' });
  fs.createReadStream(f).pipe(res);
});
await new Promise((ok) => serveur.listen(8683, '127.0.0.1', ok));
for (const c of args) {
  const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-ort-'));
  const nav = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: 'new',
    userDataDir: profil, args: ['--no-first-run', '--enable-unsafe-webgpu', '--enable-features=Vulkan'] });
  const page = await nav.newPage();
  let faux; const erreur = new Promise((ok) => { faux = ok; });
  page.on('pageerror', (e) => faux({ erreur: e.message, etapes: [] }));
  await page.goto(`http://127.0.0.1:8683/banc/memoire_ort.html?${c}`);
  const r = await Promise.race([erreur, page.waitForFunction(() => window.resultat, { timeout: 180_000 }).then((h) => h.jsonValue()).catch((e) => ({ erreur: e.message, etapes: [] }))]);
  console.log(`\n== ${c}  ${r.erreur ?? `somme ${r.somme}`}`);
  for (const e of r.etapes) console.log('  ' + e.join(' '));
  console.log(`  TOTAL au pic : ${Math.max(0, ...r.etapes.map((e) => e[3] + e[7]))} Mo, ${r.etapes.reduce((s, e) => s + e[1], 0).toFixed(1)} s`);
  await nav.close();
  try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 }); } catch { /* tenu par Chrome */ }
}
serveur.close(); process.exit(0);
