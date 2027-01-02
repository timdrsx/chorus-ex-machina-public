// Assemble le dossier du site public de Chorus ex machina, prêt pour Cloudflare Pages — sans rien déployer.
// Lancer depuis la racine du dépôt :
//   node site/assemble.mjs [--sortie site/dist] [--donnees <racine des données>] [--sans-compteur] [--appli web|prototype]
//                          [--lien-code <adresse du dépôt public>] [--morceau-mio 20]
// Sortie : <sortie>/public/ (fichiers servis, avec _headers et _routes.json), <sortie>/functions/ (compteur, partages),
// <sortie>/d1/schema.sql, <sortie>/wrangler.toml. Voir site/LISEZ-MOI.md.
// --donnees : où trouver ce qui est hors git (navigateur/node_modules, site/node_modules, navigateur/paquets, livraisons/04/modeles/web,
//   outil/voix, appli/outils/homr) ; par défaut la racine du dépôt.
// Fichiers « à la demande » (--appli web) : la lecture des scans (paquets Python et modèles de homr, ~160 Mo) n'est
//   pas dans le premier téléchargement ; le moteur la demande au premier scan, le service worker la garde ensuite.
// --appli web (défaut depuis la bêta du 2026-12-10) : la page /chanter/ est l'interface appli/web (07a), avec Google
//   Fonts et Verovio remplacés par les copies du site ; --appli prototype : le prototype navigateur/index.html.
import crypto from 'node:crypto';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';

const arg = (nom, defaut) => (process.argv.includes(nom) ? process.argv[process.argv.indexOf(nom) + 1] : defaut);
const RACINE = path.resolve('.');
const DONNEES = path.resolve(arg('--donnees', '.'));
const SORTIE = path.resolve(arg('--sortie', 'site/dist'));
const PUBLIC = path.join(SORTIE, 'public');
const COMPTEUR = !process.argv.includes('--sans-compteur');
const APPLI = arg('--appli', 'web');
const LIEN_CODE = arg('--lien-code', null);
const MORCEAU = Number(arg('--morceau-mio', 20)) * 2 ** 20;  // Cloudflare Pages : 25 Mio au plus par fichier
const LIMITE_PAGES = 25 * 2 ** 20;
const LANGUE = 'fr';
const MARQUE = '.site-chorus';
const SITE = path.join(RACINE, 'site');
const NAV = path.join(RACINE, 'navigateur');
const MODULES = path.join(DONNEES, 'navigateur', 'node_modules');
const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
  '.json': 'application/json', '.wasm': 'application/wasm', '.svg': 'image/svg+xml', '.png': 'image/png',
  '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8', '.py': 'text/plain; charset=utf-8',
  '.yaml': 'text/plain; charset=utf-8', '.webmanifest': 'application/manifest+json', '.whl': 'application/zip',
  '.zip': 'application/zip', '.npz': 'application/octet-stream', '.onnx': 'application/octet-stream',
  '.data': 'application/octet-stream', '.emb': 'application/octet-stream',
};
const type = (f) => TYPES[path.extname(f).toLowerCase()] ?? 'application/octet-stream';
const empreinte = (octets) => crypto.createHash('sha256').update(octets).digest('hex').slice(0, 20);
const lit = (f) => fs.readFileSync(f, 'utf8');
const existe = (f) => { if (!fs.existsSync(f)) throw new Error(`Introuvable : ${f}`); return f; };

// ---- dossier de sortie : jamais effacé s'il n'a pas été fait par ce script ----
if (fs.existsSync(SORTIE)) {
  if (!fs.existsSync(path.join(SORTIE, MARQUE))) throw new Error(`${SORTIE} existe et n'est pas un dossier assemblé : refusé.`);
  for (const d of ['public', 'functions', 'd1']) fs.rmSync(path.join(SORTIE, d), { recursive: true, force: true });
}
fs.mkdirSync(PUBLIC, { recursive: true });
fs.writeFileSync(path.join(SORTIE, MARQUE), 'Dossier assemblé par site/assemble.mjs : effacé et refait à chaque passage.\n');

