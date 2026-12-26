// Écran « Place sur l'appareil » (#/place) dans Chrome, sur le site assemblé (~1 min) :
//   node site/essais/place_site.mjs [--dossier site/dist] [--port 8671] [--captures <dossier>]
// Trois partitions déposées ; de fausses pistes (tailles connues) sont posées dans l'OPFS de deux d'entre elles, le site
// est rouvert, puis : tailles et ordre affichés, pistes d'une partition effacées, deux partitions supprimées (la question
// refusée d'abord), un refus du moteur qui n'arrête pas les autres, et le tout encore vrai dans l'OPFS et après
// réouverture. Code de sortie : 0 tout juste, 1 un critère manqué.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, d = null) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : d);
const puppeteer = createRequire(path.resolve('navigateur/package.json'))('puppeteer-core');
const CAPTURES = arg('--captures');
if (CAPTURES) fs.mkdirSync(CAPTURES, { recursive: true });
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-place-'));
const serveur = await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8671)), base: path.join(profil, 'compteur.sqlite') });
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: path.join(profil, 'chrome'), protocolTimeout: 300_000, args: ['--no-first-run', '--no-default-browser-check'] });
let manques = 0;
const t0 = Date.now();
const critere = (nom, ok, detail = '') => {
  if (!ok) manques += 1;
  console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(3)} s] ${ok ? 'juste ' : 'ÉCHEC '} ${nom} ${ok ? '' : JSON.stringify(detail)}`);
};
try {
  const page = await navigateur.newPage();
  page.on('pageerror', (e) => critere('aucune erreur dans la page', false, e.stack ?? e.message));
  const journal = [];
  page.on('console', (m) => journal.push(m.text().slice(0, 300)));
  page.on('requestfailed', (q) => journal.push(`${q.url()} : ${q.failure()?.errorText}`));
  let accepte = true, question = '';
  page.on('dialog', (d) => { question = d.message(); return accepte ? d.accept() : d.dismiss(); });
  const ouvre = async () => {
    await page.goto(serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
    for (const f = Date.now() + 75_000; Date.now() < f && !await page.$('#fichier').catch(() => null);) {
      await page.evaluate(() => document.querySelector('.prep-site button:not([disabled])')?.click()).catch(() => {});
      await new Promise((ok) => setTimeout(ok, 300));
    }
    if (!await page.$('#fichier')) throw new Error('site pas prêt après 75 s : ' + await page.evaluate(() => document.body.innerText.slice(0, 600)) + ' | console : ' + journal.slice(-8).join(' | '));
  };
  const vaPlace = async () => {
    await page.waitForSelector('#place a', { timeout: 60_000 });
    await page.click('#place a');
    await page.waitForSelector('#pl-supprime', { timeout: 60_000 });
  };
  const lignes = () => page.$$eval('.place-ligne', (l) => l.map((x) => ({ id: x.querySelector('input').value, choisie: x.querySelector('input').checked,
    texte: x.innerText.replace(/\s+/g, ' '), taille: x.querySelector('.place-taille').textContent })));
  const coche = (id) => page.evaluate((v) => [...document.querySelectorAll('.place-ligne input')].find((x) => x.value === v).click(), id);
  const redessine = async (clic) => {  // après une action : la liste est refaite
    await page.evaluate(() => { document.querySelector('#pl').firstElementChild.dataset.vieux = '1'; });
    await page.click(clic);
    await page.waitForFunction(() => !document.querySelector('#pl [data-vieux]'), { timeout: 60_000 });
  };
  // octets par sous-dossier de l'OPFS, lus sans passer par le moteur
  const opfs = () => page.evaluate(async () => {
    const somme = async (h) => { let n = 0; for await (const x of h.values()) n += x.kind === 'file' ? (await x.getFile()).size : await somme(x); return n; };
    const r = {};
    for await (const [nom, h] of (await (await navigator.storage.getDirectory()).getDirectoryHandle('chorus-projets')).entries()) {
      if (h.kind !== 'directory') continue;
      r[nom] = { tout: await somme(h) };
      for (const s of ['pistes', 'stems']) r[nom][s] = await h.getDirectoryHandle(s).then(somme, () => 0);
    }
    return r;
  });
  const attendOpfs = async (juste) => { let o; for (let k = 0; k < 50; k++) { o = await opfs(); if (juste(o)) break; await new Promise((ok) => setTimeout(ok, 200)); } return o; };

  await ouvre();
  const ids = [];
  for (const nom of ['Kyrie.musicxml', 'Gloria.musicxml', 'Un titre de partition vraiment très long pour un petit écran de téléphone.musicxml']) {
    const f = path.join(profil, nom);
    fs.copyFileSync('site/essais/essai.musicxml', f);
    await page.waitForSelector('#fichier', { timeout: 60_000 });
    await (await page.$('#fichier')).uploadFile(f);
    await page.waitForSelector('#structure', { timeout: 120_000 });
    await page.waitForSelector('#onglet g.note', { timeout: 60_000 });
    ids.push(await page.evaluate(() => etat.id));
    await page.evaluate((titre) => api.envoie('PUT', `/api/projets/${etat.id}/reglages`, { titre }), path.parse(nom).name);
    await page.evaluate(() => { location.hash = '#/'; });
  }
  const [a, b, c] = ids;
  await page.waitForSelector('#fichier');
  await page.evaluate(async (poses) => {
    const r = await (await navigator.storage.getDirectory()).getDirectoryHandle('chorus-projets');
    for (const [id, sous, nom, n] of poses) {
      const w = await (await (await (await r.getDirectoryHandle(id)).getDirectoryHandle(sous, { create: true })).getFileHandle(nom, { create: true })).createWritable();
      await w.write(new Uint8Array(n)); await w.close();
    }
  }, [[a, 'stems', 'x.npy', 30e6], [a, 'pistes', 'x.mp3', 2e6], [b, 'stems', 'x.npy', 5e6]]);

  await ouvre();
  await vaPlace();
  let l = await lignes();
  critere('titres', /^Kyrie/.test(l[0].texte) && /^Gloria/.test(l[1].texte) && /^Un titre/.test(l[2].texte), l);
  critere('trois partitions, la plus lourde en tête', l.map((x) => x.id).join() === [a, b, c].join(), l);
  critere('tailles et part des pistes', /^32\sMo/.test(l[0].taille) && /dont pistes 32 Mo/.test(l[0].texte) && /dont pistes 5 Mo/.test(l[1].texte) && /Ko$/.test(l[2].taille) && /sans pistes/.test(l[2].texte), l);
  const resume = await page.$eval('#pl .carte', (x) => x.innerText);
  critere('résumé : partitions, fichiers du site, place disponible', /Partitions : 37\sMo/.test(resume) && /fichiers du site : environ/.test(resume) && /disponible : environ/.test(resume), resume);
  critere('rien de choisi : rien à supprimer', await page.evaluate(() => document.querySelector('#pl-supprime').disabled && document.querySelector('#pl-pistes').disabled));
  for (const [nom, width, height] of [['telephone', 390, 844], ['ordinateur', 1280, 800]]) {
    await page.setViewport({ width, height });
    if (await page.evaluate((v) => ![...document.querySelectorAll('.place-ligne input')].find((x) => x.value === v).checked, a)) await coche(a);
    const large = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    critere(`${nom} : rien ne déborde`, large <= 0, large);
    if (CAPTURES) await page.screenshot({ path: path.join(CAPTURES, `place-${nom}.png`), fullPage: true });
  }

  await redessine('#pl-pistes');
  l = await lignes();
  let o = await attendOpfs((x) => !x[a].stems && !x[a].pistes);
  critere('pistes effacées, partition gardée', /sans pistes/.test(l.find((x) => x.id === a)?.texte) && o[a].tout > 0 && !o[a].stems && !o[a].pistes && o[b].stems === 5e6, { l, o });

  // un refus du moteur sur l'une n'arrête pas l'autre
  for (const x of await lignes()) if (x.choisie) await coche(x.id);
  await coche(b); await coche(c);
  accepte = false;
  await page.click('#pl-supprime');
  critere('question refusée : rien de supprimé', /Supprimer ces 2 partitions/.test(question) && (await lignes()).length === 3 && Object.keys(await opfs()).length === 3, question);
  accepte = true;
  await page.evaluate((id) => { const f = api.envoie; api.envoie = (m, u, x) => { if (m === 'DELETE' && u.endsWith(id)) { api.envoie = f; return Promise.reject(Object.assign(new Error('Un calcul est en cours'), { status: 409 })); } return f(m, u, x); }; }, b);
  await redessine('#pl-supprime');
  l = await lignes();
  critere('refus : celle-là reste, et reste choisie ; l\'autre est supprimée', l.length === 2 && l.find((x) => x.id === b)?.choisie && !l.some((x) => x.id === c), l);
  await redessine('#pl-supprime');
  o = await attendOpfs((x) => Object.keys(x).length === 1);
  critere('supprimées aussi dans l\'OPFS', Object.keys(o).join() === a, o);

  await ouvre();
  await vaPlace();
  critere('encore vrai après réouverture', (await lignes()).map((x) => x.id).join() === a, await lignes());
  await page.click('#pl-tout');
  await page.click('#pl-supprime');
  await page.waitForFunction(() => /Aucune partition/.test(document.querySelector('#pl').innerText), { timeout: 60_000 });
  critere('tout supprimé : écran vide', true);
} catch (e) {
  critere('scénario mené au bout', false, String(e.stack ?? e));
} finally {
  await navigateur.close();
  await serveur.ferme();
  try { fs.rmSync(profil, { recursive: true, force: true, maxRetries: 3, retryDelay: 200 }); } catch { /* Chrome le tient encore */ }
}
console.log(manques ? `${manques} critère(s) manqué(s)` : 'Tout est juste.');
process.exit(manques ? 1 : 0);
