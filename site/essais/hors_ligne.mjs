// Banc du site public en une commande (Chrome sans tête, profil jetable, faux Cloudflare local) :
//   node site/essais/hors_ligne.mjs [--sans-assembler] [--dossier site/dist] [--captures <dossier>] [--sortie <f.json>]
//                                   [--sans-coupure] [--port 8656] [--appli web|prototype] [--pdf <partition.pdf>]
//                                   [--donnees <racine des données hors git, depuis un worktree>]
//                                   [--lecteur-seul : s'arrête après le lecteur, sans rechanter hors ligne (chant long)]
// 1. assemble le site (site/assemble.mjs), le sert par serveur_site.mjs (en-têtes _headers, compteur sur SQLite) ;
// 2. première visite : pages du site, puis /chanter/ : taille annoncée, téléchargement avec progression, coupé une fois
//    au milieu (serveur arrêté 10 s) pour vérifier la reprise ; puis une partition MusicXML chantée en ligne ;
// 3. serveur arrêté pour de bon : la page est rechargée, doit rester isolée (COOP/COEP) et rechanter la partition ;
//    l'accueil et les pages légales doivent s'ouvrir aussi ;
// 4. aucun tiers : toutes les requêtes de Chrome (journal réseau --log-net-log, pages, Workers et service worker
//    compris) doivent aller au site ;
// 5. compteur : il n'a reçu que des POST sans corps ni cookie, avec e (et n), et la base ne garde que des totaux.
// --appli web (chantier 07b, défaut depuis la bêta du 2026-12-10) : le site avec l'interface complète (appli/web) ; aux étapes 2 et 3, un PDF (par défaut
//   « un chant en espagnol », du réglage) est déposé par l'interface, lu, montré (partition gravée par Verovio), puis chanté
//   depuis la page des réglages (durée estimée affichée) ; hors ligne, la même chose dans une page rechargée.
//   Lecteur de répétition (chantier 11) : ouvert et joué en ligne (à 100 %, puis à 70 % avec boucle et décompte), puis
//   hors ligne sur le chant fait en ligne ; ce même chant, rendu « d'avant le lecteur » (ses fichiers retirés du
//   stockage), doit proposer « Préparer le lecteur » et s'ouvrir ensuite sans rien rechanter.
// --appli prototype : le prototype navigateur/index.html, avec le MusicXML site/essais/essai.musicxml.
// Code de sortie : 0 tout juste, 1 un critère manqué, 2 impossible ici (mémoire, autre Chrome d'essai), 3 erreur.
import assert from 'node:assert/strict';
import { execFileSync, execSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

// puppeteer-core : celui du prototype (navigateur/node_modules)
const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const DONNEES = path.resolve(arg('--donnees', '.'));
const puppeteer = createRequire(path.join(DONNEES, 'navigateur', 'package.json'))('puppeteer-core');

const DOSSIER = arg('--dossier', 'site/dist');
const PORT = Number(arg('--port', 8656));
const CAPTURES = arg('--captures');
const SORTIE = arg('--sortie');
const LECTEUR_SEUL = process.argv.includes('--lecteur-seul');
const COUPURE = !process.argv.includes('--sans-coupure');
const CHROME = process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const APPLI = arg('--appli', 'web');
const PARTITION = path.resolve(APPLI === 'web' ? arg('--pdf', path.join(DONNEES, 'base/un chant en espagnol/un chant en espagnol.pdf')) : 'site/essais/essai.musicxml');
if (!fs.existsSync(PARTITION)) { console.error(`Partition introuvable : ${PARTITION}`); process.exit(2); }
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);

if (os.freemem() / 2 ** 30 < 4) { console.error('Refusé : moins de 4 Go libres.'); process.exit(2); }
const autres = execSync('powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \\"Name=\'chrome.exe\'\\" '
  + '| Where-Object { $_.CommandLine -like \'*chrome-04-*\' }).Count"', { encoding: 'utf8' }).trim();
if (Number(autres) > 0) { console.error(`Refusé : un autre Chrome d'essai tourne (${autres} processus chrome-04-*).`); process.exit(2); }

