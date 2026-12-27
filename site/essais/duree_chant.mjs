// Durée de la génération des pistes sur le site public, contre l'estimation annoncée (chantier 07b).
//   node site/essais/duree_chant.mjs [--sans-assembler] [--dossier site/dist-web] [--port 8658] [--sans-webgpu]
//        [--sortie livraisons/07b/duree_webgpu.json] [--captures <dossier>] [--seule-voix] [--sans-generer]
//        <partition> [<partition> …]
// 1. le site est assemblé avec l'interface complète (site/assemble.mjs --appli web --sans-compteur) et servi par
//    serveur_site.mjs ; premier chargement de /chanter/ ;
// 2. --sans-webgpu : Chrome sans WebGPU (--disable-features=WebGPUService,WebGPU : aucun adaptateur) : le moteur doit
//    passer en WASM et finir ; la durée annoncée en tient compte, sans aucun mot technique à l'écran ;
// 3. pour chaque partition : dépôt par l'interface (#fichier), lecture, page des réglages (estimation affichée),
//    « Générer les pistes », pistes finies ; durée réelle contre l'estimation (et ses comptes : lignes, phrases,
//    notes, secondes chantées, fichiers) ;
// 4. sortie JSON : une entrée par partition, pour l'étalonnage (site/essais/etalonne_duree.mjs).
// --seule-voix (bêta du 2026-12-10) : avant de générer, le choix « seulement ma voix » doit être proposé en
//   évidence (#seule-voix, seulement sans WebGPU) ; il est pris pour la première ligne : l'estimation doit passer à
//   1 ligne et durer moins longtemps, puis seule cette ligne est chantée (les autres au piano) : MP3 de cette ligne
//   et tutti seulement. --sans-generer : s'arrêter après l'estimation (et le choix), sans chanter.
// Code de sortie : 0 tout fini, 1 un critère manqué, 2 impossible ici (mémoire, autre Chrome d'essai), 3 erreur.
import { execFileSync, execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const DONNEES = process.argv.includes('--donnees') ? process.argv[process.argv.indexOf('--donnees') + 1] : '.';  // d'un worktree
const puppeteer = createRequire(path.resolve(DONNEES, 'navigateur/package.json'))('puppeteer-core');

const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const AVEC_VALEUR = new Set(['--donnees', '--dossier', '--port', '--sortie', '--captures', '--qualite']);
const fichiers = process.argv.slice(2).filter((x, i, a) => !x.startsWith('--') && !AVEC_VALEUR.has(a[i - 1]));
const DOSSIER = arg('--dossier', 'site/dist-web');
const PORT = Number(arg('--port', 8658));
const SANS_WEBGPU = process.argv.includes('--sans-webgpu');
const SEULE_VOIX = process.argv.includes('--seule-voix');
const SANS_GENERER = process.argv.includes('--sans-generer');
// --qualite 8|20 : choisie dans les réglages ; --telephone : Chrome se présente comme un téléphone Android (rapport 31)
const QUALITE = arg('--qualite');
const TELEPHONE = process.argv.includes('--telephone');
const ANDROID = 'Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Mobile Safari/537.36';
const SORTIE = arg('--sortie', `livraisons/07b/duree_${SANS_WEBGPU ? 'wasm' : 'webgpu'}.json`);
const CAPTURES = arg('--captures');
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(5)} s] ${s}`);

if (!fichiers.length) { console.error('Aucune partition.'); process.exit(3); }
if (os.freemem() / 2 ** 30 < 4) { console.error('Refusé : moins de 4 Go libres.'); process.exit(2); }
const autres = execSync('powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \\"Name=\'chrome.exe\'\\" '
  + '| Where-Object { $_.CommandLine -like \'*chrome-04-*\' }).Count"', { encoding: 'utf8' }).trim();
if (Number(autres) > 0) { console.error(`Refusé : un autre Chrome d'essai tourne (${autres} processus chrome-04-*).`); process.exit(2); }

if (!process.argv.includes('--sans-assembler')) {
  dit('Assemblage du site (interface complète)…');
  execFileSync(process.execPath, ['site/assemble.mjs', '--donnees', DONNEES, '--sortie', DOSSIER, '--appli', 'web', '--sans-compteur'],
    { stdio: ['ignore', 'ignore', 'inherit'] });
}
fs.mkdirSync(path.dirname(SORTIE), { recursive: true });
if (CAPTURES) fs.mkdirSync(CAPTURES, { recursive: true });
const PROFILS = process.env.PROFILS ?? os.tmpdir();
const PROFIL = fs.mkdtempSync(path.join(PROFILS, 'chrome-04-07b-'));
const serveur = await demarre({ dossier: DOSSIER, port: PORT });
const res = { sans_webgpu: SANS_WEBGPU, machine: { coeurs: os.cpus().length, processeur: os.cpus()[0]?.model }, partitions: [], erreurs: [] };

