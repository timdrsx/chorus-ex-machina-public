// Faux Cloudflare Pages local, pour essayer le site assemblé (site/assemble.mjs) sans rien déployer :
// - sert <dossier>/public comme Pages : « /x/ » -> x/index.html, « /x » (dossier) et « /x.html » -> redirection 308,
//   adresse inconnue -> 404.html avec le statut 404 ; en-têtes de _headers sur les fichiers seulement ; tout chemin
//   qui passe par un dossier node_modules -> 404 (wrangler ne les envoie jamais) ;
// - routes de _routes.json -> les vraies Functions (<dossier>/functions/), avec un faux R2 en mémoire et une fausse base D1 sur SQLite
//   (node:sqlite) qui suit le même schéma (<dossier>/d1/schema.sql) ;
// - journal de toutes les requêtes reçues (pour vérifier ce que reçoit le compteur et ce qui est téléchargé).
// Lancer depuis la racine : node site/essais/serveur_site.mjs [--dossier site/dist] [--port 8655] [--base <fichier.sqlite>]
// En module : demarre({ dossier, port, base, transforme(chemin, octets) }) -> { url, journal, base, ferme() }.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import { pathToFileURL } from 'node:url';

const TYPES = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
  '.json': 'application/json', '.wasm': 'application/wasm', '.svg': 'image/svg+xml', '.png': 'image/png', '.webp': 'image/webp',
  '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8', '.py': 'text/plain; charset=utf-8',
  '.webmanifest': 'application/manifest+json', '.whl': 'application/zip', '.zip': 'application/zip',
};

// Règles de _headers : motif d'adresse (« * » = n'importe quoi), puis lignes indentées « Nom: valeur ».
function lisEntetes(texte) {
  const regles = [];
  for (const ligne of texte.split(/\r?\n/)) {
    if (!ligne.trim() || ligne.trim().startsWith('#')) continue;
    if (!/^\s/.test(ligne)) {
      const motif = new RegExp('^' + ligne.trim().replace(/[.+?^${}()|[\]\\]/g, '\\$&').replace(/\*/g, '.*') + '$');
      regles.push({ motif, entetes: [] });
    } else {
      if (ligne.trim().startsWith('! ')) { regles.at(-1).entetes.push([ligne.trim().slice(2), null]); continue; }  // en-tête retiré
      const i = ligne.indexOf(':');
      regles.at(-1).entetes.push([ligne.slice(0, i).trim(), ligne.slice(i + 1).trim()]);
    }
  }
  return (chemin) => Object.fromEntries(Object.entries(Object.fromEntries(regles.filter((r) => r.motif.test(chemin)).flatMap((r) => r.entetes)))
    .filter(([, v]) => v !== null));
}

// Fausse base D1 : prepare(sql).bind(...).run() / .all(), batch([...]) dans une transaction.
function fausseD1(fichier, schema) {
  const db = new DatabaseSync(fichier);
  db.exec(schema);
  const prepare = (sql) => {
    let args = [];
    const st = {
      bind: (...a) => { args = a; return st; },
      run: async () => { db.prepare(sql).run(...args); return { success: true }; },
      all: async () => ({ results: db.prepare(sql).all(...args), success: true }),
      _sync: () => db.prepare(sql).run(...args),
    };
    return st;
  };
  return {
    prepare,
    batch: async (sts) => {
      db.exec('BEGIN');
      try { for (const s of sts) s._sync(); db.exec('COMMIT'); } catch (e) { db.exec('ROLLBACK'); throw e; }
      return sts.map(() => ({ success: true }));
    },
    sqlite: db,
  };
}

