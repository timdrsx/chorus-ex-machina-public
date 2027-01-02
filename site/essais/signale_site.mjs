// « Signaler un problème » dans Chrome (sans tête, profil jetable), ~40 s, à la taille d'un ordinateur et d'un téléphone :
//   node site/essais/signale_site.mjs [--dossier site/dist] [--sortie <dossier>] [--port 8685]
// Critères : un seul appui suffit, sans rien écrire ; ni titre, ni nom de fichier, ni clé de partage ne part ; le détail et la partition ne
// partent que sur leur bouton et se rattachent au même signalement ; un envoi coupé se refait ; le bouton marche encore quand le moteur est en panne.
// Code de sortie : 0 tout juste, 1 un critère manqué.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const SORTIE = path.resolve(arg('--sortie', 'site/captures'));
fs.mkdirSync(SORTIE, { recursive: true });
const t0 = Date.now();
let code = 0;
const critere = (nom, ok, detail = null) => {
  if (!ok) code = 1;
  console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(3)} s] ${ok ? 'juste ' : 'ÉCHEC '} ${nom}${ok || detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 600)}`);
};
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-signale-'));
let casse = false;  // api.js remplacé par une erreur : le moteur ne démarre pas
const serveur = await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8685)), base: path.join(profil, 's.sqlite'),
  transforme: (chemin, b) => (casse && /\/api\.js$/.test(chemin) ? Buffer.from('throw new Error("moteur en panne");') : b) });
const toutes = () => serveur.base.prepare('SELECT * FROM signalements').all();
const vide = () => { serveur.base.exec('DELETE FROM signalements'); serveur.objets.clear(); };
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: profil, protocolTimeout: 600_000, args: ['--no-first-run', '--no-default-browser-check'] });
try {
  const page = await navigateur.newPage();
  const taille = (width, height, mobile) => page.setViewport({ width, height, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile });
  await taille(1280, 800, false);
  page.on('console', (m) => { if (/Content Security Policy/.test(m.text())) critere('CSP', false, m.text()); });
  const envoye = (sel, motif) => page.waitForFunction((s, m) => new RegExp(m).test(document.querySelector(s)?.textContent ?? ''), { timeout: 30_000 }, sel, motif);
  const capture = async (nom) => {
    await page.screenshot({ path: path.join(SORTIE, `signale-${nom}.png`), captureBeyondViewport: false });
    critere(`${nom} : rien ne déborde`, await page.evaluate(() => { const d = document.querySelector('dialog.signale'), c = d.querySelector('.aide-corps');
      return document.documentElement.scrollWidth <= innerWidth && c.scrollWidth <= c.clientWidth && d.getBoundingClientRect().height <= innerHeight; }));
  };
  const appuie = async () => { await page.evaluate(() => document.querySelector('.pied-site [data-signale]').scrollIntoView()); await page.click('.pied-site [data-signale]'); };
  const ferme = async () => { await page.click('#sig-ferme'); await page.waitForSelector('dialog.signale', { hidden: true }); };

  // 1. l'appli, un chant ouvert à l'étape 2
  await page.goto(serveur.url + '/chanter/', { waitUntil: 'networkidle0' });
  await page.waitForSelector('.prep-site button:not([disabled])', { timeout: 60_000 });
  await page.click('.prep-site button');
  await page.waitForSelector('#exemple', { timeout: 120_000 });
  await page.click('#exemple');
  await page.waitForFunction(() => document.querySelector('#a-relire:not(.attend)') && document.querySelector('#onglet g.note'), { timeout: 60_000, polling: 200 });
  critere('rien n’est envoyé avant l’appui', !toutes().length);
  const noms = await page.evaluate(() => [etat.P.titre, etat.P.fichier, etat.id]);
  await page.evaluate((n) => toast(`Erreur d’essai sur ${n}`, true), noms[1]);
  await appuie();
  await envoye('#sig-etat', 'est envoyé');
  let [l] = toutes(), e = JSON.parse(l.etat);
  critere('un seul appui : page, étape, version, erreur et appareil reçus', toutes().length === 1 && e.page === '/chanter/' && e.etape === 2 && e.site && e.partition?.statut === 'pret'
    && e.erreurs.some((x) => /Erreur d’essai sur \[chant\]/.test(x.texte)) && e.gestes.length && /Chrome/.test(e.appareil.navigateur), e);
  critere('ni titre, ni nom de fichier, ni identifiant', !noms.some((n) => l.etat.includes(n) || l.etat.includes(encodeURIComponent(n))), [noms, l.etat]);
  critere('rien de plus sans le demander', l.texte === null && l.type === null && !serveur.objets.size);
  await capture('ordinateur');
  await page.type('#sig-texte', 'Le son ne part pas');
  critere('une lettre tapée ne touche pas la partition', await page.$eval('#sig-texte', (t) => t.value) === 'Le son ne part pas');
  await page.keyboard.press('Escape');
  critere('détail non envoyé : prévient avant de fermer', await page.evaluate(() => /pas encore envoyé/.test(document.querySelector('#sig-dit')?.textContent ?? '')));
  await page.click('#sig-envoie');
  await envoye('#sig-dit', 'Détail envoyé');
  await page.click('#sig-joint');
  await envoye('#sig-joint-dit', 'Partition envoyée');
  [l] = toutes();
  const projet = serveur.objets.get(`signalement-${l.id}`);
  critere('détail et projet entier rattachés au même signalement', toutes().length === 1 && l.texte === 'Le son ne part pas' && l.type === '.chorus'
    && projet?.subarray(0, 2).toString() === 'PK' && projet.includes('partition/source.'), [l.texte, l.type, projet?.length]);
  fs.writeFileSync(path.join(profil, 'recu.chorus'), projet);
  await capture('tout-envoye');
  await ferme();

  // le fichier reçu se rouvre dans l'appli : le problème peut être refait ici
  await page.evaluate(() => { location.hash = '#/'; });
  await page.waitForSelector('#ouvrir');
  await (await page.$('#ouvrir')).uploadFile(path.join(profil, 'recu.chorus'));
  await page.waitForFunction((avant) => etat.id && etat.id !== avant && etat.P?.statut === 'pret' || document.querySelector('main .erreur'), { timeout: 60_000 }, noms[2]);
  critere('la partition reçue se rouvre dans l’appli', await page.evaluate(() => !document.querySelector('main .erreur')));

  // 2. connexion coupée, puis rétablie ; le bouton est aussi dans l'aide
  vide();
  await page.click('.aide-bouton');
  await page.click('dialog.aide [data-question=probleme] summary');
  await page.setOfflineMode(true);
  await page.click('dialog.aide [data-signale]');
  await envoye('#sig-etat', 'connexion');
  critere('connexion coupée : le dit, et propose de réessayer', await page.$eval('#sig-encore', (b) => b.offsetHeight > 0) && !toutes().length);
  await page.type('#sig-texte', 'Coupure');
  await page.setOfflineMode(false);
  await page.click('#sig-envoie');
  await envoye('#sig-dit', 'Détail envoyé');
  critere('connexion revenue : signalement et détail partent ensemble', toutes().length === 1 && toutes()[0].texte === 'Coupure');
  await ferme();
  await page.keyboard.press('Escape');

  // 3. téléphone, page d'information, fichier choisi
  vide();
  await taille(375, 720, true);
  await page.goto(serveur.url + '/vie-privee/', { waitUntil: 'networkidle0' });
  await appuie();
  await envoye('#sig-etat', 'est envoyé');
  await capture('telephone');
  const faux = path.join(profil, 'notes.exe'), pdf = path.join(profil, 'Mon chant secret.pdf');
  fs.writeFileSync(faux, 'x'); fs.writeFileSync(pdf, '%PDF-1.4 essai');
  await (await page.$('#sig-fichier')).uploadFile(faux);
  await envoye('#sig-joint-dit', 'pas une partition');
  await (await page.$('#sig-fichier')).uploadFile(pdf);
  await envoye('#sig-joint-dit', 'Partition envoyée');
  [l] = toutes();
  critere('fichier choisi reçu, sans son nom', l.type === '.pdf' && serveur.objets.size === 1 && !JSON.stringify(l).includes('secret'), l);

  // 4. chant partagé : la clé du lien ne part pas
  vide();
  await page.goto(`${serveur.url}/ecoute/#${'i'.repeat(22)}.${'CLESECRETE'.repeat(4)}ABC`, { waitUntil: 'networkidle0' });
  await page.waitForSelector('main [data-signale]');
  await page.click('main [data-signale]');
  await envoye('#sig-etat', 'est envoyé');
  critere('chant partagé : message reçu, clé jamais', JSON.parse(toutes()[0].etat).messages.length === 1 && !/CLESECRETE|iiiiii/.test(toutes()[0].etat), toutes()[0].etat);
  critere('chant partagé : pas de partition à joindre', !(await page.$('.sig-partition')));

  // 5. moteur en panne, dans un navigateur neuf (rien de gardé)
  vide(); casse = true;
  const autre = await (await navigateur.createBrowserContext()).newPage();
  await autre.goto(serveur.url + '/chanter/', { waitUntil: 'load' });
  await autre.waitForSelector('.pied-site [data-signale]');
  await autre.evaluate(() => document.querySelector('.pied-site [data-signale]').click());
  await autre.waitForFunction(() => /est envoyé/.test(document.querySelector('#sig-etat')?.textContent ?? ''), { timeout: 30_000 });
  critere('moteur en panne : le signalement part quand même, avec l’erreur', /moteur en panne/.test(toutes()[0]?.etat), toutes()[0]?.etat);
} catch (e) {
  critere('essai', false, String(e.stack ?? e));
} finally {
  await navigateur.close();
  await serveur.ferme();
  serveur.base.close();
  try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 }); } catch { /* Chrome tient encore son profil jetable */ }
}
console.log(code ? 'Des contrôles ont échoué.' : 'Tout est juste.');
process.exit(code);