// ---- fichiers : [adresse, contenu (Buffer)] ----
const coquille = new Map();  // installé par le SW : pages, styles, scripts du site
const lourds = new Map();    // téléchargé une fois avec progression
const demande = new Map();   // téléchargé seulement quand le moteur en a besoin (lecture des scans : homr)
const modeles = new Set();
const ajoute = (carte, url, src) => carte.set(url, Buffer.isBuffer(src) ? src : fs.readFileSync(existe(src)));
const dossier = (carte, prefixe, dir, garde = () => true) => {
  for (const e of fs.readdirSync(existe(dir), { withFileTypes: true, recursive: true })) {
    if (!e.isFile()) continue;
    const rel = path.relative(dir, path.join(e.parentPath ?? e.path, e.name)).split(path.sep).join('/');
    if (garde(rel)) ajoute(carte, prefixe + rel, path.join(dir, rel));
  }
};

// moteur Python : les fichiers suivis par git (code et données apprises), comme le serveur de développement les sert
const suivis = execFileSync('git', ['ls-files', 'appli/moteur', 'navigateur/py'], { cwd: RACINE, encoding: 'utf8' })
  .split('\n').filter((f) => f && !f.includes('__pycache__'));
for (const f of suivis.filter((f) => f.startsWith('appli/moteur/'))) ajoute(lourds, '/' + f, path.join(RACINE, f));
ajoute(lourds, '/py/synthese_web.py', path.join(NAV, 'py', 'synthese_web.py'));

// Pyodide (avec les roues de sa distribution que prepare.mjs a posées), onnxruntime-web, espeak-ng, LAME
dossier(lourds, '/node_modules/pyodide/', path.join(MODULES, 'pyodide'),
  (f) => !/\.(d\.ts|map|md|html)$/.test(f) && !f.includes('/') && f !== 'package.json');
for (const f of ['ort.all.min.mjs', 'ort-wasm-simd-threaded.jsep.mjs', 'ort-wasm-simd-threaded.jsep.wasm']) {
  ajoute(lourds, '/node_modules/onnxruntime-web/dist/' + f, path.join(MODULES, 'onnxruntime-web', 'dist', f));
}
ajoute(lourds, '/node_modules/wasm-media-encoders/dist/esnext/index.mjs', path.join(MODULES, 'wasm-media-encoders', 'dist', 'esnext', 'index.mjs'));
for (const f of ['espeak-ng.js', 'espeak-ng.data']) {
  ajoute(lourds, '/node_modules/@echogarden/espeak-ng-emscripten/' + f, path.join(MODULES, '@echogarden', 'espeak-ng-emscripten', f));
}
dossier(lourds, '/paquets/', path.join(DONNEES, 'navigateur', 'paquets'), (f) => f.endsWith('.whl') || f === 'liste.json');

// voix : les seuls fichiers que lit chant.Banque (même filtre que synthese.mjs)
const synthese = lit(path.join(NAV, 'synthese.mjs'));
const filtreVoix = eval(synthese.match(/const FICHIERS_VOIX = ([\s\S]*?);\r?\n/)[1]);
for (const b of ['albus', 'llane']) dossier(lourds, `/voix/${b}/`, path.join(DONNEES, 'outil', 'voix', b), filtreVoix);

// modèles : ceux que nomment les scripts du navigateur, et le modèle acoustique de chaque voix (voix.json)
const DIR_MODELES = path.join(DONNEES, 'livraisons', '04', 'modeles', 'web');
const partage = JSON.parse(lit(existe(path.join(DIR_MODELES, 'voix.json'))));
const nomsModeles = new Set(['voix.json']);
for (const f of fs.readdirSync(NAV).filter((f) => f.endsWith('.mjs'))) {
  for (const m of lit(path.join(NAV, f)).matchAll(/'([a-z_]+\.onnx)'/g)) nomsModeles.add(m[1]);
}
for (const b of ['llane', 'albus']) for (const s of ['avant', 'diffusion']) nomsModeles.add(`${partage[b] ?? b}_${s}.onnx`);
for (const n of nomsModeles) {
  ajoute(lourds, '/livraisons/modeles/web/' + n, path.join(DIR_MODELES, n));
  modeles.add('/livraisons/modeles/web/' + n);
}
// méthode rapide et essai de vitesse (rapport 31) : mêmes poids que les modèles ci-dessus
const RAPIDES = ['albus_diffusion_rapide.graphe', 'albus_diffusion_leger.json', 'vocoder_leger.graphe', 'vocoder_leger.json'];
for (const f of RAPIDES) ajoute(lourds, '/livraisons/modeles/web/' + f, path.join(DIR_MODELES, f));
// iPhone (rapport 29) : graphes sans poids (navigateur/essais/prepare_legers.py) et onnxruntime sans WebGPU, seulement à la demande
for (const n of nomsModeles) {
  for (const f of n.endsWith('.onnx') && n !== 'ppocr.onnx' ? [n.replace('.onnx', '_leger.graphe'), n.replace('.onnx', '_leger.json')] : []) {
    if (!RAPIDES.includes(f)) ajoute(demande, '/livraisons/modeles/web/' + f, path.join(DIR_MODELES, f));
  }
}
for (const f of ['ort.wasm.min.mjs', 'ort-wasm-simd-threaded.mjs', 'ort-wasm-simd-threaded.wasm']) {
  ajoute(demande, '/node_modules/onnxruntime-web/dist/' + f, path.join(MODULES, 'onnxruntime-web', 'dist', f));
}
const CACHE_MODELES = synthese.match(/const CACHE = '([^']+)'/)[1];
// PP-OCR (synthese.installeOcr) : alphabet et module Python ; sans eux, ni tempo écrit en contours ni paroles des scans
if (fs.existsSync(path.join(DIR_MODELES, 'ppocr.json'))) {
  ajoute(lourds, '/livraisons/modeles/web/ppocr.json', path.join(DIR_MODELES, 'ppocr.json'));
  ajoute(lourds, '/py/ocr_web.py', path.join(NAV, 'py', 'ocr_web.py'));
} else {
  console.warn('ppocr.json absent : le site assemblé lira sans PP-OCR (ni tempo écrit en contours ni paroles des scans)');
}

