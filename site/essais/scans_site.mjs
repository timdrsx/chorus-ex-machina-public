// Scénario d'un scan sur le site public, de bout en bout, en une commande (Chrome sans tête, profil jetable) :
//   node site/essais/scans_site.mjs [--sans-assembler] [--dossier site/dist-scans] [--port 8657]
//                                   [--captures livraisons/07s/captures] [--sortie livraisons/07s/scans_site.json]
//                                   [--chant 042 | --pdf <vrai scan.pdf>] [--pages 3] [--sans-chant]
//                                   [--delai-lecture 600]
//    (--pdf : un vrai scan du réglage à la place du faux scan ; --pages est alors son nombre de pages)
// 1. un faux scan de 2 ou 3 pages (pages d'un chant du réglage, essais/banc_scans_travail/<chant>/p<k>/scan.png)
//    est rangé dans un PDF ;
// 2. le site est assemblé avec l'interface complète (site/assemble.mjs --appli web --sans-compteur), servi par
//    serveur_site.mjs ; premier chargement de /chanter/ ;
// 3. dépôt du PDF : l'alerte des scans doit s'afficher avant toute lecture (titre, durée, téléchargement annoncé,
//    deux choix) ; « Lire quand même » ;
// 4. lecture (homr dans la page, modèles téléchargés au premier scan) : progression page par page ; puis
//    vérification : le rappel permanent doit s'afficher, et son bouton mener à une mesure douteuse ;
// 5. une correction de l'éditeur (hauteur d'une note) ;
// 6. chant : génération des pistes, MP3 non vides.
// Mémoire de tous les processus de Chrome relevée toutes les 5 s (pic). Code de sortie : 0 tout juste, 1 un critère
// manqué, 2 impossible ici (mémoire, autre Chrome d'essai, pages absentes), 3 erreur.
import assert from 'node:assert/strict';
import { execFile, execFileSync, execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');

const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const DOSSIER = arg('--dossier', 'site/dist-scans');
const PORT = Number(arg('--port', 8657));
const CAPTURES = arg('--captures', 'livraisons/07s/captures');
const SORTIE = arg('--sortie', 'livraisons/07s/scans_site.json');
const CHANT = arg('--chant', '042');
const VRAI = arg('--pdf');
const NPAGES = Number(arg('--pages', 3));
const CHANTER = !process.argv.includes('--sans-chant');
const DELAI_LECTURE = Number(arg('--delai-lecture', 600));  // secondes
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PYTHON = fs.existsSync('.venv/Scripts/python.exe') ? '.venv/Scripts/python.exe' : 'python';
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);

if (os.freemem() / 2 ** 30 < 4) { console.error('Refusé : moins de 4 Go libres.'); process.exit(2); }
const autres = execSync('powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \\"Name=\'chrome.exe\'\\" '
  + '| Where-Object { $_.CommandLine -like \'*chrome-04-*\' }).Count"', { encoding: 'utf8' }).trim();
if (Number(autres) > 0) { console.error(`Refusé : un autre Chrome d'essai tourne (${autres} processus chrome-04-*).`); process.exit(2); }

// ---- 1. faux scan en PDF ----
const pages = VRAI ? [] : Array.from({ length: NPAGES }, (_, k) => path.resolve(`essais/banc_scans_travail/${CHANT}/p${k + 1}/scan.png`));
if (VRAI && !fs.existsSync(VRAI)) { console.error(`Scan introuvable : ${VRAI}`); process.exit(2); }
if (!pages.every((p) => fs.existsSync(p))) { console.error(`Pages du faux scan ${CHANT} introuvables (banc_scans.py).`); process.exit(2); }
fs.mkdirSync(path.dirname(SORTIE), { recursive: true });
fs.mkdirSync(CAPTURES, { recursive: true });
const PDF = VRAI ? path.resolve(VRAI) : path.resolve(path.dirname(SORTIE), `faux-scan-${CHANT}.pdf`);
if (!VRAI) execFileSync(PYTHON, ['-X', 'utf8', '-c', `
import sys, pymupdf
from PIL import Image
doc = pymupdf.open()
for f in sys.argv[2:]:
    im = Image.open(f)
    dpi = im.info.get('dpi', (200,))[0]  # comme essais/banc_scans.py
    page = doc.new_page(width=im.width * 72 / dpi, height=im.height * 72 / dpi)
    page.insert_image(page.rect, filename=f)
doc.save(sys.argv[1])`, PDF, ...pages], { stdio: ['ignore', 'ignore', 'inherit'] });

