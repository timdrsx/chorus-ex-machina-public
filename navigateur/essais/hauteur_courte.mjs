// Le modèle de hauteur du site après une erreur (chantier 07b-hauteur) : la session d'onnxruntime-web qui a échoué
// sur une phrase reste-t-elle utilisable, et le Worker répond-il encore ? Une variante par lancement de Chrome.
//   node navigateur/essais/hauteur_courte.mjs [--port 8671] [ep=webgpu,tampons=recycle,apres=meme,tirage=4] …
// Chaque variante : clés de hauteur_courte_travail.mjs (ep webgpu|wasm, tampons recycle|onnx, apres meme|recree,
// tirage 4|5). Sortie : une ligne JSON par variante (étapes faites, erreur, Worker bloqué ou non).
// Un seul Chrome d'essai à la fois (profils chrome-04-*). Code 0 : rien de bloqué ; 1 : un Worker bloqué.
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';

const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const PORT = Number(arg('--port', 8671));
const variantes = process.argv.slice(2).filter((x, i, a) => !x.startsWith('--') && a[i - 1] !== '--port');
if (!variantes.length) variantes.push('ep=webgpu', 'ep=webgpu,apres=recree', 'ep=webgpu,tirage=5', 'ep=wasm');
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PROFILS = process.env.PROFILS ?? os.tmpdir();

const serveur = spawn(process.execPath, ['navigateur/serveur.mjs', String(PORT)], { stdio: 'ignore' });
await new Promise((ok) => setTimeout(ok, 1500));
let bloque = false;
try {
  for (const v of variantes) {
    const requete = v.split(',').join('&');
    const profil = fs.mkdtempSync(path.join(PROFILS, 'chrome-04-hauteur-'));
    const nav = await puppeteer.launch({ executablePath: CHROME, headless: 'new', userDataDir: profil,
      args: ['--no-first-run', '--enable-unsafe-webgpu', '--enable-features=Vulkan'] });
    const res = { variante: v, etapes: [] };
    try {
      const page = await nav.newPage();
      await page.goto(`http://127.0.0.1:${PORT}/index.html`, { waitUntil: 'domcontentloaded' });
      res.etapes = await page.evaluate((r) => new Promise((ok) => {
        const etapes = [];
        const w = new Worker(`/banc/hauteur_courte_travail.mjs?${r}`, { type: 'module' });
        let dernier = performance.now();
        let pong = true;
        w.onmessage = ({ data }) => {
          if (data.pong) { pong = true; return; }
          dernier = performance.now();
          etapes.push(data);
          if (data.fini || data.panne) { clearInterval(h); w.terminate(); ok(etapes); }
        };
        // Worker muet 60 s : bloqué ? (un ping sans réponse en 5 s : son fil ne rend plus la main)
        const h = setInterval(() => {
          if (!pong) { clearInterval(h); etapes.push({ bloque: true, fil_muet: true }); w.terminate(); ok(etapes); return; }
          if (performance.now() - dernier > 60000) { pong = false; w.postMessage('ping'); }
        }, 5000);
      }), requete);
    } catch (e) {
      res.erreur = String(e?.message ?? e);
    } finally {
      await nav.close().catch(() => {});
      try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 10, retryDelay: 300 }); } catch { /* gardé */ }
    }
    if (res.etapes.some((e) => e.bloque) || !res.etapes.some((e) => e.fini)) bloque = true;
    console.log(JSON.stringify(res));
  }
} finally {
  serveur.kill();
}
process.exit(bloque ? 1 : 0);
