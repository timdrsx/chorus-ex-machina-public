// Les projets du site dans l'OPFS (stockage privé du navigateur), recopiés dans le système de fichiers de Pyodide
// quand le moteur en a besoin, et réécrits dans l'OPFS après chaque requête.
//
// Pourquoi une recopie et pas pyodide.mountNativeFS : mountNativeFS charge TOUT le dossier monté en mémoire au
// montage (même mécanisme qu'IDBFS : « syncfs » compare l'arbre entier), et le réécrit en entier à chaque syncfs. Or
// un projet garde ses lignes chantées (stems/, ~30 Mo par ligne de 3 min) et ses pistes (MP3) : avec quelques chants,
// des centaines de Mo chargés à chaque ouverture du site. Ici :
//   - au démarrage, seul etat.json de chaque projet est recopié (la liste des partitions) ;
//   - une requête sur un projet recopie sa famille (partition entière et parties), sauf stems/ ;
//   - stems/ n'est recopié que pour une génération (les lignes déjà chantées ne sont pas refaites), et retiré de la
//     mémoire après ;
//   - les pistes des familles qui ne servent plus sont retirées de la mémoire (gardées dans l'OPFS) ;
//   - après chaque requête (et pendant les calculs longs), ce qui a changé est écrit dans l'OPFS, ce qui a été
//     effacé y est effacé.
const RACINE = '/travail/projets';
const DOSSIER_OPFS = 'chorus-projets';
const DATES = '.dates.json';  // dates des dossiers de projets (l'accueil les trie par date, comme l'appli locale)
const FAMILLES_EN_MEMOIRE = 2;
const ID = /^[\p{L}\p{N}_-]+$/u;

// fichiers dont on garde l'empreinte : tout sauf les lignes chantées et les pistes (gros, écrits une fois)
const petit = (rel, taille) => taille < (4 << 20) && !/\/(stems|pistes)\//.test(rel);
function empreinte(o) {  // FNV-1a 32 bits, et la taille
  let h = 0x811c9dc5;
  for (let i = 0; i < o.length; i++) h = Math.imul(h ^ o[i], 0x01000193);
  return `${o.length}:${h >>> 0}`;
}
const parent = (rel) => rel.slice(0, Math.max(0, rel.lastIndexOf('/')));
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// Une opération de l'OPFS qui ne répond pas : abandonnée au bout de DELAI_OPFS, l'écriture est refaite à la
// synchronisation suivante. Chrome laisse parfois createSyncAccessHandle sans réponse (vu sur .dates.json pendant le
// téléchargement de homr au premier scan : 58 s, 111 s, ou jamais) ; sans délai, toute la file du stockage restait
// prise et les requêtes de la page attendaient derrière (lecture « bloquée » 4 passes sur 10, scans_site.mjs).
export const DELAI_OPFS = { ms: 30_000 };
const SANS_REPONSE = Symbol('sans réponse');
async function dansLeDelai(promesse, quoi, abandon = () => {}) {
  let minuteur;
  const r = await Promise.race([promesse, new Promise((ok) => { minuteur = setTimeout(() => ok(SANS_REPONSE), DELAI_OPFS.ms); })]);
  clearTimeout(minuteur);
  if (r !== SANS_REPONSE) return r;
  promesse.then(abandon, () => {});  // réponse tardive : une poignée ouverte est refermée (sinon le fichier reste verrouillé)
  throw new Error(`OPFS : ${quoi} sans réponse après ${DELAI_OPFS.ms / 1000} s`);
}

// Écrit octets dans le fichier nom du dossier d (FileSystemDirectoryHandle) ; faux si l'OPFS n'a pas répondu à temps.
export async function ecritOpfs(d, nom, octets, quoi = nom) {
  let h;
  try {
    const fh = await dansLeDelai(d.getFileHandle(nom, { create: true }), `ouverture de ${quoi}`);
    h = await dansLeDelai(fh.createSyncAccessHandle(), `verrou de ${quoi}`, (x) => x.close());
  } catch (e) {
    console.warn('synchronise :', e.message);
    return false;
  }
  try {
    h.truncate(0);
    h.write(octets, { at: 0 });
    h.flush();
  } finally { h.close(); }
  return true;
}

