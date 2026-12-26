// Gel du moteur pendant la lecture d'un PDF numérique sur le site (chantier 07b), en une commande (Chrome sans tête,
// profil jetable) :
//   node site/essais/lecture_fluide.mjs [--sans-assembler] [--dossier site/dist-fluide] [--port 8658]
//                                       [--sortie livraisons/07b/lecture_fluide.json] [--seuil 2] [pdf…]
//                                       [--iphone] [--donnees <racine des données>] [--limite 1200]
// --iphone : Chrome se présente comme un iPhone (Workers compris) ; Pyodide prend alors les chemins qu'il réserve à iOS
//   (navigateur/appels_python.mjs). Ce n'est pas Safari : seuls ces chemins sont essayés, pas le moteur de WebKit.
// --limite : lecture abandonnée au bout de ce nombre de secondes.
// Le site est assemblé avec l'interface complète, puis chaque PDF (par défaut : quatre PDF du réglage, du plus long
// à lire au plus court) est déposé par l'API (POST /api/projets) depuis la page ; pendant sa lecture, la page
// demande sans arrêt GET /api/projets/<id> (une requête dès que la précédente a répondu, après 50 ms) et chronomètre
// chaque réponse. Le plus long délai de réponse est le plus long gel du moteur (le Worker ne répond qu'entre deux
// cessions de la tâche de lecture). Code de sortie : 0 tout gel sous le seuil (s), 1 un gel au-dessus ou une lecture
// ratée, 2 impossible ici (mémoire, autre Chrome d'essai), 3 erreur.
import { execFileSync, execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');

const options = new Set(['--dossier', '--port', '--sortie', '--seuil', '--donnees', '--limite']);
const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const DOSSIER = arg('--dossier', 'site/dist-fluide');
const PORT = Number(arg('--port', 8658));
const SORTIE = arg('--sortie', 'livraisons/07b/lecture_fluide.json');
const SEUIL = Number(arg('--seuil', 2));
const LIMITE = Number(arg('--limite', 1200));
const DONNEES = arg('--donnees', '.');
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Mobile/15E148 Safari/604.1';
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const B = path.join(DONNEES, 'base') + '/';
const libres = process.argv.slice(2).filter((a, i, l) => !a.startsWith('--') && !options.has(l[i - 1]));
// réglage (essais/jeux.py), lus justes par eval_vect : messe à parties, MuseScore 4 long, autres logiciels
const PDFS = libres;  // PDF à donner en arguments (quatre PDF numériques lus justes, dont une messe à parties)
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);

if (os.freemem() / 2 ** 30 < 3) { console.error('Refusé : moins de 3 Go libres.'); process.exit(2); }
const autres = execSync('powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \\"Name=\'chrome.exe\'\\" '
  + '| Where-Object { $_.CommandLine -like \'*chrome-04-*\' }).Count"', { encoding: 'utf8' }).trim();
if (Number(autres) > 0) { console.error(`Refusé : un autre Chrome d'essai tourne (${autres} processus chrome-04-*).`); process.exit(2); }
for (const f of PDFS) if (!fs.existsSync(f)) { console.error(`Introuvable : ${f}`); process.exit(2); }