export async function demarre({ dossier = 'site/dist', port = 8655, base = null, transforme = (chemin, b) => b } = {}) {
  const racine = path.resolve(dossier);
  const pub = path.join(racine, 'public');
  const entetes = lisEntetes(fs.readFileSync(path.join(pub, '_headers'), 'utf8'));
  const routes = JSON.parse(fs.readFileSync(path.join(pub, '_routes.json'), 'utf8'));
  const fichierBase = path.resolve(base ?? path.join(racine, 'compteur-local.sqlite'));
  const D1 = fausseD1(fichierBase, fs.readFileSync(path.join(racine, 'd1', 'schema.sql'), 'utf8'));
  // faux R2 : les contenus en mémoire
  const objets = new Map();
  const R2 = {
    put: async (id, corps) => { const b = Buffer.from(await new Response(corps).arrayBuffer()); objets.set(id, b); return { size: b.length }; },
    get: async (id) => (objets.has(id) ? { size: objets.get(id).length, body: new Response(objets.get(id)).body } : null),
    delete: async (id) => { objets.delete(id); },
  };
  const fonctions = {};
  for (const r of routes.include) {
    fonctions[r] = await import(pathToFileURL(path.join(racine, 'functions', r.slice(1) + '.js')).href);
  }
  const journal = [];
  const serveur = http.createServer(async (req, res) => {
    const u = new URL(req.url, 'http://x');
    const chemin = decodeURIComponent(u.pathname);
    const corps = [];
    for await (const c of req) corps.push(c);
    const note = { t: Date.now(), methode: req.method, chemin, requete: u.search, cookie: !!req.headers.cookie,
                   corps_octets: Buffer.concat(corps).length, statut: 0, octets: 0 };
    journal.push(note);
    const envoie = (statut, h, b = null) => {
      note.statut = statut;
      note.octets = b ? b.length : 0;
      res.writeHead(statut, h);
      res.end(req.method === 'HEAD' ? undefined : b ?? undefined);
    };
    if (fonctions[chemin]) {
      const r = await fonctions[chemin].onRequest({
        request: new Request(`http://${req.headers.host}${req.url}`, { method: req.method, headers: req.headers,
          body: ['GET', 'HEAD'].includes(req.method) ? undefined : Buffer.concat(corps) }),
        env: { DB: D1, PARTAGES: R2 },
      });
      return envoie(r.status, Object.fromEntries(r.headers), Buffer.from(await r.arrayBuffer()));
    }
    if (req.method !== 'GET' && req.method !== 'HEAD') return envoie(405, { Allow: 'GET, HEAD' });
    const f = path.join(pub, ...chemin.split('/').filter(Boolean));
    if (!f.startsWith(pub)) return envoie(400, {});
    if (chemin.endsWith('/index.html')) return envoie(308, { Location: chemin.slice(0, -'index.html'.length) });
    if (chemin.endsWith('.html')) return envoie(308, { Location: chemin.slice(0, -5) });
    let cible = null;
    // comme `wrangler pages deploy`, qui n'envoie jamais un dossier node_modules : un tel fichier n'existe pas en ligne
    if (chemin.split('/').includes('node_modules')) {
      return envoie(404, { ...entetes(chemin), 'Content-Type': TYPES['.html'] }, fs.readFileSync(path.join(pub, '404.html')));
    }
    if (fs.existsSync(f) && fs.statSync(f).isDirectory()) {
      if (!chemin.endsWith('/')) return envoie(308, { Location: chemin + '/' + u.search });
      if (fs.existsSync(path.join(f, 'index.html'))) cible = path.join(f, 'index.html');
    } else if (fs.existsSync(f)) {
      cible = f;
    } else if (fs.existsSync(f + '.html')) {
      cible = f + '.html';
    }
    const h = { ...entetes(chemin) };
    if (!cible) {
      return envoie(404, { ...h, 'Content-Type': TYPES['.html'] }, fs.readFileSync(path.join(pub, '404.html')));
    }
    const b = transforme(chemin, fs.readFileSync(cible));
    envoie(200, { 'Content-Type': TYPES[path.extname(cible)] ?? 'application/octet-stream',
                  'Cache-Control': 'public, max-age=0, must-revalidate', ...h, 'Content-Length': b.length }, b);
  });
  await new Promise((ok) => serveur.listen(port, '127.0.0.1', ok));
  const url = `http://127.0.0.1:${serveur.address().port}`;
  return {
    url, journal, base: D1.sqlite, objets, fichierBase,
    ferme: () => new Promise((ok) => { serveur.closeAllConnections?.(); serveur.close(() => ok()); }),
  };
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) {
  const arg = (n, d) => (process.argv.includes(n) ? process.argv[process.argv.indexOf(n) + 1] : d);
  const s = await demarre({ dossier: arg('--dossier', 'site/dist'), port: Number(arg('--port', 8655)), base: arg('--base', null) });
  console.log(`Faux Cloudflare Pages : ${s.url}/  (compteur : ${s.fichierBase})`);
}