export class Stockage {
  constructor(py) {
    this.FS = py.FS;
    this.connus = new Map();  // chemin relatif -> {mtime, taille, mem} : ce que l'OPFS contient de ce qu'on a vu
    // empreinte du contenu écrit des petits fichiers (etat.json, edition.musicxml, historique…) : une réécriture de
    // même taille dans la même milliseconde ne change ni la date ni la taille, elle se voit ici
    this.petits = new Map();
    this.dossiersOpfs = new Set();  // dossiers (relatifs) présents dans l'OPFS
    this.charges = new Set();  // projets recopiés en entier (sauf stems/)
    this.familles = [];  // familles chargées, la plus récente d'abord
    this.dates = {};
    this.chaine = Promise.resolve();
  }

  // une opération d'entrée-sortie à la fois
  exclusif(f, nom = '?') {
    this.attente = (this.attente ?? 0) + 1;
    const g = () => { this.depuis = Date.now(); this.etape = nom; return f(); };  // diagnostic (travail_site.mjs, diag)
    const p = this.chaine.then(g, g)
      .finally(() => { this.attente -= 1; this.depuis = null; this.etape = null; });
    this.chaine = p.catch(() => {});
    return p;
  }

  async poignee(rel, creer = false) {
    let h = this.racine;
    for (const n of rel.split('/').filter(Boolean)) h = await h.getDirectoryHandle(n, { create: creer });
    return h;
  }

  // note : inscrire les dossiers vus dans dossiersOpfs. Seulement pour un projet recopié en mémoire : synchronise
  // efface de l'OPFS tout dossier de cette liste absent de la mémoire (un simple parcours, comme taille(), y effacerait
  // les sous-dossiers d'un projet pas encore rechargé : historique des corrections, pages)
  async *fichiersOpfs(h, prefixe, note = true) {
    for await (const [nom, x] of h.entries()) {
      if (x.kind === 'directory') {
        if (note) this.dossiersOpfs.add(prefixe + nom);
        yield* this.fichiersOpfs(x, prefixe + nom + '/', note);
      } else yield [prefixe + nom, x];
    }
  }

  versMemoire(rel, octets, mtime) {
    const p = `${RACINE}/${rel}`;
    this.FS.mkdirTree(p.slice(0, p.lastIndexOf('/')));
    this.FS.writeFile(p, octets);
    this.FS.utime(p, mtime, mtime);
    this.connus.set(rel, { mtime, taille: octets.length, mem: true });
    if (petit(rel, octets.length)) this.petits.set(rel, empreinte(octets));
  }

  async litOpfs(rel, fh) {
    const f = await fh.getFile();
    this.versMemoire(rel, new Uint8Array(await f.arrayBuffer()), f.lastModified);
  }

  async ouvre() {
    this.racine = await (await navigator.storage.getDirectory()).getDirectoryHandle(DOSSIER_OPFS, { create: true });
    this.FS.mkdirTree(RACINE);
    try {
      const f = await (await this.racine.getFileHandle(DATES)).getFile();
      this.dates = JSON.parse(await f.text());
    } catch { this.dates = {}; }
    for await (const [nom, h] of this.racine.entries()) {
      if (h.kind !== 'directory') continue;
      this.dossiersOpfs.add(nom);
      this.FS.mkdirTree(`${RACINE}/${nom}`);
      try { await this.litOpfs(`${nom}/etat.json`, await h.getFileHandle('etat.json')); } catch { /* dossier abîmé */ }
      const d = this.dates[nom] ?? this.connus.get(`${nom}/etat.json`)?.mtime;
      if (d) this.FS.utime(`${RACINE}/${nom}`, d, d);
    }
  }

  racineDe(ident) {
    try {
      const e = JSON.parse(new TextDecoder().decode(this.FS.readFile(`${RACINE}/${ident}/etat.json`)));
      return e.parent || ident;
    } catch { return ident; }
  }

  famille(racine) {
    const motif = new RegExp(`^${esc(racine)}-p\\d+$`, 'u');
    return [racine, ...[...this.dossiersOpfs].filter((n) => !n.includes('/') && motif.test(n))];
  }