const navigateur = await puppeteer.launch({
  executablePath: CHROME, headless: 'new', userDataDir: PROFIL, protocolTimeout: 7200_000,
  args: [...(TELEPHONE ? [`--user-agent=${ANDROID}`] : []), '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-component-update',
         '--disable-sync',
         // un seul --disable-features (Chrome ne garde que le dernier) : remplissage automatique (requêtes de Chrome
         // à Google sur le formulaire de dépôt), et, pour --sans-webgpu, WebGPU : navigator.gpu reste, mais
         // requestAdapter() rend null dans la page et les Workers (comme un ordinateur sans carte graphique
         // utilisable). « WebGPU » seul, ou --disable-blink-features=WebGPU, laissent un adaptateur (Chrome 158).
         SANS_WEBGPU ? '--disable-features=AutofillServerCommunication,WebGPUService,WebGPU'
                     : '--disable-features=AutofillServerCommunication',
         ...(SANS_WEBGPU ? [] : ['--enable-unsafe-webgpu', '--enable-features=Vulkan'])],
});
let code = 0;
const journal = [];
// une requête qui ne revient pas (moteur arrêté) ne doit pas bloquer le banc des heures
const avecDelai = (p, ms, quoi) => Promise.race([p, new Promise((_, non) => setTimeout(() => non(new Error(`${quoi} : pas de réponse en ${ms / 1000} s`)), ms))]);
const echec = (s) => { code = code || 1; res.erreurs.push(s); dit('ÉCHEC : ' + s); };
try {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 1280, height: 900 });
  page.on('pageerror', (e) => { journal.push('pageerror ' + e.message); dit('[erreur page] ' + e.message); });
  page.on('console', (m) => journal.push(`${m.type()} ${m.text().slice(0, 2000)}`));
  page.on('workercreated', (w) => w.on('console', (m) => journal.push(`worker ${m.type()} ${m.text().slice(0, 2000)}`)));
  page.on('dialog', (d) => d.accept());
  const capture = (nom) => CAPTURES && page.screenshot({ path: path.join(CAPTURES, nom + '.png'), fullPage: true });
  const api = (methode, url) => avecDelai(page.evaluate(async (m, u) => {
    const r = await fetch(u, { method: m });
    const t = await r.text();
    try { return { statut: r.status, json: JSON.parse(t) }; } catch { return { statut: r.status, texte: t.slice(0, 500) }; }
  }, methode, url), 180_000, `${methode} ${url}`);

  let t = Date.now();
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 120_000 });
  await page.click('.prep-site button');
  await page.waitForFunction(() => window.CHORUS_SITE?.stats && !document.querySelector('.prep-site'), { timeout: 1800_000, polling: 1000 });
  res.webgpu_dans_la_page = await page.evaluate(async () => !!(navigator.gpu && await navigator.gpu.requestAdapter()));
  res.moteur = await page.evaluate(() => ({ ep: window.CHORUS_SITE.stats.ep, demarrage_s: window.CHORUS_SITE.stats.demarrage_s }));
  res.premier_chargement_s = Math.round((Date.now() - t) / 1000);
  dit(`Site prêt en ${res.premier_chargement_s} s, moteur ${res.moteur.ep} (WebGPU dans la page : ${res.webgpu_dans_la_page}).`);
  if (SANS_WEBGPU && res.moteur.ep !== 'wasm') echec(`sans WebGPU, le moteur est en ${res.moteur.ep}`);

  for (const f of fichiers) {
    const e = { fichier: f };
    res.partitions.push(e);
    try {
      await page.goto(serveur.url + '/chanter/#/', { waitUntil: 'domcontentloaded' });
      await page.waitForSelector('#fichier', { timeout: 120_000 });
      t = Date.now();
      await (await page.$('#fichier')).uploadFile(path.resolve(f));
      // dépôt : l'interface passe à la vérification (#/p/<id>/2) et suit la lecture
      await page.waitForFunction(() => /^#\/p\/[^/]+\/[2-9]/.test(location.hash), { timeout: 300_000, polling: 500 });
      const ident = await page.evaluate(() => decodeURIComponent(location.hash.match(/^#\/p\/([^/]+)\//)[1]));
      e.id = ident;
      for (;;) {
        const s = (await api('GET', `/api/projets/${encodeURIComponent(ident)}`)).json;
        if (s?.statut === 'pret') break;
        if (s?.statut !== 'lecture') throw new Error(`lecture : ${JSON.stringify(s).slice(0, 300)}`);
        await new Promise((ok) => setTimeout(ok, 1000));
      }
      e.lecture_s = Math.round((Date.now() - t) / 1000);
      // réglages : l'estimation doit s'afficher avant « Générer les pistes »
      await page.evaluate((i) => { location.hash = `#/p/${i}/3`; }, ident);
      await page.waitForSelector('#lancer', { timeout: 120_000 });
      await page.waitForFunction(() => /min|s\b/.test(document.getElementById('estimation')?.textContent ?? ''), { timeout: 120_000, polling: 500 })
        .catch(() => null);
      e.qualite_defaut = await page.$eval('#r-qualite', (x) => x.value);
      if (e.qualite_defaut !== (TELEPHONE ? '8' : '20')) echec(`${f} : qualité par défaut ${e.qualite_defaut}`);
      if (QUALITE && QUALITE !== e.qualite_defaut) {
        const avant = await page.$eval('#estimation', (x) => x.textContent);
        await page.evaluate((v) => { const s = document.getElementById('r-qualite'); s.value = v; s.onchange({ target: s }); }, QUALITE);
        await page.waitForFunction((a) => document.getElementById('estimation').textContent !== a, { timeout: 15_000 }, avant).catch(() => null);
        await new Promise((ok) => setTimeout(ok, 2000));
      }
      e.vitesse = await page.evaluate(() => JSON.parse(localStorage.getItem('chorus-vitesse')));
      e.ep = await page.evaluate(() => window.CHORUS_SITE.stats.ep);
      e.mp3_ensemble = await page.evaluate(() => window.CHORUS_SITE.stats.mp3_ensemble);
      dit(`essai de vitesse : ${JSON.stringify(e.vitesse)} ; calcul ${e.ep}`);
      e.annonce = await page.$eval('#estimation', (x) => x.textContent.trim()).catch(() => null);
      e.compte = (await api('GET', `/api/projets/${ident}/estimation`)).json;
      e.estimation = await page.evaluate((c) => window.CHORUS_SITE.estimeGeneration?.(c) ?? null, e.compte);
      await capture(`reglages-${path.basename(f, path.extname(f))}`);
      if (!e.annonce) echec(`${f} : aucune durée annoncée avant de chanter`);
      const ecran = await page.evaluate(() => document.body.innerText);
      if (/WebGPU|WASM|processeur/i.test(ecran)) echec(`${f} : mot technique à l'écran (${ecran.match(/.{0,40}(?:WebGPU|WASM|processeur).{0,40}/i)[0]})`);
      if (SEULE_VOIX) {
        // proposé en évidence sans WebGPU (et pas avec) quand il y a plusieurs lignes
        const lignes = Object.keys(e.compte?.par_ligne ?? {});
        await page.waitForFunction(() => { const b = document.getElementById('seule-voix'); return b && !b.hidden; }, { timeout: 30_000, polling: 500 })
          .catch(() => null);
        e.seule_voix_propose = await page.$eval('#seule-voix', (b) => (b.hidden ? null : b.textContent.replace(/\s+/g, ' ').trim())).catch(() => null);
        if (SANS_WEBGPU && lignes.length > 1 && !e.seule_voix_propose) echec(`${f} : « seulement ma voix » pas proposé sans WebGPU`);
        if (!SANS_WEBGPU && e.seule_voix_propose) echec(`${f} : « seulement ma voix » mis en avant alors que WebGPU marche`);
        if (e.seule_voix_propose) {
          const avant = e.annonce;
          await page.click('#sv-choisit');
          await page.waitForFunction((a) => (document.getElementById('estimation')?.textContent ?? '') !== a, { timeout: 60_000, polling: 500 }, avant)
            .catch(() => null);
          e.annonce_seule = await page.$eval('#estimation', (x) => x.textContent.trim()).catch(() => null);
          e.compte_seule = (await api('GET', `/api/projets/${ident}/estimation`)).json;
          e.estimation_seule = await page.evaluate((c) => window.CHORUS_SITE.estimeGeneration?.(c) ?? null, e.compte_seule);
          e.seule_voix_apres = await page.$eval('#seule-voix', (b) => b.textContent.replace(/\s+/g, ' ').trim()).catch(() => null);
          await capture(`reglages-seule-${path.basename(f, path.extname(f))}`);
          if (e.compte_seule?.seulement !== lignes[0] || e.compte_seule?.lignes !== 1) echec(`${f} : le choix « seulement ma voix » n'est pas pris (${JSON.stringify(e.compte_seule).slice(0, 200)})`);
          if (!(e.estimation_seule?.secondes < e.estimation?.secondes)) echec(`${f} : une seule voix n'est pas annoncée plus courte (${e.estimation_seule?.secondes} s contre ${e.estimation?.secondes} s)`);
          if (!/1 ligne/.test(e.annonce_seule ?? '')) echec(`${f} : l'annonce ne dit pas « 1 ligne » (« ${e.annonce_seule} »)`);
          dit(`${path.basename(f)} : seulement « ${lignes[0]} » : « ${e.annonce_seule} » (toutes : « ${avant} »)`);
          e.estimation = e.estimation_seule;
          e.compte = e.compte_seule;
        }
      }
      if (SANS_GENERER) {
        await api('DELETE', `/api/projets/${ident}`);
        fs.writeFileSync(SORTIE, JSON.stringify(res, null, 1));
        continue;
      }
      t = Date.now();
      await page.click('#lancer');
      await page.waitForFunction(() => /fichiers prêts|a échoué/.test(document.getElementById('pistes')?.textContent ?? ''),
        { timeout: Math.max(900_000, 8000 * (e.estimation?.secondes ?? 600)), polling: 1000 });
      e.generation_s = Math.round((Date.now() - t) / 10) / 100;
      const tr = (await api('GET', `/api/projets/${ident}/travail`)).json;
      e.etat = tr?.etat;
      e.message = tr?.message;
      e.detail = tr?.detail;
      e.mp3 = (tr?.fichiers ?? []).length;
      e.correction = await page.evaluate(() => JSON.parse(localStorage.getItem('chorus-vitesse'))?.correction);
      e.calcul = await page.evaluate(async () => (await window.CHORUS_SITE.diag())?.stats).catch(() => null);
      await capture(`pistes-${path.basename(f, path.extname(f))}`);
      if (tr?.etat !== 'fini') {
        echec(`${f} : génération ${tr?.etat} (${tr?.message} ; ${String(tr?.detail ?? '').slice(0, 300)})`);
        throw new Error('génération : ' + tr?.etat);
      }
      if (e.estimation) e.ecart = +((e.estimation.secondes - e.generation_s) / e.generation_s).toFixed(3);
      if (e.compte_seule?.seulement) {
        // une seule ligne chantée : ses MP3 (avec le chœur au piano, seule) et le tutti, rien pour les autres lignes
        const autres = Object.keys(e.compte_seule.par_ligne).filter((k) => k !== e.compte_seule.seulement);
        e.fichiers = tr?.fichiers ?? [];
        if (e.fichiers.some((x) => autres.some((k) => x.includes(` - ${k}`)))) echec(`${f} : MP3 d'une ligne non chantée (${e.fichiers.join(', ')})`);
        if (!e.fichiers.some((x) => x.includes(` - ${e.compte_seule.seulement}`))) echec(`${f} : pas de MP3 pour la ligne chantée (${e.fichiers.join(', ')})`);
      }
      dit(`${path.basename(f)} : lu en ${e.lecture_s} s, chanté en ${e.generation_s} s ; annoncé « ${e.annonce} » `
        + `(${JSON.stringify(e.compte)})`);
      // place rendue (les pistes et lignes chantées d'un banc n'ont pas à s'accumuler dans le profil)
      await api('DELETE', `/api/projets/${ident}`);
    } catch (err) {
      e.erreur = String(err?.message ?? err);
      if (!/^génération/.test(e.erreur)) echec(`${f} : ${e.erreur}`);
      // un moteur en échec peut ne plus répondre : page rechargée, moteur neuf pour la partition suivante
      dit('Page rechargée (moteur neuf).');
      // (un simple changement d'ancre resterait dans le même document, avec le même moteur)
      await page.evaluate(() => { location.hash = '#/'; }).catch(() => {});
      await page.reload({ waitUntil: 'domcontentloaded' }).catch(() => {});
      await page.waitForFunction(() => window.CHORUS_SITE?.stats, { timeout: 300_000, polling: 1000 }).catch(() => {});
    }
    fs.writeFileSync(SORTIE, JSON.stringify(res, null, 1));
    fs.writeFileSync(SORTIE.replace(/\.json$/, '_console.txt'), journal.join(String.fromCharCode(10)));
  }
} catch (err) {
  res.erreurs.push(String(err?.stack ?? err));
  code = 3;
} finally {
  res.duree_totale_s = Math.round((Date.now() - t0) / 1000);
  await navigateur.close().catch(() => navigateur.process()?.kill('SIGKILL'));
  await serveur.ferme().catch(() => {});
}
fs.writeFileSync(SORTIE, JSON.stringify(res, null, 1));
fs.writeFileSync(SORTIE.replace(/\.json$/, '_console.txt'), journal.join(String.fromCharCode(10)));
dit(`Résultat : ${SORTIE} ; ${code ? 'ÉCHEC' : 'tout fini'}.`);
for (const e of res.erreurs) console.error(e);
try { fs.rmSync(PROFIL, { recursive: true, force: true, maxRetries: 20, retryDelay: 500 }); } catch { /* profil gardé */ }
process.exit(code);