// ---- coquille ----
const WEB = path.join(SITE, 'web');
for (const f of ['site.mjs', 'partage.mjs', 'signale.mjs', 'ecoute.mjs', 'site.css', 'entree-prototype.mjs', 'entree-web.js', 'neuve.js', 'icone-192.png', 'icone-512.png', 'icone-masquable-512.png']) {
  ajoute(coquille, '/site/' + f, path.join(WEB, f));
}
dossier(coquille, '/site/aide/', path.join(WEB, 'aide'), (f) => f.endsWith('.webp'));  // images du mode d'emploi (essais/parcours_debutant.mjs)
ajoute(coquille, `/site/textes/${LANGUE}.json`, path.join(SITE, 'textes', `${LANGUE}.json`));
ajoute(coquille, '/appli/web/style.css', path.join(RACINE, 'appli', 'web', 'style.css'));
ajoute(coquille, '/appli/web/icone.svg', path.join(RACINE, 'appli', 'web', 'icone.svg'));
ajoute(coquille, '/licence/agpl-3.0.txt', path.join(RACINE, 'LICENSE'));
// police du logo (Cormorant Garamond, OFL) servie par le site, au lieu de Google Fonts
const FONTS = path.join(DONNEES, 'site', 'node_modules', '@fontsource', 'cormorant-garamond');
let polices = '/* Cormorant Garamond (SIL OFL-1.1), copie servie par le site (@fontsource/cormorant-garamond) */\n';
for (const [poids, style] of [[700, 'normal'], [500, 'italic']]) {
  const f = `cormorant-garamond-latin-${poids}-${style}.woff2`;
  ajoute(coquille, '/site/polices/' + f, path.join(FONTS, 'files', f));
  polices += `@font-face { font-family: "Cormorant Garamond"; font-style: ${style}; font-weight: ${poids}; font-display: swap; src: url(/site/polices/${f}) format("woff2"); }\n`;
}
ajoute(coquille, '/site/polices/polices.css', Buffer.from(polices));
ajoute(coquille, '/site/polices/OFL.txt', path.join(FONTS, 'LICENSE'));