if (!process.argv.includes('--sans-assembler')) {
  dit('Assemblage du site (interface complète)…');
  execFileSync(process.execPath, ['site/assemble.mjs', '--sortie', DOSSIER, '--appli', 'web', '--sans-compteur'],
    { stdio: ['ignore', 'ignore', 'inherit'] });
}
const resume = JSON.parse(fs.readFileSync(path.join(DOSSIER, 'resume.json'), 'utf8'));
const PROFILS = process.env.PROFILS ?? os.tmpdir();
const PROFIL = fs.mkdtempSync(path.join(PROFILS, 'chrome-04-07s-'));
const serveur = await demarre({ dossier: DOSSIER, port: PORT });
const res = { version: resume.version, chant: VRAI ? path.basename(VRAI) : CHANT, pages: NPAGES, a_la_demande_mo: resume.a_la_demande_mo,
              etapes: {}, criteres: {}, erreurs: [] };

// mémoire de tous les processus du Chrome d'essai (comme navigateur/faisabilite/pilote.mjs)
const memoire = { prive_max_mo: 0, travail_max_mo: 0, releves: 0, par_type_max_mo: {}, par_etape: {} };
let etapeCourante = 'debut';
const SCRIPT_MEMOIRE = `Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*${path.basename(PROFIL)}*' } | ForEach-Object { `
  + "$t = if ($_.CommandLine -match '--type=([a-z-]+)') { $matches[1] } else { 'browser' }; "
  + "$p = Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue; "
  + "if ($p) { '{0} {1} {2}' -f $t, $p.PrivateMemorySize64, $p.WorkingSet64 } }";
const releve = () => execFile('powershell', ['-NoProfile', '-Command', SCRIPT_MEMOIRE], (err, out) => {
  if (err) return;
  const lignes = out.trim().split(/\r?\n/).map((l) => l.trim().split(' ')).filter((l) => l.length === 3);
  if (!lignes.length) return;
  let a = 0, b = 0;
  const parType = {};
  for (const [t, p, w] of lignes) { a += Number(p); b += Number(w); parType[t] = (parType[t] ?? 0) + Number(p); }
  memoire.prive_max_mo = Math.max(memoire.prive_max_mo, Math.round(a / 1e6));
  memoire.travail_max_mo = Math.max(memoire.travail_max_mo, Math.round(b / 1e6));
  memoire.par_etape[etapeCourante] = Math.max(memoire.par_etape[etapeCourante] ?? 0, Math.round(a / 1e6));
  for (const [t, p] of Object.entries(parType)) memoire.par_type_max_mo[t] = Math.max(memoire.par_type_max_mo[t] ?? 0, Math.round(p / 1e6));
  memoire.releves += 1;
});
const sonde = setInterval(releve, 5000);

