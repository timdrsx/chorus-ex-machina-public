// Module commun du site public de Chorus ex machina, chargé par chaque page (<script type="module" src="/site/site.mjs">).
// - enregistre le service worker (/sw.js : site et modèles gardés pour marcher hors ligne) ;
// - compteur : POST /compte?e=visite à l'ouverture d'une page, POST /compte?e=pistes&n=<1..32> quand l'appli annonce
//   des pistes produites (événement « chorus:pistes ») ; rien d'autre ne part, et rien hors ligne ;
// - case « Ne pas me compter » de la page Vie privée ;
// - pret() : premier chargement de Python, du moteur et des voix, avec la taille annoncée, une progression et la reprise.
//
// Point d'entrée pour l'interface (07a) — voir site/LISEZ-MOI.md :
//   import { pret } from '/site/site.mjs';
//   await pret(document.querySelector('main'));   // rend la main quand tout est en cache (et le SW aux commandes)
//   ...
//   dispatchEvent(new CustomEvent('chorus:pistes', { detail: { n: nombreDeMp3 } }));   // après une génération
const MANIFESTE = '/site/fichiers.json';
const CLE_NE_PAS_COMPTER = 'chorus-ne-pas-compter';
let textesP = null;
let manifesteP = null;

export const textes = () => (textesP ??= fetch(`/site/textes/${document.documentElement.lang || 'fr'}.json`).then((r) => r.json()));
export const manifeste = () => (manifesteP ??= fetch(MANIFESTE).then((r) => r.json()));
const remplit = (t, v) => t.replace(/\{(\w+)\}/g, (_, k) => v[k] ?? '');

export function taille(o, T = { o: 'o', ko: 'Ko', mo: 'Mo', go: 'Go' }) {
  if (o < 1e3) return `${o} ${T.o}`;
  if (o < 1e6) return `${Math.round(o / 1e3)} ${T.ko}`;
  if (o < 1e9) return `${Math.round(o / 1e6)} ${T.mo}`;
  return `${(o / 1e9).toFixed(1).replace('.', ',')} ${T.go}`;
}

// ---- compteur (totaux seulement : voir site/functions/compte.js) ----
const neComptePas = () => {
  try { if (localStorage.getItem(CLE_NE_PAS_COMPTER) === '1') return true; } catch { /* stockage refusé */ }
  return navigator.globalPrivacyControl === true;
};

export async function compte(e, n = 1) {
  if (!navigator.onLine || neComptePas()) return;
  let m;
  try { m = await manifeste(); } catch { return; }
  if (!m.compteur) return;
  const p = new URLSearchParams({ e });
  if (e === 'pistes') p.set('n', String(Math.min(32, Math.max(1, Math.round(n)))));
  // sans corps, sans cookie (credentials: 'omit'), sans référent : seuls le nom de l'événement et le nombre partent
  fetch('/compte?' + p, { method: 'POST', credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer',
                          keepalive: true }).catch(() => {});
}

addEventListener('chorus:pistes', (ev) => compte('pistes', Number(ev.detail?.n) || 1));

async function caseNePasCompter() {
  const c = document.getElementById('ne-pas-compter');
  if (!c) return;
  const T = (await textes()).js;
  try { c.checked = localStorage.getItem(CLE_NE_PAS_COMPTER) === '1'; } catch { c.disabled = true; }
  if (navigator.globalPrivacyControl === true) {
    c.checked = true;
    c.disabled = true;
    document.getElementById('ne-pas-compter-texte').textContent = T.compte_gpc;
  }
  c.onchange = () => {
    try {
      if (c.checked) localStorage.setItem(CLE_NE_PAS_COMPTER, '1');
      else localStorage.removeItem(CLE_NE_PAS_COMPTER);
    } catch { /* stockage refusé */ }
  };
}

// ---- service worker ----
function bandeau(texte, bouton, action) {
  const d = document.createElement('div');
  d.className = 'bandeau-site';
  d.setAttribute('role', 'status');
  d.append(Object.assign(document.createElement('span'), { textContent: texte }));
  if (bouton) d.append(Object.assign(document.createElement('button'), { textContent: bouton, className: 'mini principal', onclick: action }));
  document.body.append(d);
  return d;
}

