// Le piano échantillonné dans Chrome (sans tête, profil jetable), ~2 min : écoute d'une mesure dans l'éditeur, puis pistes.
//   node site/essais/piano_site.mjs [--dossier site/dist] [--port 8673] [--url http://127.0.0.1:8643/]
//        [--donnees <racine des données hors git>] [--python <python du moteur>] [--sortie <dossier>]
// --url : une appli locale déjà lancée, ou le site en ligne (adresse en /chanter/), au lieu du site assemblé. Une voix et un piano sont déposés. Critères : les touches
// servies à la page sont celles du calcul natif ; « Écouter » joue des enregistrements, pas la synthèse de secours ; la
// voix « Instruments (piano) » du lecteur est, à la compression près, le piano natif aux mêmes instants.
// Code de sortie : 0 tout juste, 1 un critère manqué, 3 erreur.
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createRequire } from 'node:module';
import { demarre } from './serveur_site.mjs';

const arg = (nom, defaut) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : defaut);
const puppeteer = createRequire(path.join(path.resolve(arg('--donnees', '.')), 'navigateur', 'package.json'))('puppeteer-core');
const SORTIE = path.resolve(arg('--sortie', 'livraisons/piano_site'));
fs.mkdirSync(SORTIE, { recursive: true });
const t0 = Date.now();
const dit = (s) => console.log(`[${((Date.now() - t0) / 1000).toFixed(0).padStart(4)} s] ${s}`);
const dort = (ms) => new Promise((ok) => setTimeout(ok, ms));
let code = 0;
const critere = (nom, ok, detail = null) => {
  if (!ok) code = 1;
  dit(`${ok ? 'juste ' : 'ÉCHEC '} ${nom}${detail == null ? '' : ' — ' + JSON.stringify(detail).slice(0, 300)}`);
};

const note = (pas, octave, texte = '') => `<note><pitch><step>${pas}</step><octave>${octave}</octave></pitch><duration>1</duration>`
  + `<type>quarter</type>${texte && `<lyric number="1"><syllabic>single</syllabic><text>${texte}</text></lyric>`}</note>`;
const mesures = (f) => [1, 2].map((n) => `<measure number="${n}">${n > 1 ? '' : '<attributes><divisions>1</divisions><key><fifths>0</fifths></key>'
  + '<time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>'}${f(n)}</measure>`).join('');
const PARTITION = path.join(SORTIE, 'voix-et-piano.musicxml');
fs.writeFileSync(PARTITION, '<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>'
  + '<score-part id="P1"><part-name>Soprano</part-name></score-part><score-part id="P2"><part-name>Piano</part-name></score-part></part-list>'
  + `<part id="P1">${mesures(() => ['C', 'D', 'E', 'C'].map((p) => note(p, 5, 'la')).join(''))}</part>`
  + `<part id="P2">${mesures((n) => ['C', 'E', 'G', 'A'].map((p) => note(p, 2 + n)).join(''))}</part></score-partwise>`);

const local = arg('--url', null);
const serveur = local ? null : await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8673)) });
const navigateur = await puppeteer.launch({ executablePath: process.env.CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe',
  headless: 'new', userDataDir: fs.mkdtempSync(path.join(os.tmpdir(), 'chrome-04-piano-')), protocolTimeout: 600_000,
  args: ['--no-first-run', '--no-default-browser-check', '--disable-sync', '--enable-unsafe-webgpu', '--enable-features=Vulkan',
         '--autoplay-policy=no-user-gesture-required'] });
const fin = async (c) => { await navigateur.close().catch(() => {}); await serveur?.ferme().catch(() => {}); process.exit(c); };
setTimeout(() => { dit('ÉCHEC  délai de 9 min dépassé'); fin(3); }, 540_000);