if (!process.argv.includes('--sans-assembler')) {
  dit('Assemblage du site…');
  execFileSync(process.execPath, ['site/assemble.mjs', '--sortie', DOSSIER, '--appli', APPLI, '--donnees', DONNEES], { stdio: ['ignore', 'ignore', 'inherit'] });
}
const resume = JSON.parse(fs.readFileSync(path.join(DOSSIER, 'resume.json'), 'utf8'));
const base = path.join(path.resolve(DOSSIER), 'compteur-essai.sqlite');
fs.rmSync(base, { force: true });
if (CAPTURES) fs.mkdirSync(CAPTURES, { recursive: true });

const PROFILS = process.env.PROFILS ?? os.tmpdir();
const PROFIL = fs.mkdtempSync(path.join(PROFILS, 'chrome-04-07c-'));
const NETLOG = path.join(PROFILS, path.basename(PROFIL) + '-netlog.json');
let serveur = await demarre({ dossier: DOSSIER, port: PORT, base });
const journal = [...serveur.journal];
const suis = (s) => { s.journal.push = (...x) => { journal.push(...x); return Array.prototype.push.apply(s.journal, x); }; };
suis(serveur);
const URL0 = serveur.url;
const res = { appli: APPLI, partition: path.basename(PARTITION), version: resume.version, premier_telechargement_annonce_mo: resume.premier_telechargement_mo, etapes: {}, erreurs: [] };
const console_ = [];