// Passe à la version en attente, puis recharge. Chrome ne laisse la place au nouveau service worker qu'une fois finies
// les requêtes de l'ancien : une requête /api/ restée sans réponse (page fermée pendant le démarrage du moteur) le retient
// jusqu'à 5 minutes, sans rien montrer. Au bout de 3 s, on retire donc l'enregistrement : la page rechargée vient du
// réseau et réinstalle la dernière version. Les caches (voix, modèles, partitions) ne sont pas touchés.
function metAJour(reg) {
  window.__chorusRechargeAuChangement = true;
  try { sessionStorage.setItem('chorus-maj', String(Date.now())); } catch { /* stockage refusé */ }
  if (reg.waiting) reg.waiting.postMessage('activer');  // la dernière installée, pas celle du premier bandeau
  else location.reload();  // déjà activée depuis un autre onglet
  setTimeout(async () => {
    if (navigator.onLine) await reg.unregister().catch(() => {});
    location.reload();
  }, 3000);
}

let bandeauMaj = null;
async function proposeMaj(reg) {
  const T = (await textes()).js;
  if (bandeauMaj) return;  // plusieurs versions publiées de suite : un seul bandeau
  bandeauMaj = bandeau(T.maj_dispo, T.maj_bouton, (ev) => {
    ev.currentTarget.disabled = true;
    ev.currentTarget.textContent = T.maj_encours;
    metAJour(reg);
  });
}

// Moteur en marche dans un autre onglet du site (verrou de navigateur/site/api.js) : un calcul peut être en cours.
async function autreOngletOccupe() {
  try { return (await navigator.locks.query()).held.some((v) => v.name === 'chorus-moteur'); } catch { return true; }
}
const majRecente = () => {
  try { return Date.now() - Number(sessionStorage.getItem('chorus-maj') || 0) < 60_000; } catch { return true; }
};

let enregistrement = null;
export const enregistre = () => (enregistrement ??= enregistreUneFois());
async function enregistreUneFois() {
  if (!('serviceWorker' in navigator)) return null;
  const reg = await navigator.serviceWorker.register('/sw.js', { scope: '/', updateViaCache: 'none' });
  // nouvelle version installée pendant qu'une ancienne tient la page : on propose de recharger (pas d'arrêt d'un
  // calcul en cours sans le demander)
  reg.addEventListener('updatefound', () => {
    const w = reg.installing;
    w?.addEventListener('statechange', () => {
      if (w.state === 'installed' && navigator.serviceWorker.controller) proposeMaj(reg);
    });
  });
  let recharge = false;
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (recharge || !window.__chorusRechargeAuChangement) return;
    recharge = true;
    location.reload();
  });
  if (reg.waiting && navigator.serviceWorker.controller) {
    // version déjà prête à l'ouverture : rien n'est encore commencé dans cette page (le moteur attend cette fonction),
    // on y passe tout de suite ; une seule fois par minute, pour ne jamais recharger en boucle
    if (!majRecente() && !(await autreOngletOccupe())) {
      metAJour(reg);
      await new Promise(() => {});  // la page se recharge
    }
    proposeMaj(reg);
  }
  return reg;
}

// Attend que le service worker tienne la page (il sert les listes de dossiers et réassemble les gros fichiers).
async function auxCommandes() {
  const reg = await navigator.serviceWorker.ready;
  if (navigator.serviceWorker.controller) return;
  const change = new Promise((ok) => navigator.serviceWorker.addEventListener('controllerchange', ok, { once: true }));
  reg.active.postMessage('prendre');  // rechargement forcé (Maj+F5) : la page n'est pas tenue, le SW la reprend
  await change;
}

// ---- premier chargement ----
async function enCache(f, m) {
  const c = await caches.open(f.modele ? m.cacheModeles : m.cacheLourd);
  const r = await c.match(f.url);
  return r?.headers.get('x-empreinte') === f.empreinte;
}

// Fichiers lourds encore absents du cache, avec leurs morceaux déjà gardés (reprise après une coupure).
export async function reste() {
  const m = await manifeste();
  const manquants = [];
  const morceaux = await caches.open(m.cacheMorceaux);
  let octets = 0;
  for (const f of m.lourds) {
    if (await enCache(f, m)) continue;
    let r = f.taille;
    for (const x of f.morceaux ?? []) if (await morceaux.match(x.url)) r -= x.taille;
    manquants.push(f);
    octets += r;
  }
  return { manquants, octets, total: m.taille_lourds + m.taille_coquille };
}