// ---- pages ----
const T = JSON.parse(lit(path.join(SITE, 'textes', `${LANGUE}.json`)));
const SIGNALE = `<button class="signale-bouton" data-signale>${T.nav.signale}</button>`;  // site/web/signale.mjs
const prototype = lit(path.join(NAV, 'index.html'));
const LOGO = prototype.match(/<svg class="logo-symbole"[\s\S]*?<\/svg>/)[0];
const gabarit = lit(path.join(SITE, 'gabarit.html'));
const tailleMo = (o) => `${Math.round(o / 1e6)} Mo`;
const somme = (carte) => [...carte.values()].reduce((s, b) => s + b.length, 0);
const valeurs = {
  taille_premier: tailleMo(somme(lourds) + somme(coquille) + 400e3),  // + pages, à quelques Ko près
  date: new Date().toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' }),
  lien_code: LIEN_CODE ? `<a href="${LIEN_CODE}">${LIEN_CODE}</a>` : 'à venir (le dépôt public n\'est pas encore ouvert)',
};
const remplit = (s, v) => s.replace(/\{\{([\w.-]+)\}\}/g, (tout, k) => {
  const x = k.split('.').reduce((o, p) => o?.[p], v);
  if (x === undefined) throw new Error(`Texte manquant : ${k}`);
  return x;
});
const insecables = (s) => s.replace(/« /g, '«\u00a0').replace(/ »/g, '\u00a0»');  // un guillemet ne reste pas seul en bout de ligne
function page(nom, url) {
  const contenu = insecables(remplit(lit(path.join(SITE, 'pages', LANGUE, nom + '.html')), valeurs));
  return Buffer.from(remplit(gabarit, { ...T, ...valeurs, langue: LANGUE, page: nom, logo: LOGO, titre: T.pages[nom], contenu }));
}
for (const [nom, url] of [['accueil', '/'], ['aide', '/aide/'], ['credits', '/credits/'], ['licence', '/licence/'],
                          ['mentions-legales', '/mentions-legales/'], ['vie-privee', '/vie-privee/']]) {
  ajoute(coquille, url, page(nom, url));
}
// passage vers une page neuve avant le chant, sur iPhone (neuve.js)
ajoute(coquille, '/neuve/', Buffer.from(`<!doctype html><html lang="${LANGUE}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">`
  + `<meta name="robots" content="noindex"><title>Chorus ex machina</title><link rel="stylesheet" href="/appli/web/style.css"></head>`
  + `<body><p style="text-align:center;margin-top:40vh">Préparation du chant…</p><script src="/site/neuve.js"></script></body></html>`));
const page404 = page('404', '/404');  // servi par Pages pour toute adresse inconnue (hors coquille)

// ---- l'appli (/chanter/) ----
const PIED = `<footer class="pied-site"><nav><a href="/">${T.nav.accueil}</a><a href="/aide/">${T.nav.aide}</a><a href="/credits/">${T.nav.credits}</a>`
  + `<a href="/licence/">${T.nav.licence}</a><a href="/mentions-legales/">${T.nav['mentions-legales']}</a>`
  + `<a href="/vie-privee/">${T.nav['vie-privee']}</a><a href="https://github.com/timdrsx" rel="noopener">${T.nav.contact}</a></nav>${SIGNALE}</footer>`;
const TETE = `<link rel="manifest" href="/manifest.webmanifest">\n  <meta name="theme-color" content="#14213d">\n`
  + `  <link rel="stylesheet" href="/site/polices/polices.css">\n  <link rel="stylesheet" href="/site/site.css">\n`
  + `  <script type="module" src="/site/site.mjs"></script>\n`;
// page d'un chant partagé (site/web/ecoute.mjs) : le lecteur de l'appli, sans moteur ni service worker
ajoute(coquille, '/ecoute/', Buffer.from(`<!doctype html><html lang="${LANGUE}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">`
  + `<meta name="robots" content="noindex"><title>${T.pages.ecoute}</title><meta name="description" content="${T.ecoute}"><meta name="theme-color" content="#14213d">`
  + `<link rel="icon" href="/appli/web/icone.svg" type="image/svg+xml"><link rel="stylesheet" href="/site/polices/polices.css"><link rel="stylesheet" href="/appli/web/style.css"><link rel="stylesheet" href="/site/site.css">`
  + ['verovio-toolkit-wasm', 'commun', 'attente', 'repetition'].map((f) => `<script src="/chanter/${f}.js" defer></script>`).join('')
  + `<script type="module" src="/site/signale.mjs"></script><script type="module" src="/site/ecoute.mjs"></script><script type="module" src="/site/site.mjs"></script></head>`
  + `<body class="site page-ecoute" data-sans-enregistrement="1"><header class="barre"><a class="logo" href="/">${LOGO}<span>Chorus <em>ex machina</em></span></a></header>`
  + `<main><h1 id="titre" class="titre-accueil"></h1>${insecables(T.aide_ecoute)}<div id="partage"></div><p class="petit doux">${T.credits_ecoute}</p></main><div id="toast" role="status"></div>${PIED}</body></html>`));