const navigateur = await puppeteer.launch({
  executablePath: CHROME, headless: 'new', userDataDir: PROFIL, protocolTimeout: 3600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--enable-unsafe-webgpu', '--enable-features=Vulkan',
         `--log-net-log=${NETLOG}`, '--net-log-capture-mode=Default',
         // trafic de fond de Chrome (sans rapport avec le site), pour un journal lisible
         '--disable-background-networking', '--disable-component-update', '--disable-domain-reliability', '--disable-sync',
         // remplissage automatique : Chrome demande à Google la description des formulaires d'une page (champ de dépôt
         // de l'interface complète), avec la clé réseau du site ; ce n'est pas le site qui appelle
         '--disable-features=AutofillServerCommunication'],
});
let code = 0;
try {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 1280, height: 900 });
  page.on('console', (m) => {
    console_.push(`${m.type()} ${m.text()}`);
    if (/Refused to|Content Security Policy|ERR_|Erreur/i.test(m.text())) dit('[page] ' + m.text());
  });
  page.on('workercreated', (w) => w.on('console', (m) => console_.push(`worker ${m.type()} ${m.text().slice(0, 500)}`)));
  page.on('pageerror', (e) => { console_.push('pageerror ' + e.message); dit('[erreur page] ' + e.message); });
  page.on('dialog', (d) => d.accept());
  // requêtes qui échouent (hors ligne : ce que le service worker ne garde pas)
  page.on('requestfailed', (r) => { console_.push(`requestfailed ${r.url()} ${r.failure()?.errorText}`); });
  const capture = async (nom) => CAPTURES && page.screenshot({ path: path.join(CAPTURES, nom + '.png'), fullPage: true });
  const isole = () => page.evaluate('crossOriginIsolated');

  // ---- 1. pages du site ----
  for (const [nom, url] of [['accueil', '/'], ['credits', '/credits/'], ['licence', '/licence/'],
                            ['mentions-legales', '/mentions-legales/'], ['vie-privee', '/vie-privee/']]) {
    const r = await page.goto(URL0 + url, { waitUntil: 'networkidle0' });
    assert.equal(r.status(), 200, url);
    assert.ok(await isole(), `${url} : pas isolée (COOP/COEP)`);
    await capture(nom);
  }
  await page.goto(URL0 + '/', { waitUntil: 'networkidle0' });
  await page.evaluate('navigator.serviceWorker.ready');
  res.etapes.pages = 'ok';
  dit('Pages du site : ok, service worker installé.');

  // ---- 2. premier chargement ----
  await page.goto(URL0 + '/chanter/', { waitUntil: 'domcontentloaded' });
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 120_000 });
  res.texte_premier_chargement = await page.$eval('.prep-site', (e) => e.innerText);
  await capture('premier-chargement');
  const avant = journal.reduce((s, x) => s + x.octets, 0);
  const tDl = Date.now();
  await page.click('.prep-site button');
  let coupe = false;
  for (;;) {
    if (!(await page.$('.prep-site'))) break;
    const fait = journal.reduce((s, x) => s + x.octets, 0) - avant;
    if (COUPURE && !coupe && fait > resume.lourds_mo * 1e6 * 0.4) {
      coupe = true;
      dit(`Coupure du serveur à ${(fait / 1e6).toFixed(0)} Mo…`);
      await serveur.ferme();
      await new Promise((ok) => setTimeout(ok, 10_000));
      res.texte_coupure = await page.$eval('.prep-site .prep-etat', (e) => e.textContent).catch(() => null);
      await capture('coupure');
      serveur = await demarre({ dossier: DOSSIER, port: PORT, base });
      suis(serveur);
      dit('Serveur relancé.');
    }
    await new Promise((ok) => setTimeout(ok, 500));
  }
  res.etapes.premier_chargement = {
    secondes: Math.round((Date.now() - tDl) / 1000), octets_recus_mo: +((journal.reduce((s, x) => s + x.octets, 0) - avant) / 1e6).toFixed(1),
    coupure: coupe, reprise_annoncee: !!res.texte_coupure && /coupée/.test(res.texte_coupure),
    persistant: await page.evaluate('navigator.storage.persisted()'),
    estimation_mo: await page.evaluate('navigator.storage.estimate().then((e) => Math.round(e.usage / 1e6))'),
  };
  dit(`Premier chargement : ${JSON.stringify(res.etapes.premier_chargement)}`);

  async function chante(etiquette) {
    await page.waitForFunction(() => !document.querySelector('.prep-site') && document.getElementById('chanter')?.onclick, { timeout: 300_000, polling: 500 });
    assert.ok(await isole(), `${etiquette} : page de l'appli pas isolée`);
    await (await page.$('#partition')).uploadFile(PARTITION);
    const t = Date.now();
    await page.click('#chanter');
    await page.waitForFunction(() => /Terminé|Erreur/.test(document.getElementById('etat').textContent), { timeout: 1800_000, polling: 1000 });
    const etat = await page.$eval('#etat', (e) => e.textContent);
    if (!/Terminé/.test(etat)) throw new Error(`${etiquette} : ${etat}`);
    const mp3 = await page.evaluate(async () => Promise.all([...document.querySelectorAll('#pistes a')].map(async (a) => {
      const b = new Uint8Array(await (await fetch(a.href)).arrayBuffer());
      const debut = new TextDecoder('utf-16le').decode(b.subarray(0, 4000));
      return { nom: a.download, octets: b.length, id3: String.fromCharCode(...b.subarray(0, 3)) === 'ID3',
               credits: debut.includes('Albus Korde from LUNAI Project') || debut.includes('Llane Crow from LUNAI Project') };
    })));
    assert.ok(mp3.length > 0, `${etiquette} : aucune piste`);
    assert.ok(mp3.every((m) => m.id3 && m.credits), `${etiquette} : crédits absents d'un MP3`);
    await capture('pistes-' + etiquette);
    return { secondes: Math.round((Date.now() - t) / 1000), etat, mp3 };
  }

  // interface complète : dépôt, lecture, partition gravée, réglages (durée estimée), pistes
  async function chanteWeb(etiquette) {
    await page.waitForFunction(() => window.CHORUS_SITE?.stats && !document.querySelector('.prep-site'), { timeout: 900_000, polling: 500 });
    await page.waitForSelector('#fichier', { timeout: 120_000 });
    assert.ok(await isole(), `${etiquette} : page de l'appli pas isolée`);
    const api = (u, m = 'GET') => page.evaluate(async (x, y) => (await fetch(x, { method: y })).json(), u, m);
    const t = Date.now();
    await (await page.$('#fichier')).uploadFile(PARTITION);
    await page.waitForFunction(() => /^#\/p\/[^/]+\/2/.test(location.hash), { timeout: 300_000, polling: 500 });
    const id = await page.evaluate(() => decodeURIComponent(location.hash.match(/^#\/p\/([^/]+)\//)[1]));
    for (;;) {
      const s = await api(`/api/projets/${encodeURIComponent(id)}`);
      if (s.statut === 'pret') break;
      if (s.statut !== 'lecture') throw new Error(`${etiquette} : lecture ${JSON.stringify(s).slice(0, 300)}`);
      await new Promise((ok) => setTimeout(ok, 1000));
    }
    const lecture_s = Math.round((Date.now() - t) / 1000);
    // vérification : la partition est gravée (Verovio, servi par le site)
    await page.evaluate(() => { location.hash = location.hash; });
    await page.waitForFunction(() => document.querySelectorAll('svg .note, svg g.note').length > 10, { timeout: 180_000, polling: 1000 });
    const notes_gravees = await page.evaluate(() => document.querySelectorAll('svg g.note').length);
    await capture('verification-' + etiquette);
    // réglages : durée estimée, puis « Générer les pistes »
    await page.evaluate((i) => { location.hash = `#/p/${encodeURIComponent(i)}/3`; }, id);
    await page.waitForSelector('#lancer', { timeout: 120_000 });
    await page.waitForFunction(() => /Durée estimée/.test(document.getElementById('estimation')?.textContent ?? ''), { timeout: 120_000, polling: 500 });
    const estimation = await page.$eval('#estimation', (e) => e.textContent.trim());
    const t2 = Date.now();
    await page.click('#lancer');
    await page.waitForFunction(() => /fichiers prêts|a échoué/.test(document.getElementById('pistes')?.textContent ?? ''), { timeout: 3600_000, polling: 1000 });
    const etat = await page.$eval('#pistes', (e) => e.innerText.match(/\d+ fichiers prêts|.*a échoué.*/)?.[0] ?? '');
    if (!/fichiers prêts/.test(etat)) throw new Error(`${etiquette} : ${etat}`);
    const mp3 = await page.evaluate(async () => Promise.all([...document.querySelectorAll('#pistes a[download]')].map(async (a) => {
      const b = new Uint8Array(await (await fetch(a.href)).arrayBuffer());
      const debut = new TextDecoder('utf-16le').decode(b.subarray(0, 4000));
      return { nom: decodeURIComponent(a.href.split('/').pop()), octets: b.length, id3: String.fromCharCode(...b.subarray(0, 3)) === 'ID3',
               credits: debut.includes('Albus Korde from LUNAI Project') || debut.includes('Llane Crow from LUNAI Project') };
    })));
    assert.ok(mp3.length > 0, `${etiquette} : aucune piste`);
    assert.ok(mp3.every((m) => m.id3 && m.credits && m.octets > 10_000), `${etiquette} : MP3 vide ou sans crédits`);
    await capture('pistes-' + etiquette);
    return { id, lecture_s, notes_gravees, estimation, secondes: Math.round((Date.now() - t2) / 1000), etat, mp3: mp3.length, ep: await page.evaluate(() => window.CHORUS_SITE.stats.ep) };
  }
  // ---- lecteur de répétition (chantier 11) ----
  // ouvre l'étape 4 du chant id dans une page rechargée
  async function ouvrePistes(id) {
    await page.goto('about:blank');
    await page.goto(`${URL0}/chanter/#/p/${encodeURIComponent(id)}/4`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => window.CHORUS_SITE?.stats && !document.querySelector('.prep-site'), { timeout: 900_000, polling: 500 });
  }
  // écoute s secondes : niveau du son qui sort, position dans la partition, mesures surlignées
  const ecoute = (s) => page.evaluate(async (duree) => {
    const M = repetition.moteur, a = M.ctx.createAnalyser(), x = new Float32Array(a.fftSize = 2048);
    M.sortie.connect(a);
    let pic = 0; const vues = new Set(), de = M.instant(), t = performance.now();
    while (performance.now() - t < duree * 1000) {
      a.getFloatTimeDomainData(x); for (const v of x) pic = Math.max(pic, Math.abs(v));
      vues.add(document.querySelectorAll('.mesure-jouee').length === 1 ? repetition.rang : -1);
      await new Promise((ok) => setTimeout(ok, 50));
    }
    M.sortie.disconnect(a);
    return { pic: +pic.toFixed(3), avance: +(M.instant() - de).toFixed(2), marche: M.enMarche, mesures: [...vues] };
  }, s);
  // mémoire privée des processus de ce Chrome (Mo)
  const memoire = () => Number(execSync('powershell -NoProfile -Command "(Get-CimInstance Win32_Process -Filter \\"Name=\'chrome.exe\'\\" '
    + `| Where-Object { $_.CommandLine -like '*${path.basename(PROFIL)}*' } | Measure-Object PrivatePageCount -Sum).Sum / 1MB"`, { encoding: 'utf8' }).trim().replace(',', '.'));
  async function repete(etiquette) {
    const t = Date.now();
    await page.waitForFunction(() => typeof repetition !== 'undefined' && repetition?.gMesures?.length, { timeout: 120_000, polling: 200 });
    const r = { ouverture_s: +((Date.now() - t) / 1000).toFixed(1) };
    Object.assign(r, await page.evaluate(() => ({ voix: repetition.repere.voix.length, mesures: repetition.repere.mesures.length, gravees: repetition.gMesures.length })));
    assert.equal(r.gravees, r.mesures, `${etiquette} : mesures affichées et repère`);
    // le lecteur retient tempo et boucle d'un passage à l'autre : c'est voulu, on repart du tempo des pistes sans boucle
    r.retenu = await page.evaluate(() => [Math.round(repetition.vitesse * 100), repetition.choix.enBoucle]);
    await page.evaluate(() => { repetition.changeTempo(repetition.base); if (repetition.choix.enBoucle) repetition.basculeBoucle(); repetition.moteur.position = 0;
      const c = document.getElementById('rep-compte'); if (c.checked) c.click(); document.getElementById('rep-jouer').scrollIntoView({ block: 'center' }); });
    // la note du tempo (« ♩ = 72 ») : police de Verovio chargée malgré la CSP
    r.police = await page.waitForFunction(() => !document.querySelector('#rep-partition .tempo') || [...document.fonts].some((f) => f.family === 'Leipzig' && f.status === 'loaded'), { timeout: 5_000 }).then(() => true, () => false);
    assert.ok(r.police, `${etiquette} : police des notes du texte absente`);
    r.duree_chant_s = await page.evaluate(() => Math.round(repetition.repere.duree));
    const mo = Math.round(memoire());
    const t2 = Date.now();
    await page.click('#rep-jouer');
    await page.waitForFunction('repetition.moteur.enMarche', { timeout: 120_000 });
    r.voix_pretes_s = +((Date.now() - t2) / 1000).toFixed(1);
    r.memoire_mo = [mo, Math.round(memoire())];  // avant et après le décodage des voix
    r.normal = await ecoute(5);
    // passage de deux mesures, décompte, 70 % : le module de ralenti se charge maintenant
    await page.evaluate(() => { repetition.poseBoucle(2, 3); document.getElementById('rep-compte').click(); repetition.changeTempo(repetition.base * 0.7); });
    await page.waitForFunction('repetition.moteur.enMarche && Math.abs(repetition.moteur.vitesse - 0.7) < 0.01', { timeout: 60_000 });
    r.ralenti = await ecoute(9);
    r.etire = await page.evaluate(() => !!repetition.moteur.etire && Math.round(repetition.vitesse * 100) === 70);
    await capture('lecteur-' + etiquette);
    await page.evaluate(() => repetition.bascule());
    assert.ok(r.normal.marche && r.normal.pic > 0.02 && r.normal.avance > 4 && !r.normal.mesures.includes(-1), `${etiquette} : écoute ${JSON.stringify(r.normal)}`);
    assert.ok(r.etire && r.ralenti.marche && r.ralenti.pic > 0.02 && r.ralenti.mesures.every((m) => m === 2 || m === 3), `${etiquette} : ralenti ${JSON.stringify(r)}`);
    return r;
  }
  // le chant id tel qu'une version sans lecteur l'aurait laissé (page fermée : le moteur n'écrit plus dans l'OPFS)
  async function commeAvant(id) {
    await page.goto(URL0 + '/', { waitUntil: 'domcontentloaded' });
    await page.evaluate(async (nom) => {
      const d = await (await (await navigator.storage.getDirectory()).getDirectoryHandle('chorus-projets')).getDirectoryHandle(nom);
      await (await d.getDirectoryHandle('pistes')).removeEntry('lecteur', { recursive: true });
      const f = await d.getFileHandle('etat.json'), e = JSON.parse(await (await f.getFile()).text());
      if (!e.derniere_generation?.lecteur) throw new Error('etat.json : lecteur attendu');
      delete e.derniere_generation.lecteur;
      const w = await f.createWritable(); await w.write(JSON.stringify(e)); await w.close();
    }, id);
  }
  async function prepareAncien(id) {
    await commeAvant(id);
    await ouvrePistes(id);
    await page.waitForSelector('#rep-prepare', { timeout: 120_000 });
    const t = Date.now();
    await page.click('#rep-prepare');
    await page.waitForFunction(() => (typeof repetition !== 'undefined' && repetition?.gMesures?.length) || /a échoué/.test(document.getElementById('pistes')?.textContent ?? ''), { timeout: 600_000, polling: 300 });
    return { preparation_s: Math.round((Date.now() - t) / 1000), ...await repete('ancien') };
  }

  // en cas d'échec : ce que la page montre (vue, message, bandeau du moteur) et une capture
  const chanteAppli = APPLI === 'web' ? async (etiquette) => {
    try { return await chanteWeb(etiquette); } catch (e) {
      res.etat_page = await page.evaluate(() => ({ hash: location.hash, toast: document.getElementById('toast')?.textContent,
        moteur: document.getElementById('moteur-etat')?.textContent, vue: document.querySelector('main')?.innerText.slice(0, 600) })).catch(() => null);
      await capture('echec-' + etiquette).catch(() => {});
      throw e;
    }
  } : chante;

  // ---- en ligne : une partition chantée (le compteur reçoit les pistes) ----
  res.etapes.chant_en_ligne = await chanteAppli('en-ligne');
  dit(`Chant en ligne : ${JSON.stringify(res.etapes.chant_en_ligne).slice(0, 400)}`);
  if (APPLI === 'web') {
    res.etapes.lecteur_en_ligne = await repete('en-ligne');
    dit(`Lecteur en ligne : ${JSON.stringify(res.etapes.lecteur_en_ligne)}`);
  }
  await new Promise((ok) => setTimeout(ok, 1500));

  // ---- 3. hors ligne ----
  await serveur.ferme();
  const nAvant = journal.length;
  const consoleAvant = console_.length;
  dit('Serveur arrêté : rechargement hors ligne.');
  if (APPLI === 'web') {
    const id = res.etapes.chant_en_ligne.id;
    await ouvrePistes(id);
    res.etapes.lecteur_hors_ligne = await repete('hors-ligne');
    assert.deepEqual(res.etapes.lecteur_hors_ligne.retenu, [70, true], 'hors ligne : tempo et boucle retenus');
    dit(`Lecteur hors ligne : ${JSON.stringify(res.etapes.lecteur_hors_ligne)}`);
    res.etapes.lecteur_chant_d_avant = await prepareAncien(id);
    dit(`Chant d'avant le lecteur : ${JSON.stringify(res.etapes.lecteur_chant_d_avant)}`);
  }
  if (!LECTEUR_SEUL) {
    await page.goto(URL0 + '/chanter/', { waitUntil: 'domcontentloaded' });
    res.etapes.chant_hors_ligne = await chanteAppli('hors-ligne');
    dit(`Chant hors ligne : ${JSON.stringify(res.etapes.chant_hors_ligne).slice(0, 400)}`);
  }
  for (const url of ['/', '/credits/', '/vie-privee/', '/mentions-legales/', '/licence/licence-absente/']) {
    await page.goto(URL0 + url, { waitUntil: 'domcontentloaded' });
    assert.ok(/Chorus/.test(await page.title()), `${url} hors ligne : ${await page.title()}`);
  }
  res.etapes.pages_hors_ligne = 'ok';
  assert.equal(journal.length, nAvant, 'des requêtes sont arrivées au serveur arrêté ?');
  res.requetes_echouees_hors_ligne = console_.slice(consoleAvant).filter((l) => l.startsWith('requestfailed') && !/\/compte\b/.test(l));
} catch (e) {
  res.erreurs.push(String(e && e.stack || e));
  code = 1;
} finally {
  await navigateur.close().catch(() => navigateur.process()?.kill('SIGKILL'));
  await serveur.ferme().catch(() => {});
}

// ---- 4. aucun tiers (journal réseau de tout Chrome) ----
try {
  const brut = fs.readFileSync(NETLOG, 'utf8').trim();
  let nl;
  try { nl = JSON.parse(brut); } catch { nl = JSON.parse(brut.replace(/,\s*$/, '') + ']}'); }  // journal non refermé
  // Chaque requête porte la clé d'isolement réseau du site qui la fait (pages, Workers et service worker
  // compris) : « http://127.0.0.1 http://127.0.0.1 » pour le site. Les autres sont des requêtes de Chrome lui-même
  // (« null null » : mises à jour de composants ; « https://google.com … » : compte Google du navigateur) : elles ne
  // viennent pas du site et sont seulement listées, avec leur clé.
  const DEBUT = Object.entries(nl.constants.logEventTypes).find(([k]) => k === 'URL_REQUEST_START_JOB')[1];
  const ici = new URL(URL0).host;
  const duSite = new Set(), chrome = new Set();
  for (const ev of nl.events ?? []) {
    const u = ev.params?.url;
    if (ev.type !== DEBUT || typeof u !== 'string' || !/^(https?|wss?):/.test(u)) continue;
    const cle = ev.params.network_isolation_key ?? 'null null';
    if (cle.split(' ').some((x) => x.startsWith('http://127.0.0.1'))) duSite.add(u);
    else chrome.add(`${new URL(u).host} (${cle})`);
  }
  const dehors = [...duSite].filter((u) => new URL(u).host !== ici);
  res.reseau = { requetes_du_site: duSite.size, du_site_hors_site: dehors,
                 requetes_internes_de_chrome: [...chrome].sort() };
  if (!duSite.size) { code = code || 3; res.erreurs.push('Journal réseau : aucune requête du site (journal illisible ?)'); }
  if (dehors.length) { code = 1; res.erreurs.push('Requêtes du site vers un tiers : ' + dehors.join(', ')); }
} catch (e) {
  code = code || 3;
  res.erreurs.push('Journal réseau illisible : ' + e.message);
}
res.csp = console_.filter((l) => /Content Security Policy|Refused to/.test(l));
if (res.csp.length) { code = 1; res.erreurs.push('Violations de CSP : ' + res.csp.length); }

// ---- 5. compteur ----
try {
  const appels = journal.filter((x) => x.chemin === '/compte');
  res.compteur = {
    appels: appels.length,
    tous_post_sans_corps_ni_cookie: appels.every((x) => x.methode === 'POST' && x.corps_octets === 0 && !x.cookie),
    parametres: [...new Set(appels.flatMap((x) => [...new URLSearchParams(x.requete).keys()]))].sort(),
  };
  const { DatabaseSync } = await import('node:sqlite');
  const db = new DatabaseSync(base);
  res.compteur.tables = db.prepare("SELECT name FROM sqlite_master WHERE type = 'table'").all().map((x) => x.name);
  res.compteur.colonnes = db.prepare('PRAGMA table_info(totaux)').all().map((x) => x.name);
  res.compteur.totaux = db.prepare('SELECT * FROM totaux').all().map((x) => ({ ...x }));
  db.close();
  const ok = res.compteur.tous_post_sans_corps_ni_cookie && res.compteur.parametres.every((p) => ['e', 'n'].includes(p))
    && JSON.stringify(res.compteur.tables) === '["totaux"]' && JSON.stringify(res.compteur.colonnes) === '["jour","evenement","total"]'
    && res.compteur.totaux.some((x) => x.evenement === 'visite') && res.compteur.totaux.some((x) => x.evenement === 'pistes');
  if (!ok) { code = 1; res.erreurs.push('Compteur : ' + JSON.stringify(res.compteur)); }
} catch (e) {
  code = code || 3;
  res.erreurs.push('Compteur illisible : ' + e.message);
}

res.secondes = Math.round((Date.now() - t0) / 1000);
res.reussi = code === 0;
console.log(JSON.stringify(res, null, 1));
if (SORTIE) {
  fs.writeFileSync(SORTIE, JSON.stringify(res, null, 1));
  fs.writeFileSync(SORTIE.replace(/\.json$/, '') + '_console.txt', console_.join(String.fromCharCode(10)));
}
try {
  fs.rmSync(PROFIL, { recursive: true, force: true, maxRetries: 20, retryDelay: 500 });
  fs.rmSync(NETLOG, { force: true });
} catch (e) { console.error(`Profil non effacé : ${PROFIL}`); }
process.exit(code);