  async chargeProjet(nom) {
    let h;
    try { h = await this.poignee(nom); } catch { return; }  // projet tout neuf : rien dans l'OPFS
    const dateDossier = this.FS.stat(`${RACINE}/${nom}`).mtime;
    for await (const [rel, fh] of this.fichiersOpfs(h, nom + '/')) {
      const c = this.connus.get(rel);
      if (rel.startsWith(`${nom}/stems/`)) {
        this.FS.mkdirTree(`${RACINE}/${nom}/stems`);
        if (!c) {
          const f = await fh.getFile();
          this.connus.set(rel, { mtime: f.lastModified, taille: f.size, mem: false });
        }
      } else if (!c?.mem) { this.etape = 'lit ' + rel; await this.litOpfs(rel, fh); }
    }
    this.FS.utime(`${RACINE}/${nom}`, +dateDossier, +dateDossier);
    this.charges.add(nom);
  }

  // Le projet ident et sa famille, lisibles par Python.
  assure(ident) {
    return this.exclusif(async () => {
      this.etape = "assure";
      if (!ID.test(ident)) return;
      const racine = this.racineDe(ident);
      for (const n of this.famille(racine)) if (!this.charges.has(n)) await this.chargeProjet(n);
      this.familles = [racine, ...this.familles.filter((x) => x !== racine)];
      for (const vieille of this.familles.splice(FAMILLES_EN_MEMOIRE)) this.evince(vieille, '/pistes/');
    });
  }

  // Retire de la mémoire les fichiers d'un sous-dossier (gardés dans l'OPFS) ; le projet se recharge au besoin.
  evince(racine, sous) {
    for (const n of this.famille(racine)) {
      for (const [rel, c] of this.connus) {
        if (c.mem && rel.startsWith(n + sous)) {
          try { this.FS.unlink(`${RACINE}/${rel}`); } catch { /* déjà parti */ }
          c.mem = false;
        }
      }
      if (sous === '/pistes/') this.charges.delete(n);
    }
  }

  chargeStems(ident) {
    return this.exclusif(async () => {
      this.etape = "chargeStems";
      for (const [rel, c] of this.connus) {
        if (!c.mem && rel.startsWith(`${ident}/stems/`)) {
          await this.litOpfs(rel, await (await this.poignee(parent(rel))).getFileHandle(rel.split('/').pop()));
        }
      }
    });
  }

  // Une seule ligne chantée (mixage sur iPhone, site_web._lit_ligne), puis toutes hors de la mémoire.
  chargeStem(ident, nom) {
    return this.exclusif(async () => {
      this.etape = 'chargeStem';
      const h = await (await this.poignee(`${ident}/stems`)).getFileHandle(nom);
      await this.litOpfs(`${ident}/stems/${nom}`, h);
    });
  }

  oublieStems(ident) {
    return this.exclusif(async () => { this.etape = 'oublieStems'; this.evince(ident, '/stems/'); });
  }

  // Phrases gardées pendant un chant sur iPhone (site_web, PHRASE) : plus utiles une fois la génération finie ou arrêtée.
  effacePhrases(ident) {
    return this.exclusif(async () => {
      this.etape = 'effacePhrases';
      let h;
      try { h = await this.poignee(`${ident}/stems`); } catch { return; }
      const noms = [];
      for await (const n of h.keys()) if (n.startsWith('phrase-')) noms.push(n);
      for (const n of noms) {
        const rel = `${ident}/stems/${n}`;
        try { this.FS.unlink(`${RACINE}/${rel}`); } catch { /* hors de la mémoire */ }
        this.connus.delete(rel);
        try { await h.removeEntry(n); } catch { /* déjà partie */ }
      }
    });
  }

  async stemsFinis(ident) {
    await this.synchronise();
    return this.exclusif(async () => {
      this.etape = "stemsFinis"; this.evince(ident, '/stems/'); this.charges.add(ident); });
  }

