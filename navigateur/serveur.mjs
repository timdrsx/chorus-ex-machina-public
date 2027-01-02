// Serveur de fichiers local (127.0.0.1 seulement) pour le prototype navigateur de Chorus ex machina.
// Il ne calcule rien : il sert les pages, les bibliothèques, les voix et les essais.
// Lancer depuis la racine du dépôt : node navigateur/serveur.mjs [port] [--depot]   (défaut 8643)
// En-têtes COOP/COEP : nécessaires à SharedArrayBuffer, donc au calcul WASM sur plusieurs fils.
// <dossier>?liste : liste (JSON) des fichiers d'un dossier servi, sous-dossiers compris.
// --depot : les essais automatiques déposent leurs résultats par POST /depot/<chemin> dans livraisons/04/synthese/.
// --site : le site (chantier 07a) à la racine : l'interface de l'appli locale (appli/web, avec navigateur/site/api.js
// injecté dans index.html), son Service Worker et son moteur (navigateur/site), le moteur du prototype (navigateur).
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';

const PORT = Number(process.argv.slice(2).find((a) => /^\d+$/.test(a)) ?? 8643);
const DEPOT = process.argv.includes('--depot') ? path.resolve('livraisons', '04', 'synthese') : null;
const RACINE = path.resolve('.');
const SITE = process.argv.includes('--site');
const MONTAGES = [
  ['/voix/', path.join(RACINE, 'outil', 'voix')],
  ['/livraisons/', path.join(RACINE, 'livraisons', '04')],
  ['/appli/', path.join(RACINE, 'appli')],
  ['/essais/', path.join(RACINE, 'essais')],
  ['/base/', path.join(RACINE, 'base')],
  ['/paquets/', path.join(RACINE, 'navigateur', 'paquets')],
  ['/site/textes/', path.join(RACINE, 'site', 'textes')],  // textes du site (alerte des scans dans l'interface)
  ['/banc/', path.join(RACINE, 'navigateur', 'essais')],  // pages d'essai du prototype (/essais/ : ceux du dépôt)
  ...(SITE ? [['/', path.join(RACINE, 'appli', 'web')], ['/', path.join(RACINE, 'navigateur', 'site')]] : []),
  ['/', path.join(RACINE, 'navigateur')],
];
// page d'accueil du site : celle de l'appli locale, avec l'aiguillage vers le moteur de la page avant app.js
const indexSite = () => fs.readFileSync(path.join(RACINE, 'appli', 'web', 'index.html'), 'utf8')
  .replace(/(\s*)<script src="app\.js/, '$1<script src="api.js?v=3" defer></script>$1<script src="app.js');
const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
  '.json': 'application/json', '.wasm': 'application/wasm', '.svg': 'image/svg+xml', '.png': 'image/png',
  '.onnx': 'application/octet-stream', '.bin': 'application/octet-stream', '.py': 'text/plain; charset=utf-8',
  '.yaml': 'text/plain; charset=utf-8', '.txt': 'text/plain; charset=utf-8', '.mp3': 'audio/mpeg',
  '.whl': 'application/zip', '.zip': 'application/zip', '.tar': 'application/x-tar', '.data': 'application/octet-stream',
};

function chemin(url) {
  const p = decodeURIComponent(new URL(url, 'http://x').pathname);
  let premier = null;
  for (const [prefixe, dossier] of MONTAGES) {
    if (p.startsWith(prefixe)) {
      const f = path.resolve(dossier, '.' + p.slice(prefixe.length - 1));
      if (!f.startsWith(dossier)) return null;  // pas de sortie du dossier monté
      if (fs.existsSync(f)) return f;
      premier ??= f;  // plusieurs dossiers montés au même endroit (--site) : le premier qui a le fichier
    }
  }
  return premier;
}

function liste(dossier, prefixe = '') {
  return fs.readdirSync(dossier, { withFileTypes: true }).flatMap((e) => (e.isDirectory()
    ? liste(path.join(dossier, e.name), prefixe + e.name + '/') : [prefixe + e.name]));
}

function depose(req, res) {
  const rel = decodeURIComponent(new URL(req.url, 'http://x').pathname).slice('/depot/'.length);
  const f = path.resolve(DEPOT, rel);
  if (!rel || !f.startsWith(DEPOT + path.sep)) {
    res.writeHead(400).end('chemin refusé');
    return;
  }
  fs.mkdirSync(path.dirname(f), { recursive: true });
  const flux = fs.createWriteStream(f);
  req.pipe(flux);
  flux.on('finish', () => res.writeHead(200).end('ok'));
  flux.on('error', (e) => res.writeHead(500).end(String(e)));
}

http.createServer((req, res) => {
  if (req.method === 'POST') {
    if (DEPOT && req.url.startsWith('/depot/')) depose(req, res);
    else res.writeHead(405).end('lecture seule');
    return;
  }
  const p = new URL(req.url, 'http://x').pathname;
  if (SITE && (p === '/' || p === '/index.html')) {
    const html = indexSite();
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cross-Origin-Opener-Policy': 'same-origin',
                         'Cross-Origin-Embedder-Policy': 'require-corp', 'Cache-Control': 'no-cache' }).end(html);
    return;
  }
  if (SITE && p.startsWith('/api/')) {
    // le Service Worker ne tient pas (encore) la page : jamais de réponse du serveur de fichiers à la place du moteur
    res.writeHead(503, { 'Content-Type': 'application/json', 'Cross-Origin-Resource-Policy': 'same-origin' })
      .end(JSON.stringify({ detail: "Le moteur du site n'est pas chargé : rechargez la page (F5)." }));
    return;
  }
  let f = chemin(req.url);
  if (f && new URL(req.url, 'http://x').search === '?liste' && fs.existsSync(f) && fs.statSync(f).isDirectory()) {
    res.writeHead(200, { 'Content-Type': 'application/json', 'Cache-Control': 'no-cache' })
      .end(JSON.stringify(liste(f)));
    return;
  }
  if (f && fs.existsSync(f) && fs.statSync(f).isDirectory()) f = path.join(f, 'index.html');
  if (!f || !fs.existsSync(f)) {
    res.writeHead(404).end('introuvable');
    return;
  }
  const taille = fs.statSync(f).size;
  res.writeHead(200, {
    'Content-Type': TYPES[path.extname(f).toLowerCase()] ?? 'application/octet-stream',
    'Content-Length': taille,
    'Cross-Origin-Opener-Policy': 'same-origin',
    'Cross-Origin-Embedder-Policy': 'require-corp',
    'Cache-Control': 'no-cache',
  });
  if (req.method === 'HEAD') res.end();
  else fs.createReadStream(f).pipe(res);
}).listen(PORT, '127.0.0.1', () => console.log(`Chorus ex machina (${SITE ? 'site' : 'navigateur'}) : http://127.0.0.1:${PORT}/`));