if (!process.argv.includes('--sans-assembler')) {
  dit('Assemblage du site (interface complète)…');
  execFileSync(process.execPath, ['site/assemble.mjs', '--sortie', DOSSIER, '--appli', 'web', '--sans-compteur', '--donnees', DONNEES],
    { stdio: ['ignore', 'ignore', 'inherit'] });
}
const resume = JSON.parse(fs.readFileSync(path.join(DOSSIER, 'resume.json'), 'utf8'));
const PROFILS = process.env.PROFILS ?? os.tmpdir();
const PROFIL = fs.mkdtempSync(path.join(PROFILS, 'chrome-04-07b-'));
const serveur = await demarre({ dossier: DOSSIER, port: PORT });
const res = { version: resume.version, seuil_s: SEUIL, pdfs: [] };
const navigateur = await puppeteer.launch({
  executablePath: CHROME, headless: 'new', userDataDir: PROFIL, protocolTimeout: 3600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--enable-unsafe-webgpu', '--enable-features=Vulkan',
         '--disable-background-networking', '--disable-component-update', '--disable-sync',
         ...(process.argv.includes('--iphone') ? [`--user-agent=${IPHONE}`] : [])],
});
let code = 0;
try {
  const page = await navigateur.newPage();
  page.on('workercreated', (w) => w.on('console', (m) => {
    if (/Erreur|error|Traceback/i.test(m.type() + m.text())) dit('[worker] ' + m.text().slice(0, 300));
  }));
  page.on('pageerror', (e) => dit('[erreur page] ' + e.message));
  let t = Date.now();
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 120_000 });
  await page.click('.prep-site button');
  await page.waitForFunction(() => window.CHORUS_SITE?.pret && !document.querySelector('.prep-site'), { timeout: 900_000, polling: 1000 });
  await page.evaluate(() => window.CHORUS_SITE.pret);
  await page.waitForSelector('#fichier', { timeout: 120_000 });
  res.premier_chargement_s = Math.round((Date.now() - t) / 1000);
  dit(`Site prêt en ${res.premier_chargement_s} s.`);

  for (const f of PDFS) {
    const octets = fs.readFileSync(f).toString('base64');
    dit(`Lecture de ${path.basename(f)}…`);
    const r = await page.evaluate(async (nom, b64, limite) => {
      const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      const fd = new FormData();
      fd.append('fichier', new File([bin], nom, { type: 'application/pdf' }));
      const t0 = performance.now();
      const d = await fetch('/api/projets', { method: 'POST', body: fd });
      const depot_s = (performance.now() - t0) / 1000;
      const { id } = await d.json();
      const delais = [];  // [instant de la demande (s), délai de réponse (s), statut, progression]
      // en même temps : le diagnostic du Worker (CHORUS_SITE.diag : un appel Python de rien, sans le stockage) ;
      // son délai est le gel du Worker lui-même, sans l'attente du stockage (OPFS) que fait chaque requête
      const sondes = [];
      let fini = false;
      const sonde = (async () => {
        while (!fini) {
          await new Promise((ok) => setTimeout(ok, 50));
          const a = performance.now();
          await window.CHORUS_SITE.diag();
          sondes.push([(a - t0) / 1000, (performance.now() - a) / 1000]);
        }
      })();
      // empreinte de ce qui a été lu (voix, paroles, partition), pour comparer deux passes (--iphone ou non) ; music21 tire ses id au hasard
      const lu = async (id) => {
        const t = await Promise.all(['lignes', 'edition.musicxml'].map(async (x) => (await fetch(`/api/projets/${id}/${x}`)).text()));
        const h = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(t.join('\n').replaceAll(id, '')
          .replace(/<encoding-date>[^<]*/g, '').replace(/\bid="[^"]*"/g, '')));
        return { octets: t.map((x) => x.length), sha: [...new Uint8Array(h)].slice(0, 8).map((o) => o.toString(16).padStart(2, '0')).join('') };
      };
      const rend = async (x) => { fini = true; await sonde; return { ...x, lu: x.statut === 'pret' ? await lu(x.id) : null, sondes }; };
      let stable = null;
      for (;;) {
        await new Promise((ok) => setTimeout(ok, 50));
        const a = performance.now();
        const e = await (await fetch(`/api/projets/${id}`)).json();
        const b = performance.now();
        delais.push([(a - t0) / 1000, (b - a) / 1000, e.statut, e.progres ?? '']);
        if (e.statut === 'lecture') stable = null;
        else if (stable == null) stable = b;
        else if (b - stable > 3000) return rend({ id, depot_s, statut: e.statut, erreur: e.erreur ?? null, delais });
        if ((b - t0) > limite * 1000) return rend({ id, depot_s, statut: 'trop long', delais });
      }
    }, path.basename(f), octets, LIMITE);
    const d = r.delais;
    const pire = d.reduce((m, x) => (x[1] > m[1] ? x : m), [0, 0]);
    const pireW = r.sondes.reduce((m, x) => (x[1] > m[1] ? x : m), [0, 0]);
    // fin de la lecture : première réponse qui ne dit plus « lecture » (parties comprises)
    const fin = d[d.findLastIndex((x) => x[2] === 'lecture') + 1] ?? d[0];
    const info = { pdf: f, id: r.id, statut: r.statut, erreur: r.erreur, lu: r.lu, depot_s: +r.depot_s.toFixed(2),
                   lecture_s: +(fin[0] + fin[1]).toFixed(1), requetes: d.length,
                   gel_max_s: +Math.max(r.depot_s, pire[1]).toFixed(2), gel_max_a_s: +pire[0].toFixed(1),
                   gel_max_progres: pire[3],
                   worker_gel_max_s: +pireW[1].toFixed(2), worker_gel_max_a_s: +pireW[0].toFixed(1),
                   worker_sondes: r.sondes.length,
                   worker_gels_plus_1s: r.sondes.filter((x) => x[1] > 1).map((x) => [+x[0].toFixed(1), +x[1].toFixed(2)]),
                   gels_plus_1s: d.filter((x) => x[1] > 1).map((x) => [+x[0].toFixed(1), +x[1].toFixed(2), x[3]]) };
    res.pdfs.push(info);
    dit(`  ${info.statut} : lecture ${info.lecture_s} s, ${info.requetes} requêtes, plus long gel ${info.gel_max_s} s `
        + `(à ${info.gel_max_a_s} s, « ${info.gel_max_progres} »), dépôt ${info.depot_s} s ; Worker : plus long gel `
        + `${info.worker_gel_max_s} s (à ${info.worker_gel_max_a_s} s, ${info.worker_sondes} sondes)`);
    if (info.statut !== 'pret' || info.gel_max_s > SEUIL) code = 1;
  }
} catch (e) {
  console.error(e);
  code = 3;
} finally {
  await navigateur.close().catch(() => {});
  await serveur.ferme().catch(() => {});
  fs.rmSync(PROFIL, { recursive: true, force: true });
  res.duree_s = Math.round((Date.now() - t0) / 1000);
  res.code = code;
  fs.mkdirSync(path.dirname(SORTIE), { recursive: true });
  fs.writeFileSync(SORTIE, JSON.stringify(res, null, 1));
  dit(`Fini (code ${code}) : ${SORTIE}`);
}
process.exit(code);
