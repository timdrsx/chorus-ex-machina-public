// Scénario de l'éditeur de partition du site, de bout en bout, en une commande (Chrome sans tête, profil jetable) :
//   node site/essais/editeur_site.mjs [--sans-assembler] [--dossier site/dist-ed] [--port 8662]
//                                     [--sortie livraisons/editeur-partition/editeur_site.json] [--sans-chant]
// Un choriste corrige lui-même ce que la lecture d'un scan a manqué, à la souris et au clavier, comme sur le site :
// 1. le site est assemblé (interface complète) et servi ; page 2 du faux scan 027 du réglage
//    (150 dpi) en PDF, lue par homr dans la page ;
// 2. mesures 2, 4 et 6 de la portée du haut (ronde lue AVANT les croches au lieu de pendant, silence caché de trop) :
//    le silence caché, montré en gris, est cliqué puis supprimé (Suppr) ; la ronde est cliquée, puis « Tenue pendant
//    les suivantes » ;
// 3. notes justes contre la vérité de la page (site/essais/editeur_verite.py, comme essais/banc_scans.compare_page),
//    avant et après ; compte des temps des mesures corrigées ;
// 4. palette : mots de choriste (pas de « 8ve », de « Voice »...), armure et chiffrage de la mesure dans les menus ;
//    mesure ajoutée puis retirée (même partition qu'avant) ; la palette ne couvre pas la mesure en grand, à 1366 × 768
//    et à 800 × 600 ;
// 5. les pistes séparées suivent la correction (croches de la mesure 2 sur le 2e temps), puis une voix chantée (MP3).
// Code de sortie : 0 tout juste, 1 un critère manqué, 2 impossible ici, 3 erreur.
import { execFileSync, execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');

const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const DOSSIER = arg('--dossier', 'site/dist-ed');
const PORT = Number(arg('--port', 8662));
const SORTIE = arg('--sortie', 'livraisons/editeur-partition/editeur_site.json');
const CAPTURES = path.join(path.dirname(SORTIE), 'captures');
const RANG = 27, PAGE = 2;  // faux scan 027 du réglage, page 2
const MESURES = [1, 3, 5];   // rangs des mesures 2, 4 et 6 de la page
const CHANTER = !process.argv.includes('--sans-chant');
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const PYTHON = fs.existsSync('.venv/Scripts/python.exe') ? '.venv/Scripts/python.exe' : 'python';
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const pause = (ms) => new Promise((ok) => setTimeout(ok, ms));

if (os.freemem() / 2 ** 30 < 3) { console.error('Refusé : moins de 3 Go libres.'); process.exit(2); }
const autres = execSync('powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \\"Name=\'chrome.exe\'\\" '
  + '| Where-Object { $_.CommandLine -like \'*chrome-04-*\' }).Count"', { encoding: 'utf8' }).trim();
if (Number(autres) > 0) { console.error(`Refusé : un autre Chrome d'essai tourne (${autres} processus chrome-04-*).`); process.exit(2); }

const png = path.resolve(`essais/banc_scans_travail/${String(RANG).padStart(3, '0')}/p${PAGE}/scan.png`);
if (!fs.existsSync(png)) { console.error(`Page du faux scan introuvable : ${png}`); process.exit(2); }
fs.mkdirSync(CAPTURES, { recursive: true });
const PDF = path.resolve(path.dirname(SORTIE), 'faux-scan-027-p2.pdf');
execFileSync(PYTHON, ['-X', 'utf8', '-c', `
import sys, pymupdf
from PIL import Image
doc = pymupdf.open()
im = Image.open(sys.argv[2])
dpi = im.info.get('dpi', (200,))[0]
page = doc.new_page(width=im.width * 72 / dpi, height=im.height * 72 / dpi)
page.insert_image(page.rect, filename=sys.argv[2])
doc.save(sys.argv[1])`, PDF, png], { stdio: ['ignore', 'ignore', 'inherit'] });

if (!process.argv.includes('--sans-assembler')) {
  dit('Assemblage du site (interface complète)…');
  execFileSync(process.execPath, ['site/assemble.mjs', '--sortie', DOSSIER, '--appli', 'web', '--sans-compteur'],
    { stdio: ['ignore', 'ignore', 'inherit'] });
}
const PROFILS = process.env.PROFILS ?? os.tmpdir();
const PROFIL = fs.mkdtempSync(path.join(PROFILS, 'chrome-04-ed-'));
const serveur = await demarre({ dossier: DOSSIER, port: PORT });
const res = { chant: RANG, page: PAGE, etapes: {}, criteres: {}, erreurs: [], corrections: [] };
const navigateur = await puppeteer.launch({
  executablePath: CHROME, headless: 'new', userDataDir: PROFIL, protocolTimeout: 3600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-component-update',
         '--disable-sync', '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
         '--disable-backgrounding-occluded-windows'],
});
let code = 0;
const journal = [];
const critere = (nom, ok, detail = null) => {
  res.criteres[nom] = detail == null ? !!ok : { ok: !!ok, detail };
  dit(`${ok ? 'ok    ' : 'ÉCHEC '} ${nom}${detail != null ? ' — ' + JSON.stringify(detail).slice(0, 300) : ''}`);
  if (!ok) code = 1;
};

