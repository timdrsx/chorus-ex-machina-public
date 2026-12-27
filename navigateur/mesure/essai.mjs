// Essai de la page de mesure dans Chrome (~1 min) : node navigateur/mesure/essai.mjs --donnees <racine> --dossier <page assemblée> [--gpu] [--url <page en ligne>]
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
const arg = (n) => process.argv[process.argv.indexOf(n) + 1];
const S = path.resolve(arg('--dossier')), puppeteer = createRequire(path.join(path.resolve(arg('--donnees')), 'navigateur/package.json'))('puppeteer-core');
const T = { '.html': 'text/html', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json' };
const entetes = Object.fromEntries(fs.readFileSync(path.join(S, '_headers'), 'utf8').split('\n').slice(1).filter((l) => l.includes(':')).map((l) => [l.slice(0, l.indexOf(':')).trim(), l.slice(l.indexOf(':') + 1).trim()]));
const serveur = http.createServer((q, r) => {
  const f = path.join(S, decodeURIComponent(new URL(q.url, 'http://x').pathname).replace(/\/$/, '/index.html'));
  if (!fs.existsSync(f)) { r.writeHead(404).end(); return; }
  r.writeHead(200, { ...entetes, 'content-type': T[path.extname(f)] ?? 'application/octet-stream' }); fs.createReadStream(f).pipe(r);
});
await new Promise((ok) => serveur.listen(8684, '127.0.0.1', ok));
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-mesure-'));
const nav = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: 'new', userDataDir: profil, args: ['--no-first-run', '--enable-unsafe-webgpu', '--enable-features=Vulkan'] });
const page = await nav.newPage();
await page.setViewport({ width: 390, height: 844 });
page.on('console', (m) => ['error', 'warn'].includes(m.type()) && console.log('console :', m.text().slice(0, 300)));
page.on('pageerror', (e) => console.log('erreur :', e.message));
await page.goto(process.argv.includes('--url') ? arg('--url') : 'http://127.0.0.1:8684/');
await page.click(process.argv.includes('--gpu') ? '#tout' : '#cpu');
const r = await page.waitForFunction(() => window.resultat, { timeout: 400_000 }).then((h) => h.jsonValue());
console.log(JSON.stringify(r, null, 1));
await page.screenshot({ path: path.join(path.dirname(S), 'mesure.png') });
await nav.close(); serveur.close(); process.exit(0);