const remplace = (s, avant, apres) => {
  if (!s.includes(avant)) throw new Error(`Introuvable dans la page de l'appli : ${avant}`);
  return s.replace(avant, apres);
};
if (APPLI === 'prototype') {
  let h = prototype;
  h = remplace(h, '<title>Chorus ex machina</title>', `<title>${T.pages.chanter}</title>`);
  h = remplace(h, '</head>', TETE + `  <style>label.champ:has(#projet), label.champ:has(#dossier) { display: none; }</style>\n</head>`);
  h = remplace(h, '<script type="module" src="index.mjs"></script>', '<script type="module" src="/site/entree-prototype.mjs"></script>');
  h = remplace(h, '</body>', PIED + '\n</body>');
  ajoute(coquille, '/chanter/', Buffer.from(h));
  for (const f of ['index.mjs', 'moteur_page.mjs', 'travail.mjs', 'synthese.mjs', 'tampons_gpu.mjs', 'appels_python.mjs', 'memoire_wasm.mjs', 'mp3_lot.mjs', 'mp3_travail.mjs']) ajoute(coquille, '/chanter/' + f, path.join(NAV, f));
} else if (APPLI === 'web') {
  const W = path.join(RACINE, 'appli', 'web');
  let h = lit(path.join(W, 'index.html'));
  h = h.replace(/\s*<link rel="preconnect"[^>]*>/g, '');
  h = h.replace(/\s*<link rel="stylesheet" href="https:\/\/fonts\.googleapis\.com[^>]*>/, '');  // la police vient de TETE
  h = h.replace(/<script src="https:\/\/cdn\.jsdelivr\.net\/npm\/verovio@[^/]+\/dist\/verovio-toolkit-wasm\.js"/, '<script src="/chanter/verovio-toolkit-wasm.js"');
  h = remplace(h, '</head>', TETE + '</head>');
  h = remplace(h, '<meta charset="utf-8">', '<meta charset="utf-8">\n  <script type="module" src="/site/signale.mjs"></script>');  // avant tout : il note les pannes du démarrage
  // pied de l'appli : les liens s'ouvrent à côté, pour ne pas quitter un chant en cours de création
  h = remplace(h, '</body>', `<footer class="pied-site">${SIGNALE}<nav>${['aide', 'mentions-legales', 'vie-privee']
    .map((n) => `<a href="/${n}/" target="_blank" rel="noopener">${T.nav[n]}</a>`).join('')}</nav></footer>\n</body>`);
  // moteur de la page (07a) : api.js avant app.js ; il attend pret() (fichiers lourds en cache) avant de lancer le Worker
  h = h.replace(/(\s*)<script src="app\.js/, '$1<script src="/site/entree-web.js" defer></script>'
    + '$1<script src="/chanter/api.js" defer></script>$1<script src="app.js');
  if (!h.includes('/chanter/api.js')) throw new Error("Introuvable dans la page de l'appli : <script src=\"app.js");
  ajoute(coquille, '/chanter/', Buffer.from(h));
  for (const f of fs.readdirSync(W).filter((f) => /\.(js|mjs|css|svg|musicxml)$/.test(f))) ajoute(coquille, '/chanter/' + f, path.join(W, f));
  const SW07a = path.join(NAV, 'site');
  for (const f of ['api.js', 'travail_site.mjs', 'stockage.mjs', 'essai_vitesse.mjs']) ajoute(coquille, '/chanter/' + f, path.join(SW07a, f));
  ajoute(coquille, '/chanter/synthese.mjs', path.join(NAV, 'synthese.mjs'));
  ajoute(coquille, '/chanter/tampons_gpu.mjs', path.join(NAV, 'tampons_gpu.mjs'));  // importé par synthese.mjs (07b)
  ajoute(coquille, '/chanter/appels_python.mjs', path.join(NAV, 'appels_python.mjs'));  // importé par synthese.mjs
  ajoute(coquille, '/chanter/memoire_wasm.mjs', path.join(NAV, 'memoire_wasm.mjs'));  // importé par synthese.mjs
  for (const f of ['mp3_lot.mjs', 'mp3_travail.mjs']) ajoute(coquille, '/chanter/' + f, path.join(NAV, f));  // encodeur MP3
  ajoute(coquille, '/chanter/homr_page.mjs', path.join(NAV, 'homr_page.mjs'));  // lecture des scans (07h), au premier scan
  // homr : paquets Python purs et les modèles que nomme homr_page.mjs (dossier HOMR de homr_page.mjs : code principal
  // de homr depuis le chantier 07q, appli/outils/homr617), à la demande (pas au premier chargement)
  const homrPage = lit(path.join(NAV, 'homr_page.mjs'));
  const URL_HOMR = homrPage.match(/const HOMR = '([^']+)'/)[1];  // /appli/outils/<dossier>/Lib/site-packages/
  const SP = path.join(DONNEES, ...URL_HOMR.split('/').filter(Boolean));
  const tailles = Object.fromEntries([...homrPage.match(/const TAILLES = \{([^}]*)\}/)[1].matchAll(/(\w+): ([\d_]+)/g)]
    .map((m) => [m[1], Number(m[2].replaceAll('_', ''))]));
  const nomsHomr = [...homrPage.matchAll(/HOMR \+ '([^']+\.onnx)'/g)].map((m) => m[1]);
  if (nomsHomr.length !== Object.keys(tailles).length) throw new Error('homr_page.mjs : un modèle par taille attendu');
  for (const paquet of ['homr', 'musicxml', 'tree'].filter((p) => fs.existsSync(path.join(SP, p)))) {
    dossier(demande, `${URL_HOMR}${paquet}/`, path.join(SP, paquet),
      (f) => !f.includes('__pycache__') && (!f.endsWith('.onnx') || nomsHomr.includes(`${paquet}/${f}`)));
  }
  ajoute(demande, URL_HOMR + 'typing_extensions.py', path.join(SP, 'typing_extensions.py'));
  const total = nomsHomr.reduce((s, n) => s + demande.get(URL_HOMR + n).length, 0);
  const annonce = Object.values(tailles).reduce((s, v) => s + v, 0);
  if (total !== annonce) throw new Error(`homr_page.mjs : TAILLES (${annonce}) ≠ taille des modèles (${total})`);
  ajoute(lourds, '/appli/api.py', path.join(RACINE, 'appli', 'api.py'));
  ajoute(lourds, '/py/site_web.py', path.join(NAV, 'py', 'site_web.py'));
  ajoute(lourds, '/chanter/verovio-toolkit-wasm.js', path.join(DONNEES, 'site', 'node_modules', 'verovio', 'dist', 'verovio-toolkit-wasm.js'));
} else {
  throw new Error(`--appli ${APPLI} : prototype ou web`);
}