// Lit une réponse en entier (le SW la met en cache en même temps), en comptant les octets.
async function tire(url, avance) {
  const r = await fetch(url, { cache: 'no-store' });
  if (!r.ok) throw new Error(`${url} : ${r.status}`);
  const lecteur = r.body.getReader();
  for (;;) {
    const { done, value } = await lecteur.read();
    if (done) return;
    avance(value.length);
  }
}

async function telecharge(manquants, avance) {
  const m = await manifeste();
  const morceaux = await caches.open(m.cacheMorceaux);
  for (const f of manquants) {
    if (f.morceaux) {
      for (const x of f.morceaux) if (!(await morceaux.match(x.url))) await tire(x.url, avance);
      await tire(f.url, () => {});  // le SW recolle les morceaux et range le fichier entier
    } else {
      await tire(f.url, avance);
    }
  }
}

// Range dans son cache un fichier que le SW n'a pas gardé ; faux si le stockage du navigateur est plein. Le SW range
// chaque fichier pendant que la page le lit, et un échec y passe inaperçu : sans ce contrôle, pret() retéléchargeait
// sans fin les mêmes fichiers (« 97 Mo sur 417 Ko »).
async function garde(f, m) {
  for (let k = 0; k < 10; k++) {  // le SW finit d'écrire
    if (await enCache(f, m)) return true;
    await new Promise((ok) => setTimeout(ok, 100));
  }
  try {
    const r = await fetch(f.url, { cache: 'no-store' });
    if (!r.ok) throw new Error(`${f.url} : ${r.status}`);
    const h = new Headers(r.headers);
    h.set('x-empreinte', f.empreinte);
    const b = await r.blob();
    await (await caches.open(f.modele ? m.cacheModeles : m.cacheLourd)).put(f.url, new Response(b, { headers: h }));
    return true;
  } catch (e) {
    if (e.name === 'QuotaExceededError') return false;
    throw e;
  }
}
const SANS_GARDER = 20e6;  // octets redemandés au réseau à chaque ouverture, au plus, quand le stockage est plein