try {
  const page = await navigateur.newPage();
  await page.setViewport({ width: 1366, height: 768 });
  page.on('pageerror', (e) => critere('erreur de la page', false, e.message));
  await page.evaluateOnNewDocument(() => {  // sons lancés par la page : enregistrements ou oscillateurs
    window.lances = { enregistrements: 0, synthese: 0 };
    for (const [C, k] of [[AudioBufferSourceNode, 'enregistrements'], [OscillatorNode, 'synthese']]) {
      const start = C.prototype.start;
      C.prototype.start = function (...a) { window.lances[k]++; return start.apply(this, a); };
    }
  });
  await page.goto(local ?? serveur.url + '/chanter/', { waitUntil: 'domcontentloaded' });
  if (!local || /\/chanter\/?$/.test(local)) {
    for (const f = Date.now() + 300_000; Date.now() < f; await dort(300)) {
      if (await page.evaluate(() => {
        document.querySelector('.prep-site button:not([disabled])')?.click();
        return !!window.CHORUS_SITE?.stats && !document.querySelector('.prep-site');
      }).catch(() => false)) break;
    }
  }
  await page.waitForSelector('#fichier', { timeout: 120_000 });
  dit('Prêt.');
  const lit = async (u) => Buffer.from(await page.evaluate(async (a) => {
    const r = await fetch(a); if (!r.ok) throw new Error(`${a} : ${r.status}`);
    const o = new Uint8Array(await r.arrayBuffer()); let s = '';
    for (let i = 0; i < o.length; i += 32768) s += String.fromCharCode(...o.subarray(i, i + 32768));
    return btoa(s);
  }, u), 'base64');

  await (await page.$('#fichier')).uploadFile(PARTITION);
  await page.waitForFunction(() => /^#\/p\//.test(location.hash), { timeout: 60_000 });
  const id = await page.evaluate(() => location.hash.split('/')[2]);
  const onglet = '.onglets button[data-o="correction"]';  // un MusicXML s'ouvre sur « Écouter chaque voix »
  await page.waitForSelector(onglet, { timeout: 120_000 });
  await page.click(onglet);
  await page.waitForFunction(() => typeof ed !== 'undefined' && ed.index && document.querySelector('#v-lu svg'), { timeout: 120_000 });
  await dort(1000);
  const joue = await page.evaluate(async () => {
    const t = performance.now(); await ecouteMesure(0);
    const r = { ...window.lances, notes: ed.dernierMelange.length, ms: Math.round(performance.now() - t) }; arreteLecture(); return r;
  });
  critere('« Écouter » joue les enregistrements', joue.notes > 0 && joue.enregistrements === joue.notes && !joue.synthese, joue);
  for (const m of [48, 60, 79]) fs.writeFileSync(path.join(SORTIE, `touche-${m}.wav`), await lit(`/api/piano/${m}.wav`));

  await page.evaluate((i) => { location.hash = `#/p/${i}/4`; }, id);
  await page.waitForSelector('#gen');
  await page.click('#gen');
  const travail = () => page.evaluate(async (i) => (await fetch(`/api/projets/${i}/travail`)).json(), id);
  let w = await travail();
  while (!['fini', 'erreur'].includes(w.etat)) { await dort(1000); w = await travail(); }
  critere('pistes faites', w.etat === 'fini', w.message);
  await page.waitForFunction(() => typeof repetition !== 'undefined' && repetition?.gMesures?.length, { timeout: 120_000 });
  const cadre = await page.evaluate(() => {
    const el = document.querySelector('#rep-partition');
    return { systeme: Math.round(Math.max(...[...el.querySelectorAll('g.system')].map((s) => s.getBoundingClientRect().height))), cadre: el.clientHeight, limite: el.style.maxHeight, ecran: innerHeight };
  });
  critere('partition des pistes : toutes les voix dans le cadre', !!cadre.limite && cadre.systeme > 0 && cadre.systeme <= cadre.cadre && cadre.cadre < cadre.ecran, cadre);
  const repere = JSON.parse(await lit(`/api/projets/${id}/lecteur/repere.json`));
  const v = repere.voix.find((x) => x.instruments);
  critere('le lecteur a la voix du piano', v?.piano === true, v?.nom);
  fs.writeFileSync(path.join(SORTIE, 'repere.json'), JSON.stringify(repere));
  fs.writeFileSync(path.join(SORTIE, 'piano.mp3'), await lit(`/api/projets/${id}/lecteur/${v.fichier}`));
  const r = JSON.parse(execFileSync(arg('--python', '.venv/Scripts/python.exe'), ['-X', 'utf8', '-c', `
import io, json, sys, wave
import av, numpy as np
sys.path.insert(0, 'appli')
from moteur import mixage as m
d = sys.argv[1] + '/'
pcm = lambda o: np.frombuffer((lambda w: w.readframes(w.getnframes()))(wave.open(io.BytesIO(o))), '<i2').astype(int)
ecart = max(int(np.abs(pcm(open(f'{d}touche-{h}.wav', 'rb').read()) - pcm(m.touche_wav(h))).max()) for h in (48, 60, 79))
rep = json.load(open(d + 'repere.json', encoding='utf-8'))
# instants des temps d'après le repère (il ne donne pas les notes des instruments), hauteurs de la partition déposée
t = [x for mes in rep['mesures'] for x in mes['temps']] + [rep['mesures'][-1]['fin']]
notes = list(zip(t[:-1], t[1:], (48, 52, 55, 57, 60, 64, 67, 69), strict=True))
with av.open(d + 'piano.mp3') as c:
    x = np.concatenate([f.to_ndarray()[0] for f in c.decode(audio=0)]).astype(float)
y = m.piano([{'t': int(round(a * 1e4)), 'dur': int(round((b - a) * 1e4)), 'pitch': h} for a, b, h in notes], lambda q: float(q) / 1e4, 0, len(x)).astype(float)
c = np.fft.irfft(np.fft.rfft(x, 2 * len(x)) * np.conj(np.fft.rfft(y, 2 * len(x))))
k = int(c.argmax())
print(json.dumps({'ecart_touches': ecart, 'ressemblance': c[k] / np.sqrt((x @ x) * (y @ y)), 'retard_ms': (k if k < len(x) else k - 2 * len(x)) / 44.1}))
`, SORTIE], { encoding: 'utf8' }).trim().split('\n').at(-1));
  critere('touches identiques au calcul natif', r.ecart_touches <= 1, r.ecart_touches);
  critere('piste du piano : celle du calcul natif', r.ressemblance > 0.99 && Math.abs(r.retard_ms) < 60, r);
} catch (e) {
  dit('ERREUR ' + (e.stack ?? e)); code = 3;
}
await fin(code);