// notes justes contre la vérité, pour des versions de la partition corrigée
const verite = (fichiers) => JSON.parse(execFileSync(PYTHON, ['-X', 'utf8', 'site/essais/editeur_verite.py', String(RANG),
  String(PAGE), ...fichiers], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim().split('\n').at(-1));

try {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 1366, height: 768 });
  page.on('console', (m) => journal.push(`${m.type()} ${m.text()}`));
  page.on('pageerror', (e) => { journal.push('pageerror ' + (e.stack || e.message)); dit('[erreur page] ' + (e.stack || e.message).slice(0, 400)); });
  page.on('dialog', (d) => d.accept());  // « Retirer la mesure ? »
  const capture = (nom) => page.screenshot({ path: path.join(CAPTURES, nom + '.png') });
  const api = (methode, url, corps) => page.evaluate(async (m, u, c) => {
    const r = await fetch(u, { method: m, headers: c ? { 'Content-Type': 'application/json' } : {}, body: c ? JSON.stringify(c) : undefined });
    const t = await r.text();
    try { return { statut: r.status, json: JSON.parse(t) }; } catch { return { statut: r.status, texte: t }; }
  }, methode, url, corps ?? null);
  // fin des corrections en cours (file de l'éditeur) et de l'affichage
  const calme = async () => {
    await page.waitForFunction(() => typeof ed !== 'undefined' && !ed.opsEnCours && ed.index && !document.querySelector('#v-lu .spinner'),
      { timeout: 120_000, polling: 200 });
    await pause(600);
  };
  // une note dans la vue visible : la mesure en grand quand une mesure est ouverte (vue « relecture »), sinon la
  // partition entière
  const vise = (id) => page.evaluate((id) => {
    for (const v of ['#dp-lu', '#v-lu']) {
      const g = document.querySelector(`${v} [data-id="${CSS.escape(id)}"]`);
      if (g && g.getBoundingClientRect().width > 0 && g.closest(v).offsetParent !== null) return `${v} [data-id="${id}"]`;
    }
    return null;
  }, id);
  const clique = async (sel) => {
    await page.$eval(sel, (e) => e.scrollIntoView({ block: 'center', inline: 'center' }));
    await pause(150);
    await page.click(sel);
    await pause(250);
  };

  // ---- 1. site, dépôt du scan, lecture ----
  let t = Date.now();
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 120_000 });
  await page.click('.prep-site button');
  await page.waitForFunction(() => window.CHORUS_SITE?.pret && !document.querySelector('.prep-site'), { timeout: 900_000, polling: 1000 });
  await page.waitForSelector('#fichier', { timeout: 120_000 });
  res.etapes.chargement_s = Math.round((Date.now() - t) / 1000);
  dit(`Site prêt en ${res.etapes.chargement_s} s.`);
  t = Date.now();
  await (await page.$('#fichier')).uploadFile(PDF);
  await page.waitForSelector('#as-lire', { timeout: 120_000 });
  await page.click('#as-lire');
  await page.waitForFunction(() => document.querySelector('#atelier') && typeof ed !== 'undefined' && ed.index
    && document.querySelector('#v-lu svg'), { timeout: 1200_000, polling: 2000 });
  await calme();
  res.etapes.lecture_s = Math.round((Date.now() - t) / 1000);
  dit(`Lecture : ${res.etapes.lecture_s} s.`);
  const ident = await page.evaluate(() => etat.id);
  const xml = async (nom) => {
    const r = await api('GET', `/api/projets/${ident}/edition.musicxml?v=${Date.now()}`);
    const f = path.resolve(path.dirname(SORTIE), nom);
    fs.writeFileSync(f, r.texte ?? JSON.stringify(r.json));
    return f;
  };
  const fAvant = await xml('lu-avant.musicxml');
  const barre = () => page.$eval('#doutes', (e) => e.innerText.split('\n')[0]).catch(() => null);
  res.doutes_avant = await barre();
  await capture('01-editeur-lu');

  // ---- 2. corrections à la souris ----
  const etatMesure = (mi) => page.evaluate((mi) => {
    const l = ed.index.portees[0].filter((x) => x.mesure === mi);
    return { caches: l.filter((x) => x.cache).map((x) => x.id), rondes: l.filter((x) => x.voix === '1' && x.type === 'whole' && !x.silence && !x.accord).map((x) => x.id),
      comptes: ed.index.comptes[0][mi]?.[1] ?? null, attendu: ed.index.comptes[0][mi]?.[0] ?? null };
  }, mi);
  for (const mi of MESURES) {
    const avant = await etatMesure(mi);
    const c = { mesure: mi + 1, avant: avant.comptes, gestes: [] };
    // la mesure est ouverte comme par « Suivante ▶ » de la barre des mesures douteuses
    if (mi !== MESURES[0]) { await page.evaluate((mi) => ouvreMesure(mi), mi); await calme(); }
    // le silence caché : montré en gris (cliquable), puis supprimé
    for (const id of avant.caches) {
      const sel = await vise(id);
      const gris = !!sel && await page.$eval(sel, (e) => e.classList.contains('cache')).catch(() => false);
      c.gestes.push({ silence_cache: id, montre_en_gris: gris });
      if (!gris) continue;
      await clique(sel);
      const choisi = await page.evaluate(() => ed.sel);
      if (choisi !== id) { c.gestes.push({ erreur: `clic : ${choisi} choisi au lieu de ${id}` }); continue; }
      await page.keyboard.press('Delete');
      await calme();
    }
    // la ronde lue avant les croches : tenue pendant les suivantes
    const rondes = (await etatMesure(mi)).rondes;
    if (rondes.length) {
      const sel = await vise(rondes[0]);
      if (sel) await clique(sel);
      else c.gestes.push({ erreur: `ronde ${rondes[0]} introuvable à l'écran` });
      if (mi === MESURES[0]) {
        // la palette d'une note, en mots de choriste ; armure et chiffrage en vigueur dans les menus
        const p = await page.evaluate((mi) => ({ texte: document.querySelector('#palette').innerText,
          armure: +document.querySelector('#p-armure')?.value, temps: +document.querySelector('#p-temps')?.value,
          unite: +document.querySelector('#p-unite')?.value, vrai: ed.index.attributs[0][mi] }), mi);
        res.palette = p;
        const interdits = ['8ve', 'Voice', 'n-olet', 'voix 1', 'voix 2'].filter((m) => p.texte.includes(m));
        critere('palette_mots_de_choriste', !interdits.length && /plus aigu/.test(p.texte) && /ronde \(4 temps\)/.test(p.texte) && /Soprano/.test(p.texte), interdits);
        critere('menus_armure_chiffrage_justes', p.armure === p.vrai[0] && p.temps === p.vrai[1] && p.unite === p.vrai[2], p);
        await capture('02-palette-ronde');
      }
      await clique('#p-voix');
      await calme();
      c.gestes.push({ tenue: rondes[0] });
    }
    c.apres = (await etatMesure(mi)).comptes;
    c.attendu = avant.attendu;
    res.corrections.push(c);
    dit(`Mesure ${mi + 1} : ${JSON.stringify(c.avant)} -> ${JSON.stringify(c.apres)}`);
  }
  await capture('03-apres-corrections');
  critere('silences_caches_montres', res.corrections.every((c) => c.gestes.filter((g) => g.silence_cache).every((g) => g.montre_en_gris))
    && res.corrections.some((c) => c.gestes.some((g) => g.silence_cache)), res.corrections.map((c) => c.gestes));
  const justes = res.corrections.filter((c) => c.apres && Object.values(c.apres).every((f) => Math.abs(f - c.attendu) < 1e-6));
  critere('mesures_2_et_4_au_compte', justes.some((c) => c.mesure === 2) && justes.some((c) => c.mesure === 4),
    res.corrections.map((c) => ({ m: c.mesure, avant: c.avant, apres: c.apres })));
  res.doutes_apres = await barre();
  const fApres = await xml('corrige.musicxml');
  const v = verite([fAvant, fApres]);
  const [A, B] = [v.lectures['lu-avant.musicxml'], v.lectures['corrige.musicxml']];
  res.verite = { avant: { notes: A.notes, hauteur: A.hauteur, rythme: A.rythme, en_trop: A.en_trop, portee1: A.portees[0].mesures },
                 apres: { notes: B.notes, hauteur: B.hauteur, rythme: B.rythme, en_trop: B.en_trop, portee1: B.portees[0].mesures } };
  dit(`Vérité : notes justes (hauteur et durée) ${A.rythme}/${A.notes} -> ${B.rythme}/${B.notes}, en trop ${A.en_trop} -> ${B.en_trop}`);
  critere('notes_justes_en_hausse', B.rythme > A.rythme && B.hauteur >= A.hauteur, res.verite);

  // ---- 3. mesure ajoutée puis retirée : la partition revient à l'identique ----
  const nMes = () => page.evaluate(() => listeMesures().length);
  const n0 = await nMes();
  await page.evaluate(() => ouvreMesure(2));
  await calme();
  await clique('#p-mes-apres');
  await calme();
  const n1 = await nMes();
  await clique('#p-mes-retire');
  await calme();
  const n2 = await nMes();
  const fAllerRetour = await xml('aller-retour.musicxml');
  const v2 = verite([fAllerRetour]).lectures['aller-retour.musicxml'];
  critere('mesure_ajoutee_puis_retiree', n1 === n0 + 1 && n2 === n0 && v2.rythme === B.rythme && v2.hauteur === B.hauteur,
    { n0, n1, n2, rythme: v2.rythme });

  // ---- 4. la palette ne couvre pas la mesure en grand ----
  for (const [l, h] of [[1366, 768], [800, 600]]) {
    await page.setViewport({ width: l, height: h });
    await pause(800);
    await page.evaluate((mi) => ouvreMesure(mi), MESURES[0]);
    await calme();
    const r = await page.evaluate(() => {
      const g = document.querySelector('#dp-lu g.note') || document.querySelector('#v-lu g.note');
      if (!g) return null;
      g.scrollIntoView({ block: 'center' });
      const b = g.getBoundingClientRect();
      const sous = document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2);
      return { vue: g.closest('#dp-lu') ? 'mesure en grand' : 'partition', libre: !!sous && !!sous.closest('#dp-lu, #v-lu'),
        palette: !!document.querySelector('#palette:not([hidden])') };
    });
    await capture(`04-ecran-${l}x${h}`);
    critere(`palette_ne_couvre_pas_${l}x${h}`, r && r.libre, r);
  }
  await page.setViewport({ width: 1366, height: 768 });

  // ---- 5. pistes séparées et chant ----
  t = Date.now();
  const relu = await api('POST', `/api/projets/${ident}/relire`, {});
  await page.evaluate(() => { ed.modifie = false; });
  const L = (await api('GET', `/api/projets/${ident}/lignes`)).json;
  res.etapes.relecture_s = Math.round((Date.now() - t) / 1000);
  const mes = L.mesures, temps = (mes[2] - mes[1]) / 4;
  // mesure 2 : la ronde (Ré5) tenue depuis le début, les croches (La4) à partir du 2e temps
  const tenue = Object.entries(L.lignes).filter(([, ev]) => ev.some((e) => e[2] === 74 && Math.abs(e[0] - mes[1]) < 0.05 && Math.abs(e[1] - mes[2]) < 0.05));
  const croches = Object.entries(L.lignes).filter(([, ev]) => ev.some((e) => e[2] === 69 && Math.abs(e[0] - (mes[1] + temps)) < 0.05));
  res.pistes = { relecture: relu.statut, noms: Object.keys(L.lignes), tenue: tenue.map((x) => x[0]), croches: croches.map((x) => x[0]) };
  critere('pistes_suivent_la_correction', relu.statut === 200 && tenue.length > 0 && croches.length > 0, res.pistes);
  await page.evaluate(() => document.querySelector('.onglets button[data-o="lignes"]')?.click());
  await pause(3000);
  await capture('05-pistes-separees');
  if (CHANTER) {
    t = Date.now();
    const ligne = tenue[0]?.[0] ?? Object.keys(L.lignes)[0];
    await api('PUT', `/api/projets/${ident}/reglages`, { seulement: ligne });
    const g = await api('POST', `/api/projets/${ident}/generer`);
    let tr;
    for (;;) {
      await pause(5000);
      tr = (await api('GET', `/api/projets/${ident}/travail`)).json;
      if (tr?.etat !== 'en cours') break;
    }
    res.etapes.chant_s = Math.round((Date.now() - t) / 1000);
    const fichiers = (tr?.fichiers ?? []).map((f) => (typeof f === 'string' ? f : f.nom ?? f.fichier)).filter((x) => /\.mp3$/i.test(x ?? ''));
    const tailles = [];
    for (const f of fichiers) tailles.push(await page.evaluate(async (u) => (await (await fetch(u)).arrayBuffer()).byteLength, `/api/projets/${ident}/pistes/${encodeURIComponent(f)}`));
    res.chant = { ligne, lancement: g.statut, etat: tr?.etat, message: tr?.message, fichiers, octets: tailles };
    dit(`Chant : ${res.etapes.chant_s} s.`);
    critere('voix_chantee', tr?.etat === 'fini' && tailles.length > 0 && tailles.every((n) => n > 10_000), res.chant);
  }
  res.console_erreurs = journal.filter((l) => /^error|pageerror/.test(l)).slice(0, 20);
} catch (e) {
  res.erreurs.push(String(e && e.stack || e));
  code = code || 3;
} finally {
  res.duree_totale_s = Math.round((Date.now() - t0) / 1000);
  await navigateur.close().catch(() => navigateur.process()?.kill('SIGKILL'));
  await serveur.ferme().catch(() => {});
  fs.rmSync(PROFIL, { recursive: true, force: true, maxRetries: 3 });
}
fs.writeFileSync(SORTIE, JSON.stringify(res, null, 1));
fs.writeFileSync(SORTIE.replace(/\.json$/, '_journal.txt'), journal.join('\n'));
dit(`Résultat : ${SORTIE} ; ${code ? 'ÉCHEC' : 'tout juste'}.`);
for (const e of res.erreurs) console.error(e);
process.exit(code);