const navigateur = await puppeteer.launch({
  executablePath: CHROME, headless: 'new', userDataDir: PROFIL, protocolTimeout: 3600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--enable-unsafe-webgpu', '--enable-features=Vulkan',
         '--disable-background-networking', '--disable-component-update', '--disable-sync'],
});
let code = 0;
const journalTout = [];
const critere = (nom, ok, detail = null) => {
  res.criteres[nom] = detail == null ? !!ok : { ok: !!ok, detail };
  if (!ok) { code = 1; dit(`ÉCHEC : ${nom}${detail ? ' — ' + JSON.stringify(detail) : ''}`); }
};
try {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 1280, height: 900 });
  const journal = journalTout;
  page.on('console', (m) => { journal.push(`${m.type()} ${m.text()}`); if (/Erreur|error/i.test(m.type() + m.text())) dit('[page] ' + m.text().slice(0, 300)); });
  // le Worker du moteur (Pyodide, homr) : son journal dit où une lecture s'arrête
  page.on('workercreated', (w) => w.on('console', (m) => {
    journal.push(`worker ${m.type()} ${m.text()}`);
    if (/Erreur|error|Traceback/i.test(m.type() + m.text())) dit('[worker] ' + m.text().slice(0, 300));
  }));
  page.on('pageerror', (e) => { journal.push('pageerror ' + e.message); dit('[erreur page] ' + e.message); });
  const capture = (nom) => page.screenshot({ path: path.join(CAPTURES, nom + '.png'), fullPage: true });
  const api = (methode, url, corps) => page.evaluate(async (m, u, c) => {
    const r = await fetch(u, { method: m, headers: c ? { 'Content-Type': 'application/json' } : {}, body: c ? JSON.stringify(c) : undefined });
    const t = await r.text();
    try { return { statut: r.status, json: JSON.parse(t) }; } catch { return { statut: r.status, texte: t.slice(0, 500) }; }
  }, methode, url, corps ?? null);

  // ---- 2. premier chargement ----
  etapeCourante = 'premier_chargement';
  let t = Date.now();
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 120_000 });
  await page.click('.prep-site button');
  await page.waitForFunction(() => window.CHORUS_SITE?.pret && !document.querySelector('.prep-site'), { timeout: 900_000, polling: 1000 });
  await page.evaluate(() => window.CHORUS_SITE.pret);
  await page.waitForSelector('#fichier', { timeout: 120_000 });
  res.etapes.premier_chargement_s = Math.round((Date.now() - t) / 1000);
  dit(`Site prêt en ${res.etapes.premier_chargement_s} s.`);

  // ---- 3. dépôt : alerte ----
  etapeCourante = 'alerte';
  t = Date.now();
  await (await page.$('#fichier')).uploadFile(PDF);
  await page.waitForSelector('.alerte-scan', { timeout: 120_000 });
  res.etapes.alerte_s = Math.round((Date.now() - t) / 1000);
  const alerte = await page.$eval('.alerte-scan', (e) => ({
    texte: e.innerText, role: e.getAttribute('role'),
    boutons: [...e.querySelectorAll('button, a.bouton')].map((b) => ({ id: b.id, texte: b.textContent.trim(), actif: !b.disabled })),
  }));
  res.alerte = alerte;
  await capture('alerte-scan');
  const T = JSON.parse(fs.readFileSync('site/textes/fr.json', 'utf8')).scans;
  critere('alerte_titre', alerte.texte.includes(T.titre));
  critere('alerte_conseil', alerte.texte.includes(T.conseil));
  critere('alerte_duree', new RegExp(`${NPAGES} pages`).test(alerte.texte), alerte.texte.match(/[^\n]*pages[^\n]*/)?.[0]);
  critere('alerte_telechargement', /\d+ Mo/.test(alerte.texte));
  critere('alerte_deux_choix', alerte.boutons.length === 2 && alerte.boutons.every((b) => b.actif && b.texte));
  // aucun projet créé avant le choix
  const avant = await api('GET', '/api/projets');
  critere('rien_lu_avant_choix', Array.isArray(avant.json) ? avant.json.length === 0 : !(avant.json?.projets?.length), avant.json);

  // ---- 4. lecture ----
  etapeCourante = 'lecture';
  t = Date.now();
  await page.click('#as-lire');
  const progres = new Set();
  globalThis.progresVu = progres;
  // état de PP-OCR dans le Worker (étiquettes des pupitres, après homr)
  const sondeOcr = setInterval(async () => {
    // ce que le moteur fait (requêtes en cours, verrous de Python, file du stockage) ; « muet » : le Worker ne répond
    // plus du tout
    const d = await page.evaluate(() => Promise.race([window.CHORUS_SITE?.diag?.(),
      new Promise((ok) => setTimeout(() => ok('muet (5 s)'), 5000))])).catch((x) => 'erreur ' + String(x).slice(0, 80));
    journalTout.push(`diag ${Math.round((Date.now() - t0) / 1000)} s ${JSON.stringify(d)}`);
    for (const w of page.workers()) {
      if (/ort-wasm/.test(w.url())) continue;  // fils d'onnxruntime : un fil en attente ne répond pas
      const e = await w.evaluate(() => {
        const o = globalThis.chorusOcr;
        if (o && !o.__compte) {  // appels commencés / finis (un appel bloqué reste commencé)
          const f = o.ppocr.bind(o);
          o.__compte = { debut: 0, fin: 0, erreur: 0 };
          o.ppocr = async (x) => { o.__compte.debut++; try { const r = await f(x); o.__compte.fin++; return r; } catch (err) { o.__compte.erreur++; throw err; } };
        }
        return JSON.stringify({ ocr: o ? { appels: o.stats.appels, calcul_s: o.stats.calcul_s, compte: o.__compte } : null });
      }).catch((x) => 'erreur ' + String(x).slice(0, 80));
      journalTout.push(`sonde ${Math.round((Date.now() - t0) / 1000)} s ${w.url().slice(-40)} ${e}`);
    }
  }, 30_000);
  const suivi = setInterval(async () => {
    // la vue de lecture et le bandeau du moteur (#moteur-etat : téléchargement de homr)
    const s = await page.evaluate(() => document.body.innerText).catch(() => '');
    for (const l of s.split('\n')) if (/page \d+ sur \d+|Téléchargement de la lecture des scans|restant/i.test(l)) progres.add(l.trim());
  }, 500);
  try {
    await page.waitForFunction(() => document.querySelector('#rappel-scan:not([hidden])')
      || /erreur|impossible/i.test(document.querySelector('.carte.erreur, .erreur')?.textContent ?? ''), { timeout: DELAI_LECTURE * 1000, polling: 2000 });
  } finally { clearInterval(suivi); clearInterval(sondeOcr); }
  res.etapes.lecture_s = Math.round((Date.now() - t) / 1000);
  res.progression = [...progres];
  dit(`Lecture : ${res.etapes.lecture_s} s.`);
  // le rappel doit être vu, pas seulement présent : l'éditeur plein écran (réglage par défaut) couvre la page,
  // il porte alors son propre rappel (#rappel-atelier)
  await page.waitForSelector('#atelier', { timeout: 120_000 }).catch(() => null);
  await new Promise((ok) => setTimeout(ok, 2000));
  const vu = (sel) => page.$eval(sel, (e) => {
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height || getComputedStyle(e).display === 'none' || e.hidden) return null;
    const sous = document.elementFromPoint(r.x + Math.min(20, r.width / 2), r.y + r.height / 2);
    return { texte: e.innerText, recouvert: !!sous && sous !== e && !e.contains(sous) };
  }).catch(() => null);
  const plein = await page.$eval('#atelier', (e) => e.classList.contains('plein')).catch(() => false);
  const rappel = await vu(plein ? '#rappel-atelier' : '#rappel-scan');
  res.rappel = { plein, ...rappel };
  await capture('verification-rappel');
  critere('rappel_affiche', rappel && !rappel.recouvert && rappel.texte.includes(T.rappel_titre), res.rappel);
  critere('progression_par_page', [...progres].some((l) => /page \d+ sur \d+/i.test(l)), [...progres].slice(0, 6));
  critere('telechargement_annonce', [...progres].some((l) => /Téléchargement de la lecture des scans/.test(l)));
  const projets = (await api('GET', '/api/projets')).json;
  const liste = Array.isArray(projets) ? projets : projets?.projets ?? [];
  const ident = liste[0]?.id;
  assert.ok(ident, 'aucun projet après la lecture');
  const P = (await api('GET', `/api/projets/${ident}`)).json;
  res.projet = { statut: P.statut, source: P.source, portees: (P.portees ?? []).map((p) => p.nom ?? p.pupitre ?? p) };
  const scans = await page.evaluate(() => window.CHORUS_SITE.scans?.()).catch(() => null);
  res.homr = scans;
  // ce qui a été lu, avant toute correction : comparé à la lecture Python native (site/essais/compare_scan_natif.py)
  fs.writeFileSync(SORTIE.replace(/\.json$/, '_lu.json'), JSON.stringify({
    pdf: PDF, projet: P, index: (await api('GET', `/api/projets/${ident}/edition/index`)).json }));

  // le bouton du rappel mène à une mesure douteuse, avec l'extrait du scan
  etapeCourante = 'doutes';
  const panneauVu = async () => {
    await page.waitForSelector('#doute-panneau:not([hidden])', { timeout: 60_000 }).catch(() => null);
    return page.$eval('#doute-panneau', (e) => ({ visible: !e.hidden, texte: e.innerText.slice(0, 300),
      images: [...e.querySelectorAll('img, canvas, svg')].length,
      barre: document.querySelector('#doutes')?.innerText.split(String.fromCharCode(10))[0] ?? null })).catch(() => null);
  };
  // a. dans l'éditeur plein écran : « Suivante ▶ » de la barre des doutes
  if (plein) {
    await page.click('#d-suiv');
    res.doute_plein = await panneauVu();
    await new Promise((ok) => setTimeout(ok, 3000));
    await capture('mesure-douteuse');
    critere('suivante_mene_aux_doutes', res.doute_plein?.visible, res.doute_plein);
    await page.click('#ed-plein');  // retour à la page de vérification
    await new Promise((ok) => setTimeout(ok, 1500));
    await page.evaluate(() => { ed.mesure = null; panneauDoute(); });
  }
  // b. le bouton du rappel de la page (hors plein écran), cliqué là où on le voit
  const bouton = await vu('#rs-doutes');
  res.clic_rappel = bouton;
  if (bouton && !bouton.recouvert) await page.click('#rs-doutes');
  const panneau = await panneauVu();
  res.doute = panneau;
  if (!plein) { await new Promise((ok) => setTimeout(ok, 3000)); await capture('mesure-douteuse'); }
  else await capture('mesure-douteuse-page');
  critere('rappel_mene_aux_doutes', bouton && !bouton.recouvert && panneau?.visible, { bouton, panneau });
  const places = (await api('GET', `/api/projets/${ident}/edition/places`)).json ?? {};
  res.places = Object.keys(places).length;

  // ---- 5. une correction ----
  etapeCourante = 'correction';
  const index = (await api('GET', `/api/projets/${ident}/edition/index`)).json;
  const note = index.portees.flat().find((x) => !x.silence && !x.accord);
  const r = await api('POST', `/api/projets/${ident}/edition`, { op: 'hauteur', id: note.id, pas: 1 });
  const apres = r.json?.portees?.flat().find((x) => x.id === note.id);
  res.correction = { statut: r.statut, note: note.id, avant: note.hauteur ?? note.midi ?? null, apres: apres?.hauteur ?? apres?.midi ?? null };
  critere('correction_appliquee', r.statut === 200 && JSON.stringify(apres) !== JSON.stringify(note), res.correction);

  // ---- 6. chant ----
  if (CHANTER) {
    etapeCourante = 'chant';
    t = Date.now();
    const g = await api('POST', `/api/projets/${ident}/generer`);
    assert.equal(g.statut, 200, JSON.stringify(g));
    let tr;
    for (;;) {
      await new Promise((ok) => setTimeout(ok, 5000));
      tr = (await api('GET', `/api/projets/${ident}/travail`)).json;
      if (tr?.etat !== 'en cours') break;
    }
    res.etapes.chant_s = Math.round((Date.now() - t) / 1000);
    const fichiers = (tr?.fichiers ?? []).map((f) => (typeof f === 'string' ? f : f.nom ?? f.fichier));
    const tailles = [];
    for (const f of fichiers.filter((x) => /\.mp3$/i.test(x ?? ''))) {
      tailles.push(await page.evaluate(async (u) => (await (await fetch(u)).arrayBuffer()).byteLength,
        `/api/projets/${ident}/pistes/${encodeURIComponent(f)}`));
    }
    res.chant = { etat: tr?.etat, message: tr?.message, fichiers, octets: tailles };
    dit(`Chant : ${res.etapes.chant_s} s, ${tailles.length} MP3.`);
    critere('pistes_chantees', tr?.etat === 'fini' && tailles.length > 0 && tailles.every((n) => n > 10_000), res.chant);
  }
  res.tas_js_mo = Math.round((await page.metrics()).JSHeapUsedSize / 1e6);
  res.console_erreurs = journal.filter((l) => /^error|pageerror/.test(l)).slice(0, 20);
} catch (e) {
  res.progression ??= [...(globalThis.progresVu ?? [])];
  res.erreurs.push(String(e && e.stack || e));
  code = code || 3;
} finally {
  clearInterval(sonde);
  res.memoire = memoire;
  res.duree_totale_s = Math.round((Date.now() - t0) / 1000);
  await navigateur.close().catch(() => navigateur.process()?.kill('SIGKILL'));
  await serveur.ferme().catch(() => {});
}
fs.writeFileSync(SORTIE, JSON.stringify(res, null, 1));
fs.writeFileSync(SORTIE.replace(/\.json$/, '_journal.txt'), journalTout.join(String.fromCharCode(10)));
dit(`Résultat : ${SORTIE} ; captures : ${CAPTURES} ; ${code ? 'ÉCHEC' : 'tout juste'}.`);
for (const e of res.erreurs) console.error(e);
process.exit(code);