// Rend la main quand le site peut chanter : SW aux commandes, fichiers lourds en cache. Montre au besoin, dans
// `hote`, la taille à télécharger, un bouton, la progression, et reprend tout seul après une coupure.
// auto : lance le téléchargement sans attendre le bouton (essais automatiques : ?auto=1).
export async function pret(hote = document.querySelector('main'), { auto = new URLSearchParams(location.search).has('auto') } = {}) {
  const T = await textes();
  const J = T.js;
  const t = (o) => taille(o, T.octets);
  if (!('serviceWorker' in navigator) || !window.caches) {
    hote.prepend(Object.assign(document.createElement('p'), { className: 'carte', textContent: J.sans_sw }));
    return { horsLigne: false };
  }
  await enregistre().catch(() => null);
  await auxCommandes();
  let { manquants, octets, total } = await reste();
  if (!manquants.length) return { horsLigne: true };

  const carte = document.createElement('section');
  carte.className = 'carte prep-site';
  carte.innerHTML = '<h2></h2><p class="prep-texte"></p><p class="prep-conseil doux petit"></p>'
    + '<div class="barre-prog" role="progressbar" aria-valuemin="0" aria-valuemax="100" hidden><div></div></div>'
    + '<p class="prep-etat doux" role="status" hidden></p><div class="actions"><button class="principal"></button></div>'
    + '<details class="doux petit"><summary></summary><p class="prep-place"></p></details>';
  // une partie déjà là (installation interrompue, ou nouvelle version du site) : on le dit au lieu de tout réannoncer ;
  // la page elle-même en charge déjà un peu (graveur de partition), d'où les 90 %
  const entame = octets < 0.9 * (await manifeste()).taille_lourds;
  carte.querySelector('h2').textContent = entame ? J.prep_titre_reste : J.prep_titre;
  carte.querySelector('.prep-texte').textContent = remplit(entame ? J.prep_reste : J.prep_texte, { reste: t(octets), taille: t(total) });
  const mobile = navigator.userAgentData?.mobile ?? /Android|iPhone|iPad|Mobile/.test(navigator.userAgent);
  carte.querySelector('.prep-conseil').textContent = mobile ? J.prep_mobile : window.chorusSite?.chromeOuEdge ? '' : J.non_pris_en_charge;
  carte.querySelector('summary').textContent = J.prep_details;
  const bouton = carte.querySelector('button');
  bouton.textContent = remplit(entame ? J.prep_bouton_reste : J.prep_bouton, { reste: t(octets) });
  const etat = carte.querySelector('.prep-etat');
  const barre = carte.querySelector('.barre-prog > div');
  hote.prepend(carte);
  const est = await navigator.storage?.estimate?.().catch(() => null);
  if (est?.quota) carte.querySelector('.prep-place').textContent = remplit(J.prep_place, { libre: t(est.quota - est.usage), taille: t(total) });

  if (!auto) await new Promise((ok) => { bouton.onclick = ok; });
  bouton.disabled = true;
  bouton.parentElement.hidden = true;
  carte.querySelector('h2').textContent = J.prep_titre_encours;
  carte.querySelector('.prep-texte').textContent = J.prep_attends;
  etat.hidden = barre.parentElement.hidden = false;
  // stockage persistant : demandé au moment où la personne choisit de télécharger
  const persiste = await navigator.storage?.persist?.().catch(() => false);
  carte.querySelector('.prep-place').textContent += ' ' + (persiste ? J.prep_persiste_oui : J.prep_persiste_non);

  const aFaire = octets, debut = Date.now();
  let fait = 0;
  const avance = (n) => {
    fait += n;
    const pc = Math.min(100, Math.floor((100 * fait) / Math.max(1, aFaire)));
    barre.style.width = pc + '%';
    barre.parentElement.setAttribute('aria-valuenow', pc);
    // temps restant : après cinq secondes, quand la vitesse de la connexion se voit
    const s = (Date.now() - debut) / 1000, min = Math.ceil((aFaire - fait) * s / Math.max(1, fait) / 60);
    etat.textContent = remplit(J.prep_encours, { fait: t(fait), reste: t(aFaire), pc }) + (s > 5 && fait < aFaire ? remplit(min > 1 ? J.prep_temps : J.prep_temps_court, { min }) : '');
  };
  avance(0);
  for (let essai = 0; ; essai++) {
    try {
      await telecharge(manquants, avance);
      const m = await manifeste();
      const perdus = [];
      for (const f of manquants) {
        if (!(perdus.length ? await enCache(f, m) : await garde(f, m))) perdus.push(f);
      }
      if (perdus.length) {
        const o = perdus.reduce((s, f) => s + f.taille, 0);
        carte.remove();
        if (o > SANS_GARDER) throw Object.assign(new Error(remplit(J.prep_plein, { taille: t(o) })), { plein: true });
        const b = bandeau(J.stockage_plein, J.stockage_plein_bouton, () => b.remove());
        return { horsLigne: false, plein: true };
      }
      ({ manquants } = await reste());
      if (!manquants.length) break;
    } catch (e) {
      if (e.plein) throw e;
      const est = await navigator.storage?.estimate?.().catch(() => null);
      const { octets: o } = await reste();
      if (est?.quota && est.quota - est.usage < o) { carte.remove(); throw new Error(remplit(J.prep_plein, { taille: t(o) })); }
      if (essai >= 30) { carte.remove(); throw new Error(remplit(J.prep_erreur, { erreur: e.message ?? e })); }
      const s = Math.min(30, 2 ** Math.min(essai, 5));
      etat.textContent = remplit(J.prep_coupe, { s });
      await new Promise((ok) => setTimeout(ok, s * 1000));
      ({ manquants, octets } = await reste());
      fait = aFaire - octets;
    }
  }
  etat.textContent = J.prep_fini;
  carte.remove();
  return { horsLigne: true, telecharge: aFaire };
}

// ---- à l'ouverture de chaque page ----
const nav = navigator.userAgentData;
window.chorusSite = { compte, pret, reste, taille, chromeOuEdge: !!nav?.brands?.some((b) => /Chrome|Edge/.test(b.brand)) && !nav.mobile };
if (document.readyState === 'loading') await new Promise((ok) => addEventListener('DOMContentLoaded', ok, { once: true }));
caseNePasCompter();
if (!document.body.dataset.sansEnregistrement) enregistre().catch(() => {});
compte('visite');