  // Ce qui a changé dans Pyodide depuis la dernière fois, écrit dans l'OPFS.
  // Une synchronisation encore en file, pas commencée, sert à tous ceux qui en demandent une : elle verra leurs
  // fichiers. Sans cela, pendant une lecture de scan (homr occupe le Worker, une synchronisation dure plus que les 3 s
  // du minuteur de travail_site.mjs), la file grossissait sans fin et les requêtes de la page (api.charge ->
  // assure) attendaient derrière elle plus de 5 min : lecture « bloquée » 7 passes sur 10 (scans_site.mjs).
  synchronise() {
    if (this.prochaine) return this.prochaine;
    const p = this.exclusif(async () => {
      this.prochaine = null;
      this.etape = 'synchronise';
      const FS = this.FS;
      const vus = new Map();
      const dossiers = new Set();
      const parcours = (rel) => {
        for (const n of FS.readdir(`${RACINE}/${rel}`)) {
          if (n === '.' || n === '..') continue;
          const r = rel ? `${rel}/${n}` : n;
          const st = FS.lstat(`${RACINE}/${r}`);
          if (FS.isDir(st.mode)) { dossiers.add(r); parcours(r); } else if (FS.isFile(st.mode)) vus.set(r, st);
        }
      };
      parcours('');
      // écritures
      for (const [rel, st] of vus) {
        const c = this.connus.get(rel);
        const mtime = +st.mtime;
        let change = !c || !c.mem || c.mtime !== mtime || c.taille !== st.size;
        let octets = null;
        if (!change && petit(rel, st.size)) {
          try { octets = FS.readFile(`${RACINE}/${rel}`); } catch { continue; }
          change = this.petits.get(rel) !== empreinte(octets);
        }
        if (!change) continue;
        try {
          octets ??= FS.readFile(`${RACINE}/${rel}`);
        } catch (e) {
          // effacé par une tâche de Python pendant cette synchronisation : la suivante le verra
          console.warn('synchronise : illisible', rel, e?.errno ?? e);
          continue;
        }
        this.etape = 'écrit ' + rel;
        const d = await this.poignee(parent(rel), true);
        for (let p = parent(rel); p; p = parent(p)) this.dossiersOpfs.add(p);
        if (!await ecritOpfs(d, rel.split('/').pop(), octets, rel)) continue;  // refait à la synchronisation suivante
        this.connus.set(rel, { mtime, taille: octets.length, mem: true });
        if (petit(rel, octets.length)) this.petits.set(rel, empreinte(octets));
      }
      // effacements : un fichier en mémoire disparu, ou un dossier disparu (avec ce qu'il gardait hors mémoire)
      for (const [rel, c] of [...this.connus]) {
        if (vus.has(rel) || (!c.mem && dossiers.has(parent(rel)))) continue;
        this.etape = 'efface ' + rel;
        try { await (await this.poignee(parent(rel))).removeEntry(rel.split('/').pop()); } catch { /* déjà parti */ }
        this.connus.delete(rel);
        this.petits.delete(rel);
      }
      for (const rel of [...this.dossiersOpfs].sort((a, b) => b.length - a.length)) {
        if (dossiers.has(rel)) continue;
        try { await (await this.poignee(parent(rel))).removeEntry(rel.split('/').pop(), { recursive: true }); } catch { /* déjà parti */ }
        this.dossiersOpfs.delete(rel);
        for (const k of [...this.connus.keys()]) if (k.startsWith(rel + '/')) this.connus.delete(k);
        this.charges.delete(rel);
      }
      for (const rel of dossiers) if (!rel.includes('/')) this.dossiersOpfs.add(rel);
      // dates des dossiers de projets
      const date = (r) => { try { return +FS.stat(`${RACINE}/${r}`).mtime; } catch { return this.dates[r] ?? 0; } };
      const dates = Object.fromEntries([...dossiers].filter((r) => !r.includes('/')).map((r) => [r, date(r)]));
      if (JSON.stringify(dates) !== JSON.stringify(this.dates)) {
        this.etape = 'dates';
        if (await ecritOpfs(this.racine, DATES, new TextEncoder().encode(JSON.stringify(dates)), DATES)) this.dates = dates;
      }
    }, 'synchronise');
    this.prochaine = p;
    return p;
  }

  // Place prise dans l'OPFS par un projet, ou par ces seuls sous-dossiers (octets).
  async taille(ident, ...sous) {
    await this.synchronise();
    return this.exclusif(async () => {
      this.etape = "taille";
      if (!ID.test(ident)) return 0;
      let n = 0;
      for (const rel of sous.length ? sous.map((s) => `${ident}/${s}`) : [ident]) {
        let h;
        try { h = await this.poignee(rel); } catch { continue; }
        for await (const [, fh] of this.fichiersOpfs(h, rel + '/', false)) n += (await fh.getFile()).size;
      }
      return n;
    });
  }
}