// manifeste de l'appli installable
const CACHE_HOMR = lit(path.join(NAV, 'homr_page.mjs')).match(/const CACHE = '([^']+)'/)[1];
ajoute(coquille, '/manifest.webmanifest', Buffer.from(JSON.stringify({
  name: T.nom, short_name: 'Chorus', description: T.description, lang: LANGUE, dir: 'ltr',
  start_url: '/chanter/', scope: '/', display: 'standalone', background_color: '#f7f7f2', theme_color: '#14213d',
  icons: [
    { src: '/appli/web/icone.svg', sizes: 'any', type: 'image/svg+xml' },
    { src: '/site/icone-192.png', sizes: '192x192', type: 'image/png' },
    { src: '/site/icone-512.png', sizes: '512x512', type: 'image/png' },
    { src: '/site/icone-masquable-512.png', sizes: '512x512', type: 'image/png', purpose: 'maskable' },
  ],
}, null, 1)));

// ---- aucun tiers : aucune page, feuille ni script du site ne charge quoi que ce soit d'un autre site ----
const tiers = [];
for (const [url, b] of coquille) {
  const s = b.toString('utf8');
  const motifs = /\.html?$|\/$/.test(url) ? [/<(?:script|link|img|iframe|audio|video|source)\b[^>]*\b(?:src|href)=["']?(?:https?:)?\/\//gi]
    : /\.css$/.test(url) ? [/url\(\s*["']?(?:https?:)?\/\//gi, /@import\s+["']?(?:https?:)?\/\//gi]
      : /\.m?js$/.test(url) ? [/(?:import\s*\(|from\s+)\s*["'](?:https?:)?\/\//g, /fetch\(\s*["'](?:https?:)?\/\//g] : [];
  for (const m of motifs) for (const x of s.matchAll(m)) tiers.push(`${url} : ${x[0]}`);
}
if (tiers.length) throw new Error('Ressources d\'un autre site :\n' + tiers.join('\n'));

// `wrangler pages deploy` n'envoie jamais un dossier « node_modules » (exclusion codée en dur dans wrangler ; le
// premier déploiement du 2026-12-10 servait 404 pour Pyodide, onnxruntime et espeak) : ces modules sont servis à
// /modules/, et les scripts de la page qui les importent sont réécrits en conséquence.
const NM = '/node_modules/', MOD = '/modules/';
for (const carte of [coquille, lourds, demande]) {
  for (const [url, b] of [...carte]) {
    let u = url, c = b;
    if (url.startsWith(NM)) u = MOD + url.slice(NM.length);
    if (/\.(m?js|html?)$|\/$/.test(url) && !url.startsWith(NM)) {
      const s = b.toString('utf8');
      if (s.includes(NM)) c = Buffer.from(s.split(NM).join(MOD));
    }
    if (u !== url) carte.delete(url);
    if (u !== url || c !== b) carte.set(u, c);
  }
}
for (const url of [...coquille.keys(), ...lourds.keys(), ...demande.keys()]) {
  if (url.split('/').includes('node_modules')) throw new Error(`${url} : dossier node_modules, jamais envoyé par wrangler`);
}

// Cloudflare Pages redirige toute adresse en .html (308) : seules les pages (« /x/ ») en servent
for (const url of [...coquille.keys(), ...lourds.keys(), ...demande.keys()]) {
  if (/\.html?$/i.test(url)) throw new Error(`${url} : adresse en .html, redirigée par Cloudflare Pages`);
}

// ---- écriture, morceaux, manifeste des fichiers ----
const ecrit = (url, b) => {
  const f = path.join(PUBLIC, ...(url.endsWith('/') ? url + 'index.html' : url).split('/').filter(Boolean));
  fs.mkdirSync(path.dirname(f), { recursive: true });
  fs.writeFileSync(f, b);
};
const entreeCoquille = [];
for (const [url, b] of coquille) {
  ecrit(url, b);
  entreeCoquille.push({ url, taille: b.length, empreinte: empreinte(b) });
}
ecrit('/404.html', page404);
const entreeLourds = [];
const entreeDemande = [];
for (const [url, b] of [...lourds, ...demande]) {
  const e = { url, taille: b.length, empreinte: empreinte(b), type: type(url) };
  if (modeles.has(url)) e.modele = true;
  if (demande.has(url) && url.endsWith('.onnx')) e.homr = true;  // rangé dans le cache que lit homr_page.mjs
  if (b.length > MORCEAU) {
    e.morceaux = [];
    for (let i = 0, k = 0; i < b.length; i += MORCEAU, k++) {
      const x = { url: `${url}.${e.empreinte.slice(0, 8)}.${String(k).padStart(3, '0')}.morceau`, taille: Math.min(MORCEAU, b.length - i) };
      ecrit(x.url, b.subarray(i, i + MORCEAU));
      e.morceaux.push(x);
    }
  } else {
    ecrit(url, b);
  }
  (demande.has(url) ? entreeDemande : entreeLourds).push(e);
}
// listes de dossiers (synthese.mjs demande <dossier>/?liste) : tous les dossiers des fichiers lourds hors modules
const listes = {};
for (const { url } of [...entreeLourds, ...entreeDemande]) {
  if (url.startsWith(MOD)) continue;
  const parts = url.split('/');
  for (let i = 2; i < parts.length; i++) {
    const d = parts.slice(0, i).join('/') + '/';
    (listes[d] ??= []).push(parts.slice(i).join('/'));
  }
}
for (const l of Object.values(listes)) l.sort();

const swModele = lit(path.join(WEB, 'sw.js'));
const version = crypto.createHash('sha256')
  .update(JSON.stringify([entreeCoquille, [...entreeLourds, ...entreeDemande].map((e) => [e.url, e.empreinte]), COMPTEUR, swModele]))
  .digest('hex').slice(0, 12);
const tailleCoquille = entreeCoquille.reduce((s, e) => s + e.taille, 0);
const tailleLourds = entreeLourds.reduce((s, e) => s + e.taille, 0);
const tailleDemande = entreeDemande.reduce((s, e) => s + e.taille, 0);
const manifeste = {
  version, date: new Date().toISOString(), langue: LANGUE, appli: APPLI, compteur: COMPTEUR,
  cacheModeles: CACHE_MODELES, cacheLourd: 'chorus-lourd', cacheMorceaux: 'chorus-morceaux', cacheHomr: CACHE_HOMR,
  taille_coquille: tailleCoquille, taille_lourds: tailleLourds, taille_demande: tailleDemande, coquille: entreeCoquille,
  lourds: entreeLourds, demande: entreeDemande, listes,
};
ecrit('/site/fichiers.json', Buffer.from(JSON.stringify(manifeste)));
ecrit('/sw.js', Buffer.from(swModele.replace('%%VERSION%%', version)));

// ---- Cloudflare Pages : en-têtes, routes des Functions, compteur ----
const CSP = ["default-src 'self'", "script-src 'self' 'wasm-unsafe-eval'", "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:", "media-src 'self' blob:", "font-src 'self'", "connect-src 'self' blob: data:",
  "worker-src 'self' blob:", "manifest-src 'self'", "object-src 'none'", "base-uri 'self'", "form-action 'self'",
  "frame-ancestors 'none'"].join('; ');
ecrit('/_headers', Buffer.from(`# En-têtes de Cloudflare Pages (assemblés par site/assemble.mjs).
# COOP/COEP : isolement nécessaire à SharedArrayBuffer (calcul WASM sur plusieurs fils).
# CSP : aucune ressource d'un autre site ne peut être chargée ni contactée (connect-src 'self').
# Ces règles ne s'appliquent pas aux réponses des Functions (/compte, /partage, /signale) : elles posent les leurs.
/*
  Cross-Origin-Opener-Policy: same-origin
  Cross-Origin-Embedder-Policy: require-corp
  Cross-Origin-Resource-Policy: same-origin
  Content-Security-Policy: ${CSP}
  X-Content-Type-Options: nosniff
  Referrer-Policy: no-referrer
  Permissions-Policy: camera=(), microphone=(), geolocation=(), interest-cohort=()

# sans COOP : le navigateur change de processus (site/web/neuve.js)
/neuve/*
  ! Cross-Origin-Opener-Policy

/sw.js
  Cache-Control: no-cache

/site/fichiers.json
  Cache-Control: no-cache
`));
ecrit('/_routes.json', Buffer.from(JSON.stringify({ version: 1, include: [...(COMPTEUR ? ['/compte'] : []), '/partage', '/signale'], exclude: [] }, null, 1)));
fs.mkdirSync(path.join(SORTIE, 'functions'), { recursive: true });
for (const f of [...(COMPTEUR ? ['compte.js'] : []), 'partage.js', 'signale.js']) fs.copyFileSync(path.join(SITE, 'functions', f), path.join(SORTIE, 'functions', f));
fs.mkdirSync(path.join(SORTIE, 'd1'), { recursive: true });
fs.copyFileSync(path.join(SITE, 'd1', 'schema.sql'), path.join(SORTIE, 'd1', 'schema.sql'));
fs.copyFileSync(path.join(SITE, 'wrangler.toml'), path.join(SORTIE, 'wrangler.toml'));

// ---- contrôles et résumé ----
let nb = 0, plusGros = ['', 0];
for (const e of fs.readdirSync(PUBLIC, { withFileTypes: true, recursive: true })) {
  if (!e.isFile()) continue;
  nb++;
  const f = path.join(e.parentPath ?? e.path, e.name);
  const t = fs.statSync(f).size;
  if (t > plusGros[1]) plusGros = [path.relative(PUBLIC, f), t];
}
if (plusGros[1] > LIMITE_PAGES) throw new Error(`${plusGros[0]} dépasse 25 Mio`);
const resume = {
  sortie: SORTIE, version, appli: APPLI, compteur: COMPTEUR, fichiers_servis: nb,
  plus_gros_fichier: `${plusGros[0]} (${(plusGros[1] / 2 ** 20).toFixed(1)} Mio)`,
  coquille_mo: +(tailleCoquille / 1e6).toFixed(2), lourds_mo: +(tailleLourds / 1e6).toFixed(1),
  premier_telechargement_mo: +((tailleCoquille + tailleLourds) / 1e6).toFixed(1),
  dont_modeles_mo: +(entreeLourds.filter((e) => e.modele).reduce((s, e) => s + e.taille, 0) / 1e6).toFixed(1),
  a_la_demande_mo: +(tailleDemande / 1e6).toFixed(1),
  fichiers_en_morceaux: [...entreeLourds, ...entreeDemande].filter((e) => e.morceaux).map((e) => `${e.url} (${e.morceaux.length})`),
};
fs.writeFileSync(path.join(SORTIE, 'resume.json'), JSON.stringify(resume, null, 1));
console.log(JSON.stringify(resume, null, 1));
