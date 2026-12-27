// Assemblage des pistes (mélange et MP3) sur le site : plusieurs MP3 à la fois contre l'un après l'autre (?mp3=0), ~3 min.
//   node site/essais/assemblage.mjs <partition> --donnees <racine hors git> [--dossier site/dist] [--port 8693]
// Le chant est fait une fois ; les générations suivantes reprennent les voix chantées et ne font qu'assembler. Critères : mêmes
// fichiers, octet pour octet (pistes et voix du lecteur) ; l'écran avance pendant l'assemblage ; un arrêt pendant l'assemblage
// s'arrête, et la génération d'après est entière. Code de sortie : 0 tout juste, 1 un critère manqué, 3 erreur.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, defaut) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : defaut);
const puppeteer = createRequire(path.join(path.resolve(arg('--donnees', '.')), 'navigateur', 'package.json'))('puppeteer-core');
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = '') => { if (!ok) code = 1; dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom} ${detail}`); };
const srv = await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8693)) });
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-assemblage-'));
const nav = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: profil, protocolTimeout: 600_000, args: ['--no-first-run', '--enable-unsafe-webgpu',
    '--user-agent=Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Mobile Safari/537.36'] });
try {
  const page = await nav.newPage();
  await page.setViewport({ width: 412, height: 900 });
  page.on('pageerror', (e) => critere('erreur de la page', false, e.message));
  page.on('console', (m) => { if (/encodeur MP3|tâche/.test(m.text())) critere('encodeur', false, m.text()); });
  const pret = () => page.waitForFunction(() => window.CHORUS_SITE?.stats && !document.querySelector('.prep-site'), { timeout: 480_000, polling: 500 });
  await page.goto(`${srv.url}/chanter/?mp3=0`, { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 120_000 });
  await page.click('.prep-site button');
  await pret();
  await (await page.$('#fichier')).uploadFile(path.resolve(process.argv[2]));
  await page.waitForFunction(() => /^#\/p\/[^/]+\/[2-9]/.test(location.hash), { timeout: 120_000 });
  const id = await page.evaluate(() => location.hash.split('/')[2]);
  while (await page.evaluate(async (i) => (await (await fetch(`/api/projets/${i}`)).json()).statut, id) !== 'pret') await dort(500);

  // une génération depuis les réglages : durée, plus longue attente sans changement à l'écran, empreinte de chaque fichier
  async function genere(nom, arret = false) {
    await page.evaluate((i) => { location.hash = `#/p/${i}/3`; }, id);
    await page.waitForFunction(() => /Durée estimée/.test(document.getElementById('estimation')?.textContent ?? ''), { timeout: 120_000 });
    await page.click('#lancer');
    const debut = Date.now();
    let vu = '', depuis = 0, fige = 0, assemble = 0, montre = 0, arrete = false;
    for (;;) {
      await dort(100);
      const t = await page.evaluate(() => {
        const e = document.getElementById('pistes');
        const h = e?.querySelector('h2')?.textContent ?? '';
        return { h, x: e?.querySelector('.prog-ligne:last-child')?.lastElementChild.textContent ?? '', tout: e?.querySelector('#gen-suivi')?.textContent ?? '',
          fini: /fichiers prêts|a échoué/.test(e?.textContent ?? ''), annule: /annulée|arrêtée/i.test(e?.textContent ?? '') };
      });
      if (arrete && !/^(Assemblage|Arrêt)/.test(t.h)) break;
      if (/^Assemblage/.test(t.h)) {
        assemble ||= Date.now();
        depuis ||= Date.now();
        if (t.tout !== vu) { fige = Math.max(fige, Date.now() - depuis); vu = t.tout; depuis = Date.now(); if (/[1-9]/.test(t.x)) montre++; }
        if (arret && !arrete && /[1-9]/.test(t.x)) { arrete = true; await page.evaluate(() => { document.getElementById('gen-annule').click(); document.getElementById('gen-arrete').click(); }); }
      }
      if (t.fini) break;
      if (Date.now() - debut > 400_000) throw new Error('génération trop longue');
    }
    if (arret) {
      let j;
      for (let k = 0; k < 100; k++) { j = await page.evaluate(async (i) => (await fetch(`/api/projets/${i}/travail`)).json(), id); if (j.etat !== 'en cours') break; await dort(100); }
      critere(`${nom} : arrêt pendant l'assemblage`, arrete && ['annule', 'aucun'].includes(j.etat), `${j.etat}`);
      return null;
    }
    const fichiers = await page.evaluate(async (i) => {
      const j = await (await fetch(`/api/projets/${i}/travail`)).json();
      const r = await (await fetch(`/api/projets/${i}/lecteur/repere.json`)).json().catch(() => null);
      const noms = [...j.fichiers, ...(r?.voix ?? []).map((v) => `lecteur/${v.fichier}`)];
      const out = {};
      for (const f of noms) {
        const b = await (await fetch(`/api/projets/${i}/${f.startsWith('lecteur/') ? '' : 'pistes/'}${f.split('/').map(encodeURIComponent).join('/')}`)).arrayBuffer();
        out[f] = `${b.byteLength} ${[...new Uint8Array(await crypto.subtle.digest('SHA-256', b))].slice(0, 8).map((x) => x.toString(16).padStart(2, '0')).join('')}`;
      }
      return { out, message: j.message, etat: j.etat, lecteur: r?.voix?.length ?? 0 };
    }, id);
    const s = assemble ? (Date.now() - assemble) / 1000 : 0;
    dit(`${nom} : ${fichiers.etat}, ${fichiers.message}, assemblage vu ${s.toFixed(1)} s, écran figé ${(fige / 1000).toFixed(1)} s au plus, ${montre} pas montrés, ${Object.keys(fichiers.out).length} fichiers`);
    return { ...fichiers, s, fige, montre, total: Number(fichiers.message.match(/(\d+) s/)?.[1]) };
  }
  await genere('chant et assemblage');
  const avant = await genere("l'un après l'autre");
  critere("l'un après l'autre (iPhone) : l'écran avance", avant.montre >= 3, `figé ${avant.fige} ms au plus`);
  await page.goto(`${srv.url}/chanter/`, { waitUntil: 'domcontentloaded' });
  await pret();
  const apres = await genere('plusieurs à la fois');
  critere('voix du lecteur comparées', apres.lecteur > 0, `${apres.lecteur}`);
  critere('mêmes fichiers, octet pour octet', JSON.stringify(avant.out) === JSON.stringify(apres.out), `${Object.keys(apres.out).length} fichiers`);
  critere("l'écran avance", apres.fige < 4000 && apres.montre >= 2, `figé ${apres.fige} ms au plus`);
  critere('pas plus lent', apres.total <= avant.total, `${avant.total} s -> ${apres.total} s`);
  await genere('annulée', true);
  const encore = await genere('après un arrêt');
  critere('entière après un arrêt', JSON.stringify(encore.out) === JSON.stringify(apres.out));
} catch (e) { console.error(e); code = 3; } finally {
  await nav.close();
  await srv.ferme();
  try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 9, retryDelay: 300 }); } catch { /* Chrome tient encore un fichier */ }
}
process.exit(code);
