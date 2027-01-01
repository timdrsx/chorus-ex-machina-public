'use strict';
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const vue = () => $('#vue');

// messages d'erreur : toujours en français simple, jamais un code ou un message technique du navigateur
const SANS_REPONSE = "L'appli ne répond pas : vérifie qu'elle est toujours lancée (fenêtre « Chorus ex machina » ouverte), puis réessaie.";
const PAR_CODE = {
  400: "L'appli a refusé cette demande. Vérifie ce que tu as saisi ou choisi, puis réessaie.",
  403: "Cette action n'est pas permise.",
  404: "Ce qui est demandé n'existe plus (partition supprimée ?). Retourne à l'accueil.",
  409: 'Un calcul est déjà en cours pour cette partition : attends qu\'il se termine.',
  413: 'Le fichier est trop lourd pour être envoyé.',
  422: "La demande envoyée à l'appli est incomplète. Recharge la page (F5) et réessaie.",
  500: "L'appli a rencontré un problème inattendu. Réessaie ; si cela recommence, relance l'appli.",
};
async function message(r) {
  let j = null;
  try { j = await r.json(); } catch { /* réponse sans JSON */ }
  // sans message du serveur : texte du code, ou d'une demande refusée (4xx) plutôt que d'une panne (5xx)
  const e = new Error(j && typeof j.detail === 'string' ? j.detail : PAR_CODE[r.status] || PAR_CODE[r.status < 500 ? 400 : 500]);
  e.status = r.status;
  e.detail = j && (j.detail_technique || (typeof j.detail !== 'string' && j.detail ? JSON.stringify(j.detail) : null));
  return e;
}
async function appel(u, options) {
  let r;
  try { r = await fetch(u, options); } catch { throw Object.assign(new Error(SANS_REPONSE), { status: 0 }); }
  if (!r.ok) throw await message(r);
  return r;
}
const api = {
  async get(u) { return (await appel(u)).json(); },
  async texte(u) { return (await appel(u)).text(); },
  async envoie(method, u, body) {
    return (await appel(u, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })).json();
  },
  async fichier(u, f) {
    const fd = new FormData(); fd.append('fichier', f);
    return (await appel(u, { method: 'POST', body: fd })).json();
  },
};

let toastT;
function toast(t, erreur = false) {
  const el = $('#toast'); el.textContent = t; el.classList.add('vu'); el.classList.toggle('t-erreur', erreur);
  clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove('vu'), erreur ? 7000 : 2200);
}
// filet de sécurité : une action qui échoue sans être prise en charge s'affiche quand même, en clair
window.addEventListener('unhandledrejection', e => { toast(e.reason?.message || PAR_CODE[500], true); });

// message d'erreur, avec le détail technique replié (utile pour signaler un problème)
const blocErreur = (msg, detail) => `<p class="erreur">${esc(msg)}</p>${detail ? `<details class="petit doux"><summary>Détail technique (pour signaler le problème)</summary><pre class="technique">${esc(detail)}</pre></details>` : ''}`;

const NOTES = ['Do', 'Do♯', 'Ré', 'Mi♭', 'Mi', 'Fa', 'Fa♯', 'Sol', 'La♭', 'La', 'Si♭', 'Si'];
const nomNote = m => m == null ? '–' : NOTES[((m % 12) + 12) % 12] + (Math.floor(m / 12) - 1);
const CONFORT = { albus: [38, 67], llane: [55, 81] };
const LANGUES = { la: 'Latin', en: 'Anglais', fr: 'Français', de: 'Allemand', it: 'Italien', es: 'Espagnol' };
const ACCENTS = { natif: 'Naturel (celui de la langue)', fr: 'Accent français', it: 'Accent italien', de: 'Accent allemand', es: 'Accent espagnol', en: 'Accent anglais', ja: 'Accent japonais', zh: 'Accent chinois (pour rire)' };

const etat = { id: null, P: null, etape: 1 };
// le site (navigateur/site/api.js) : moteur dans la page, sans MuseScore ; absent dans l'appli locale
const SITE = window.CHORUS_SITE || null;
const FORMATS = SITE?.formats || '.pdf,.mscz,.mscx,.musicxml,.xml,.mxl,.png,.jpg,.jpeg,.tif,.tiff';
const FORMATS_CORRIGE = SITE?.formatsCorrige || '.musicxml,.xml,.mxl,.mscz';
// téléphone : l'éditeur ne s'ouvre pas de lui-même en plein écran, les réglages secondaires sont repliés
const petitEcran = () => matchMedia('(max-width: 720px)').matches;
const mo = n => `${(n / 1e6).toLocaleString('fr', { maximumFractionDigits: n < 1e7 ? 1 : 0 })} Mo`;
// la même en Ko ou en Go quand il le faut (une partition sans pistes pèse souvent moins d'un Mo)
const octets = n => !n ? '0 Ko' : n < 1e6 ? `${Math.max(1, Math.round(n / 1e3))} Ko` : n < 1e9 ? mo(n) : `${(n / 1e9).toLocaleString('fr', { maximumFractionDigits: 1 })} Go`;

// --- navigation ---------------------------------------------------------------------

window.addEventListener('hashchange', route);
// boutons « ← Réglages », « Déposer un autre fichier »… : par délégation, sans onclick="…" écrit dans le HTML, que la
// politique de sécurité du site public (CSP sans 'unsafe-inline', chantier 07b) bloque
document.addEventListener('click', e => {
  const b = e.target.closest?.('[data-va]');
  if (b) return va(+b.dataset.va);
  if (e.target.closest?.('[data-route]')) route();
});
document.addEventListener('DOMContentLoaded', route);

// --- site : premier chargement et démarrage du moteur ---------------------------------
// Rien ne peut être déposé ni ouvert avant que le moteur de la page soit prêt : le champ de dépôt n'existe pas encore.
// #preparation reçoit la carte d'installation de site/web/site.mjs (pret()) ; le même élément est remis à chaque vue.
const PREPARATION = $('#preparation');
let sitePret = !SITE, sitePanne = null;
// sans service worker (navigation privée de certains navigateurs), api.js s'arrête avant de poser « pret »
if (SITE) (SITE.pret || Promise.reject(new Error('Ce navigateur ne permet pas au site de fonctionner. Ouvre-le dans Chrome ou Edge, hors navigation privée.')))
  .then(() => { sitePret = true; }, e => { sitePanne = e; }).then(() => route());

function vuePreparation() {
  document.body.classList.add('en-preparation');
  vue().innerHTML = `${enTeteAccueil()}<div id="place-preparation"></div>${sitePanne
    ? `<div class="carte" role="alert"><h2>Le site n'a pas pu démarrer</h2>${blocErreur(sitePanne.message)}<div class="actions"><button class="principal" id="recharge">Réessayer</button></div></div>`
    : `<div class="depot attente" role="status"><div class="spinner"></div><div class="grand">Le site se prépare…</div>
      <div class="doux">Encore quelques secondes, et tu pourras ${etat.id ? 'retrouver ta partition' : 'choisir ta partition'}.</div></div>`}`;
  if (!sitePanne) $('#place-preparation').replaceWith(PREPARATION);
  else $('#recharge').onclick = () => location.reload();
}

function va(etape, id = etat.id) { location.hash = `#/p/${id}/${etape}`; }

function majNav() {
  const nav = $('#etapes');
  nav.hidden = !etat.id || !sitePret;
  $$('a', nav).forEach(a => {
    const n = +a.dataset.etape;
    a.classList.toggle('actif', n === etat.etape);
    a.classList.toggle('faite', n < etat.etape);
    if (n === etat.etape) a.setAttribute('aria-current', 'step'); else a.removeAttribute('aria-current');
    a.href = +a.dataset.etape === 1 ? '#/' : `#/p/${etat.id}/${a.dataset.etape}`;
  });
}

let sondage = null;
let vueMontree = null;  // partition et étape affichées : on repart du haut de la page quand elles changent
let repetition = null;  // lecteur de répétition ouvert à l'étape 4 (repetition.js)
function arreteTout() { arreteLecture(); repetition?.quitte(); repetition = null; clearTimeout(sondage); sondage = null; }

let structureEnAttente = null;  // pupitres changés à l'étape 2, pas encore appliqués : envoyés avant de quitter l'écran

async function route() {
  arreteTout();
  const envoie = structureEnAttente;
  structureEnAttente = null;
  if (envoie) try { await envoie(); } catch (e) { if (e.status !== 404) toast(e.message, true); }  // 404 : projet supprimé
  document.body.classList.remove('atelier-ouvert', 'en-preparation');
  if (vueMontree !== location.hash) { vueMontree = location.hash; scrollTo(0, 0); }
  // identifiant de projet : lettres accentuées comprises (« …-Église »), parfois encodées par le navigateur
  const m = location.hash.match(/^#\/p\/([^/]+)\/(\d)/);
  if (!m) { ecran?.garde(false); etat.id = null; etat.etape = 1; majNav(); return !sitePret ? vuePreparation() : location.hash === '#/place' ? vuePlace() : vueAccueil(); }
  try { etat.id = decodeURIComponent(m[1]); } catch { etat.id = m[1]; }
  etat.etape = +m[2];
  majNav();
  if (!sitePret) return vuePreparation();
  const enLecture = etat.P?.id === etat.id && etat.P?.statut === 'lecture';
  try { etat.P = await api.get(`/api/projets/${etat.id}`); }
  catch (e) {
    // pendant une lecture, une coupure passagère (appli occupée, relancée) ne doit pas arrêter le suivi
    const reessai = enLecture && e.status !== 404;
    vue().innerHTML = `<div class="carte">${blocErreur(e.message, e.detail)}${reessai ? '<p class="doux petit">Nouvel essai dans quelques secondes…</p>' : ''}<div class="actions"><a class="bouton" href="#/">Retour à l'accueil</a></div></div>`;
    if (reessai) sondage = setTimeout(route, 3000);
    return;
  }
  if (etat.P.statut !== 'lecture') ecran?.garde(false);
  if (etat.P.statut !== 'pret') return vueLecture();
  ({ 1: vueAccueil, 2: vueVerif, 3: vueReglages, 4: vuePistes }[etat.etape] || vueVerif)();
}

// --- étape 1 : dépôt ------------------------------------------------------------------

const enTeteAccueil = () => `
    <h1 class="titre-accueil">Pistes de répétition chantées</h1>
    <p class="doux">Donne la partition de ton chœur : chaque pupitre est chanté par une voix de synthèse, avec les paroles.</p>`;

async function vueAccueil() {
  const tactile = matchMedia('(pointer: coarse)').matches;
  vue().innerHTML = `${enTeteAccueil()}
    <label class="depot" id="depot">
      <input type="file" id="fichier" accept="${FORMATS}" hidden>
      <svg class="depot-icone" viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M28 5H13a4 4 0 0 0-4 4v30a4 4 0 0 0 4 4h22a4 4 0 0 0 4-4V16z"/><path d="M28 5v11h11"/><path d="M21 34V23l9-2v11"/><ellipse cx="18.5" cy="34" rx="2.6" ry="2" fill="currentColor"/><ellipse cx="27.5" cy="32" rx="2.6" ry="2" fill="currentColor"/></svg>
      <div class="grand">${tactile ? 'Ta partition' : 'Dépose ta partition ici'}</div>
      <span class="bouton principal depot-bouton">Choisir un fichier</span>
      <p class="petit doux">${esc(SITE?.conseilFormats || 'Le plus fiable : le fichier MuseScore (.mscz) ou MusicXML. Un PDF exporté par un logiciel de musique est lu exactement ; un scan ou une photo passe par la reconnaissance optique.')}</p>
      ${SITE ? `<p class="petit doux">${esc(SITE.calculLocal)}</p>` : ''}
    </label>
    <div class="actions"><label class="bouton mini" title="Un projet enregistré (fichier .chorus) : partition, corrections et réglages, sans les pistes">Ouvrir un projet enregistré<input type="file" id="ouvrir" accept=".chorus,.zip" hidden></label><span class="petit doux" id="place"></span></div>
    <div class="carte" id="recentes" style="margin-top:1.2rem"><h2>Partitions récentes</h2><div class="liste-projets" id="liste"><div class="spinner"></div></div></div>`;
  const depot = $('#depot'), input = $('#fichier');
  input.onchange = () => input.files[0] && envoie(input.files[0]);
  depot.ondragover = e => { e.preventDefault(); depot.classList.add('survol'); };
  depot.ondragleave = () => depot.classList.remove('survol');
  depot.ondrop = e => { e.preventDefault(); depot.classList.remove('survol'); e.dataTransfer.files[0] && envoie(e.dataTransfer.files[0]); };
  $('#ouvrir').onchange = e => e.target.files[0] && envoie(e.target.files[0], '/api/projets/ouvrir');
  // la page a pu changer pendant l'attente (alerte d'un scan déposé tout de suite) : on n'écrit que dans ses éléments
  const place = $('#place'), boite = $('#liste');
  api.get('/api/place').then(r => { if (r.total && place.isConnected) place.innerHTML = `Partitions gardées : ${octets(r.total)} · <a href="#/place">Gérer la place</a>`; }).catch(() => {});
  let liste;
  try { liste = await api.get('/api/projets'); } catch (e) { if (boite.isConnected) boite.innerHTML = blocErreur(e.message); return; }
  if (!boite.isConnected) return;
  $('#recentes').hidden = !liste.length;
  // les parties (Kyrie, Gloria… d'une messe) viennent juste sous leur partition, dans l'ordre
  const ids = new Set(liste.map(p => p.id));
  const enfants = {};
  liste.filter(p => p.parent && ids.has(p.parent)).forEach(p => (enfants[p.parent] ||= []).push(p));
  Object.values(enfants).forEach(l => l.sort((a, b) => a.id.localeCompare(b.id, 'fr', { numeric: true })));
  const ordre = liste.filter(p => !p.parent || !ids.has(p.parent)).flatMap(p => [p, ...(enfants[p.id] || [])]);
  boite.innerHTML = ordre.length ? ordre.map(p => `
    <a data-id="${esc(p.id)}" href="#/p/${p.id}/${p.statut === 'pret' ? 2 : 1}" class="${p.parent && ids.has(p.parent) ? 'partie' : ''}"><span>${esc(p.titre)} ${p.parent ? '' : `<span class="petit doux">${esc(p.fichier)}</span>`} <span class="gen-etat"></span></span>
    <span class="petit doux">${p.parent ? '' : esc(p.cree)} ${p.statut === 'erreur' ? '<span class="pastille attention">illisible</span>' : ''}</span></a>`).join('') : '';
  if (ordre.length) suisGenerations(boite);
}

// Accueil : les générations en cours, à côté du nom de leur partition ; le lien mène alors droit aux pistes. Une
// génération qui finit pendant que la page est affichée le dit aussi (celles d'avant, non : rien de neuf à signaler).
function etiquetteGeneration(t, suivie) {
  if (t?.etat === 'en cours') return { texte: t.annule ? 'arrêt en cours' : t.attente ? 'en attente de son tour' : t.fait >= 1 ? 'assemblage des pistes' : `génération en cours · ${Math.floor(t.fait * 100)} %`, classe: 'encours' };
  if (suivie && t?.etat === 'fini') return { texte: 'pistes prêtes', classe: 'ok' };
  if (suivie && t?.etat === 'erreur') return { texte: 'génération échouée', classe: 'attention' };
  return null;
}
async function suisGenerations(boite) {
  const suivies = new Set();
  const pas = async () => {
    let r = null;
    try { r = await api.get('/api/travaux'); } catch { /* coupure passagère : on garde l'affichage */ }
    if (!boite.isConnected) return;
    if (r) for (const a of $$('a[data-id]', boite)) {
      const { id } = a.dataset, t = r[id];
      if (t?.etat === 'en cours') suivies.add(id);
      const e = etiquetteGeneration(t, suivies.has(id)), el = $('.gen-etat', a);
      if (el.textContent !== (e?.texte || '')) {
        el.textContent = e?.texte || '';
        el.className = `gen-etat${e ? ` pastille ${e.classe}` : ''}`;
      }
      if (e) a.setAttribute('href', `#/p/${id}/4`);
    }
    sondage = setTimeout(pas, 2000);
  };
  await pas();
}

// --- place prise sur l'appareil : chaque partition, ses pistes, suppression de plusieurs à la fois ---------------------

async function vuePlace() {
  vue().innerHTML = `<h1>Place sur l'appareil</h1><div id="pl"><div class="carte"><div class="spinner"></div><p style="text-align:center">Calcul de la place…</p></div></div>
    <div class="actions"><a class="bouton" href="#/">← Retour à l'accueil</a></div>`;
  const el = $('#pl');
  let choix = new Set();  // gardé quand une suppression échoue, pour réessayer
  const dessine = async () => {
    let r, liste, est = null;
    try {
      [r, liste] = await Promise.all([api.get('/api/place'), api.get('/api/projets')]);
      if (SITE) est = await navigator.storage?.estimate?.().catch(() => null);
    } catch (e) { if (el.isConnected) el.innerHTML = `<div class="carte">${blocErreur(e.message, e.detail)}</div>`; return; }
    if (!el.isConnected) return;
    const ids = new Set(liste.map(p => p.id));
    const parties = {};
    liste.forEach(p => { if (p.parent) parties[p.parent] = (parties[p.parent] || 0) + 1; });
    const lignes = liste.filter(p => !p.parent || !ids.has(p.parent))
      .map(p => ({ ...p, taille: r.projets[p.id] || 0, pistes: r.pistes[p.id] || 0, parties: parties[p.id] || 0 })).sort((a, b) => b.taille - a.taille);
    choix = new Set(lignes.filter(p => choix.has(p.id)).map(p => p.id));
    const max = Math.max(1, ...lignes.map(p => p.taille));
    const site = est?.usage ? Math.max(0, est.usage - r.total) : 0;
    const libre = est?.quota ? Math.max(0, est.quota - est.usage) : 0;
    el.innerHTML = `<div class="carte"><p style="margin:0"><b>Partitions : ${octets(r.total)}</b>${site ? ` · Voix et fichiers du site : environ ${octets(site)}` : ''}${libre ? ` · Encore disponible : environ ${octets(libre)}` : ''}</p>
      <p class="petit doux" style="margin:.4rem 0 0">Les pistes prennent presque toute la place. Tu peux les effacer en gardant la partition et tes corrections : il suffira de les générer à nouveau.</p></div>
      ${lignes.length ? `<div class="carte"><label class="case"><input type="checkbox" id="pl-tout"> Tout choisir</label>
      <div class="liste-place">${lignes.map(p => `<label class="place-ligne"><input type="checkbox" value="${esc(p.id)}" ${choix.has(p.id) ? 'checked' : ''}>
        <span class="place-nom">${esc(p.titre)}${p.statut === 'lecture' ? ' <span class="pastille">lecture en cours</span>' : p.statut === 'erreur' ? ' <span class="pastille attention">illisible</span>' : ''}
          <span class="petit doux">${esc([p.cree, p.parties ? `${p.parties} partie${p.parties > 1 ? 's' : ''}` : '', p.pistes ? `dont pistes ${octets(p.pistes)}` : 'sans pistes'].filter(Boolean).join(' · '))}</span></span>
        <b class="place-taille">${octets(p.taille)}</b>
        <span class="barre-prog" aria-hidden="true"><span style="width:${(p.taille / max * 100).toFixed(1)}%"></span></span></label>`).join('')}</div>
      <div class="actions"><span class="petit doux" id="pl-choix" role="status"></span><span class="espace"></span>
        <button id="pl-pistes">Effacer les pistes</button><button class="principal" id="pl-supprime">Supprimer</button></div></div>`
      : '<div class="carte"><p style="margin:0">Aucune partition gardée sur cet appareil.</p></div>'}`;
    if (!lignes.length) return;
    const cases = $$('.place-ligne input', el), tout = $('#pl-tout');
    const pris = () => lignes.filter(p => choix.has(p.id));
    const somme = (l, k) => l.reduce((s, p) => s + p[k], 0);
    const maj = () => {
      choix = new Set(cases.filter(c => c.checked).map(c => c.value));
      const l = pris(), n = l.length;
      tout.checked = n === lignes.length; tout.indeterminate = n > 0 && n < lignes.length;
      $('#pl-choix').textContent = n ? `${n} partition${n > 1 ? 's' : ''} choisie${n > 1 ? 's' : ''} : ${octets(somme(l, 'taille'))}` : 'Choisis les partitions à alléger ou à supprimer.';
      $('#pl-supprime').disabled = !n;
      $('#pl-pistes').disabled = !somme(l, 'pistes');
    };
    cases.forEach(c => { c.onchange = maj; });
    tout.onchange = () => { cases.forEach(c => { c.checked = tout.checked; }); maj(); };
    maj();
    // une partition après l'autre ; un refus (calcul en cours…) n'arrête pas les autres et reste choisi
    const fait = async (l, chemin, bilan) => {
      $$('button, input', el).forEach(b => { b.disabled = true; });
      const refus = [];
      for (const [i, p] of l.entries()) {
        if (el.isConnected) $('#pl-choix').textContent = `${i + 1} sur ${l.length} : ${p.titre}…`;
        try { await api.envoie('DELETE', chemin(p)); choix.delete(p.id); }
        catch (e) { if (e.status === 404) choix.delete(p.id); else refus.push(`« ${p.titre} » : ${e.message}`); }
      }
      toast(refus.length ? refus.join(' ') : bilan, !!refus.length);
      if (el.isConnected) await dessine();
    };
    const noms = l => l.length > 1 ? `ces ${l.length} partitions` : `« ${l[0].titre} »`;
    $('#pl-pistes').onclick = () => {
      const l = pris().filter(p => p.pistes);
      if (confirm(`Effacer les pistes de ${noms(l)} (${octets(somme(l, 'pistes'))}) ? Il faudra les générer à nouveau pour les écouter.`)) fait(l, p => `/api/projets/${p.id}/pistes`, `Pistes effacées : ${octets(somme(l, 'pistes'))} libérés`);
    };
    $('#pl-supprime').onclick = () => {
      const l = pris();
      if (confirm(`Supprimer ${noms(l)} (${octets(somme(l, 'taille'))}), avec les corrections et les pistes ? C'est définitif.${l.length > 1 ? '\n\n' + l.slice(0, 12).map(p => '– ' + p.titre).join('\n') + (l.length > 12 ? `\n… et ${l.length - 12} autres` : '') : ''}`)) fait(l, p => `/api/projets/${p.id}`, `${l.length > 1 ? 'Partitions supprimées' : 'Partition supprimée'} : ${octets(somme(l, 'taille'))} libérés`);
    };
  };
  await dessine();
}

async function envoie(f, adresse = '/api/projets') {
  vue().innerHTML = `<div class="carte"><div class="spinner"></div><p style="text-align:center">Envoi de ${esc(f.name)}…</p></div>`;
  try {
    // site : un scan est annoncé avant d'être lu (qualité, durée, téléchargement), et on peut choisir autre chose
    if (SITE && adresse === '/api/projets' && !(await alerteScan(f))) return;
    const { id } = await api.fichier(adresse, f); va(2, id);
  }
  catch (e) { vue().innerHTML = `<div class="carte"><h2>Ce fichier ne peut pas être lu</h2>${blocErreur(e.message, e.detail)}<div class="actions"><a class="bouton" href="#/" data-route>Déposer un autre fichier</a></div></div>`; }
}

// --- scans sur le site (chantier 07) : alerte de qualité avant la lecture, rappel pendant la vérification -----------
// textes dans site/textes/<langue>.json (« scans »), chargés par navigateur/site/api.js
const remplit = (t, v) => String(t ?? '').replace(/\{(\w+)\}/g, (_, k) => v[k] ?? '');
const duree = s => s < 90 ? `${Math.max(10, Math.round(s / 10) * 10)} s` : `${Math.round(s / 60)} min`;
async function textesScans() { return (await SITE?.textes)?.scans || null; }
let TS = null;  // les mêmes, une fois chargés (vues qui ne les attendent pas)
textesScans().then(t => { TS = t; }).catch(() => {});
// attente.js : vitesse de lecture mesurée sur cet appareil, écran gardé allumé pendant la lecture, la génération et l'écoute des pistes
let stockVitesse = null;
try { stockVitesse = localStorage; } catch { /* stockage refusé */ }
const suiviScan = SITE && new SuiviScan(SITE.secondesParPage || 45, stockVitesse);
const ecranAllume = new EcranAllume();
const ecran = SITE && ecranAllume;  // calculs : seulement sur le site, où ils se font dans la page

// Écran gardé allumé tant qu'un de ces enregistrements joue. Un enregistrement retiré de la page s'arrête, et le dit aussi.
function veilleEnregistrements(audios) {
  const maj = () => ecranAllume.garde(audios.some(a => !a.paused && !a.error), audios);
  for (const a of audios) for (const e of ['play', 'pause', 'ended', 'error']) a.addEventListener(e, maj);
}
if (SITE) document.addEventListener('visibilitychange', () => suiviScan.coupe(performance.now() / 1000));

// Écran gardé allumé jusqu'à la fin de la génération, même si on va voir une autre étape ou l'accueil pendant ce temps.
const generationsVeillees = new Set();
async function veilleGeneration(id) {
  if (!ecran || generationsVeillees.has(id)) return;
  generationsVeillees.add(id);
  ecran.garde(true, `génération ${id}`);
  for (let enCours = true; enCours;) {
    await new Promise(ok => setTimeout(ok, 3000));
    try { enCours = (await api.get(`/api/projets/${id}/travail`)).etat === 'en cours'; } catch (e) { enCours = e.status !== 404; }
  }
  generationsVeillees.delete(id);
  ecran.garde(false, `génération ${id}`);
}

// L'écran est demandé dès l'appui, avant toute attente : Safari le refuse sans geste récent.
async function lanceGeneration(id, avant = null, suite = false) {
  if (!suite) window.CHORUS_SITE?.nouveauChant?.(derniereEstimation?.id === id ? derniereEstimation : null);  // iPhone : les chutes d'avant sont oubliées, la carte graphique ressert
  ecran?.garde(true, 'lancement');
  try { await avant?.(); await api.envoie('POST', `/api/projets/${id}/generer`, {}); veilleGeneration(id); }
  catch (e) { toast(e.message, true); }
  ecran?.garde(false, 'lancement');
}

// Vrai si le fichier doit être lu : ce n'est pas un scan, ou la personne a choisi de le lire quand même.
async function alerteScan(f) {
  const T = await textesScans();
  if (!T || !/\.(pdf|png|jpe?g|tiff?)$/i.test(f.name)) return true;
  $('.carte p', vue()).textContent = T.examen;
  const x = await api.fichier('/api/examen', f);  // refus clair (fichier abîmé…) : levé comme pour l'envoi
  if (!x.scan) return true;
  const sp = Math.round(suiviScan.parPage);
  let reste = null;
  try { reste = (await SITE.scans?.())?.reste; } catch { reste = null; }
  vue().innerHTML = `<div class="carte alerte-scan" role="alertdialog" aria-labelledby="as-titre">
    <h2 id="as-titre">⚠ ${esc(T.titre)}</h2>
    <p><b>${esc(T.texte)}</b></p>
    <p>${esc(T.conseil)}</p>
    <p class="doux">${esc(remplit(suiviScan.mesuree ? T.duree_mesuree : T.duree, { duree: duree(x.pages * sp), pages: x.pages > 1 ? remplit(T.pages, { n: x.pages }) : T.page, secondes: sp }))}</p>
    ${reste == null ? '' : `<p class="doux">${esc(reste > 0 ? remplit(T.telechargement, { taille: mo(reste) }) : T.deja)}</p>`}
    <div class="actions"><button class="principal" id="as-lire">${esc(T.continuer)}</button><a class="bouton" href="#/" id="as-autre">${esc(T.autre)}</a></div></div>`;
  return new Promise(ok => {
    $('#as-lire').onclick = () => { vue().innerHTML = `<div class="carte"><div class="spinner"></div><p style="text-align:center">Envoi de ${esc(f.name)}…</p></div>`; ok(true); };
    $('#as-autre').onclick = e => { e.preventDefault(); ok(false); location.hash = '#/'; route(); };
  });
}

// rappel permanent sur un projet lu d'un scan (site) ; les mesures à relire ont leur propre bandeau (bandeauRelire)
async function rappelScan(P) {
  const el = $('#rappel-scan');
  const T = await textesScans();
  if (!el || !T) return;
  el.innerHTML = `<p style="margin:0"><b>⚠ ${esc(T.rappel_titre)}.</b> ${esc(T.rappel)}</p>
    <div class="actions"><button class="mini" id="rs-editeur">${esc(T.rappel_editeur)}</button></div>`;
  el.hidden = false;
}

// étape 2, et pendant la lecture (elle s'arrête alors au prochain pas) ; les parties d'une messe partent avec l'entière
async function supprimePartition(P, question, enLecture = false) {
  if (!confirm(question)) return;
  try {
    await api.envoie('DELETE', `/api/projets/${P.id}`);
    if (enLecture) toast('Lecture arrêtée, partition supprimée');
    location.hash = '#/';
  } catch (e) { toast(e.message, true); }
}

function vueLecture() {
  const P = etat.P;
  if (P.statut === 'erreur') {
    vue().innerHTML = `<div class="carte"><h2>Lecture impossible</h2>${blocErreur(P.erreur, P.erreur_detail)}
      <div class="actions"><a class="bouton" href="#/">Déposer un autre fichier</a>${P.parent ? '' : '<button id="supprimer">Supprimer</button>'}</div></div>`;
    if ($('#supprimer')) $('#supprimer').onclick = () => supprimePartition(P, `Supprimer « ${P.titre} » ?`);
    return;
  }
  const scan = SCAN(P) && !/numérique/.test(P.progres || '');
  const t = P.lecture_depuis || 0;
  // site : lecture d'un scan dans la page, page par page : temps restant estimé
  const pg = SITE && suiviScan.suit(P.id, P.progres, performance.now() / 1000);
  const enScan = SITE && TS && scan;
  if (SITE) ecran.garde(true);
  const depuis = t >= 60 ? `${Math.floor(t / 60)} min ${t % 60} s` : `${t} s`;
  vue().innerHTML = `<div class="carte"><div class="spinner"></div><p style="text-align:center">${esc(P.progres || 'Lecture de la partition…')}</p>
    <p class="doux petit" style="text-align:center">${pg && TS ? esc(remplit(suiviScan.mesuree ? TS.progression_mesuree : TS.progression, { reste: duree(pg.reste) })) : scan ? (enScan ? esc(TS.lecture) : 'Un scan demande une reconnaissance optique : compte environ 20 à 40 secondes par page.') : 'Notes, rythmes, voix, paroles, reprises.'}
    ${t >= 10 ? `<br>En cours depuis ${depuis}. ${enScan ? '' : 'Tu peux laisser cette page ouverte.'}` : ''}</p>
    ${enScan ? `<p style="text-align:center">${esc(TS.consigne)}</p>` : ''}
    ${P.parent ? '' : '<div class="actions" style="justify-content:center"><button class="mini" id="supprimer">Arrêter et supprimer</button></div>'}</div>`;
  if ($('#supprimer')) $('#supprimer').onclick = () => supprimePartition(P, `Arrêter la lecture de « ${P.titre} » et supprimer cette partition ?`, true);
  sondage = setTimeout(route, 1500);
}

// --- étape 2 : vérification et correction ---------------------------------------------

const SCAN = P => P.ext === '.pdf' || ['.png', '.jpg', '.jpeg', '.tif', '.tiff'].includes(P.ext);

async function vueVerif() {
  const P = etat.P;
  const al = P.alertes || [];
  const nCouplets = P.couplets.length;
  vue().innerHTML = `
    <h1><input type="text" id="titre" value="${esc(P.titre)}" style="font-size:1.3rem;font-weight:700;width:min(36rem,90vw)" aria-label="Titre"></h1>
    <div class="actions" style="margin-top:0"><a class="bouton mini" href="/api/projets/${P.id}/projet.chorus" download title="Un fichier .chorus : la partition, ses corrections et ses réglages (sans les pistes, qui se recalculent), à rouvrir ici ou sur un autre appareil${P.parent ? ' ; toute la partition, avec ses parties' : ''}">Enregistrer le projet</a>
      ${P.parent ? '' : '<button class="mini" id="supprimer">Supprimer la partition</button>'}</div>
    <p>
      <span class="pastille">${esc(P.source)}</span>
      <span class="pastille">${P.mesures} mesures</span>
      ${P.reprises ? '<span class="pastille ok">reprises développées</span>' : ''}
      ${P.points_orgue ? `<span class="pastille">${P.points_orgue} point${P.points_orgue > 1 ? 's' : ''} d'orgue</span>` : ''}
      <span id="pastille-doutes">${al.length ? `<span class="pastille attention">${al.length} point${al.length > 1 ? 's' : ''} à vérifier</span>` : '<span class="pastille ok">aucune anomalie détectée</span>'}</span>
      ${P.edition ? '<span class="pastille">corrigée à la main</span>' : ''}
    </p>
    <div class="a-relire attend" id="a-relire" role="status"><span class="doux">Recherche des mesures à relire…</span></div>
    ${SITE && SCAN(P) && /optique/i.test(P.source || '') ? '<div class="carte alerte-scan" id="rappel-scan" role="note" hidden></div>' : ''}
    ${P.parent ? `<div class="carte"><p style="margin:0">Partie <b>« ${esc(P.partie?.nom)} »</b> de <a href="#/p/${P.parent}/2">${esc(P.parent_titre || 'la partition entière')}</a> : elle a ses propres pistes. Le découpage se change dans la partition entière.</p></div>` : ''}
    ${!P.parent ? blocParties(P) : ''}
    ${nCouplets > 1 || P.enchainer > 1 ? `<div class="carte ligne-champs" style="align-items:center">
      <b>Couplets</b>
      <select id="enchainer">
        <option value="1" ${P.forme_couplets === 'une' ? 'selected' : ''}>${P.reprises ? 'Selon les reprises de la partition' : 'Chanter une seule fois (couplet choisi à l\'étape 3)'}</option>
        ${(P.passages_couplets || []).length ? `<option value="passage" ${P.forme_couplets === 'passage' ? 'selected' : ''}>Reprendre ${P.passages_couplets.map(x => `les mesures ${esc(x.de)} à ${esc(x.a)} ${x.n} fois`).join(', ')} (une fois par couplet)</option>` : ''}
        ${Array.from({ length: Math.max(nCouplets, P.enchainer || 1) - 1 }, (_, i) => i + 2).map(n => `<option value="${n}" ${P.enchainer === n ? 'selected' : ''}>Enchaîner toute la pièce, couplets 1 à ${n}</option>`).join('')}
      </select>
      <span class="doux petit">${nCouplets} couplets écrits sous les notes.${(P.passages_couplets || []).length ? ' Reprendre = seul le passage où les couplets sont écrits est rechanté, le reste (refrain) une fois.' : ''} Enchaîner = toute la pièce est chantée une fois par couplet.</span></div>` : ''}
    ${P.contrechants ? `<div class="carte ligne-champs" style="align-items:center">
      <b>Contrechants</b>
      <select id="contrechants">
        <option value="tour" ${P.contrechants.forme === 'tour' ? 'selected' : ''}>L'un après l'autre : mesures ${esc(P.contrechants.de)} à ${esc(P.contrechants.a)} chantées ${P.contrechants.noms.length} fois</option>
        <option value="ensemble" ${P.contrechants.forme === 'ensemble' ? 'selected' : ''}>Tous en même temps, une seule fois</option>
      </select>
      <span class="doux petit">${P.contrechants.noms.map(esc).join(', ')}. L'un après l'autre = le refrain est rechanté avec chaque contrechant, comme des couplets.</span></div>` : ''}
    ${al.length ? `<div class="carte"><h2>Points à vérifier</h2>
      <details ${al.length <= 6 ? 'open' : ''}><summary>${al.length} remarque${al.length > 1 ? 's' : ''} de la lecture</summary>
      <p class="doux petit" style="margin:.3rem 0">Ces mesures sont aussi montrées dans l'éditeur, avec les mesures douteuses.</p>
      <ul>${al.map(a => `<li>${a.mesure ? `<b>Mesure ${esc(a.mesure)}</b>` : ''}${a.portee != null && P.portees[a.portee] ? ` · ${esc(P.portees[a.portee].nom)}` : ''} ${esc(a.texte)}</li>`).join('')}</ul></details></div>` : ''}
    <div class="carte">
      <h2>Pupitres et divisions</h2>
      <p class="doux petit">Une portée peut porter un pupitre, ou deux (partition serrée : sopranes et altis en haut, ténors et basses en bas ;
      la voix hampes en haut va au pupitre du haut). Chaque pupitre peut se diviser en plusieurs pistes, de la plus aiguë à la plus grave.</p>
      <p class="doux petit">Pour chaque portée, choisis : <b>Chantée</b> (une voix du chœur), <b>Au piano</b> (un instrument, moins fort que les voix) ou <b>Muette</b>.
      Les instruments reconnus sont déjà au piano : tu n'as rien à cocher.</p>
      <div id="structure"></div>
      <div class="actions"><button id="appliquer" disabled>Appliquer les changements</button><span class="doux petit" id="struct-msg"></span></div>
    </div>
    <div class="carte" id="carte-lecture">
      <div class="onglets"><button data-o="correction">${petitEcran() ? 'Vérifier la lecture' : 'Corriger la lecture'} <span class="compte" id="compte-relire" hidden></span></button><button data-o="lignes">Écouter chaque voix</button></div>
      <div id="onglet"></div>
    </div>
    <div class="actions suite"><span class="espace"></span><button class="principal" id="vers3">Réglages des voix →</button></div>`;

  $('#titre').onchange = async e => { await api.envoie('PUT', `/api/projets/${P.id}/reglages`, { titre: e.target.value }); toast('Titre enregistré'); };
  if ($('#enchainer')) $('#enchainer').onchange = async e => { await api.envoie('PUT', `/api/projets/${P.id}/enchainer`, e.target.value === 'passage' ? { forme: 'passage' } : { n: +e.target.value }); route(); };
  if ($('#contrechants')) $('#contrechants').onchange = async e => { await api.envoie('PUT', `/api/projets/${P.id}/enchainer`, { contrechants: e.target.value }); route(); };
  $('#vers3').onclick = async () => { if (await appliquePupitres()) { await relireSiBesoin(); va(3); } };
  if ($('#supprimer')) $('#supprimer').onclick = () => supprimePartition(P, `Supprimer « ${P.titre} »${(P.parties || []).length ? ' et ses parties' : ''}, ses corrections et ses pistes ? Enregistre d'abord le projet pour le garder.`);
  // téléphone : comparer l'original et la lecture d'abord, le reste dessous (l'avertissement d'un scan reste en tête)
  if (petitEcran()) $('h1', vue()).after(...[$('#a-relire'), $('#rappel-scan'), $('#carte-lecture')].filter(Boolean));
  const appliquePupitres = dessineStructure(P);
  brancheParties(P);
  const ong = $$('.onglets button');
  // chargement de l'éditeur en cours : le rappel des scans l'attend (sinon sa fin efface la mesure choisie)
  let enCours = null;
  const ouvre = o => { ong.forEach(x => x.classList.toggle('actif', x.dataset.o === o)); document.body.classList.remove('atelier-ouvert'); if (o === 'correction') enCours = vueCorrection(); else vueLignes(); };
  ong.forEach(b => b.onclick = async () => { if (b.dataset.o === 'lignes') await relireSiBesoin(); ouvre(b.dataset.o); });
  ouvre(SCAN(P) || P.edition ? 'correction' : 'lignes');
  const editeur = async doutes => {
    if (!$('#atelier')) ouvre('correction');
    $('#carte-lecture').scrollIntoView({ behavior: 'smooth', block: 'start' });
    await enCours?.catch(() => {});
    if (!ed.index || !$('#v-lu')) return;  // lecture illisible (message affiché) ou écran quitté
    $('#onglet').scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (!doutes) return;
    ed.toutes = false;
    // la mesure à relire déjà ouverte reste ouverte (allerDoute la sauterait)
    const ici = rangCourant();
    if (mesuresDouteuses().some(([m]) => m === ici)) ouvreMesure(ici); else allerDoute(1);
  };
  $('#a-relire').onclick = e => { if (e.target.closest('#ar-ouvre')) editeur(true); };
  rappelScan(P).then(() => { if ($('#rs-editeur')) $('#rs-editeur').onclick = () => editeur(false); });
  // l'éditeur n'est pas ouvert d'office (MuseScore, MusicXML) : les mesures à relire sont cherchées quand même
  if (!$('#atelier')) compteRelire(P);
}

async function compteRelire(P) {
  let index = null;
  try { index = await api.get(`/api/projets/${P.id}/edition/index`); } catch { /* le bandeau s'efface */ }
  if (etat.id !== P.id || !$('#a-relire') || $('#atelier')) return;  // écran quitté, ou éditeur ouvert depuis : il compte lui-même
  if (!index) { $('#a-relire').hidden = true; return; }
  poseIndex(P, index);
  bandeauRelire();
}

// en tête de la vérification : combien de mesures restent à relire, et le bouton qui y mène
function bandeauRelire() {
  const n = mesuresDouteuses().length, s = n > 1 ? 's' : '';
  const past = $('#pastille-doutes'), el = $('#a-relire'), compte = $('#compte-relire');
  if (past) past.innerHTML = n ? `<span class="pastille attention">${n} mesure${s} à relire</span>` : '<span class="pastille ok">aucune mesure à relire</span>';
  if (compte) { compte.hidden = !n; compte.textContent = n; compte.title = `${n} mesure${s} à relire`; }
  if (!el) return;
  el.hidden = false;
  el.className = `a-relire ${n ? 'reste' : 'fini'}`;
  el.innerHTML = n ? `<span class="ar-signe" aria-hidden="true">⚠</span>
      <div class="ar-texte"><b>${n} mesure${s} à relire</b><span>L'appli n'est pas sûre de les avoir bien lues. Compare-les à ta partition avant de créer les pistes.</span></div>
      <button class="principal" id="ar-ouvre">${n > 1 ? `Relire les ${n} mesures` : 'Relire la mesure'} →</button>`
    : `<span class="ar-signe" aria-hidden="true">✓</span><div class="ar-texte"><b>${ed.index.justes?.length ? 'Tout est relu' : 'Aucune mesure à relire'}</b></div>`;
}

// --- parties (messe : Kyrie, Gloria…) ---------------------------------------------------

const lignePartie = (x = {}) => `<div class="ligne-champs partie-edit">
      <label>Nom<input type="text" class="pa-nom" value="${esc(x.nom || '')}" placeholder="Gloria"></label>
      <label>Commence à la mesure<input type="text" class="pa-debut" value="${esc(x.de || '')}" inputmode="numeric" style="width:6rem"></label>
      <button class="pa-retire" title="Retirer cette partie">Retirer</button></div>`;

function blocParties(P) {
  const L = P.parties || [];
  return `<div class="carte" id="parties">
    <h2>${L.length ? `${L.length} parties` : 'Parties'}</h2>
    ${L.length ? `<p class="doux petit">Cette partition contient plusieurs pièces. Chacune a son projet et ses propres pistes : ouvre-la pour régler ses pupitres et ses voix, puis générer.</p>
      <ul class="liste-parties">${L.map(x => `<li><a href="#/p/${x.id}/2"><b>${esc(x.nom)}</b></a> <span class="doux petit">mesures ${esc(x.de)} à ${esc(x.a)}</span>
        ${x.statut === 'erreur' ? '<span class="pastille attention">illisible</span>' : ''}</li>`).join('')}</ul>`
      : '<p class="doux petit">Aucune partie trouvée : la partition est d\'un seul tenant. Si c\'est une messe ou un recueil, tu peux la découper ici.</p>'}
    <details><summary>${L.length ? 'Changer le découpage' : 'Découper en parties'}</summary>
      <div id="pa-lignes">${(L.length ? L : [{}, {}]).map(x => lignePartie(x)).join('')}</div>
      <div class="actions"><button id="pa-ajoute">Ajouter une partie</button><span class="espace"></span>
        <button id="pa-applique" class="principal">Appliquer le découpage</button></div>
      <p class="doux petit">Une seule partie (ou aucune) : la partition redevient d'un seul tenant. Les réglages d'une partie dont les mesures changent sont refaits.</p>
    </details></div>`;
}

function brancheParties(P) {
  const bloc = $('#parties');
  if (!bloc) return;
  const branche = () => $$('.pa-retire', bloc).forEach(b => b.onclick = () => b.closest('.partie-edit').remove());
  branche();
  $('#pa-ajoute').onclick = () => {
    $('#pa-lignes').insertAdjacentHTML('beforeend', lignePartie());
    branche();
  };
  $('#pa-applique').onclick = async () => {
    const liste = $$('.partie-edit', bloc).map(l => ({ nom: $('.pa-nom', l).value.trim(), debut: $('.pa-debut', l).value.trim() }))
      .filter(x => x.nom || x.debut);
    try { await api.envoie('PUT', `/api/projets/${P.id}/parties`, liste); }
    catch (e) { toast(e.message, true); return; }
    toast('Découpage en cours…');
    route();
  };
}

async function relireSiBesoin() {
  if (!ed.modifie) return;
  toast('Prise en compte des corrections…');
  etat.P = await api.envoie('POST', `/api/projets/${etat.id}/relire`, {});
  ed.modifie = false;
}

// ce qu'on fait d'une portée : un seul choix, au lieu d'une case « chantée » et d'une autre « au piano »
const ROLES = [['chante', 'Chantée'], ['piano', 'Au piano'], ['muette', 'Muette']];
const roleDe = (s, p) => s.chante ? 'chante' : s.piano !== false && p.jouable ? 'piano' : 'muette';
function noteRole(role, p, r) {
  if (role === 'piano') return r?.instruments_db === null ? 'Coupé pour l\'instant : choisis son volume à l\'étape 3, dans « Mixage ».'
    : 'Joué au piano, derrière les voix. Son volume se règle à l\'étape 3, dans « Mixage ».';
  if (p.jouable) return 'Absente des pistes.';
  return p.notes ? 'Absente des pistes : le ton de cet instrument n\'a pas été reconnu, il sonnerait faux.' : 'Absente des pistes : aucune note lue.';
}

function dessineStructure(P) {
  const st = JSON.parse(JSON.stringify(P.structure));
  st.forEach(s => { if (!s.pupitres) s.pupitres = [{ nom: s.nom, divisions: s.divisions, lignes: s.lignes }]; });
  const el = $('#structure');
  const suff = { 1: [''], 2: [' 1 (aigu)', ' 2 (grave)'], 3: [' 1 (aigu)', ' 2 (milieu)', ' 3 (grave)'], 4: [' 1', ' 2', ' 3', ' 4'] };
  const sale = () => { $('#appliquer').disabled = false; $('#appliquer').classList.add('principal'); structureEnAttente = envoie; };
  const envoie = async () => {
    await relireSiBesoin();
    etat.P = await api.envoie('PUT', `/api/projets/${P.id}/structure`, st);
  };
  // vrai si tout est appliqué (ou s'il n'y avait rien à appliquer)
  const applique = async () => {
    if (!structureEnAttente) return true;
    structureEnAttente = null;
    $('#appliquer').disabled = true; $('#struct-msg').textContent = 'Mise à jour…';
    try { await envoie(); } catch (e) {
      structureEnAttente = envoie;
      $('#struct-msg').innerHTML = `<span class="erreur">${esc(e.message)}</span>`; $('#appliquer').disabled = false;
      $('#struct-msg').scrollIntoView({ block: 'center' });
      return false;
    }
    toast('Pupitres mis à jour');
    return true;
  };
  const rend = () => {
    el.innerHTML = st.map((s, i) => {
      const p = P.portees[s.index], role = roleDe(s, p);
      const dm = s.pupitres.length === 2 ? p.divisions_max2 : [p.divisions_max];
      return `<div class="portee-struct ${role}" data-i="${i}">
        <div class="ps-tete">
          <b class="ps-nom">${esc(role === 'piano' ? p.nom.replace(/^Portée (?=\d+$)/, 'Instrument, portée ') : p.nom)}</b>
          <span class="petit doux">${p.notes} notes · ${p.paroles ? `${p.paroles} syllabes` : 'sans paroles'}</span>
          <span class="espace"></span>
          <span class="ps-role" role="radiogroup" aria-label="Comment jouer « ${esc(p.nom)} »">${ROLES.map(([v, t]) =>
            `<label><input type="radio" class="s-role" name="role-${i}" value="${v}" ${v === role ? 'checked' : ''} ${v === 'piano' && !p.jouable ? 'disabled' : ''}><span>${t}</span></label>`).join('')}</span>
        </div>
        ${s.chante ? `<div class="ps-tete ps-options"><label class="petit">Pupitres sur cette portée
            <select class="s-npup"><option value="1" ${s.pupitres.length === 1 ? 'selected' : ''}>1</option><option value="2" ${s.pupitres.length === 2 ? 'selected' : ''}>2 (partition serrée)</option></select></label>
          <label class="petit">Paroles
            <select class="s-paroles"><option value="">les siennes</option>
            ${P.portees.map((q, j) => j === s.index ? '' : `<option value="${j}" ${s.paroles_de === j ? 'selected' : ''}>celles de « ${esc(q.nom)} » quand elle n'en a pas</option>`).join('')}</select></label></div>` : `<p class="petit doux ps-note">${noteRole(role, p, P.reglages)}</p>`}
        ${s.chante ? `<div class="ps-pupitres">${s.pupitres.map((pu, k) => `
          <div class="ps-pupitre" data-k="${k}">
            <div class="ligne-champs"><label class="champ"><span>${s.pupitres.length === 2 ? (k === 0 ? 'Pupitre du haut' : 'Pupitre du bas') : 'Pupitre'}</span><input type="text" class="s-nom" value="${esc(pu.nom)}" size="12"></label>
            <label class="champ"><span>Divisions</span><select class="s-div">${[1, 2, 3, 4].map(n => `<option ${n === pu.divisions ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
            ${dm[k] > 1 ? `<span class="petit doux">jusqu'à ${dm[k]} notes ensemble</span>` : ''}</div>
            <div class="ligne-champs" ${pu.lignes.length === 1 && pu.lignes[0] === pu.nom ? 'hidden' : ''}>${pu.lignes.map((l, j) => `<input type="text" class="s-ligne" data-j="${j}" value="${esc(l)}">`).join('')}</div>
          </div>`).join('')}</div>` : ''}
      </div>`;
    }).join('');
    $$('.portee-struct', el).forEach(box => {
      const s = st[+box.dataset.i];
      $$('.s-role', box).forEach(c => c.onchange = () => {
        s.chante = c.value === 'chante';
        if (!s.chante) s.piano = c.value === 'piano';
        rend(); sale();
        $(`.portee-struct[data-i="${box.dataset.i}"] .s-role:checked`, el)?.focus();
      });
      if (!s.chante) return;
      $('.s-paroles', box).onchange = e => { s.paroles_de = e.target.value === '' ? null : +e.target.value; sale(); };
      $('.s-npup', box).onchange = e => {
        s.pupitres = +e.target.value === 2
          ? [{ nom: 'Soprano', divisions: 1, lignes: ['Soprano'] }, { nom: 'Alto', divisions: 1, lignes: ['Alto'] }]
          : [{ nom: P.portees[s.index].nom, divisions: 1, lignes: [P.portees[s.index].nom] }];
        if (+e.target.value === 2 && /t[ée]n|bas|fa|homme|men/i.test(P.portees[s.index].nom + P.portees[s.index].cle.replace('G', '')))
          s.pupitres = [{ nom: 'Ténor', divisions: 1, lignes: ['Ténor'] }, { nom: 'Basse', divisions: 1, lignes: ['Basse'] }];
        rend(); sale();
      };
      $$('.ps-pupitre', box).forEach(pb => {
        const pu = s.pupitres[+pb.dataset.k];
        $('.s-nom', pb).onchange = e => {
          const ancien = pu.nom; pu.nom = e.target.value.trim() || ancien;
          pu.lignes = pu.lignes.map(l => l.startsWith(ancien) ? pu.nom + l.slice(ancien.length) : l); rend(); sale();
        };
        $('.s-div', pb).onchange = e => { pu.divisions = +e.target.value; pu.lignes = (suff[pu.divisions] || []).map(x => pu.nom + x); rend(); sale(); };
        $$('.s-ligne', pb).forEach(inp => inp.onchange = () => { pu.lignes[+inp.dataset.j] = inp.value; sale(); });
      });
    });
  };
  rend();
  $('#appliquer').onclick = async () => { if (await applique()) vueVerif(); };
  return applique;
}

let tk = null;
function verovioPret() {
  return new Promise((res, rej) => {
    if (tk) return res(tk);
    if (!window.verovio) return rej(new Error("L'afficheur de partition (Verovio) n'a pas pu être chargé : vérifie la connexion internet."));
    const go = () => { tk = new verovio.toolkit(); res(tk); };
    if (verovio.module.calledRun) go(); else verovio.module.onRuntimeInitialized = go;
  });
}

// Verovio met dans chaque dessin qui écrit une note dans du texte (tempo « ♩ = 72 ») sa police entière, en « data: » : la
// CSP du site la refuse (un carré à la place de la note). On la charge ici depuis ses octets, une fois, et on la retire.
const policesSvg = new Set();
function sansPolice(svg) {
  return svg.replace(/@font-face\s*\{[^}]*\}/g, regle => {
    const nom = regle.match(/font-family:\s*['"]?([^;'"]+)/)?.[1].trim(), b64 = regle.match(/;base64,([A-Za-z0-9+/=]+)/)?.[1];
    if (!nom || !b64) return regle;
    if (!policesSvg.has(nom)) {
      policesSvg.add(nom);
      const f = new FontFace(nom, Uint8Array.from(atob(b64), c => c.charCodeAt(0)));
      f.load().then(() => document.fonts.add(f), e => console.warn('police de Verovio', e));
    }
    return '';
  });
}

// Deux mots sur une note (« que‿es- ») : la lecture les garde dans un seul texte, où Verovio réserve moins de place
// qu'il n'en faut pour l'arc, et la syllabe suivante s'imprimait par-dessus. La balise <elision> du MusicXML, elle, est
// mesurée juste. Pour l'affichage seulement.
function elisions(xml) {
  return xml.replace(/<text>([^<]*‿[^<]*)<\/text>/g, (_, t) =>
    t.split('‿').filter(Boolean).map(x => `<text>${x}</text>`).join('<elision>‿</elision>') || '<text/>');
}
const ESPACE_MOTS = 2.4;  // entre deux mots des paroles (1,2 pour Verovio : ils se touchaient presque)

async function rendXml(el, xml, { scale = 38, parPage = false } = {}) {
  const t = await verovioPret();
  xml = elisions(xml);
  // téléphone : lignes plus courtes, donc notes plus grandes (la page de 600 px y était réduite de moitié)
  t.setOptions({ pageWidth: Math.max(petitEcran() ? 420 : 600, el.clientWidth - 20) * 100 / scale, scale, adjustPageHeight: true, footer: 'none',
    header: 'none', breaks: 'auto', pageMarginLeft: 30, pageMarginRight: 30, pageMarginTop: 30,
    pageMarginBottom: 30, lyricSize: 4.2, lyricWordSpace: ESPACE_MOTS, svgHtml5: true });
  // parPage : un bloc par page de l'original, pour rester face au scan
  const blocs = parPage ? decoupePages(xml) : [xml];
  let html = '';
  blocs.forEach((x, k) => {
    t.loadData(x);
    let svg = '';
    for (let i = 1; i <= t.getPageCount(); i++) svg += sansPolice(t.renderToSVG(i));
    html += `<div class="page-lue" data-page="${k + 1}">${parPage ? `<div class="num-page">page ${k + 1}</div>` : ''}${svg}</div>`;
  });
  el.innerHTML = html;
  if (parPage) t.loadData(xml);  // la partition entière reste chargée (écoute, temps des notes)
  return t;
}

function sansRedites(d) {
  // clés et armures répétées à chaque début de système du scan : inutiles (et gênantes) à l'affichage
  const sig = x => x.tagName + (x.getAttribute('number') || '') + x.textContent.replace(/\s+/g, '');
  for (const part of d.querySelectorAll('score-partwise > part')) {
    const courant = {};
    for (const m of part.querySelectorAll(':scope > measure')) {
      for (const x of m.querySelectorAll(':scope > attributes > key, :scope > attributes > time, :scope > attributes > clef')) {
        const k = x.tagName + (x.getAttribute('number') || '');
        if (courant[k] === sig(x)) x.remove(); else courant[k] = sig(x);
      }
    }
  }
}

// partition affichée dans l'éditeur : les silences cachés de la lecture sont montrés (en gris, pour pouvoir les
// retirer) ; avec un couplet choisi, seules ses paroles sont écrites (les autres se superposeraient)
// portées nommées par leurs pupitres (« Soprano / Alto ») au lieu du nom lu (« Voice », « Portée 1 »)
function nomsPupitres(xml) {
  const d = new DOMParser().parseFromString(xml, 'application/xml');
  [...d.querySelectorAll('part-list > score-part')].forEach((sp, pi) => {
    const n = sp.querySelector(':scope > part-name');
    if (n) n.textContent = nomPartie(pi);
  });
  return new XMLSerializer().serializeToString(d);
}

function pourEditeur(xml, couplet) {
  const d = new DOMParser().parseFromString(xml, 'application/xml');
  for (const n of d.querySelectorAll('note[print-object="no"]')) if (n.querySelector(':scope > rest')) n.removeAttribute('print-object');
  if (couplet && couplet !== 'tous') for (const ly of d.querySelectorAll('note > lyric')) if ((ly.getAttribute('number') || '1') !== couplet) ly.remove();
  return new XMLSerializer().serializeToString(d);
}

// couplets écrits sous les notes ; choix retenu par partition (au-delà de deux, un seul à la fois par défaut)
function coupletsLus() {
  const c = new Set();
  for (const l of ed.index.portees) for (const x of l) for (const k of Object.keys(x.paroles)) c.add(k);
  return [...c].sort((a, b) => (+a - +b) || a.localeCompare(b));
}

function majCoupletVu() {
  const el = $('#ed-couplet-l'); if (!el) return;
  const cs = coupletsLus();
  el.hidden = cs.length < 2;
  if (ed.coupletVu == null) ed.coupletVu = cs.length > 2 ? cs[0] : 'tous';
  if (ed.coupletVu !== 'tous' && !cs.includes(ed.coupletVu)) ed.coupletVu = 'tous';
  $('#ed-couplet').innerHTML = `<option value="tous" ${ed.coupletVu === 'tous' ? 'selected' : ''}>tous les couplets</option>`
    + cs.map(c => `<option value="${esc(c)}" ${c === ed.coupletVu ? 'selected' : ''}>couplet ${esc(c)}</option>`).join('');
}

function sansParties(xml, cachees) {
  // retire des parties (et leur entrée dans la liste des parties) avant l'affichage
  const d = new DOMParser().parseFromString(xml, 'application/xml');
  const parts = [...d.querySelectorAll('score-partwise > part')];
  const garde = parts.filter((p, i) => !cachees.has(i));
  if (!garde.length) return xml;
  // les sauts de page sont lus sur la première partie affichée
  const sauts = parts[0].querySelectorAll(':scope > measure');
  garde[0].querySelectorAll(':scope > measure').forEach((m, i) => {
    const pr = sauts[i]?.querySelector(':scope > print');
    if (pr && !m.querySelector(':scope > print')) m.insertBefore(pr.cloneNode(true), m.firstChild);
  });
  parts.forEach((p, i) => {
    if (!cachees.has(i)) return;
    d.querySelector(`part-list > score-part[id="${CSS.escape(p.getAttribute('id'))}"]`)?.remove();
    p.remove();
  });
  return new XMLSerializer().serializeToString(d);
}

function decoupePages(xml) {
  // les mesures marquées « nouvelle page » dans la première portée délimitent les pages
  const doc = new DOMParser().parseFromString(xml, 'application/xml');
  const parts = [...doc.querySelectorAll('score-partwise > part')];
  if (!parts.length) return [xml];
  const m0 = [...parts[0].querySelectorAll(':scope > measure')];
  const debuts = m0.map((m, i) => [m, i]).filter(([m, i]) => i === 0 || m.querySelector(':scope > print[new-page="yes"]')).map(([, i]) => i);
  ed.debutsPage = debuts;
  if (debuts.length < 2) return [xml];
  return debuts.map((a, k) => tranche(doc, a, debuts[k + 1] ?? m0.length));
}

// mesures a à b - 1 d'une partition (document XML), avec les attributs en vigueur à leur début
function tranche(doc, a, b) {
  const d = doc.cloneNode(true);
  for (const part of d.querySelectorAll('score-partwise > part')) {
    const ms = [...part.querySelectorAll(':scope > measure')];
    // attributs en vigueur au début de la page (divisions, armure, chiffrage, clé)
    const courant = {};
    ms.slice(0, a).forEach(m => m.querySelectorAll(':scope > attributes > *').forEach(x => {
      if (['divisions', 'key', 'time', 'clef'].includes(x.tagName)) courant[x.tagName] = x;
    }));
    ms.forEach((m, i) => { if (i < a || i >= b) m.remove(); });
    const prem = ms[a];
    if (!prem) continue;
    prem.querySelectorAll(':scope > print').forEach(x => x.remove());
    let at = prem.querySelector(':scope > attributes');
    if (!at) { at = d.createElement('attributes'); prem.insertBefore(at, prem.firstChild); }
    const ordre = ['divisions', 'key', 'time', 'staves', 'clef'];
    for (const tag of ['divisions', 'key', 'time', 'clef']) {
      if (at.querySelector(':scope > ' + tag) || !courant[tag]) continue;
      const apres = [...at.children].find(c => ordre.indexOf(c.tagName) > ordre.indexOf(tag));
      at.insertBefore(courant[tag].cloneNode(true), apres || null);
    }
  }
  d.querySelectorAll('print').forEach(x => x.removeAttribute('new-page'));
  sansRedites(d);
  return new XMLSerializer().serializeToString(d);
}

// --- onglet « pistes séparées » : ce que chantera chaque piste, avec écoute de contrôle ---
async function vueLignes() {
  const P = etat.P, onglet = $('#onglet');
  if (!onglet) return;  // écran quitté pendant la prise en compte des corrections
  onglet.innerHTML = `
    <div class="lecteur">
      <select id="l-lignes" aria-label="Piste à écouter"></select>
      <label class="petit">depuis la mesure <input type="number" id="l-depuis" value="1" min="1" max="${P.mesures}"></label>
      <button id="l-jouer" class="principal">▶ Écouter</button>
      <span class="pos doux" id="l-pos"></span>
      <span class="espace"></span>
      <a class="bouton mini" href="/api/projets/${P.id}/controle.musicxml">Télécharger (MusicXML)</a>
    </div>
    <p class="doux petit">Chaque piste telle qu'elle sera chantée (pupitres et divisions séparés, paroles attribuées). Écoute de contrôle au son simple.</p>
    <div id="score" class="partition"><div class="spinner"></div></div>`;
  prepareLecteur(P);
  const score = $('#score');  // gardé : l'écran a pu être quitté quand la réponse arrive
  try {
    const xml = await api.texte(`/api/projets/${P.id}/controle.musicxml?v=${Date.now()}`);
    if (score.isConnected) await rendXml(score, xml);
  } catch (e) { score.innerHTML = `<p class="erreur">${esc(e.message)}</p>`; }
}

// --- onglet « correction » : original à gauche, lecture à droite, palette d'édition -----
const ed = { index: null, infos: {}, sel: null, mesure: null, modifie: false, lie: true, couplet: '1' };

// bouton de l'éditeur en plein écran : en sortir (grand, toujours visible) ou y entrer
const TEXTE_PLEIN = p => (p ? '✕ Quitter l’éditeur' : '⤢ Éditeur en plein écran');
const TITRE_PLEIN = p => (p ? 'Revenir à la page de vérification : les corrections sont déjà enregistrées.' : 'L’éditeur occupe toute la fenêtre, sans défilement de la page.');

function poseIndex(P, index) {
  ed.index = index;
  if (ed.seuil == null || !(index.niveaux || [ed.seuil]).includes(ed.seuil)) ed.seuil = index.seuil;
  // portées non chantées (accompagnement) : masquées, sauf si on demande à les voir ; seulement quand les
  // parties du fichier lu correspondent une à une aux portées de la structure
  const muettes = index.portees.length === P.structure.length ? P.structure.filter(s => !s.chante).map(s => s.index) : [];
  ed.cachees = new Set(muettes.length < P.structure.length ? muettes : []);
}

async function vueCorrection() {
  const P = etat.P, onglet = $('#onglet');
  const pages = SCAN(P) ? (P.nb_pages || 0) : 0;
  const plein = preference('atelier', petitEcran() ? '0' : '1') === '1';
  // projet lu d'un scan (site) : l'éditeur plein écran couvre le rappel de la page, il porte donc le sien
  const TR = SITE && SCAN(P) && /optique/i.test(P.source || '') ? await textesScans().catch(() => null) : null;
  if (!onglet?.isConnected) return;  // écran quitté entre-temps
  onglet.innerHTML = `
    <div id="atelier" class="atelier ${plein ? 'plein' : ''}">
    <div class="at-barre petit">
      <b class="at-titre">${esc(P.titre)}</b>
      <button class="mini principal" id="ed-ajoute" title="Ajouter une note après la note choisie (N) ; avant : I ; dans l'accord : Maj+N">＋ Ajouter une note <kbd>N</kbd></button>
      <button class="mini" id="ed-supprime" title="Supprimer la note choisie (Suppr)">✕ Supprimer</button>
      <button class="mini" id="ed-annule" title="Annuler la dernière correction (Ctrl+Z)">↶ <span class="lib">Annuler</span></button>
      <button class="mini" id="ed-retablit" title="Refaire ce qu'on vient d'annuler (Ctrl+Y ou Ctrl+Maj+Z)">↷ <span class="lib">Rétablir</span></button>
      <button class="mini" id="ed-paroles" title="Corriger les paroles d'un passage, tous ses couplets, et les copier vers d'autres voix (P)">✎ Paroles…</button>
      <details class="at-aide"><summary>Raccourcis</summary><div class="at-aide-corps">
        <p><b>Choisir</b> : clique une note (ou tout près). <kbd>←</kbd> <kbd>→</kbd> note voisine.</p>
        <p><b>Plus aigu, plus grave</b> : glisse la note vers le haut ou le bas, ou <kbd>↑</kbd> <kbd>↓</kbd> ; <kbd>Ctrl</kbd>+<kbd>↑</kbd> <kbd>↓</kbd> une octave.</p>
        <p><b>Durée</b> : <kbd>7</kbd> ronde (4 temps), <kbd>6</kbd> blanche (2), <kbd>5</kbd> noire (1), <kbd>4</kbd> croche (½), <kbd>3</kbd> double croche (¼), <kbd>.</kbd> pointée.</p>
        <p><b>Note tenue pendant les suivantes</b> (lue avant elles au lieu d'en même temps) : <kbd>V</kbd>.</p>
        <p><b>Ajouter</b> : <kbd>N</kbd> après, <kbd>I</kbd> avant, <kbd>Maj</kbd>+<kbd>N</kbd> dans l'accord. La nouvelle note reprend la hauteur et la durée : change-les ensuite.</p>
        <p><b>Retirer</b> : <kbd>Suppr</kbd> ; <kbd>0</kbd> note ↔ silence ; <kbd>Ctrl</kbd>+<kbd>Z</kbd> annule, <kbd>Ctrl</kbd>+<kbd>Y</kbd> rétablit.</p>
        <p><b>Notes serrées dans un temps</b> (trois croches qui font un temps : triolet) : choisis la première, puis <kbd>T</kbd>.</p>
        <p><b>Autres</b> : <kbd>+</kbd> liaison, <kbd>L</kbd> paroles de la note, <kbd>P</kbd> paroles du passage, <kbd>Espace</kbd> écouter d'ici, <kbd>D</kbd> mesure douteuse suivante, <kbd>J</kbd> juste, <kbd>M</kbd> écouter la mesure, <kbd>Échap</kbd> désélectionner.</p>
      </div></details>
      <button class="mini" id="ed-options" aria-expanded="false" aria-controls="at-options">Affichage ▾</button>
      <div class="at-options" id="at-options">
      <span class="espace"></span>
      ${pages ? '<label class="case"><input type="checkbox" id="ed-lie" checked>Défilement lié</label>' : ''}
      <label class="case" id="ed-acc-l" hidden><input type="checkbox" id="ed-acc">Accompagnement</label>
      <label id="ed-couplet-l" hidden title="Paroles écrites sur la partition lue : un couplet à la fois se lit mieux">Paroles <select id="ed-couplet"></select></label>
      <span class="at-vue" role="group" title="Mesure par mesure : la mesure d'origine et la mesure lue côte à côte, en grand. Partition entière : les pages d'origine et toute la lecture.">Vue
        <button class="mini ${vueRelecture() ? 'actif' : ''}" id="ed-vue-r">Mesure par mesure</button><button class="mini ${vueRelecture() ? '' : 'actif'}" id="ed-vue-p">Partition entière</button></span>
      <label title="Taille de la partition lue">Taille <input type="range" class="at-zoom" id="ed-zoom" min="25" max="60" value="${+preference('zoom', '38') || 38}"></label>
      <details class="at-plus"><summary>Fichier</summary><div class="at-aide-corps">
        <a class="bouton mini" href="/api/projets/${P.id}/edition.musicxml">Télécharger (MusicXML)</a>
        <label class="bouton mini">Envoyer une version corrigée<input type="file" id="corrige" accept="${FORMATS_CORRIGE}" hidden></label>
      </div></details>
      </div>
      <button class="${plein ? 'sortie' : 'mini'}" id="ed-plein" title="${TITRE_PLEIN(plein)}">${TEXTE_PLEIN(plein)}</button>
    </div>
    ${TR ? `<div class="rappel-atelier petit" id="rappel-atelier" role="note">⚠ <b>${esc(TR.rappel_titre)}.</b> ${esc(TR.rappel_atelier)}</div>` : ''}
    <div id="doutes" class="petit"></div>
    <div class="at-bas">
    <div class="at-centre">
    <div id="doute-panneau" class="doute-panneau" hidden></div>
    <div class="cote ${pages ? '' : 'seul'}">
      ${pages ? `<div class="volet" id="v-orig">${Array.from({ length: pages }, (_, i) => `<img class="page-orig" data-page="${i + 1}" src="/api/projets/${P.id}/pages/${i + 1}.png" alt="Page ${i + 1} de l'original">`).join('')}</div>` : ''}
      <div class="volet partition" id="v-lu"><div class="spinner"></div></div>
    </div>
    </div>
    <div id="palette" class="palette" hidden></div>
    <div id="pal-vide" class="pal-vide petit doux">${petitEcran() ? 'Touche une note de la partition lue : les outils pour la corriger s\'ouvrent en bas de l\'écran.' : 'Choisis une note de la partition lue (ou tout près) pour la corriger. Glisse-la vers le haut ou le bas pour changer sa hauteur. Pour <b>ajouter une note</b>, choisis la note voisine puis « ＋ Ajouter une note » <kbd>N</kbd>.'}</div>
    </div>
    </div>`;
  document.body.classList.toggle('atelier-ouvert', plein);
  $('#ed-plein').onclick = () => {
    const p = !$('#atelier').classList.contains('plein');
    preference('atelier', p ? '1' : '0', true);
    $('#atelier').classList.toggle('plein', p);
    document.body.classList.toggle('atelier-ouvert', p);
    const b = $('#ed-plein');
    b.className = p ? 'sortie' : 'mini'; b.textContent = TEXTE_PLEIN(p); b.title = TITRE_PLEIN(p);
    if (!p) $('#onglet').scrollIntoView({ block: 'start' });
    dessineLu(true);
  };
  const choisisVue = r => {
    preference('vue', null, r ? 'relecture' : 'partition');
    $('#ed-vue-r').classList.toggle('actif', r); $('#ed-vue-p').classList.toggle('actif', !r);
    if (r && mesureParMesure() && rangCourant() == null) return ouvreMesure(premiereMesure());
    const mi = rangCourant();
    if (!r && petitEcran() && !ed.sel) ed.mesure = null;  // rien de choisi : la partition entière, sans outils ouverts
    palette(); panneauDoute(); barreDoutes();
    if (!r) { ed.cibles = null; marque(); const g = mi != null && gMesure(mi); if (g) g.scrollIntoView({ block: 'center', inline: 'nearest' }); }
  };
  $('#ed-vue-r').onclick = () => choisisVue(true);
  $('#ed-vue-p').onclick = () => choisisVue(false);
  // téléphone : les réglages d'affichage sont repliés derrière un seul bouton (sur ordinateur, ils sont dans la barre)
  $('#ed-options').onclick = () => {
    const o = $('#at-options').classList.toggle('ouvert');
    $('#ed-options').setAttribute('aria-expanded', o); $('#ed-options').textContent = o ? 'Affichage ▴' : 'Affichage ▾';
  };
  $('#ed-ajoute').onclick = () => ajouteNote('apres');
  $('#ed-supprime').onclick = () => supprimeNote();
  $('#ed-annule').onclick = annule;
  $('#ed-retablit').onclick = retablit;
  $('#corrige').onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    try { await api.fichier(`/api/projets/${P.id}/corrige`, f); } catch (err) { e.target.value = ''; return toast(err.message, true); }
    toast('Version corrigée envoyée'); route();
  };
  if ($('#ed-lie')) $('#ed-lie').onchange = e => ed.lie = e.target.checked;
  $('#ed-zoom').onchange = e => { preference('zoom', e.target.value, true); dessineLu(true); };
  $('#ed-paroles').onclick = () => ouvrePassage(ed.sel);
  ed.sel = null; ed.mesure = null; ed.passage = null; ed.places = {};
  ed.file = Promise.resolve(); ed.opsEnCours = 0; ed.attente = null; ed.glisse = null;
  const lu = $('#v-lu');
  brancheSouris(lu);
  surRedimension();
  let index;
  try { index = await api.get(`/api/projets/${P.id}/edition/index`); }
  catch (e) { ed.index = null; lu.innerHTML = blocErreur(e.message, e.detail); if ($('#a-relire')) $('#a-relire').hidden = true; return; }
  if (!lu.isConnected) return;  // écran ou onglet quitté : la réponse n'écrase pas l'éditeur ouvert depuis
  poseIndex(P, index);
  // place de chaque mesure sur les pages de l'original (extrait montré à côté de la mesure choisie)
  ed.pages = pages; ed.nbPlaces = null; ed.placesLues = !ed.pages;
  majPlaces();
  if (ed.cachees.size) {
    $('#ed-acc-l').hidden = false;
    $('#ed-acc').onchange = () => dessineLu(true);
  }
  indexe();
  ed.coupletVu = null;
  majCoupletVu();
  $('#ed-couplet').onchange = e => { ed.coupletVu = e.target.value; if (e.target.value !== 'tous') ed.couplet = e.target.value; ed.svgMesure = null; dessineLu(true); palette(); };
  // téléphone : une mesure à la fois, dès l'ouverture, et seulement celles à relire
  if (mesureParMesure() && listeMesures().length) { ed.toutes = false; ed.aRelu = false; const m = premiereMesure(); ed.mesure = `m${Math.max(0, partiesVues().indexOf(true))}-${m}`; ed.mesureMontree = m; panneauDoute(); }
  await dessineLu();
  if (!lu.isConnected) return;
  lieDefilement();
  document.onkeydown = raccourcis;
}

// place de chaque mesure sur les pages du scan : redemandée quand une mesure est ajoutée ou retirée (ou que
// l'annulation la remet), le moteur relie alors les mesures suivantes à leur place d'origine sur le scan
function majPlaces() {
  const n = ed.index?.attributs?.[0]?.length ?? null;
  if (!ed.pages || n === ed.nbPlaces) return;
  ed.nbPlaces = n;
  const id = etat.id;
  api.get(`/api/projets/${id}/edition/places`).then(r => { if (etat.id === id) ed.places = r; }).catch(() => {})
    .then(() => { if (etat.id === id) { ed.placesLues = true; panneauDoute(); cadreOriginal(); } });
}

function indexe() {
  majPlaces();
  if ($('#ed-annule')) $('#ed-annule').disabled = !ed.index.annulable;
  if ($('#ed-retablit')) $('#ed-retablit').disabled = !ed.index.retablissable;
  ed.infos = {};
  ed.ordre = {};
  ed.index.portees.forEach((l, pi) => l.forEach((x, k) => { ed.infos[x.id] = x; ed.ordre[x.id] = [pi, k]; }));
  barreDoutes();
  panneauDoute();
}

// --- mesures douteuses (moteur/doute.py) : surlignées, parcourues une à une, avec l'extrait du scan à côté ---------
const NOMS_NIVEAUX = ['les plus douteuses', 'les douteuses', 'toutes les suspectes'];
// niveaux du repérage : donnés par le moteur (un scan lu par homr seul a ses propres seuils, doute.niveaux_de)
const niveaux = () => (ed.index?.niveaux || [0.5, 0.3, 0.15]).map((s, k) => [s, NOMS_NIVEAUX[k]]);

// parties affichées (l'accompagnement peut être masqué)
function partiesVues() {
  const montre = $('#ed-acc')?.checked;
  return ed.index.portees.map((_, pi) => !(ed.cachees?.has(pi) && !montre));
}

// doutes des parties affichées, au-dessus du seuil choisi (les mesures marquées justes n'y sont plus)
function doutesVus() {
  const vues = partiesVues();
  return [...(ed.index.doutes || []).filter(d => d.indice >= ed.seuil && vues[d.part]), ...alertesVues(vues)];
}

// remarques de la lecture (« Points à vérifier » de la page) sur une mesure : montrées comme mesures douteuses,
// tant que la mesure n'est pas marquée juste et que la remarque tient (compte des temps faux, s'il en parle)
function alertesVues(vues) {
  const al = etat.P.alertes || [];
  if (!al.length) return [];
  const rang = new Map(listeMesures().map(([m, n]) => [String(n), m]));
  const justes = new Set(ed.index.justes || []), deja = new Set((ed.index.doutes || []).filter(d => d.indice >= ed.seuil).map(d => `${d.part}-${d.rang}`));
  const out = [];
  for (const a of al) {
    const mi = rang.get(String(a.mesure ?? ''));
    if (mi == null) continue;
    if (a.portee != null && !vues[a.portee]) continue;  // portée masquée (piano) : pas un doute sur la première voix
    const pi = a.portee ?? vues.indexOf(true);
    if (pi < 0 || justes.has(`${pi}-${mi}`) || deja.has(`${pi}-${mi}`)) continue;
    // une remarque sur le nombre de temps ne tient plus quand toutes les voix tombent juste
    if (/temps|dur[ée]e|mesure/i.test(a.texte || '') && comptes(pi, mi).length && comptes(pi, mi).every(x => !x.ecart)) continue;
    const notes = (ed.index.doutes || []).find(d => d.rang === mi && d.part === pi)?.notes || [];
    out.push({ rang: mi, part: pi, staff: 1, indice: 1, raisons: [a.texte], alerte: true, notes });
    deja.add(`${pi}-${mi}`);
  }
  return out;
}

// [[rang de mesure, [doutes]]] dans l'ordre de la partition
function mesuresDouteuses() {
  const m = new Map();
  for (const d of doutesVus()) { if (!m.has(d.rang)) m.set(d.rang, []); m.get(d.rang).push(d); }
  return [...m.entries()].sort((a, b) => a[0] - b[0]);
}

const premiereMesure = () => (ed.toutes ? null : mesuresDouteuses()[0]?.[0]) ?? 0;
const rangCourant = () => ed.mesure ? +ed.mesure.split('-')[1] : null;
// nom d'une portée : ses pupitres quand la structure les connaît (« Soprano / Alto »), sinon le nom lu
const nomPartie = pi => {
  const P = etat.P, st = ed.index && ed.index.portees.length === (P.structure || []).length ? P.structure.find(s => s.index === pi) : null;
  const pus = st && st.chante !== false && st.pupitres;
  const lu = P.portees[pi] ? P.portees[pi].nom : '';
  if (pus && pus.length && (!lu || /^(voice|voix|portée|staff|part|piano|p\d|\d)/i.test(lu) || pus.length > 1)) return pus.map(x => x.nom).join(' / ');
  return lu || `Portée ${pi + 1}`;
};

// la mesure affichée (Verovio garde l'identifiant de la première partie affichée)
function gMesure(mi, racine = '#v-lu') {
  const vues = partiesVues();
  for (let p = 0; p < vues.length; p++) {
    if (!vues[p]) continue;
    const g = $(`${racine} [data-id="m${p}-${mi}"]`);
    if (g) return g;
  }
  return $(`${racine} [data-id="m0-${mi}"]`);
}

// la portée affichée d'une partie dans une mesure (parties masquées et parties à plusieurs portées comptées)
function staffRendu(g, part, staff = 1) {
  const vues = partiesVues(), n = ed.index.portees_par_partie || [];
  let k = 0;
  for (let p = 0; p < part; p++) if (vues[p]) k += n[p] || 1;
  return $$(':scope > .staff', g)[k + staff - 1];
}

function barreDoutes() {
  const el = $('#doutes'); if (!el) return;
  const ms = mesuresDouteuses();
  bandeauRelire();
  const ici = rangCourant();
  const i = ici == null ? -1 : ms.findIndex(([mi]) => mi === ici);
  el.innerHTML = `<div class="barre-doutes ${ms.length ? '' : 'rien'}">
    ${ms.length ? `<b>⚠ ${ms.length} mesure${ms.length > 1 ? 's' : ''} à relire</b>` : '<b>✓ Aucune mesure douteuse</b>'}
    <button class="mini" id="d-prec" ${ms.length ? '' : 'disabled'} title="Mesure douteuse précédente (Maj+D)">◀ Précédente</button>
    <button class="mini principal" id="d-suiv" ${ms.length ? '' : 'disabled'} title="Mesure douteuse suivante (D)">Suivante ▶</button>
    ${i >= 0 ? `<span class="doux">${i + 1} sur ${ms.length}</span>` : ''}
    ${petitEcran() && !vueRelecture() ? '<button class="mini" id="d-seule">Mesure par mesure</button>' : ''}
    <span class="espace"></span>
    <label><span class="lib">Montrer</span> <select id="d-niveau" aria-label="Mesures à montrer">${niveaux().map(([s, t]) => `<option value="${s}" ${s === ed.seuil ? 'selected' : ''}>${t}</option>`).join('')}</select></label>
    <span class="doux">D : suivante · J : juste · M : écouter la mesure</span></div>`;
  $('#d-prec').onclick = () => allerDoute(-1);
  $('#d-suiv').onclick = () => allerDoute(1);
  if ($('#d-seule')) $('#d-seule').onclick = () => $('#ed-vue-r').click();
  $('#d-niveau').onchange = e => { ed.seuil = +e.target.value; marque(); barreDoutes(); panneauDoute(); };
}

// mesure douteuse suivante (sens 1) ou précédente (-1), à partir de la mesure choisie
function allerDoute(sens) {
  const ms = mesuresDouteuses();
  if (!ms.length) return toast('Aucune mesure douteuse.');
  const ici = rangCourant() ?? (sens > 0 ? -1 : Infinity);
  let cible = sens > 0 ? ms.find(([mi]) => mi > ici) : [...ms].reverse().find(([mi]) => mi < ici);
  if (!cible) {
    cible = sens > 0 ? ms[0] : ms.at(-1);
    toast(sens > 0 ? 'Fin de la partition : retour à la première mesure douteuse.' : 'Début de la partition : retour à la dernière mesure douteuse.');
  }
  ouvreMesure(cible[0]);
}

// choisit une mesure : la note la plus douteuse de sa voix la plus douteuse est sélectionnée (corrections au clavier)
function ouvreMesure(mi, defile = true) {
  if (ed.passage && !ed.passage.modifie) { ed.passage = null; marqueApercu([]); }
  const us = doutesVus().filter(d => d.rang === mi).sort((a, b) => b.indice - a.indice);
  const pi = us.length ? us[0].part : partiesVues().indexOf(true);
  const notes = (ed.index.portees[pi] || []).filter(x => x.mesure === mi);
  const n = notes.find(x => x.id === us[0]?.notes?.[0]) || notes.find(x => !x.silence) || notes[0];
  // mesure par mesure (téléphone) : aucune note choisie d'office, les outils cacheraient la moitié de l'écran
  ed.sel = n && !mesureParMesure() ? n.id : null;
  ed.mesure = `m${pi}-${mi}`;
  marque(); palette(); panneauDoute(); barreDoutes(); cadreOriginal();
  if (defile) {
    const g = gMesure(mi);
    if (g) g.scrollIntoView({ block: 'center', inline: 'nearest' });
    $('#doute-panneau')?.scrollIntoView({ block: petitEcran() || $('#atelier').classList.contains('relecture') ? 'start' : 'nearest' });
  }
}

// compte des temps de chaque voix d'une partie dans une mesure : [{voix, fin, attendu, ecart}]
function comptes(pi, mi) {
  const c = (ed.index.comptes?.[pi] || [])[mi];
  if (!c) return [];
  const [att, fins] = c;
  return Object.entries(fins).sort((a, b) => (+a[0] - +b[0]) || a[0].localeCompare(b[0]))
    .map(([voix, fin]) => ({ voix, fin, attendu: att, ecart: Math.round((fin - att) * 1000) / 1000 }));
}

// « 1,5 temps » ; notes serrées (triolet) : « 1/3 temps » plutôt que « 0,333 temps »
const temps = q => {
  const d = [3, 6, 5, 12, 9].find(d => Math.abs(q * d - Math.round(q * d)) < 1e-6 && Math.abs(q * 8 - Math.round(q * 8)) > 1e-6);
  return d ? `${Math.round(q * d)}/${d} temps` : `${String(+q.toFixed(3)).replace('.', ',')} temps`;
};

// « ✓ 4 temps » ou « 3 temps : il en manque 1 » pour chaque voix de la partie
function compteHtml(pi, mi) {
  const vs = comptes(pi, mi);
  const levee = mi === 0 || mi === (ed.index.comptes?.[pi] || []).length - 1;
  return vs.map(x => {
    const v = vs.length > 1 ? `${esc(nomVoix(pi, x.voix))} ` : '';
    if (!x.ecart) return `<span class="ok">${v}✓ ${temps(x.fin)}</span>`;
    if (x.ecart < 0 && levee) return `<span class="doux">${v}${temps(x.fin)} (levée ou fin)</span>`;
    return `<span class="erreur">${v}${temps(x.fin)} : ${x.ecart < 0 ? `il en manque ${temps(-x.ecart).replace(' temps', '')}` : `${temps(x.ecart)} de trop`}</span>`;
  }).join(' · ') || '<span class="doux">rien</span>';
}

// extrait de la page du scan : la mesure seule, sur toute la hauteur du système
function cadreScan(pl, mi) {
  const w = pl.x1 - pl.x0;
  // en relecture, la mesure seule (et un liseré des voisines) : les notes y sont assez grandes pour être lues
  const cx0 = Math.max(0, pl.x0 - Math.min(0.015, w * 0.12)), cx1 = Math.min(1, pl.x1 + Math.min(0.015, w * 0.12));
  const cw = cx1 - cx0, ch = pl.y1 - pl.y0;
  return { w, cx0, cw, ch, ratio: cw / ch * (pl.ratio || 0.707) };
}

function extraitScan(pl, mi, largeur = null, hauteur = null) {
  const { w, cx0, cw, ch, ratio } = cadreScan(pl, mi);
  largeur = largeur ?? Math.min(760, ($('#doute-panneau')?.clientWidth || 800) - 40);
  let h = hauteur ?? hauteurDetail(), l = h * ratio;
  if (l > largeur) { l = largeur; h = l / ratio; }
  const pos = (a, c) => c >= 1 ? 0 : a / (1 - c) * 100;
  return `<div class="dp-scan" title="${pl.ligne ? 'Original : la ligne où la mesure devrait se trouver' : 'Original : la mesure est encadrée'}" style="width:${l.toFixed(0)}px;height:${h.toFixed(0)}px;
    background-image:url('/api/projets/${encodeURIComponent(etat.id)}/pages/${pl.page}.png');background-size:${(100 / cw).toFixed(3)}% auto;
    background-position:${pos(cx0, cw).toFixed(3)}% ${pos(pl.y0, ch).toFixed(3)}%">
    ${pl.ligne ? '' : `<div class="dp-cadre" style="left:${((pl.x0 - cx0) / cw * 100).toFixed(2)}%;width:${(w / cw * 100).toFixed(2)}%"></div>`}</div>`;
}

// place d'une mesure sur l'original ; sans place connue (mesure ajoutée, barre mal lue), sur ordinateur : toute la ligne
// de la mesure la plus proche qui en a une ({ligne: true})
function placeMesure(mi) {
  const pl = ed.places?.[mi];
  if (pl || petitEcran()) return pl;
  const proche = Object.keys(ed.places || {}).map(Number).filter(m => ed.places[m]).sort((a, b) => Math.abs(a - mi) - Math.abs(b - mi) || a - b)[0];
  return proche == null ? null : { ...ed.places[proche], x0: 0, x1: 1, ligne: true };
}

// panneau de la mesure choisie : extrait du scan, raisons du doute, compte des temps de chaque voix
function panneauDoute() {
  const el = $('#doute-panneau'); if (!el) return;
  const mi = rangCourant();
  if (mi == null || !ed.index) { ed.mesureMontree = null; el.hidden = true; $('#atelier')?.classList.remove('relecture'); return; }
  el.hidden = false;
  const us = doutesVus().filter(d => d.rang === mi);
  const justes = new Set(ed.index.justes || []);
  const vues = partiesVues();
  const pl = placeMesure(mi);
  const num = (listeMesures().find(([m]) => m === mi) || [, mi + 1])[1];
  const parts = ed.index.portees.map((_, pi) => pi).filter(pi => vues[pi] && comptes(pi, mi).length);
  // vue « mesure par mesure » : la mesure d'origine à côté de la mesure lue, en grand, à la place des partitions entières ;
  // vue « partition » : seulement les raisons du doute, au-dessus de l'original et de la lecture entiers
  // (aucune place connue sur l'original : on garde l'original et la lecture entiers, côte à côte)
  // téléphone : une mesure à la fois, même celle qui n'a pas d'extrait (ajoutée à la main), dès que d'autres en ont un
  const seule = mesureParMesure() && (!$('#v-orig') || !ed.placesLues || Object.keys(ed.places || {}).length > 0);
  const detail = seule || vueRelecture() && (!!pl || !$('#v-orig') || !ed.placesLues);
  $('#atelier')?.classList.toggle('seule', seule);
  $('#atelier')?.classList.toggle('relecture', detail);
  if (seule) return panneauMesure(el, { mi, us, pl, parts, justes });
  $('#atelier')?.style.setProperty('--h-detail-max', `${hauteurDetail()}px`);
  const ms = mesuresDouteuses().map(([m]) => m), rang = ms.indexOf(mi), n = listeMesures().length;
  // « à relire » : les flèches passent par les mesures douteuses ; « toutes » : par la mesure voisine
  const toutes = !!ed.toutes || !ms.length;
  const va = d => { envoieHauteur(); if (toutes) ouvreMesure(mi + d); else allerDoute(d); };
  const raisons = us.length ? `<ul class="dp-raisons">${us.map(d => `<li><b>${esc(nomPartie(d.part))}</b> : ${d.raisons.length ? d.raisons.map(r => esc(r.replace(/\bvoix (\d+)\b/g, (_, v) => nomVoix(d.part, v)))).join(' ; ') : 'plusieurs petits signes'}</li>`).join('')}</ul>` : '';
  // compte des temps : seulement les pupitres où il est faux
  const faux = parts.filter(pi => comptes(pi, mi).some(x => x.ecart));
  el.innerHTML = `
    <div class="dp-info">
      <div class="dp-tete">
        <button class="mini" id="dp-prec" ${toutes && mi <= 0 ? 'disabled' : ''} title="${toutes ? 'Mesure précédente' : 'Mesure à relire précédente (Maj+D)'}">◀ Précédente</button>
        <b class="dp-ou">Mesure ${esc(num)}${toutes || rang < 0 ? '' : ` <span class="doux">· ${rang + 1} sur ${ms.length} à relire</span>`}</b>
        <button class="mini principal" id="dp-suiv" ${toutes && mi >= n - 1 ? 'disabled' : ''} title="${toutes ? 'Mesure suivante' : 'Mesure à relire suivante (D)'}">Suivante ▶</button>
        ${us.length ? '<button class="juste" id="dp-juste" title="La mesure est juste : retirer le doute et passer à la suivante (J)">✓ Juste</button>' : parts.length && parts.every(pi => justes.has(`${pi}-${mi}`)) ? '<span class="pastille ok">marquée juste</span>' : ''}
        <button class="mini" id="dp-ecoute" title="Écouter la mesure au piano (M)">♪ Écouter</button>
        <span class="espace"></span>
        <span class="at-vue" role="group" aria-label="Mesures à parcourir"><button class="mini ${toutes ? '' : 'actif'}" id="dp-relire" aria-pressed="${!toutes}" ${ms.length ? '' : 'disabled'}>À relire (${ms.length})</button><button class="mini ${toutes ? 'actif' : ''}" id="dp-toutes" aria-pressed="${toutes}">Toutes (${n})</button></span>
        ${detail ? '<button class="mini" id="dp-ferme" title="Fermer la mesure et revenir à la partition entière (Échap)">Fermer la mesure</button>' : ''}</div>
      ${raisons}
      ${faux.length ? `<div class="dp-comptes">${faux.map(pi => `<div><b>${esc(nomPartie(pi))}</b> ${compteHtml(pi, mi)}</div>`).join('')}</div>` : ''}
      ${!detail && !pl && $('#v-orig') && ed.placesLues ? '<p class="doux petit">La place de cette mesure sur l\'original n\'est pas connue : compare avec la page d\'origine.</p>' : ''}
    </div>
    ${detail ? `<div class="dp-vues">
      ${$('#v-orig') ? `<div class="dp-extrait dp-ex-scan"><span class="dp-legende">${pl?.ligne ? 'Original : place exacte inconnue, voici la ligne' : 'Original'}</span><div class="dp-place">${pl ? '' : '<p class="doux petit">Extrait de l\'original en préparation…</p>'}</div></div>` : ''}
      <div class="dp-extrait"><span class="dp-legende">Lu par l'appli${us.some(d => d.notes?.length) ? ' (en rouge : à vérifier)' : ''} : clique une note pour la corriger</span><div id="dp-lu" class="dp-lu"></div></div>
    </div>` : ''}`;
  $('#dp-prec').onclick = () => va(-1);
  $('#dp-suiv').onclick = () => va(1);
  $('#dp-ecoute').onclick = () => ecouteMesure(mi);
  if ($('#dp-juste')) $('#dp-juste').onclick = () => marqueJuste();
  $('#dp-relire').onclick = () => { envoieHauteur(); ed.toutes = false; if (rang < 0) allerDoute(1); else panneauDoute(); };
  $('#dp-toutes').onclick = () => { ed.toutes = true; panneauDoute(); };
  if ($('#dp-ferme')) $('#dp-ferme').onclick = () => { envoieHauteur(); ed.sel = null; ed.mesure = null; marque(); palette(); panneauDoute(); barreDoutes(); };
  if (detail) poseMesure(mi);
  // hors plein écran, la mesure qui s'ouvre vient sous la barre des étapes
  if (detail && !$('#atelier').classList.contains('plein') && ed.mesureMontree !== mi) requestAnimationFrame(() => el.scrollIntoView({ block: 'start' }));
  ed.mesureMontree = mi;
}

// téléphone : une mesure à la fois, l'original au-dessus de la lecture (ou à côté quand le système est haut), le tout
// dans l'écran sans défiler ; les flèches, la liste ou un glissement du doigt passent à la mesure voisine : parmi celles à
// relire (au départ), ou parmi toutes (ed.toutes)
function panneauMesure(el, { mi, us, pl, parts, justes }) {
  const toutes = listeMesures(), n = toutes.length;
  const douteuses = new Set(mesuresDouteuses().map(([m]) => m));
  if (douteuses.size) ed.aRelu = true;
  // la mesure ouverte reste dans la liste même quand son doute vient de disparaître (corrigée)
  const ms = ed.toutes ? toutes : toutes.filter(([m]) => douteuses.has(m) || m === mi);
  const rang = ms.findIndex(([m]) => m === mi);
  const va = d => { const c = ms[rang + d]; if (c) { envoieHauteur(); ouvreMesure(c[0]); } };
  const choix = `<div class="dp-choix" role="group" aria-label="Mesures à parcourir">
      <button class="mini ${ed.toutes ? '' : 'actif'}" id="dp-relire" aria-pressed="${!ed.toutes}">À relire (${douteuses.size})</button>
      <button class="mini ${ed.toutes ? 'actif' : ''}" id="dp-toutes" aria-pressed="${!!ed.toutes}">Toutes (${n})</button></div>`;
  const brancheChoix = () => {
    $('#dp-relire').onclick = () => { envoieHauteur(); ed.toutes = false; ed.sel = null; ouvreMesure(douteuses.has(mi) ? mi : premiereMesure()); };
    $('#dp-toutes').onclick = () => { envoieHauteur(); ed.toutes = true; ouvreMesure(mi); };
  };
  if (!ed.toutes && !douteuses.size && !ed.sel) {
    el.innerHTML = `${choix}<div class="dp-rien" role="status"><p><b>${ed.aRelu ? '✓ Tout est relu' : '✓ Rien à relire'}</b></p>
      <p class="doux">${ed.aRelu ? 'Il ne reste aucune mesure douteuse.' : 'L\'appli n\'a repéré aucune mesure douteuse dans les voix chantées.'} Tu peux passer aux réglages des voix.</p></div>`;
    brancheChoix();
    ed.mesureMontree = null;
    return;
  }
  const faux = parts.some(pi => comptes(pi, mi).some(x => x.ecart));
  const original = $('#v-orig');
  el.innerHTML = `${choix}
    <div class="dp-nav">
      <button id="dp-avant" aria-label="Mesure précédente" ${rang <= 0 ? 'disabled' : ''}>◀</button>
      <select id="dp-aller" aria-label="Aller à la mesure">${ms.map(([m, num]) => `<option value="${m}" ${m === mi ? 'selected' : ''}>Mesure ${esc(num)}${m !== mi ? '' : !ed.toutes ? (douteuses.has(m) ? ` · ${[...douteuses].indexOf(m) + 1} sur ${douteuses.size}` : ' ✓') : +num === rang + 1 ? ` sur ${n}` : ` (${rang + 1}/${n})`}${ed.toutes && douteuses.has(m) ? ' ⚠' : ''}</option>`).join('')}</select>
      <button id="dp-apres" class="principal" aria-label="Mesure suivante" ${rang >= ms.length - 1 ? 'disabled' : ''}>▶</button></div>
    <div class="dp-actions">
      <button class="mini" id="dp-ecoute">♪ Écouter</button>
      ${us.length ? '<button class="juste" id="dp-juste">✓ Juste</button>' : ''}
      <button class="mini" id="dp-entiere">Partition entière</button></div>
    <div class="dp-vues">
      ${original ? `<div class="dp-extrait dp-ex-scan"><span class="dp-legende">Original</span><div class="dp-place">${pl ? '' : `<p class="doux petit">${ed.placesLues ? 'Cette mesure n\'a pas d\'extrait de l\'original.' : 'Extrait de l\'original en préparation…'}</p>`}</div></div>` : ''}
      <div class="dp-extrait"><span class="dp-legende">Lu par l'appli</span><div id="dp-lu" class="dp-lu"></div></div>
    </div>
    <div class="dp-info">
      ${us.length ? `<ul class="dp-raisons">${us.map(d => `<li><b>${esc(nomPartie(d.part))}</b> : ${d.raisons.length ? d.raisons.map(r => esc(r.replace(/\bvoix (\d+)\b/g, (_, v) => nomVoix(d.part, v)))).join(' ; ') : 'plusieurs petits signes'}</li>`).join('')}</ul>` : ''}
      ${faux ? `<div class="dp-comptes">${parts.map(pi => `<div><b>${esc(nomPartie(pi))}</b> ${compteHtml(pi, mi)}</div>`).join('')}</div>` : ''}
      <p class="doux petit">${parts.length && parts.every(pi => justes.has(`${pi}-${mi}`)) ? '✓ Marquée juste. ' : ''}${us.some(d => d.notes?.length) ? 'En rouge : les notes à vérifier. ' : ''}Touche une note pour la corriger.</p>
    </div>`;
  brancheChoix();
  $('#dp-avant').onclick = () => va(-1);
  $('#dp-apres').onclick = () => va(1);
  $('#dp-aller').onchange = e => { envoieHauteur(); ouvreMesure(+e.target.value); };
  $('#dp-ecoute').onclick = () => ecouteMesure(mi);
  if ($('#dp-juste')) $('#dp-juste').onclick = () => marqueJuste();
  $('#dp-entiere').onclick = () => $('#ed-vue-p').click();
  const vues = $('.dp-vues', el);
  let doigt = null;
  vues.ontouchstart = e => { doigt = e.touches.length === 1 ? [e.touches[0].clientX, e.touches[0].clientY] : null; };
  vues.ontouchend = e => {
    if (!doigt) return;
    const dx = e.changedTouches[0].clientX - doigt[0], dy = e.changedTouches[0].clientY - doigt[1];
    doigt = null;
    if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(dy)) va(dx < 0 ? 1 : -1);
  };
  poseMesure(mi);
  const outils = !$('#palette').hidden;
  if (ed.mesureMontree !== mi || (outils && !ed.outilsVus)) requestAnimationFrame(() => el.scrollIntoView({ block: 'start' }));
  ed.mesureMontree = mi; ed.outilsVus = outils;
}

// les deux extraits, à la même hauteur : côte à côte ou l'un au-dessus de l'autre, selon ce qui les montre le plus grands
async function poseMesure(mi) {
  const el = $('#doute-panneau'), lu = $('#dp-lu');
  let g = null;
  try { g = ed.xmlAffiche ? await svgMesure(mi) : null; } catch (e) { if ($('#dp-lu') === lu) lu.innerHTML = `<p class="erreur petit">${esc(e.message)}</p>`; return; }
  if ($('#dp-lu') !== lu || rangCourant() !== mi) return;  // une autre mesure a été choisie entre-temps
  if (!$('#atelier').classList.contains('seule')) return poseCote(el, lu, g, mi);
  const vues = $('.dp-vues', el), pl = ed.places?.[mi], LEGENDE = 20, ENTRE = 8;
  // place libre : l'écran moins la barre des étapes et ce qui entoure les extraits ; la palette ouverte en prend la moitié
  const largeur = Math.max(200, el.clientWidth - 20);
  const autour = $('.dp-choix', el).offsetHeight + $('.dp-nav', el).offsetHeight + $('.dp-actions', el).offsetHeight + 45;
  const bas = !$('#palette').hidden ? innerHeight * 0.5 : ($('.actions.suite')?.offsetHeight || 0) + Math.min(70, $('.dp-info', el).offsetHeight);
  const haut = Math.max(180, innerHeight - 55 - autour - bas);
  const rs = pl ? cadreScan(pl, mi).ratio : 0, rl = g ? g.W / g.H : rs || 1.5;
  const hCote = Math.min(haut - LEGENDE, (largeur - ENTRE) / (rs + rl));
  const moitie = $('.dp-place, .dp-scan', el) ? haut / 2 - LEGENDE - 3 : haut - LEGENDE;
  const hs = rs ? Math.min(moitie, largeur / rs) : 0, hl = Math.min(moitie, largeur / rl);
  const cote = !!pl && hCote > Math.min(hs, hl);
  vues.classList.toggle('cote-a-cote', cote);
  if (pl) $('.dp-place, .dp-scan', el).outerHTML = extraitScan(pl, mi, largeur, cote ? hCote : hs);
  if (!g) return;
  poseLu(lu, g, Math.min(cote ? hCote : hl, g.H * 5));
}

// ordinateur : l'original à gauche, la lecture à droite, dans la place libre de la fenêtre. Chacun a la moitié de la
// largeur ; ce que l'un n'utilise pas (mesure étroite) va à l'autre. Une ligne entière (place inconnue) passe au-dessus.
function poseCote(el, lu, g, mi) {
  const vues = $('.dp-vues', el), pl = placeMesure(mi), ENTRE = 20, plein = $('#atelier').classList.contains('plein');
  const largeur = Math.max(200, vues.clientWidth - 4), pal = $('#palette');
  // palette sous la mesure (fenêtre étroite) : elle reste collée en bas, la mesure tient au-dessus
  const dessous = !plein && !pal.hidden && innerWidth < 1100 ? Math.min(pal.offsetHeight, innerHeight * 0.42) + 10 : 0;
  const haut = Math.max(150, (plein ? $('.at-centre').clientHeight : innerHeight - $('.barre').offsetHeight - 16 - dessous) - $('.dp-info', el).offsetHeight - 56);
  const rs = pl ? cadreScan(pl, mi).ratio : 0, rl = g ? g.W / g.H : 1.5;
  const cote = !pl?.ligne;
  const hMax = Math.min(haut, g ? g.H * 3 : haut);
  let hs, hl;
  if (!pl) { hs = 0; hl = Math.min(hMax, largeur / rl); }
  else if (cote) {
    const moitie = (largeur - ENTRE) / 2;
    hs = Math.min(haut, moitie / rs); hl = Math.min(hMax, moitie / rl);
    hs = Math.min(haut, (largeur - ENTRE - Math.min(moitie, hl * rl)) / rs);
    hl = Math.min(hMax, (largeur - ENTRE - hs * rs) / rl);
  } else {
    hs = Math.min(haut * 0.45, largeur / rs); hl = Math.min(hMax, haut - hs - 24, largeur / rl);
  }
  vues.classList.toggle('cote-a-cote', cote);
  if (pl) $('.dp-place, .dp-scan', el).outerHTML = extraitScan(pl, mi, largeur, hs);
  if (g) poseLu(lu, g, hl);
}

// la mesure lue, à la hauteur h ; un clic y choisit une note
function poseLu(lu, g, h) {
  const rl = g.W / g.H;
  lu.innerHTML = g.svg;
  const s = $(':scope > svg', lu);
  s.setAttribute('viewBox', `0 0 ${g.W} ${g.H}`);
  s.setAttribute('width', `${Math.floor(h * rl)}px`); s.setAttribute('height', `${Math.floor(h)}px`);
  ed.cibles = null;
  brancheSouris(lu);
  marqueDans('#dp-lu');
}

// téléphone : l'armure et le chiffrage déjà en vigueur ne sont pas répétés (l'original ne les a pas non plus au milieu
// d'une ligne) ; la mesure prend leur place
function sansRappels(xml, doc, mi) {
  const d = new DOMParser().parseFromString(xml, 'application/xml');
  const parts = [...doc.querySelectorAll('score-partwise > part')];
  [...d.querySelectorAll('score-partwise > part')].forEach((p, i) => {
    const ecrite = parts[i]?.querySelectorAll(':scope > measure')[mi];
    for (const tag of ['key', 'time']) {
      if (mi === 0 || ecrite?.querySelector(`:scope > attributes > ${tag}`)) continue;
      p.querySelectorAll(`:scope > measure > attributes > ${tag}`).forEach(x => { if (tag === 'time') x.remove(); else x.setAttribute('print-object', 'no'); });  // (Verovio dessine un chiffrage caché)
    }
  });
  return new XMLSerializer().serializeToString(d);
}

// dessin d'une mesure, gardé tant que ni elle ni la partition ne changent : {svg, W, H}
async function svgMesure(mi) {
  const c = ed.svgMesure;
  if (c && c.mi === mi && c.xml === ed.xmlAffiche) return c;
  const source = ed.xmlAffiche;
  await verovioPret();
  if (!tk2) tk2 = new verovio.toolkit();
  const doc = new DOMParser().parseFromString(source, 'application/xml');
  let xml = tranche(doc, mi, Math.min(listeMesures().length, mi + 1));
  if (petitEcran()) xml = sansRappels(xml, doc, mi);
  tk2.setOptions({ pageWidth: 3000, scale: 40, adjustPageHeight: true, adjustPageWidth: true, breaks: 'none', footer: 'none',
    header: 'none', pageMarginLeft: 10, pageMarginRight: 10, pageMarginTop: 10, pageMarginBottom: 10, lyricSize: 4.2, lyricWordSpace: ESPACE_MOTS, svgHtml5: true });
  tk2.loadData(elisions(xml));
  const svg = sansPolice(tk2.renderToSVG(1));
  const taille = n => parseFloat(svg.match(new RegExp(`<svg[^>]*?\\s${n}="([\\d.]+)`))?.[1]) || 100;
  return ed.svgMesure = { mi, xml: source, svg, W: taille('width'), H: taille('height') };
}

// la lecture de la mesure et de ses voisines, en grand, à côté de l'extrait du scan (second afficheur Verovio : les
// identifiants des notes sont les mêmes que dans la partition entière, un clic choisit la note)
let tk2 = null;
async function dessineMesure(mi) {
  if ($('#dp-lu') && ed.xmlAffiche) return poseMesure(mi);
}

// la mesure choisie est juste : son doute disparaît (une étape d'annulation), puis on passe à la suivante
async function marqueJuste() {
  const mi = rangCourant();
  if (mi == null) return toast('Choisis d\'abord une mesure.');
  const vues = partiesVues(), der = listeMesures().length - 1;
  const faux = ed.index.portees.some((_, pi) => vues[pi] && comptes(pi, mi).some(x => x.ecart > 0 || (x.ecart < 0 && mi !== 0 && mi !== der)));
  const ok = await opere('juste', `m0-${mi}`, {});
  if (!ok) return;
  toast(faux ? 'Mesure marquée juste, mais une voix n\'a pas le bon nombre de temps : vérifie le chiffrage ou les durées.' : 'Mesure marquée juste', faux);
  if (mesuresDouteuses().length) allerDoute(1);
}

async function dessineLu(garderPosition = true) {
  const el = $('#v-lu'); if (!el) return;
  let xml;
  try {
    xml = await api.texte(`/api/projets/${etat.id}/edition.musicxml?v=${Date.now()}`);
    if (!el.isConnected) return;
    xml = nomsPupitres(xml);
    if (ed.cachees?.size && !$('#ed-acc')?.checked) xml = sansParties(xml, ed.cachees);
    xml = pourEditeur(xml, ed.coupletVu);
    ed.xmlAffiche = xml;
    // la mesure en grand d'abord : c'est elle qu'on regarde en corrigeant, et elle se dessine vite
    if (rangCourant() != null && $('#dp-lu')) await dessineMesure(rangCourant());
    const haut = el.scrollTop, gauche = el.scrollLeft;
    await rendXml(el, xml, { scale: +$('#ed-zoom').value, parPage: SCAN(etat.P) });
    if (garderPosition) { el.scrollTop = haut; el.scrollLeft = gauche; }
  } catch (e) { el.innerHTML = `<p class="erreur">${esc(e.message)}</p>`; return; }
  if (!el.isConnected) return;
  ed.largeurRendu = el.clientWidth;
  marque();
  montreSel();
}

function marque() { marqueDans('#v-lu'); marqueDans('#dp-lu'); cadreOriginal(); $('#pal-vide') && ($('#pal-vide').hidden = !!(ed.sel || ed.mesure || ed.passage)); }

// note choisie, portées douteuses et mesure courante surlignées dans une vue de la partition
function marqueDans(racine) {
  $$(`${racine} .sel, ${racine} .douteuse, ${racine} .doute-fort, ${racine} .courante`).forEach(x => x.classList.remove('sel', 'douteuse', 'doute-fort', 'courante'));
  // la mesure en grand entoure les notes douteuses : la portée entière n'y est colorée que si aucune note n'est désignée
  const vusIci = doutesVus(), designees = new Set(racine === '#dp-lu' ? vusIci.filter(d => d.notes?.length).map(d => d.rang) : []);
  for (const d of vusIci) {
    if (designees.has(d.rang)) continue;
    const g = gMesure(d.rang, racine);
    const st = g && staffRendu(g, d.part, d.staff);
    if (st) st.classList.add('douteuse', ...(d.indice >= (ed.index.niveaux?.[0] ?? 0.5) ? ['doute-fort'] : []));
  }
  const mi = rangCourant();
  if (mi != null) { const g = gMesure(mi, racine); if (g) g.classList.add('courante'); }
  for (const l of ed.index?.portees || []) for (const x of l) if (x.cache) $(`${racine} [data-id="${CSS.escape(x.id)}"]`)?.classList.add('cache');
  const el = $(racine);
  if (!el) return;
  el.querySelectorAll(':scope > .anneau.sel, :scope > .anneau.doute').forEach(x => x.remove());
  // la mesure en grand : les notes douteuses entourées en rouge
  if (racine === '#dp-lu') {
    for (const d of vusIci) {
      if (d.rang !== mi) continue;
      for (const id of d.notes || []) { const g = $(`${racine} [data-id="${CSS.escape(id)}"]`); if (g) anneau(el, g, 'doute', true); }
    }
  }
  if (ed.sel) {
    const g = $(`${racine} [data-id="${CSS.escape(ed.sel)}"]`);
    if (g) { g.classList.add('sel'); anneau(el, g, 'sel'); }
  }
}

function clicPartition(e) {
  const id = noteVisee(e.currentTarget, e);
  if (id) return selectionne(id);
  const m = e.target.closest('g.measure');
  if (m) {
    // portée cliquée : la partie qui va avec (pour la palette de la mesure)
    const st = e.target.closest('g.staff');
    const mi = +(m.dataset.id || 'm0-0').split('-')[1];
    let pi = +(m.dataset.id || 'm0-0').slice(1).split('-')[0];
    if (st) {
      const k = $$(':scope > .staff', m).indexOf(st), vues = partiesVues(), n = ed.index.portees_par_partie || [];
      for (let p = 0, c = 0; p < vues.length; p++) { if (!vues[p]) continue; if (k < c + (n[p] || 1)) { pi = p; break; } c += n[p] || 1; }
    }
    ed.sel = null; ed.mesure = `m${pi}-${mi}`; marque(); palette(); panneauDoute(); barreDoutes();
  }
}

function selectionne(id, defile = false) {
  if (ed.attente && ed.attente.id !== id) envoieHauteur();
  ed.sel = id; ed.mesure = null;
  const x = ed.infos[id];
  if (x) ed.mesure = `m${x.portee}-${x.mesure}`;
  // panneau des paroles ouvert et pas encore touché : il repart de la nouvelle note
  if (ed.passage && !ed.passage.modifie && x) return ouvrePassage(id);
  marque(); palette(); panneauDoute(); barreDoutes();
  montreSel(defile);
}

// figures : type MusicXML, signe, nom, touche, durée en noires (« temps » comme dans le compte de la mesure)
const FIGURES = [['whole', '𝅝', 'ronde', 7, 4], ['half', '𝅗𝅥', 'blanche', 6, 2], ['quarter', '♩', 'noire', 5, 1], ['eighth', '♪', 'croche', 4, 0.5], ['16th', '𝅘𝅥𝅯', 'double croche', 3, 0.25], ['32nd', '𝅘𝅥𝅰', 'triple croche', 2, 0.125]];
const ALTERATIONS = { '-2': '𝄫', '-1': '♭', 0: '', 1: '♯', 2: '𝄪' };

// « noire (1 temps) », « blanche pointée (3 temps) »
function nomDuree(x) {
  const f = FIGURES.find(f => f[0] === x.type);
  if (!f) return x.nolet ? 'note serrée' : 'durée inconnue';
  // notes serrées : 3 croches dans le temps de 2 font chacune 1/3 de temps
  const [na, nn] = Array.isArray(x.nolet) ? x.nolet : x.nolet ? [3, 2] : [1, 1];
  const q = f[4] * (x.points === 1 ? 1.5 : x.points === 2 ? 1.75 : 1) * nn / na;
  const nom = x.silence ? f[2].replace('ronde', 'pause').replace('blanche', 'demi-pause') : f[2];
  return `${nom}${x.points === 1 ? ' pointée' : x.points === 2 ? ' double pointée' : ''}${!x.nolet ? '' : na === 3 && nn === 2 ? ' de triolet' : `, ${na} dans le temps de ${nn}`} (${temps(q)})`;
}

// texte d'une note pour un choriste : « Ré5 · noire (1 temps) », « Silence · demi-pause (2 temps) »
function texteNote(x) {
  if (x.silence) return `${x.cache ? 'Silence caché' : 'Silence'} · ${nomDuree(x)}`;
  return `${NOMS_PAS[x.step] || '?'}${ALTERATIONS[x.alter || 0] || ''}${x.octave} · ${nomDuree(x)}`;
}

// nom d'une voix d'une portée : le pupitre quand la structure le dit (« Soprano »), sinon « Portée 1, voix 2 »
function nomVoix(pi, v) {
  const P = etat.P;
  const vs = [...new Set((ed.index.portees[pi] || []).filter(x => !x.silence).map(x => x.voix))]
    .sort((a, b) => (+a - +b) || String(a).localeCompare(String(b)));
  const st = ed.index.portees.length === (P.structure || []).length ? P.structure.find(s => s.index === pi) : null;
  const pus = st && st.chante !== false ? (st.pupitres || [{ nom: st.nom }]) : null;
  const k = vs.indexOf(v);
  if (pus && pus.length > 1 && vs.length > 1) {
    if (k === 0) return pus[0].nom;
    if (k === vs.length - 1) return pus.at(-1).nom;
  }
  if (pus && pus.length === 1 && vs.length <= 1) return pus[0].nom;
  return vs.length > 1 || k < 0 ? `${nomPartie(pi)}, voix ${k < 0 ? v : k + 1}` : nomPartie(pi);
}

function palette() {
  const pal = $('#palette'); if (!pal) return;
  if (ed.passage) { pal.hidden = false; return palettePassage(pal); }
  const x = ed.sel && ed.infos[ed.sel];
  if (!x && (!ed.mesure || mesureParMesure())) { pal.hidden = true; return; }
  pal.hidden = false;
  const [pi, mi] = (ed.mesure || 'm0-0').slice(1).split('-').map(Number);
  const num = x ? x.num : (listeMesures().find(([m]) => m === mi) || [, mi + 1])[1];
  const couplets = x ? [...new Set(['1', ...Object.keys(x.paroles)])].sort() : ['1'];
  if (!couplets.includes(ed.couplet)) ed.couplet = '1';
  // armure et chiffrage en vigueur ici : les menus partent de ces valeurs (« appliquer » sans rien changer ne change rien)
  const [fifths, beats, beatType] = (ed.index.attributs?.[pi] || [])[mi] || [0, 4, 4];
  const autres = voixChantees().filter(v => !(v.pi === pi && x && v.voix === x.voix));
  const nm = listeMesures().length;
  // téléphone : une famille d'outils à la fois (onglets) ; sur ordinateur, elles sont toutes affichées
  const volets = [...(x && !x.silence ? [['hauteur', 'Hauteur']] : []), ...(x ? [['duree', 'Durée']] : []),
    ...(x && !x.silence ? [['paroles', 'Paroles']] : []), ['notes', 'Notes'], ['mesure', 'Mesure']];
  const volet = volets.some(([v]) => v === ed.volet) ? ed.volet : volets[0][0];
  pal.dataset.volet = volet;
  pal.innerHTML = `
    <div class="pal-tete"><b>${x ? esc(texteNote(x)) : `Mesure ${esc(num)}`}</b>
      <span class="doux">mesure ${esc(num)} · ${x ? esc(nomVoix(pi, x.voix)) : esc(nomPartie(pi))}</span>
      <span class="pal-compte" title="Nombre de temps de chaque voix dans la mesure, après chaque correction">${compteHtml(pi, mi)}</span>
      <span class="espace"></span>
      <button class="mini" id="p-ecoute" title="Écouter à partir d'ici (Espace)">▶ <span class="lib">d'ici</span></button>
      <button class="mini" id="p-annule" ${ed.index.annulable ? '' : 'disabled'} title="Annuler la dernière correction (Ctrl+Z)">↶ <span class="lib">Annuler</span></button>
      <button class="mini" id="p-retablit" ${ed.index.retablissable ? '' : 'disabled'} title="Refaire ce qu'on vient d'annuler (Ctrl+Y)">↷ <span class="lib">Rétablir</span></button>
      <button class="mini" id="p-ferme" title="Fermer (Échap)">✕</button></div>
    <div class="pal-volets" role="tablist">${volets.map(([v, t]) => `<button role="tab" data-volet="${v}" aria-selected="${v === volet}">${t}</button>`).join('')}</div>
    ${x && x.cache ? '<p class="pal-cache petit">Ce silence est <b>caché</b> sur la partition lue (montré en gris ici) : s\'il n\'est pas sur le scan, supprime-le.</p>' : ''}
    <div class="groupe pal-ajout" data-v="notes"><span>Notes</span>
      <button data-ajout="avant" title="Nouvelle note juste avant, même hauteur et même durée (I)">＋ avant <kbd>I</kbd></button>
      <button data-ajout="apres" class="pal-cle" title="Nouvelle note juste après, même hauteur et même durée (N)">＋ après <kbd>N</kbd></button>
      ${!x || !x.silence ? `<button data-ajout="accord" title="Nouvelle note chantée en même temps, un peu plus haut (Maj+N)">＋ en même temps <kbd>Maj+N</kbd></button>` : ''}
      ${x ? `<button id="p-supprime" class="pal-retire" title="Supprimer (Suppr)">✕ Supprimer <kbd>Suppr</kbd></button>
      <button data-op="silence" title="${x.silence ? 'Changer le silence en note' : 'Changer la note en silence'} (0)">${x.silence ? 'Silence → note' : 'Note → silence'} <kbd>0</kbd></button>` : ''}
      ${x && !x.silence ? `<button data-op="voix" id="p-voix" title="La note est tenue pendant que les notes suivantes sont chantées (par un autre pupitre ou une autre division) : elle passe à part, au même instant, et les suivantes reculent à sa place (V)">⇉ Tenue pendant les suivantes <kbd>V</kbd></button>` : ''}</div>
    ${x ? `<div class="pal-groupes">
      ${x.silence ? '' : `<div class="groupe" data-v="hauteur"><span>Hauteur</span>
        <button data-op="hauteur" data-pas="1" title="Un cran plus aigu (↑)">▲ plus aigu</button><button data-op="hauteur" data-pas="-1" title="Un cran plus grave (↓)">▼ plus grave</button>
        <button data-op="hauteur" data-octave="1" title="Une octave plus aigu (Ctrl+↑)">▲ octave</button><button data-op="hauteur" data-octave="-1" title="Une octave plus grave (Ctrl+↓)">▼ octave</button>
        <button data-op="hauteur" data-alter="1" class="${x.alter === 1 ? 'actif' : ''}" title="Dièse : un demi-ton plus haut">♯ dièse</button><button data-op="hauteur" data-alter="-1" class="${x.alter === -1 ? 'actif' : ''}" title="Bémol : un demi-ton plus bas">♭ bémol</button>
        <button data-op="hauteur" data-alter="0" title="Bécarre : ni dièse ni bémol">♮</button><button data-op="hauteur" data-alter="armure" title="Comme l'armure (les dièses ou bémols du début de la ligne)">comme au début</button>
        <span class="doux petit">ou glisse la note vers le haut ou le bas</span></div>`}
      <div class="groupe" data-v="duree"><span>Durée</span>
        ${FIGURES.slice(0, 5).map(([t, s, nom, k, q]) => `<button data-op="duree" data-type="${t}" class="${x.type === t ? 'actif' : ''}" title="${nom}, ${temps(q)} (touche ${k})">${s} <small>${nom === 'double croche' ? '¼' : temps(q).replace(' temps', '')}</small></button>`).join('')}
        <button data-op="duree" data-points="${x.points ? 0 : 1}" class="${x.points ? 'actif' : ''}" title="Pointée : une fois et demie plus longue (.)">· pointée</button>
        ${x.nolet ? `<button id="p-nolet" class="actif" title="Ces notes ne sont plus serrées : chacune reprend sa durée normale (T)">✕ défaire le triolet <kbd>T</kbd></button>`
          : `<button id="p-nolet" title="Cette note et les 2 suivantes se chantent dans le temps de 2 : trois croches font un temps, trois noires font deux temps (le « 3 » écrit au-dessus des notes sur la partition) (T)">3 notes dans le temps de 2 <kbd>T</kbd></button>
        <select id="p-nolet-n" title="Autres groupes de notes serrées"><option value="">autre…</option><option value="2|3">2 notes dans le temps de 3</option><option value="5|4">5 notes dans le temps de 4</option><option value="6|4">6 notes dans le temps de 4</option></select>`}</div>
      ${x.silence ? '' : `<div class="groupe pal-paroles" data-v="paroles"><span>Paroles</span>
        <select id="p-couplet" title="Couplet">${couplets.map(c => `<option value="${c}" ${c === ed.couplet ? 'selected' : ''}>couplet ${c}</option>`).join('')}<option value="+">+ couplet</option></select>
        <input type="text" id="p-texte" value="${esc(x.paroles[ed.couplet] || '')}" placeholder="syllabe (« glo- » si le mot continue)" size="22">
        <label class="case petit" title="Cette note se chante bouche fermée, sans paroles (« m »)"><input type="checkbox" id="p-fermee" ${x.paroles[ed.couplet] === FERMEE ? 'checked' : ''}>bouche fermée</label>
        <span class="petit doux">Entrée : valider et passer à la note suivante</span>
        <button class="mini" id="p-bloc-ouvre" title="Corriger les paroles de tout le passage d'un coup (P)">Tout le passage…</button></div>`}
    </div>` : ''}
    <div class="groupe pal-mesure" data-v="mesure"><span>Mesure ${esc(num)}</span>
      <button id="p-mes-avant" title="Ajouter une mesure vide avant celle-ci, dans toutes les portées (mesure oubliée par la lecture)">＋ mesure avant</button>
      <button id="p-mes-apres" title="Ajouter une mesure vide après celle-ci, dans toutes les portées">＋ mesure après</button>
      <button id="p-mes-retire" class="pal-retire" title="Retirer cette mesure de toutes les portées (mesure lue en trop)">✕ retirer la mesure</button>
      <span class="sep"></span>
      <span class="doux petit">${esc(nomPartie(pi))}, d'ici à la fin :</span>
      <button id="p-oct-haut" title="Toutes les notes de cette portée, de cette mesure à la fin, une octave plus aigu">▲ octave</button>
      <button id="p-oct-bas" title="Toutes les notes de cette portée, de cette mesure à la fin, une octave plus grave">▼ octave</button></div>
    ${autres.length ? `<div class="groupe pal-copie" data-v="mesure"><span>Copier</span>
      <span class="petit">${x ? esc(nomVoix(pi, x.voix)) : esc(nomPartie(pi))}, mesures ${esc(num)} à</span>
      <input type="number" id="p-copie-a" min="${mi + 1}" max="${nm}" value="${mi + 1}" style="width:3.8rem" title="Dernière mesure copiée (rang dans la partition)">
      <span class="petit">vers</span>
      <select id="p-copie-vers">${autres.map(v => `<option value="${v.pi}|${esc(v.voix)}">${esc(nomVoix(v.pi, v.voix))}</option>`).join('')}</select>
      <label class="case petit"><input type="checkbox" id="p-copie-paroles" checked>avec les paroles</label>
      <button id="p-copie" title="Les notes copiées remplacent celles de la voix choisie dans ces mesures (pupitre oublié par la lecture, qui chante comme un autre)">Copier</button></div>` : ''}
    <details class="pal-plus" data-v="mesure"><summary>Plus…</summary><div class="groupe">
      ${x && !x.silence ? `<button data-op="liaison" class="${x.lie.includes('start') ? 'actif' : ''}" title="Liaison de tenue : la note continue sur la suivante de même hauteur, sans nouvelle attaque (+)">Liée à la suivante</button>` : ''}
      ${x ? `<button data-op="point_orgue" class="${x.po ? 'actif' : ''}" title="Point d'orgue : la note est tenue plus longtemps">Point d'orgue</button>` : ''}
      <span class="sep"></span>
      <label title="Nombre de temps par mesure / figure d'un temps (chiffrage écrit au début de la ligne)">mesure à <input type="number" id="p-temps" min="1" max="32" value="${beats}" style="width:3.2rem"> / <select id="p-unite">${[1, 2, 4, 8, 16].map(u => `<option ${u === beatType ? 'selected' : ''}>${u}</option>`).join('')}</select></label>
      <button id="p-chiffrage" class="mini" title="À partir de cette mesure, dans toutes les portées">appliquer d'ici</button>
      <label title="Dièses ou bémols écrits au début de chaque ligne">armure <select id="p-armure">${Array.from({ length: 15 }, (_, i) => i - 7).map(f => `<option value="${f}" ${f === fifths ? 'selected' : ''}>${f === 0 ? 'ni dièse ni bémol' : Math.abs(f) + (f > 0 ? ' ♯' : ' ♭')}</option>`).join('')}</select></label>
      <button id="p-armure-ok" class="mini" title="À partir de cette mesure, dans toutes les portées">appliquer d'ici</button></div></details>`;
  $$('.pal-volets button', pal).forEach(b => b.onclick = () => {
    pal.dataset.volet = ed.volet = b.dataset.volet;
    $$('.pal-volets button', pal).forEach(o => o.setAttribute('aria-selected', o === b));
  });
  $$('[data-ajout]', pal).forEach(b => b.onclick = () => ajouteNote(b.dataset.ajout));
  if ($('#p-supprime')) $('#p-supprime').onclick = supprimeNote;
  $$('[data-op]', pal).forEach(b => b.onclick = () => {
    if (b.dataset.op === 'hauteur' && (b.dataset.pas || b.dataset.octave)) return hauteurDifferee(+(b.dataset.pas || 0), +(b.dataset.octave || 0));
    if (b.dataset.op === 'voix') return tenue();
    const kw = {};
    for (const k of ['pas', 'octave', 'type', 'points', 'ou']) if (b.dataset[k] !== undefined) kw[k] = isNaN(+b.dataset[k]) ? b.dataset[k] : +b.dataset[k];
    if (b.dataset.alter !== undefined) kw.alter = b.dataset.alter === 'armure' ? 'armure' : +b.dataset.alter;
    opere(b.dataset.op, ed.sel, kw);
  });
  const mid = `m${pi}-${mi}`;
  $('#p-ferme').onclick = () => { envoieHauteur(); ed.sel = null; if (!mesureParMesure()) ed.mesure = null; marque(); palette(); panneauDoute(); barreDoutes(); };
  $('#p-annule').onclick = annule;
  $('#p-retablit').onclick = retablit;
  if ($('#p-nolet')) $('#p-nolet').onclick = () => nolet();
  if ($('#p-nolet-n')) $('#p-nolet-n').onchange = e => { const [n, dans] = e.target.value.split('|').map(Number); if (n) nolet(n, dans); };
  $('#p-ecoute').onclick = () => ecouteDepuis(ed.sel);
  $('#p-mes-avant').onclick = () => opereMesure('mesure', mid, { ou: 'avant' }, 'Mesure vide ajoutée avant : remplis-la avec ＋ ou en copiant une voix.');
  $('#p-mes-apres').onclick = () => opereMesure('mesure', mid, { ou: 'apres' }, 'Mesure vide ajoutée après : remplis-la avec ＋ ou en copiant une voix.');
  $('#p-mes-retire').onclick = () => {
    if (!confirm(`Retirer la mesure ${num} de toutes les portées ? (Annuler la remet.)`)) return;
    opereMesure('supprime_mesure', mid, {}, `Mesure ${num} retirée.`);
  };
  $('#p-oct-haut').onclick = () => opere('octave_portee', mid, { octave: 1 });
  $('#p-oct-bas').onclick = () => opere('octave_portee', mid, { octave: -1 });
  if ($('#p-copie')) $('#p-copie').onclick = () => {
    const [vpi, vv] = $('#p-copie-vers').value.split('|');
    const a = Math.max(mi, Math.min(nm, +$('#p-copie-a').value || mi + 1) - 1);
    const voix = x ? x.voix : (comptes(pi, mi)[0]?.voix || '1');
    opere('copie', mid, { voix, vers: [+vpi, vv], a, paroles: $('#p-copie-paroles').checked });
  };
  $('#p-chiffrage').onclick = () => opere('chiffrage', mid, { temps: +$('#p-temps').value, unite: +$('#p-unite').value });
  $('#p-armure-ok').onclick = () => opere('armure', mid, { fifths: +$('#p-armure').value });
  const txt = $('#p-texte');
  if (txt) {
    $('#p-couplet').onchange = e => {
      ed.couplet = e.target.value === '+' ? String(couplets.length + 1) : e.target.value;
      // la partition lue montre le couplet qu'on corrige
      if (ed.coupletVu && ed.coupletVu !== 'tous' && ed.coupletVu !== ed.couplet) { ed.coupletVu = ed.couplet; majCoupletVu(); dessineLu(true); }
      palette(); $('#p-texte').focus();
    };
    txt.onkeydown = async e => {
      if (e.key === 'Enter' || e.key === ' ' || (e.key === '-' && txt.selectionStart === txt.value.length)) {
        e.preventDefault();
        const v = txt.value + (e.key === '-' ? '-' : '');
        await opere('paroles', ed.sel, { texte: v, couplet: ed.couplet }, false);
        voisine(1);
        $('#p-texte') && $('#p-texte').focus();
      } else if (e.key === 'Escape') txt.blur();
      e.stopPropagation();
    };
    $('#p-fermee').onchange = e => opere('paroles', ed.sel, { texte: e.target.checked ? FERMEE : '', couplet: ed.couplet });
    $('#p-bloc-ouvre').onclick = () => ouvrePassage(ed.sel);
  }
}

// notes serrées dans un temps (triolet : 3 notes dans le temps de 2) à partir de la note choisie ; sur une note déjà
// serrée, le groupe se défait
async function nolet(n = 3, dans = 2) {
  const x = ed.sel && ed.infos[ed.sel];
  if (!x) return toast('Choisis d\'abord la première note du groupe.');
  const defait = !!x.nolet;
  if (await opere('nolet', ed.sel, defait ? {} : { n, dans }))
    toast(defait ? 'Les notes reprennent leur durée normale.' : `${n} notes dans le temps de ${dans} : vérifie le compte des temps.`);
}

// la note choisie est tenue pendant les suivantes : elle passe à part (voix de la portée qui ne chante pas ici, ou
// nouvelle), la suite de sa voix recule à sa place
async function tenue() {
  if (!ed.sel || !ed.infos[ed.sel] || ed.infos[ed.sel].silence) return toast('Choisis d\'abord la note tenue (pas un silence).');
  const id = ed.sel;
  if (await opere('voix', id)) toast('La note est tenue à part ; les notes suivantes reculent à sa place. Vérifie le compte des temps.');
}

// ajout ou retrait d'une mesure : les identifiants des mesures suivantes changent, la mesure choisie est rechargée
async function opereMesure(op, mid, kw, message) {
  const [pi, mi] = mid.slice(1).split('-').map(Number);
  ed.sel = null;
  const ok = await opere(op, mid, kw);
  if (!ok) return;
  const nmes = listeMesures().length;
  const cible = op === 'mesure' ? (kw.ou === 'avant' ? mi : mi + 1) : Math.min(mi, nmes - 1);
  ed.mesure = `m${pi}-${cible}`;
  marque(); palette(); panneauDoute(); barreDoutes();
  toast(message);
}

// --- paroles d'une voix d'un coup : « Ky-ri-e e-le-i-son », « _ » = note tenue --------------
// (même découpage que edition.decoupe_paroles côté serveur)
function decoupeParoles(t) {
  const out = [];
  for (const mot of t.replace(/[–‑]/g, '-').split(/\s+/).filter(Boolean)) {
    if (/^_+$/.test(mot)) { for (const _ of mot) out.push(null); continue; }
    const suite = mot.startsWith('-'), apres = mot.endsWith('-');
    const parts = mot.replace(/^-+|-+$/g, '').split('-').map(p => p.replace(/^_+|_+$/g, '')).filter(Boolean);
    if (!parts.length) continue;
    parts.forEach((s, i) => {
      const debut = i === 0 && !suite, fin = i === parts.length - 1 && !apres;
      out.push([s, debut && fin ? 'single' : debut ? 'begin' : fin ? 'end' : 'middle']);
    });
  }
  return out;
}

// « syllabe » d'une note chantée bouche fermée (fredonne.MARQUE côté serveur)
const FERMEE = '(m)';

// --- éditeur de paroles par passage : une voix, des mesures, tous les couplets, copie vers d'autres voix ---

// voix chantables de la partition lue : [{ pi, voix, nom }] (nommées par leur pupitre quand on le sait)
function voixChantees() {
  const P = etat.P, out = [];
  const montre = $('#ed-acc')?.checked;
  ed.index.portees.forEach((l, pi) => {
    if (ed.cachees?.has(pi) && !montre) return;
    const vs = [...new Set(l.filter(x => !x.silence).map(x => x.voix))]
      .sort((a, b) => (+a - +b) || String(a).localeCompare(String(b)));
    if (!vs.length) return;
    const nomP = P.portees[pi] ? P.portees[pi].nom : `Portée ${pi + 1}`;
    const st = ed.index.portees.length === (P.structure || []).length ? P.structure.find(s => s.index === pi) : null;
    const pus = st && st.pupitres && st.pupitres.length === vs.length && vs.length > 1 ? st.pupitres : null;
    const sens = vs.length === 2 ? [' (hampes en haut)', ' (hampes en bas)'] : [];
    vs.forEach((v, k) => out.push({ pi, voix: v, nom: pus ? pus[k].nom : vs.length > 1 ? `${nomVoix(pi, v)}${sens[k] || ''}` : nomPartie(pi) }));
  });
  return out;
}

// notes de la voix qui portent une syllabe dans les mesures de à a : têtes d'accord, ni silences ni suites de liaison
// (comme Edition._attaques_passage côté serveur)
function notesPassage(pi, voix, de, a) {
  return (ed.index.portees[pi] || []).filter(x => x.voix === voix && x.mesure >= de && x.mesure <= a
    && !x.silence && !x.accord && !x.lie.includes('stop'));
}

// paroles actuelles de ces notes, réécrites en une ligne (pour les corriger plutôt que tout retaper) ;
// « -ri » au début : le passage commence au milieu d'un mot
function texteVoix(notes, couplet) {
  let s = '', ouvert = false, trou = false;
  for (const x of notes) {
    const p = x.paroles[couplet] || '';
    if (!p) { s += (s ? ' ' : '') + '_'; trou = true; continue; }
    const t = p.replace(/-$/, ''), suite = (x.suite || []).includes(couplet);
    // collée à la précédente seulement si le mot continue vraiment ; « -t » = suite d'un mot (après un mélisme,
    // en tête de passage, ou fin de mot orpheline laissée par la lecture : on la garde telle quelle)
    if (ouvert && suite && !trou) s += t;
    else s += (s ? ' ' : '') + (suite ? '-' : '') + t;
    ouvert = p.endsWith('-'); trou = false;
    if (ouvert) s += '-';
  }
  return s.replace(/(\s+_)+\s*$/, '').replace(/^(_\s*)+$/, '');
}

// mesures (indices) du système affiché qui contient la mesure mi
function mesuresSysteme(mi) {
  const g = $(`#v-lu [data-id="m0-${mi}"]`);
  const sys = g && g.closest('g.system');
  if (!sys) return null;
  const ms = $$('g.measure', sys).map(m => +(m.dataset.id || '').split('-')[1]).filter(n => !isNaN(n));
  return ms.length ? [Math.min(...ms), Math.max(...ms)] : null;
}

function listeMesures() {
  const vu = new Map();
  for (const l of ed.index.portees) for (const x of l) if (!vu.has(x.mesure)) vu.set(x.mesure, x.num);
  return [...vu.entries()].sort((a, b) => a[0] - b[0]);
}

function ouvrePassage(id) {
  const vs = voixChantees();
  if (!vs.length) return toast('Aucune voix chantée dans la partition lue.');
  const x = id && ed.infos[id];
  let v = x ? vs.find(w => w.pi === x.portee && w.voix === x.voix) : null;
  if (!v && x) v = vs.find(w => w.pi === x.portee);
  if (!v && ed.mesure) v = vs.find(w => w.pi === +ed.mesure.slice(1).split('-')[0]);
  v = v || vs[0];
  const mi = x ? x.mesure : ed.mesure ? +ed.mesure.split('-')[1] : 0;
  const sys = mesuresSysteme(mi);
  const fin = listeMesures().at(-1)?.[0] ?? mi;
  const copies = ed.passage ? ed.passage.copies : new Set();
  const a = sys ? Math.max(sys[1], mi) : Math.min(mi + 3, fin);
  // sans note choisie : la première voix qui chante dans ces mesures
  if (!x) v = vs.find(w => w.pi === v.pi && notesPassage(w.pi, w.voix, mi, a).length)
    || vs.find(w => notesPassage(w.pi, w.voix, mi, a).length) || v;
  ed.passage = { pi: v.pi, voix: v.voix, de: mi, a, copies };
  remplitPassage();
  palette();
  const t = $('#pa-textes textarea'); if (t) { t.focus(); t.setSelectionRange(t.value.length, t.value.length); }
}

// textes de chaque couplet présent dans le passage de la voix corrigée
function remplitPassage() {
  const p = ed.passage;
  const notes = notesPassage(p.pi, p.voix, p.de, p.a);
  const cs = [...new Set(['1', ...notes.flatMap(x => Object.keys(x.paroles))])]
    .sort((a, b) => (+a - +b) || a.localeCompare(b));
  // couplet chanté bouche fermée d'un bout à l'autre du passage : la case est cochée, sans texte
  p.fermees = new Set(cs.filter(c => notes.length && notes.every(x => x.paroles[c] === FERMEE)));
  p.couplets = Object.fromEntries(cs.map(c => [c, p.fermees.has(c) ? '' : texteVoix(notes, c)]));
  p.copies.delete(`${p.pi}:${p.voix}`);
  p.modifie = false;
}

// passage suivant / précédent : le système d'après ou d'avant (4 mesures quand on ne voit pas les systèmes)
function deplacePassage(d) {
  const p = ed.passage, ms = listeMesures().map(m => m[0]);
  if (p.modifie && !confirm('Les paroles tapées ici ne sont pas posées. Changer de passage quand même ?')) return;
  const bord = d > 0 ? ms.find(m => m > p.a) : [...ms].reverse().find(m => m < p.de);
  if (bord === undefined) return toast(d > 0 ? 'C\'est la fin de la partition.' : 'C\'est le début de la partition.');
  const sys = mesuresSysteme(bord);
  if (sys) { p.de = sys[0]; p.a = sys[1]; }
  else if (d > 0) { p.de = bord; p.a = Math.min(bord + 3, ms.at(-1)); }
  else { p.a = bord; p.de = Math.max(bord - 3, ms[0]); }
  remplitPassage(); palette();
  const g = $(`#v-lu [data-id="m0-${p.de}"]`); if (g) g.scrollIntoView({ block: 'center' });
}

function fermePassage() {
  if (ed.passage?.modifie && !confirm('Les paroles tapées ici ne sont pas posées. Fermer quand même ?')) return;
  ed.passage = null; marqueApercu([]); palette();
}

// bilan d'une voix : syllabes contre notes, par couplet
function bilanVoix(notes, couplets, fermees) {
  return Object.entries(couplets).map(([c, t]) => {
    const n = decoupeParoles(t).length, d = n - notes.length;
    const coup = Object.keys(couplets).length > 1 ? `couplet ${esc(c)} : ` : '';
    if (fermees.has(c)) return `<span class="ok">${coup}✓ bouche fermée</span>`;
    if (!n) return `<span class="doux">${coup}aucune parole (celles du passage seront effacées)</span>`;
    if (d > 0) return `<span class="erreur">${coup}${d} syllabe${d > 1 ? 's' : ''} de trop (laissée${d > 1 ? 's' : ''} de côté)</span>`;
    if (d < 0) return `<span class="erreur">${coup}${-d} note${d < -1 ? 's' : ''} sans syllabe</span>`;
    return `<span class="ok">${coup}✓ ${n} syllabe${n > 1 ? 's' : ''} pour ${n} note${n > 1 ? 's' : ''}</span>`;
  }).join(' · ');
}

function palettePassage(pal) {
  const p = ed.passage;
  const vs = voixChantees();
  const ms = listeMesures();
  const notes = notesPassage(p.pi, p.voix, p.de, p.a);
  pal.innerHTML = `
    <div class="pal-tete"><b>Paroles du passage</b>
      <span class="doux petit">Recopie la ligne comme elle est imprimée ; elle est posée sur les notes du passage, une syllabe par note.</span>
      <span class="espace"></span>
      <button class="mini" id="p-annule" ${ed.index.annulable ? '' : 'disabled'} title="Ctrl+Z">↶ Annuler</button>
      <button class="mini" id="pa-ferme" title="Échap">✕</button></div>
    <div class="ligne-champs pa-choix" style="align-items:flex-end">
      <label class="champ"><span>Voix</span><select id="pa-voix">${vs.map((v, k) => `<option value="${k}" ${v.pi === p.pi && v.voix === p.voix ? 'selected' : ''}>${esc(v.nom)}</option>`).join('')}</select></label>
      <label class="champ"><span>Mesures</span><span><select id="pa-de">${ms.map(([mi, num]) => `<option value="${mi}" ${mi === p.de ? 'selected' : ''}>${esc(num)}</option>`).join('')}</select>
        à <select id="pa-a">${ms.map(([mi, num]) => `<option value="${mi}" ${mi === p.a ? 'selected' : ''}>${esc(num)}</option>`).join('')}</select></span></label>
      <button class="mini" id="pa-prec" title="Système précédent">◀ Passage précédent</button>
      <button class="mini" id="pa-suiv" title="Système suivant">Passage suivant ▶</button>
    </div>
    <div id="pa-textes">${Object.entries(p.couplets).map(([c, t]) => `<div class="pa-couplet"><span>Couplet ${esc(c)}</span>
      <textarea rows="2" spellcheck="false" data-c="${esc(c)}" aria-label="Paroles du couplet ${esc(c)}" placeholder="${p.fermees.has(c) ? 'Chanté bouche fermée' : 'Ky-ri-e e-lei-son, Chris- _ -te'}" ${p.fermees.has(c) ? 'disabled' : ''}>${esc(p.fermees.has(c) ? '' : t)}</textarea>
      <label class="case petit" title="Toutes les notes du passage se chantent bouche fermée, sans paroles (« m »)"><input type="checkbox" class="pa-fermee" data-c="${esc(c)}" ${p.fermees.has(c) ? 'checked' : ''}>bouche fermée</label></div>`).join('')}</div>
    <p class="petit doux">Syllabes séparées par « - », mots par des espaces ; « _ » = note sans nouvelle syllabe (mélisme, « Chris- _ -te ») ; « -te » au début = suite du mot d'avant. Les notes liées ne comptent pas.
      <button class="mini" id="pa-plus">+ couplet</button></p>
    <div id="pa-apercu" class="apercu-paroles petit"></div>
    ${vs.length > 1 ? `<div class="pa-copies petit"><span>Poser aussi sur :</span>${vs.map((v, k) => v.pi === p.pi && v.voix === p.voix ? '' : `<label class="case"><input type="checkbox" class="pa-copie" value="${k}" ${p.copies.has(`${v.pi}:${v.voix}`) ? 'checked' : ''}>${esc(v.nom)}</label>`).join('')}</div>` : ''}
    <div id="pa-bilans" class="petit"></div>
    <div class="ligne-champs" style="align-items:center;justify-content:flex-end">
      <button class="mini" id="pa-fermer">Fermer</button>
      <button class="mini principal" id="pa-ok" title="Ctrl+Entrée">Poser les paroles</button></div>`;
  if (!notes.length) $('#pa-apercu').innerHTML = '<p class="erreur">Aucune note de cette voix dans ces mesures.</p>';
  $('#pa-ferme').onclick = fermePassage;
  $('#pa-fermer').onclick = fermePassage;
  $('#p-annule').onclick = annule;
  $('#pa-prec').onclick = () => deplacePassage(-1);
  $('#pa-suiv').onclick = () => deplacePassage(1);
  const change = f => () => {
    if (p.modifie && !confirm('Les paroles tapées ici ne sont pas posées. Changer de passage quand même ?')) return palette();
    f(); if (p.a < p.de) [p.de, p.a] = [p.a, p.de];
    remplitPassage(); palette();
  };
  $('#pa-voix').onchange = change(() => { const v = vs[+$('#pa-voix').value]; p.pi = v.pi; p.voix = v.voix; });
  $('#pa-de').onchange = change(() => { p.de = +$('#pa-de').value; });
  $('#pa-a').onchange = change(() => { p.a = +$('#pa-a').value; });
  $('#pa-plus').onclick = () => {
    const n = Math.max(0, ...Object.keys(p.couplets).map(Number).filter(n => !isNaN(n))) + 1;
    p.couplets[String(n)] = ''; palette(); $(`#pa-textes textarea[data-c="${n}"]`)?.focus();
  };
  $$('.pa-copie').forEach(c => c.onchange = () => {
    const v = vs[+c.value], k = `${v.pi}:${v.voix}`;
    if (c.checked) p.copies.add(k); else p.copies.delete(k);
    majPassage();
  });
  $$('#pa-textes textarea').forEach(t => {
    t.oninput = () => { p.couplets[t.dataset.c] = t.value; p.modifie = true; majPassage(); };
    t.onkeydown = e => {
      if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); posePassage(); }
      else if (e.key === 'Escape') fermePassage();
      e.stopPropagation();
    };
  });
  // le texte tapé est gardé : décocher le remet
  $$('.pa-fermee').forEach(b => b.onchange = () => {
    if (b.checked) p.fermees.add(b.dataset.c); else p.fermees.delete(b.dataset.c);
    p.modifie = true; palettePassage(pal);
    $(`.pa-fermee[data-c="${CSS.escape(b.dataset.c)}"]`)?.focus();
  });
  $('#pa-ok').onclick = posePassage;
  majPassage();
}

// aperçu : syllabes par mesure pour chaque couplet, bilans par voix, notes surlignées
function majPassage() {
  const p = ed.passage; if (!p || !$('#pa-apercu')) return;
  const vs = voixChantees();
  const notes = notesPassage(p.pi, p.voix, p.de, p.a);
  if (!notes.length) return marqueApercu([]);
  const plusieurs = Object.keys(p.couplets).length > 1;
  $('#pa-apercu').innerHTML = Object.entries(p.couplets).map(([c, t]) => {
    const syl = p.fermees.has(c) ? notes.map(() => [FERMEE, 'single']) : decoupeParoles(t);
    const parMesure = [];
    notes.forEach((x, i) => {
      const s = syl[i];
      const bout = s ? esc(s[0]) + (s[1] === 'begin' || s[1] === 'middle' ? '-' : '') : '<span class="doux">_</span>';
      const der = parMesure[parMesure.length - 1];
      if (der && der.num === x.num) der.bouts.push(bout); else parMesure.push({ num: x.num, bouts: [bout] });
    });
    const trop = syl.slice(notes.length).filter(Boolean).map(s => esc(s[0]));
    return `<div class="mesures">${plusieurs ? `<b>${esc(c)}.</b>` : ''}${parMesure.map(m => `<span><b>m. ${esc(m.num)}</b> ${m.bouts.join(' ')}</span>`).join('')}${trop.length ? `<span class="erreur"><s>${trop.join(' ')}</s></span>` : ''}</div>`;
  }).join('');
  const cibles = [{ pi: p.pi, voix: p.voix, nom: (vs.find(v => v.pi === p.pi && v.voix === p.voix) || {}).nom }]
    .concat(vs.filter(v => p.copies.has(`${v.pi}:${v.voix}`)));
  $('#pa-bilans').innerHTML = cibles.map(v => {
    const ns = notesPassage(v.pi, v.voix, p.de, p.a);
    return `<div><b>${esc(v.nom || '')}</b> (${ns.length} note${ns.length > 1 ? 's' : ''}) : ${ns.length ? bilanVoix(ns, p.couplets, p.fermees) : '<span class="erreur">aucune note dans ces mesures</span>'}</div>`;
  }).join('');
  const nmax = p.fermees.size ? Infinity : Math.max(...Object.values(p.couplets).map(t => decoupeParoles(t).length));
  marqueApercu(cibles.flatMap(v => notesPassage(v.pi, v.voix, p.de, p.a).slice(0, nmax).map(x => x.id)));
}

async function posePassage() {
  const p = ed.passage; if (!p) return;
  const vs = voixChantees();
  const cibles = [[p.pi, p.voix], ...vs.filter(v => p.copies.has(`${v.pi}:${v.voix}`)).map(v => [v.pi, v.voix])];
  const ancre = notesPassage(p.pi, p.voix, p.de, p.a)[0];
  if (!ancre) return toast('Aucune note de cette voix dans ces mesures.');
  const noms = cibles.map(([pi, v]) => (vs.find(w => w.pi === pi && w.voix === v) || {}).nom).filter(Boolean);
  p.modifie = false;
  const ok = await opere('paroles_passage', ancre.id, { cibles, de: p.de, a: p.a, couplets: { ...p.couplets }, fermees: [...p.fermees] });
  if (!ok) { p.modifie = true; return; }
  toast(`Paroles posées : ${noms.join(', ')}`);
  if (ed.passage) { remplitPassage(); palette(); }
}

function marqueApercu(ids) {
  $$('#v-lu .apercu').forEach(g => g.classList.remove('apercu'));
  for (const id of ids) { const g = $(`#v-lu [data-id="${CSS.escape(id)}"]`); if (g) g.classList.add('apercu'); }
}

// les corrections partent une à une, dans l'ordre (touches pressées vite) ; la palette suit tout de suite, la
// partition est redessinée après la dernière
function enFile(appel) {
  if (!ed.file) ed.file = Promise.resolve();
  ed.opsEnCours = (ed.opsEnCours || 0) + 1;
  const tour = ed.file.then(appel);
  ed.file = tour.catch(() => {});
  return tour;
}

async function apresOps() {
  ed.opsEnCours = Math.max(0, (ed.opsEnCours || 1) - 1);
  if (ed.opsEnCours > 0) return;
  palette(); panneauDoute(); barreDoutes();
  await dessineLu();
}

async function opere(op, id, kw = {}) {
  if (!id) { toast('Sélectionne d\'abord une note ou une mesure'); return false; }
  if (op !== 'hauteur' && ed.attente) envoieHauteur();
  const ensuite = kw._ensuite; delete kw._ensuite;
  let ok = true;
  try {
    const r = await enFile(() => api.envoie('POST', `/api/projets/${etat.id}/edition`, { op, id, ...kw }));
    ed.index = r; ed.modifie = true; indexe();
    if (op === 'ajoute' && r.resultat) {
      ed.sel = r.resultat;
      toast('Note ajoutée et choisie : glisse-la ou ↑ ↓ pour sa hauteur, 3 à 7 pour sa durée.');
    }
    if (op === 'supprime' && !ed.infos[ed.sel]) ed.sel = ensuite && ed.infos[ensuite] ? ensuite : null;
  } catch (e) { toast(e.message, true); ok = false; }
  await apresOps();
  return ok;
}

async function annule() {
  if (ed.attente) envoieHauteur();
  try {
    const r = await enFile(() => api.envoie('POST', `/api/projets/${etat.id}/edition/annuler`, {}));
    ed.index = r; ed.modifie = true; indexe();
    if (ed.sel && !ed.infos[ed.sel]) ed.sel = null;
    // panneau des paroles : il montre les paroles revenues (sauf un texte tapé et pas encore posé)
    if (ed.passage && !ed.passage.modifie) remplitPassage();
    toast(petitEcran() ? 'Dernière correction annulée (↷ la rétablit)' : 'Dernière correction annulée (Ctrl+Y la rétablit)');
  } catch (e) { toast(e.message, true); }
  await apresOps();
}

// refait la dernière correction annulée
async function retablit() {
  if (ed.attente) envoieHauteur();
  try {
    const r = await enFile(() => api.envoie('POST', `/api/projets/${etat.id}/edition/retablir`, {}));
    ed.index = r; ed.modifie = true; indexe();
    if (ed.sel && !ed.infos[ed.sel]) ed.sel = null;
    if (ed.passage && !ed.passage.modifie) remplitPassage();
    toast('Correction rétablie');
  } catch (e) { toast(e.message, true); }
  await apresOps();
}

// --- confort de l'éditeur : réglages retenus, cible de clic agrandie, survol, glisser, aperçu immédiat -------

// réglage retenu dans ce navigateur (plein écran, taille, mesure en grand) ; sans stockage, la valeur par défaut
function preference(nom, defaut, valeur) {
  try {
    if (valeur !== undefined) { localStorage.setItem('chorus.' + nom, valeur); return valeur; }
    return localStorage.getItem('chorus.' + nom) ?? defaut;
  } catch { return valeur ?? defaut; }
}

// hauteur des extraits de la mesure en grand : un quart de la fenêtre, entre 100 et 240 pixels
const vueRelecture = () => preference('vue', 'relecture') !== 'partition';
const mesureParMesure = () => petitEcran() && vueRelecture();
const hauteurDetail = () => Math.round(Math.max(110, Math.min(340, innerHeight * 0.3)));

// fenêtre redimensionnée : la partition est remise à la largeur, la mesure en grand à la hauteur
let redimT = null;
function surRedimension() {
  window.onresize = () => {
    clearTimeout(redimT);
    redimT = setTimeout(() => {
      const el = $('#v-lu');
      if (!el || etat.etape !== 2) return;
      ed.cibles = null;
      if (Math.abs(el.clientWidth - (ed.largeurRendu || 0)) > 40) dessineLu(true);
      else marque();
      if (rangCourant() != null) panneauDoute();
    }, 250);
  };
}

// notes et silences cliquables d'une vue, avec le centre de leur tête (repère du contenu défilant de la vue)
function cibles(vue) {
  ed.cibles = ed.cibles || new Map();
  const cle = vue.id;
  const svg = $('svg', vue);
  const c = ed.cibles.get(cle);
  if (c && c.svg === svg && c.l === vue.clientWidth && c.h === vue.clientHeight) return c.liste;
  const r0 = vue.getBoundingClientRect();
  const liste = [];
  for (const g of $$('g.note, g.rest, g.mRest', vue)) {
    const id = g.dataset.id;
    if (!ed.infos[id]) continue;
    const t = $(':scope > .notehead', g) || g;
    const r = t.getBoundingClientRect();
    if (!r.width && !r.height) continue;
    liste.push({ id, x: r.left + r.width / 2 - r0.left + vue.scrollLeft, y: r.top + r.height / 2 - r0.top + vue.scrollTop });
  }
  ed.cibles.set(cle, { svg, l: vue.clientWidth, h: vue.clientHeight, liste });
  return liste;
}

// interligne de la portée d'un élément, en pixels à l'écran (pour le rayon de clic et le glisser)
function interlignePx(g) {
  const st = g && g.closest('g.staff');
  const ys = st ? $$(':scope > path', st).map(p => +((p.getAttribute('d') || '').match(/^M\s*[\d.-]+\s+([\d.-]+)/) || [])[1]).filter(v => !isNaN(v)) : [];
  if (ys.length < 2) return { unite: 0, px: 8 };
  ys.sort((a, b) => a - b);
  const unite = (ys[ys.length - 1] - ys[0]) / (ys.length - 1);
  const ctm = st.getScreenCTM();
  return { unite, px: unite * (ctm ? Math.abs(ctm.d) : 1) };
}

// la note visée par la souris : celle sous le pointeur, sinon la plus proche dans un rayon d'un peu plus d'un
// interligne et demi (au moins 16 pixels, au plus 28) ; la plus proche gagne, les voisines restent faciles à viser
function noteVisee(vue, e) {
  const g = e.target.closest && e.target.closest('g.note, g.rest, g.mRest');
  if (g && ed.infos[g.dataset.id]) return g.dataset.id;
  const r0 = vue.getBoundingClientRect();
  const x = e.clientX - r0.left + vue.scrollLeft, y = e.clientY - r0.top + vue.scrollTop;
  let mieux = null, d2 = Infinity;
  for (const c of cibles(vue)) {
    const d = (c.x - x) ** 2 + (c.y - y) ** 2;
    if (d < d2) { d2 = d; mieux = c; }
  }
  if (!mieux) return null;
  const gm = $(`[data-id="${CSS.escape(mieux.id)}"]`, vue);
  const rayon = Math.max(16, Math.min(28, 1.8 * interlignePx(gm).px));
  return d2 <= rayon * rayon ? mieux.id : null;
}

// anneau autour d'une note (choisie ou survolée), posé au-dessus de la partition dans le repère de la vue
function anneau(vue, g, sorte, plusieurs = false) {
  if (!plusieurs) vue.querySelectorAll(`:scope > .anneau.${sorte}`).forEach(x => x.remove());
  if (!g) return;
  const t = $(':scope > .notehead', g) || g;
  const r = t.getBoundingClientRect(), r0 = vue.getBoundingClientRect();
  if (!r.width && !r.height) return;
  const a = document.createElement('div');
  a.className = `anneau ${sorte}`;
  const m = Math.max(5, r.height * 0.6);
  Object.assign(a.style, { left: `${r.left - r0.left + vue.scrollLeft - m}px`, top: `${r.top - r0.top + vue.scrollTop - m}px`,
    width: `${r.width + 2 * m}px`, height: `${r.height + 2 * m}px` });
  vue.appendChild(a);
}

// la note choisie reste visible dans la partition entière (défilement doux seulement si elle en sort)
function montreSel() {
  const vue = $('#v-lu');
  const g = ed.sel && vue && $(`[data-id="${CSS.escape(ed.sel)}"]`, vue);
  if (!g) return;
  const r = g.getBoundingClientRect(), r0 = vue.getBoundingClientRect(), marge = 60;
  const dehorsV = r.top < r0.top + marge || r.bottom > r0.bottom - marge;
  const dehorsH = r.left < r0.left + 20 || r.right > r0.right - 20;
  if (dehorsV || dehorsH) vue.scrollTo({ behavior: 'smooth',
    top: dehorsV ? vue.scrollTop + r.top - r0.top - vue.clientHeight / 2 : vue.scrollTop,
    left: dehorsH ? vue.scrollLeft + r.left - r0.left - vue.clientWidth / 2 : vue.scrollLeft });
}

// --- hauteur : aperçu immédiat (la note bouge dans les deux vues), correction envoyée ensuite --------------
const PAS_NOTES = ['C', 'D', 'E', 'F', 'G', 'A', 'B'];
const NOMS_PAS = { C: 'Do', D: 'Ré', E: 'Mi', F: 'Fa', G: 'Sol', A: 'La', B: 'Si' };
const DEMI_PAS = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

// nouvelle hauteur d'une note décalée de n degrés (altération de l'armure non connue ici : nom sans altération)
function hauteurDecalee(x, n) {
  const i = PAS_NOTES.indexOf(x.step) + n;
  const step = PAS_NOTES[((i % 7) + 7) % 7], octave = x.octave + Math.floor(i / 7);
  return { nom: `${NOMS_PAS[step]}${octave}`, midi: 12 * (octave + 1) + DEMI_PAS[step] + (x.alter || 0) };
}

// déplace la tête de la note de n degrés dans la partition entière et dans la mesure en grand
function decaleVue(id, n) {
  for (const vue of [$('#v-lu'), $('#dp-lu')]) {
    const g = vue && $(`[data-id="${CSS.escape(id)}"]`, vue);
    if (!g) continue;
    const u = interlignePx(g).unite;
    if (!u) continue;
    if (!g.hasAttribute('data-tr0')) g.setAttribute('data-tr0', g.getAttribute('transform') || '');
    g.setAttribute('transform', `${g.getAttribute('data-tr0')} translate(0 ${-n * u / 2})`.trim());
    g.classList.add('bouge');
    if (id === ed.sel) anneau(vue, g, 'sel');
  }
}

// petite note jouée pendant qu'on change la hauteur (on entend où l'on va)
let bipCtx = null;
async function bip(midi) {
  try {
    await chargeTouches([midi], 300);
    bipCtx = bipCtx || new AudioContext();
    const g = bipCtx.createGain(); g.gain.value = 0.12; g.connect(bipCtx.destination);
    const A = bipCtx.currentTime + 0.01;
    notePiano(bipCtx, g, midi, A, A + 0.25);
  } catch { /* son indisponible : sans importance */ }
}

// bulle qui suit la note pendant le glisser ou les flèches : « Sol4 (▲ 2) »
function bulle(id, n) {
  let b = $('#bulle-hauteur');
  const x = ed.infos[id];
  if (!x || x.silence) { if (b) b.remove(); return; }
  if (!b) { b = document.createElement('div'); b.id = 'bulle-hauteur'; b.className = 'bulle-hauteur'; document.body.appendChild(b); }
  const h = hauteurDecalee(x, n);
  b.textContent = n ? `${h.nom}  (${n > 0 ? '▲' : '▼'} ${Math.abs(n)})` : h.nom;
  const g = $(`#dp-lu [data-id="${CSS.escape(id)}"]`) || $(`#v-lu [data-id="${CSS.escape(id)}"]`);
  if (!g) return;
  const r = g.getBoundingClientRect();
  b.style.left = `${Math.max(4, r.left + r.width / 2)}px`;
  b.style.top = `${Math.max(4, r.top - 34)}px`;
  clearTimeout(bulle.t);
  bulle.t = setTimeout(() => b.remove(), 1500);
}

// flèches ↑ ↓ : la note bouge tout de suite, la correction part quand on s'arrête (une seule pour plusieurs appuis)
function hauteurDifferee(pas, octave = 0) {
  const x = ed.sel && ed.infos[ed.sel];
  if (!x || x.silence) return toast('Un silence n\'a pas de hauteur : transforme-le d\'abord en note (0).');
  if (ed.attente && ed.attente.id !== ed.sel) envoieHauteur();
  ed.attente = ed.attente || { id: ed.sel, pas: 0, octave: 0 };
  ed.attente.pas += pas; ed.attente.octave += octave;
  const n = ed.attente.pas + 7 * ed.attente.octave;
  decaleVue(ed.sel, n); bulle(ed.sel, n); bip(hauteurDecalee(x, n).midi);
  clearTimeout(ed.attente.t);
  ed.attente.t = setTimeout(envoieHauteur, 350);
}

function envoieHauteur() {
  const a = ed.attente; if (!a) return;
  clearTimeout(a.t); ed.attente = null;
  if (a.pas || a.octave) opere('hauteur', a.id, { pas: a.pas, octave: a.octave });
}

// souris sur une vue de la partition : survol de la note visée, clic, glisser vertical pour la hauteur
function brancheSouris(vue) {
  if (!vue) return;
  vue.onclick = e => {
    if (ed.vientDeGlisser) { ed.vientDeGlisser = false; return; }
    clicPartition(e);
  };
  vue.onpointermove = e => {
    const gl = ed.glisse;
    if (gl && gl.vue === vue) return glisse(e);
    if (e.buttons) return;
    // au plus une recherche toutes les 16 ms (la dernière position compte)
    clearTimeout(vue._survolT);
    const maintenant = performance.now();
    const cherche = () => {
      vue._survolA = performance.now();
      const id = noteVisee(vue, e);
      if (id === vue._survol) return;
      vue._survol = id;
      vue.classList.toggle('vise', !!id);
      const g = id && id !== ed.sel ? $(`[data-id="${CSS.escape(id)}"]`, vue) : null;
      anneau(vue, g, 'survol');
    };
    if (maintenant - (vue._survolA || 0) >= 16) cherche();
    else vue._survolT = setTimeout(cherche, 16);
  };
  vue.onpointerleave = () => { vue._survol = null; vue.classList.remove('vise'); anneau(vue, null, 'survol'); };
  vue.onpointerdown = e => {
    if (e.button !== 0) return;
    const id = noteVisee(vue, e);
    const x = id && ed.infos[id];
    if (!x || x.silence) return;
    const g = $(`[data-id="${CSS.escape(id)}"]`, vue);
    // un degré tous les demi-interlignes, mais au moins 8 pixels par degré : le geste reste précis à petite taille
    ed.glisse = { vue, id, x0: e.clientX, y0: e.clientY, px: Math.max(8, interlignePx(g).px / 2), n: 0, actif: false, pointeur: e.pointerId };
  };
  vue.onpointerup = vue.onpointercancel = e => {
    const gl = ed.glisse;
    if (!gl || gl.vue !== vue) return;
    ed.glisse = null;
    try { vue.releasePointerCapture(gl.pointeur); } catch { /* déjà relâché */ }
    vue.classList.remove('glisse');
    if (!gl.actif) return;
    ed.vientDeGlisser = true;
    setTimeout(() => { ed.vientDeGlisser = false; }, 0);
    if (e.type === 'pointercancel' || !gl.n) { decaleVue(gl.id, 0); return; }
    if (ed.sel !== gl.id) selectionne(gl.id);
    opere('hauteur', gl.id, { pas: gl.n });
  };
}

function glisse(e) {
  const gl = ed.glisse;
  const dy = e.clientY - gl.y0;
  if (!gl.actif) {
    // doigt qui part de côté : il change de mesure, il ne déplace pas la note
    if (e.pointerType === 'touch' && Math.abs(e.clientX - gl.x0) > Math.max(8, Math.abs(dy))) { ed.glisse = null; return; }
    if (Math.abs(dy) < 5) return;
    gl.actif = true;
    try { gl.vue.setPointerCapture(gl.pointeur); } catch { /* sans capture : le glisser marche tant qu'on reste dans la vue */ }
    gl.vue.classList.add('glisse');
    anneau(gl.vue, null, 'survol');
    if (ed.sel !== gl.id) { if (ed.attente) envoieHauteur(); ed.sel = gl.id; const x = ed.infos[gl.id]; ed.mesure = `m${x.portee}-${x.mesure}`; marque(); palette(); }
  }
  e.preventDefault();
  const n = Math.max(-14, Math.min(14, Math.round(-dy / gl.px)));
  if (n === gl.n) return;
  gl.n = n;
  decaleVue(gl.id, n); bulle(gl.id, n); bip(hauteurDecalee(ed.infos[gl.id], n).midi);
}

// --- ajouter, supprimer --------------------------------------------------------------------------------

// la note de départ : la note choisie, sinon la dernière note de la première voix de la mesure choisie
function noteDeDepart() {
  if (ed.sel && ed.infos[ed.sel]) return ed.sel;
  if (!ed.mesure) return null;
  const [pi, mi] = ed.mesure.slice(1).split('-').map(Number);
  const ns = (ed.index.portees[pi] || []).filter(x => x.mesure === mi && !x.accord);
  if (!ns.length) return null;
  const v = ns[0].voix;
  return ns.filter(x => x.voix === v).at(-1).id;
}

function ajouteNote(ou) {
  const id = noteDeDepart();
  if (!id) return toast('Choisis d\'abord la note à côté de laquelle ajouter la nouvelle (ou une mesure).');
  if (ou === 'accord' && ed.infos[id].silence) return toast('Un silence n\'a pas d\'accord : choisis une note.');
  opere('ajoute', id, { ou });
}

function supprimeNote() {
  if (!ed.sel || !ed.infos[ed.sel]) return toast('Choisis d\'abord la note à supprimer.');
  // ensuite : la note d'avant dans la même voix (ou celle d'après), pour enchaîner les corrections
  const [pi, k] = ed.ordre[ed.sel];
  const l = ed.index.portees[pi], x = ed.infos[ed.sel];
  const meme = y => y && y.voix === x.voix && !y.accord && y.id !== x.id;
  let j = k - 1; while (j >= 0 && !meme(l[j])) j--;
  let ensuite = j >= 0 ? l[j].id : null;
  if (!ensuite) { j = k + 1; while (j < l.length && !meme(l[j])) j++; ensuite = l[j]?.id || null; }
  opere('supprime', ed.sel, { _ensuite: ensuite });
}

function voisine(d) {
  if (!ed.sel || !ed.ordre[ed.sel]) return;
  const [pi, k] = ed.ordre[ed.sel];
  const l = ed.index.portees[pi];
  let j = k + d;
  while (l[j] && l[j].accord) j += d;  // on saute les notes d'accord
  if (l[j]) selectionne(l[j].id, true);
}

function raccourcis(e) {
  if (!$('#palette') || etat.etape !== 2) { document.onkeydown = null; return; }
  if (e.target.matches && e.target.matches('input, select, textarea')) return;
  const x = ed.sel && ed.infos[ed.sel];
  const fig = { 7: 'whole', 6: 'half', 5: 'quarter', 4: 'eighth', 3: '16th', 2: '32nd' };
  const k = e.key;
  let fait = true;
  if ((e.ctrlKey || e.metaKey) && (k.toLowerCase() === 'y' || (k.toLowerCase() === 'z' && e.shiftKey))) retablit();
  else if ((e.ctrlKey || e.metaKey) && k.toLowerCase() === 'z') annule();
  else if (k.toLowerCase() === 'p' && !e.ctrlKey && !e.metaKey && !e.altKey) ouvrePassage(ed.sel);
  // mesures douteuses : D suivante, Maj+D précédente, J juste, M écouter la mesure
  else if (k.toLowerCase() === 'd' && !e.ctrlKey && !e.metaKey && !e.altKey) allerDoute(e.shiftKey ? -1 : 1);
  else if (k.toLowerCase() === 'j' && !e.ctrlKey && !e.metaKey && !e.altKey && rangCourant() != null) marqueJuste();
  else if (k.toLowerCase() === 'm' && !e.ctrlKey && !e.metaKey && !e.altKey && rangCourant() != null) ecouteMesure(rangCourant());
  else if (k === 'Escape' && !x && ed.mesure) { ed.mesure = null; marque(); palette(); panneauDoute(); barreDoutes(); }
  // ajouter : N après, I avant, Maj+N dans l'accord (sans note choisie : à la fin de la mesure choisie)
  else if (k.toLowerCase() === 'n' && !e.ctrlKey && !e.metaKey && !e.altKey) ajouteNote(e.shiftKey ? 'accord' : 'apres');
  else if (k.toLowerCase() === 'i' && !e.ctrlKey && !e.metaKey && !e.altKey) ajouteNote('avant');
  else if (k.toLowerCase() === 'v' && !e.ctrlKey && !e.metaKey && !e.altKey && x && !x.silence) tenue();
  else if (k.toLowerCase() === 't' && !e.ctrlKey && !e.metaKey && !e.altKey && x) nolet();
  else if (!x) fait = false;
  else if (k === 'ArrowUp' || k === 'ArrowDown') { const s = k === 'ArrowUp' ? 1 : -1; e.ctrlKey ? hauteurDifferee(0, s) : hauteurDifferee(s); }
  else if (k === 'ArrowLeft' || k === 'ArrowRight') voisine(k === 'ArrowRight' ? 1 : -1);
  else if (fig[k]) opere('duree', ed.sel, { type: fig[k] });
  else if (k === '.') opere('duree', ed.sel, { points: x.points ? 0 : 1 });
  else if (k === '0') opere('silence', ed.sel);
  else if (k === 'Delete' || k === 'Backspace') supprimeNote();
  else if (k === '+') opere('liaison', ed.sel);
  else if ((e.ctrlKey && k.toLowerCase() === 'l') || k.toLowerCase() === 'l') { const t = $('#p-texte'); t && t.focus(); }
  else if (k === ' ') ecouteDepuis(ed.sel);
  else if (k === 'Escape') { envoieHauteur(); ed.sel = null; ed.mesure = null; marque(); palette(); panneauDoute(); barreDoutes(); }
  else fait = false;
  if (fait) e.preventDefault();
}

// défilement lié : la même mesure de l'original et de la lecture restent face à face ; sans place connue des mesures sur
// l'original, la même page
function bornes(vol) {
  // [haut, hauteur] de chaque page dans un volet
  return $$(vol.id === 'v-orig' ? '.page-orig' : '.page-lue', vol).map(p => [p.offsetTop, p.offsetHeight]);
}

// [y sur l'original, y sur la lecture] de chaque mesure placée, gardés tant que les deux volets ne changent pas
function reperes() {
  const g = $('#v-orig'), d = $('#v-lu'), svg = $('svg', d);
  const cle = [g.clientWidth, g.scrollHeight, d.clientWidth, d.scrollHeight].join();
  if (ed.reperes?.cle === cle && ed.reperes.svg === svg && ed.reperes.places === ed.places) return ed.reperes.liste;
  const r0 = d.getBoundingClientRect().top - d.scrollTop, liste = [];
  for (const [mi] of listeMesures()) {
    const pl = ed.places?.[mi], img = pl && $(`.page-orig[data-page="${pl.page}"]`, g), m = img && gMesure(mi);
    if (m) liste.push([img.offsetTop + pl.y0 * img.offsetHeight, m.getBoundingClientRect().top - r0]);
  }
  ed.reperes = { cle, svg, places: ed.places, liste };
  return liste;
}

// position dans l'autre volet : entre les deux lignes de musique qui encadrent « y » (de = 0 : original, 1 : lecture)
function faceA(liste, de, y, actuel) {
  const lignes = [];
  for (const p of liste) if (!lignes.length || Math.abs(p[de] - lignes.at(-1)[de]) > 25) lignes.push(p);
  // un passage repris est écrit deux fois dans la lecture : la place la plus proche de ce qui est montré
  let k = -1;
  lignes.forEach((p, i) => {
    if (p[de] > y + 1) return;
    const m = lignes[k];
    if (!m || p[de] > m[de] + 25 || (p[de] > m[de] - 25 && Math.abs(p[1 - de] - actuel) < Math.abs(m[1 - de] - actuel))) k = i;
  });
  if (k < 0) return lignes[0][1 - de] * y / Math.max(1, lignes[0][de]);
  const a = lignes[k], b = lignes[k + 1];
  if (!b || b[de] <= a[de] || b[1 - de] <= a[1 - de]) return a[1 - de] + y - a[de];
  return a[1 - de] + (y - a[de]) / (b[de] - a[de]) * (b[1 - de] - a[1 - de]);
}

function lieDefilement() {
  const g = $('#v-orig'), d = $('#v-lu');
  if (!g || !d) return;
  let pilote = null, t = null;
  const suit = (src, dst) => () => {
    if (!ed.lie || ed.saut > Date.now() || (pilote && pilote !== src)) return;
    pilote = src; clearTimeout(t); t = setTimeout(() => pilote = null, 150);
    const top = src.scrollTop, liste = reperes();
    if (liste.length > 1) { dst.scrollTop = faceA(liste, src === g ? 0 : 1, top, dst.scrollTop); return; }
    const a = bornes(src), b = bornes(dst);
    const i = a.findIndex(([h, l]) => h + l > top);
    if (i < 0 || !b[i]) return;
    const frac = (top - a[i][0]) / Math.max(1, a[i][1]);
    dst.scrollTop = b[i][0] + frac * b[i][1];
  };
  g.onscroll = suit(g, d);
  d.onscroll = suit(d, g);
  $$('.page-orig', g).forEach(i => { if (!i.complete) i.addEventListener('load', () => cadreOriginal(), { once: true }); });
}

// partition entière : la mesure choisie est encadrée sur l'original aussi, et amenée à l'écran quand elle change
function cadreOriginal() {
  const g = $('#v-orig'); if (!g) return;
  $(':scope > .dp-cadre', g)?.remove();
  const mi = rangCourant(), pl = mi != null && ed.places?.[mi];
  const img = pl && g.clientHeight && $(`.page-orig[data-page="${pl.page}"]`, g);
  if (!img || !img.offsetHeight) { ed.cadree = null; return; }
  const c = document.createElement('div'), haut = img.offsetTop + pl.y0 * img.offsetHeight, h = (pl.y1 - pl.y0) * img.offsetHeight;
  c.className = 'dp-cadre';
  Object.assign(c.style, { left: `${pl.x0 * img.offsetWidth}px`, width: `${(pl.x1 - pl.x0) * img.offsetWidth}px`, top: `${haut}px`, height: `${h}px`, bottom: 'auto' });
  g.appendChild(c);
  if (ed.cadree === mi) return;
  ed.cadree = mi;
  if (haut < g.scrollTop || haut + h > g.scrollTop + g.clientHeight) {
    ed.saut = Date.now() + 700;  // le volet de la lecture se place de son côté sur la même mesure
    g.scrollTop = haut - Math.max(10, (g.clientHeight - h) / 2);
  }
}

// écoute de la partition lue à partir d'une note (synthèse simple, notes surlignées)
async function ecouteDepuis(id) {
  if (lecture) return arreteLecture();
  const t = await verovioPret();
  const carte = t.renderToTimemap({ includeMeasures: false });
  const t0 = id ? t.getTimesForElement(id)?.realTimeOnsetMilliseconds?.[0] ?? t.getTimeForElement(id) : 0;
  joueCarte(t, carte, t0, Infinity, false);
}

// écoute d'une seule mesure, au piano (toutes les parties affichées)
async function ecouteMesure(mi) {
  if (lecture) arreteLecture();
  const t = await verovioPret();
  const carte = t.renderToTimemap({ includeMeasures: true });
  const id = gMesure(mi)?.dataset.id;
  const k = id ? carte.findIndex(e => e.measureOn === id) : -1;
  if (k < 0) return toast('Cette mesure ne peut pas être jouée.');
  const suite = carte.slice(k + 1).find(e => e.measureOn);
  // la voix douteuse au premier plan, les autres en retrait (ecoute.js)
  const choisie = ed.mesure && rangCourant() === mi ? +ed.mesure.slice(1).split('-')[0] : null;
  const premiers = voixPremierPlan(doutesVus(), mi, choisie);
  const t0 = carte[k].tstamp, t1 = suite ? suite.tstamp : Infinity;
  const hauteurs = carte.filter(e => e.on && e.tstamp >= t0 && e.tstamp < t1)
    .flatMap(e => e.on.map(n => t.getMIDIValuesForElement(n)?.pitch).filter(Boolean));
  await chargeTouches(hauteurs, 1500);
  if (lecture) arreteLecture();  // second appui pendant le chargement
  joueCarte(t, carte, t0, t1, true, nid => volumeNote(ed.infos[nid], premiers));
}

// touches du piano des pistes (/api/piano/<note MIDI>.wav), gardées d'une écoute à l'autre
const touches = new Map();
const demandes = new Map();
async function chargeTouche(midi) {
  const octets = await (await appel(`/api/piano/${midi}.wav`)).arrayBuffer();
  touches.set(midi, await new OfflineAudioContext(1, 1, 44100).decodeAudioData(octets));
}
// attend les touches demandées, au plus `delai` ms : une touche absente sera jouée par la synthèse simple
function chargeTouches(hauteurs, delai) {
  const charge = [...new Set(hauteurs)].filter(m => !touches.has(m)).map(m => {
    if (!demandes.has(m)) demandes.set(m, chargeTouche(m).catch(() => {}).finally(() => demandes.delete(m)));
    return demandes.get(m);
  });
  return charge.length ? Promise.race([Promise.all(charge), new Promise(ok => setTimeout(ok, delai))]) : Promise.resolve();
}

// une note de piano : l'enregistrement s'il est chargé, sinon attaque franche, son qui s'éteint, quelques harmoniques
const NIVEAU_TOUCHE = 5;  // les enregistrements sont bien plus bas que la synthèse simple
function notePiano(ctx, sortie, midi, A, B) {
  const son = touches.get(midi);
  if (son) {
    const s = ctx.createBufferSource(), g = ctx.createGain(); s.buffer = son;
    g.gain.setValueAtTime(NIVEAU_TOUCHE, A); g.gain.setTargetAtTime(0, Math.max(B, A + 0.2), 0.09);  // étouffoir
    s.connect(g).connect(sortie); s.start(A); s.stop(Math.max(B, A + 0.2) + 0.6);
    return;
  }
  const f = 440 * 2 ** ((midi - 69) / 12);
  const fin = Math.max(B, A + 0.3);
  const g = ctx.createGain();
  g.gain.setValueAtTime(0, A); g.gain.linearRampToValueAtTime(1, A + 0.006);
  g.gain.exponentialRampToValueAtTime(0.35, A + 0.25); g.gain.exponentialRampToValueAtTime(0.12, fin);
  g.gain.linearRampToValueAtTime(0.0001, fin + 0.12);
  for (const [mult, amp, type] of [[1, 1, 'triangle'], [2, 0.3, 'sine'], [3, 0.1, 'sine']]) {
    const o = ctx.createOscillator(); o.type = type; o.frequency.value = f * mult;
    const a = ctx.createGain(); a.gain.value = amp;
    o.connect(a).connect(g); o.start(A); o.stop(fin + 0.15);
  }
  g.connect(sortie);
}

// joue les notes de la carte des temps de Verovio qui commencent entre t0 et t1 (ms), notes surlignées
function joueCarte(t, carte, t0, t1, piano, volume = () => 1) {
  const ctx = new AudioContext();
  const general = ctx.createGain(); general.gain.value = piano ? 0.12 : 0.15; general.connect(ctx.destination);
  // un gain par niveau de volume (voix au premier plan, voix en retrait)
  const gains = new Map();
  const sortieDe = nid => {
    const v = volume(nid);
    if (!gains.has(v)) { const g = ctx.createGain(); g.gain.value = v; g.connect(general); gains.set(v, g); }
    return gains.get(v);
  };
  ed.dernierMelange = [];
  const debut = ctx.currentTime + 0.1;
  let fin = t0;
  for (const ev of carte) {
    if (ev.tstamp < t0 || ev.tstamp >= t1 || !ev.on) continue;
    for (const nid of ev.on) {
      const v = t.getMIDIValuesForElement(nid);
      if (!v || !v.pitch) continue;
      const A = debut + (ev.tstamp - t0) / 1000, B = A + v.duration / 1000;
      fin = Math.max(fin, ev.tstamp + v.duration);
      const f = 440 * 2 ** ((v.pitch - 69) / 12);
      const sortie = sortieDe(nid);
      ed.dernierMelange.push([nid, sortie.gain.value]);  // ce qui a été joué, et à quel volume (vérification)
      if (piano) { notePiano(ctx, sortie, v.pitch, A, B); continue; }
      const o = ctx.createOscillator(); o.type = 'triangle'; o.frequency.value = f;
      const g = ctx.createGain(); g.gain.setValueAtTime(0, A); g.gain.linearRampToValueAtTime(1, A + 0.015);
      g.gain.exponentialRampToValueAtTime(0.5, Math.max(A + 0.05, B - 0.03)); g.gain.linearRampToValueAtTime(0, B);
      o.connect(g).connect(sortie); o.start(A); o.stop(B + 0.05);
    }
  }
  if (t1 === Infinity) fin = carte.length ? carte[carte.length - 1].tstamp : 0;
  const timer = setInterval(() => {
    const ms = (ctx.currentTime - debut) * 1000 + t0;
    $$('#v-lu .joue, #dp-lu .joue').forEach(x => x.classList.remove('joue'));
    const els = t.getElementsAtTime(Math.round(ms));
    (els.notes || []).forEach(n => $$(`#v-lu [data-id="${CSS.escape(n)}"], #dp-lu [data-id="${CSS.escape(n)}"]`).forEach(g => g.classList.add('joue')));
    if (ms > fin + 500) arreteLecture();
  }, 60);
  lecture = { ctx, timer };
}

// écoute de contrôle (synthèse simple dans le navigateur)
let lecture = null;
async function prepareLecteur(P) {
  const sel = $('#l-lignes');
  const noms = Object.keys(P.lignes);
  sel.innerHTML = `<option value="*">Tout le chœur</option>` + noms.map(n => `<option>${esc(n)}</option>`).join('');
  $('#l-jouer').onclick = async () => {
    if (lecture) return arreteLecture();
    const d = await api.get(`/api/projets/${P.id}/lignes`);
    const choix = sel.value === '*' ? Object.keys(d.lignes) : [sel.value];
    const m = Math.max(1, Math.min(+$('#l-depuis').value || 1, d.mesures.length));
    joue(d, choix, d.mesures[m - 1]);
  };
}

function joue(d, noms, depuis) {
  const ctx = new AudioContext();
  const debut = ctx.currentTime + 0.15 - depuis;
  const evts = noms.flatMap(n => d.lignes[n].map(e => [...e, n])).sort((a, b) => a[0] - b[0]);
  let i = evts.findIndex(e => e[0] >= depuis - 0.01); if (i < 0) i = evts.length;
  const sortie = ctx.createGain(); sortie.gain.value = 0.22 / Math.sqrt(noms.length); sortie.connect(ctx.destination);
  const premiere = noms[0];
  const btn = $('#l-jouer'); btn.textContent = '■ Arrêter';
  const timer = setInterval(() => {
    const t = ctx.currentTime - debut;
    while (i < evts.length && evts[i][0] < t + 0.5) {
      const [a, b, p] = evts[i];
      const o = ctx.createOscillator(); o.type = 'triangle'; o.frequency.value = 440 * 2 ** ((p - 69) / 12);
      const g = ctx.createGain(); const A = debut + a, B = debut + b;
      g.gain.setValueAtTime(0, A); g.gain.linearRampToValueAtTime(1, A + 0.015);
      g.gain.exponentialRampToValueAtTime(0.55, Math.max(A + 0.05, B - 0.03)); g.gain.linearRampToValueAtTime(0, B);
      o.connect(g).connect(sortie); o.start(A); o.stop(B + 0.05);
      i++;
    }
    let m = 0; while (m + 1 < d.mesures.length && d.mesures[m + 1] <= t) m++;
    const cur = d.lignes[premiere].find(e => e[0] <= t && t < e[1]);
    const pos = $('#l-pos');
    if (pos) pos.textContent = `mesure ${m + 1}` + (cur && cur[3] ? ` · « ${cur[3]} »` : '');
    if (t > d.duree + 0.5) arreteLecture();
  }, 80);
  lecture = { ctx, timer };
}

function arreteLecture() {
  if (!lecture) return;
  clearInterval(lecture.timer); lecture.ctx.close(); lecture = null;
  const b = $('#l-jouer'); if (b) b.textContent = '▶ Écouter';
}

// --- étape 3 : réglages ---------------------------------------------------------------

let enregistre = null;
// site : durée estimée de la génération (lignes, phrases, moteur WebGPU ou WASM : CHORUS_SITE.estimeGeneration)
let estimationEnCours = 0;
let derniereEstimation = null;  // la dernière annoncée : l'étape 4 s'en sert tant que la progression est trop courte
async function estimationComptes(id) {
  if (!window.CHORUS_SITE?.estimeGeneration) return null;
  try { return await api.get(`/api/projets/${id}/estimation`); } catch { return null; }
}
async function majEstimation() {
  const n = ++estimationEnCours;
  if (!$('#estimation')) return;
  if (window.CHORUS_SITE?.essaiVitesse) {
    const attend = setTimeout(() => { const p = $('#estimation'); if (n === estimationEnCours && p && !p.textContent) p.textContent = 'Essai de la vitesse de cet appareil…'; }, 300);
    await window.CHORUS_SITE.essaiVitesse();
    clearTimeout(attend);
  }
  if (n !== estimationEnCours) return;
  const c = await estimationComptes(etat.id);
  const e = c && window.CHORUS_SITE.estimeGeneration(c);
  const el = $('#estimation');
  if (n === estimationEnCours && el) { el.textContent = e ? e.texte : ''; }
  if (n === estimationEnCours && e) derniereEstimation = { id: etat.id, ...e };
  if (n === estimationEnCours) majSeuleVoix(c, e);
}
// site sans WebGPU (bêta du 2026-12-10) : le chant se calcule sur le processeur, plusieurs fois plus lentement ; le choix
// « seulement ma voix » (réglage 'seulement' : une ligne chantée, les autres jouées au piano) est proposé en
// évidence, au-dessus du bouton, avec la durée de chaque ligne. Jamais de mot technique (WebGPU, WASM, processeur) à l'écran :
// il inquiète sans rien apprendre, la durée suffit (retour de l'utilisateur, 2026-12-26)
function majSeuleVoix(c, e) {
  const box = $('#seule-voix');
  if (!box) return;
  const lignes = Object.keys(c?.par_ligne || {});
  if (!e?.lent || lignes.length < 2) { box.hidden = true; return; }
  const duree = x => window.CHORUS_SITE.estimeGeneration(x)?.duree || '';
  box.hidden = false;
  if (c.seulement) {
    box.innerHTML = `<p><b>Seule la ligne « ${esc(c.seulement)} » sera chantée</b> (${esc(duree(c))}) ; les autres voix
      seront jouées au piano dans « ta ligne + le chœur » et le tutti. Toutes les voix chantées : ${esc(duree(c.toutes))}.</p>
      <div class="actions"><button class="mini" id="sv-toutes">Chanter toutes les voix</button></div>`;
    $('#sv-toutes').onclick = () => choisitSeulement(null);
  } else {
    box.innerHTML = `<p><b>Chanter les ${lignes.length} voix prend ${esc(duree(c))} sur cet appareil.</b> Pour aller plus vite,
      chante seulement ta voix : les autres seront jouées au piano.</p>
      <div class="ligne-champs"><select id="sv-ligne">${lignes.map(k => `<option value="${esc(k)}">${esc(k)} — ${esc(duree(c.par_ligne[k]))}</option>`).join('')}</select>
      <button class="principal" id="sv-choisit">Chanter seulement cette voix</button></div>`;
    $('#sv-choisit').onclick = () => choisitSeulement($('#sv-ligne').value);
  }
}
function choisitSeulement(nom) {
  const r = etat.P.reglages;
  r.seulement = nom;
  if ($('#r-seulement')) $('#r-seulement').value = nom || '';
  majPistesChantees();
  sauveReglages({ seulement: nom }, true).catch(e => toast(e.message, true));
}
function majPistesChantees() {
  const el = $('#pistes-chantees');
  if (!el) return;
  const noms = Object.keys(etat.P.lignes), seule = noms.includes(etat.P.reglages.seulement) ? etat.P.reglages.seulement : null;
  el.textContent = seule ? `1 piste chantée (${seule}), ${noms.length - 1} au piano`
    : `${noms.length} piste${noms.length > 1 ? 's' : ''} chantée${noms.length > 1 ? 's' : ''}`;
}

function sauveReglages(r, immediat = false) {
  clearTimeout(enregistre);
  const go = async () => { await api.envoie('PUT', `/api/projets/${etat.id}/reglages`, r); majEstimation(); };
  if (immediat) return go();
  enregistre = setTimeout(() => go().then(() => toast('Réglages enregistrés')).catch(e => toast(e.message, true)), 500);
}

function uniteTempo(ts) {
  const [num, den] = ts;
  if (den >= 8 && num % 3 === 0 && num > 3) return { nom: 'noire pointée', f: 1.5 * 8 / den };
  return { nom: { 1: 'ronde', 2: 'blanche', 4: 'noire', 8: 'croche', 16: 'double croche' }[den] || `1/${den}`, f: 4 / den };
}

// --- réglage du tempo : ce qui est écrit sur l'original -----------------------------------

// bande de l'original (fractions de la page) à la largeur de son conteneur ; un toucher ouvre la page entière
function bandeOriginal(b, titre) {
  const pos = (a, c) => c >= 1 ? 0 : a / (1 - c) * 100, cw = b.x1 - b.x0, ch = b.y1 - b.y0;
  return `<button type="button" class="to-bande" data-page="${b.page}" data-y="${b.y0}" data-x="${b.x0}" title="Voir la page entière" aria-label="${esc(titre)} : voir la page entière"
    style="aspect-ratio:${(cw / ch * b.ratio).toFixed(4)};background-image:url('/api/projets/${encodeURIComponent(etat.id)}/pages/${b.page}.png');background-size:${(100 / cw).toFixed(3)}% auto;
    background-position:${pos(b.x0, cw).toFixed(3)}% ${pos(b.y0, ch).toFixed(3)}%">${b.cadre ? `<span class="dp-cadre" style="left:${((b.cadre[0] - b.x0) / cw * 100).toFixed(2)}%;width:${((b.cadre[1] - b.cadre[0]) / cw * 100).toFixed(2)}%"></span>` : ''}</button>`;
}

// autour d'une mesure : le haut du système, où s'écrivent les tempos, sur une demi-largeur de page
function bandeMesure(pl) {
  const [haut, bas] = pl.portees[0], il = (bas - haut) / 4, l = Math.min(1, Math.max(0.5, pl.x1 - pl.x0 + 0.04));
  const x0 = Math.min(1 - l, Math.max(0, pl.x0 - 0.06));
  return { page: pl.page, ratio: pl.ratio || 0.707, x0, x1: x0 + l, y0: Math.max(0, haut - 8 * il), y1: Math.min(1, bas + 4 * il), cadre: [pl.x0, pl.x1] };
}

// l'original entier, par-dessus les réglages, ouvert à la bonne hauteur
function ouvreOriginal(pages, page = 1, y = 0, x = 0) {
  const d = document.createElement('dialog');
  d.className = 'original';
  d.innerHTML = `<div class="or-tete"><b>Partition d'origine</b><button class="mini" autofocus>✕ Fermer</button></div>
    <div class="or-pages">${Array.from({ length: pages }, (_, i) => `<img src="/api/projets/${encodeURIComponent(etat.id)}/pages/${i + 1}.png" alt="Page ${i + 1} de l'original">`).join('')}</div>`;
  document.body.append(d);
  const ferme = () => d.close();
  $('button', d).onclick = ferme;
  d.onclick = e => { if (e.target === d) ferme(); };
  window.addEventListener('hashchange', ferme);
  d.onclose = () => { window.removeEventListener('hashchange', ferme); d.remove(); };
  d.showModal();
  const zone = $('.or-pages', d), imgs = $$('img', d);
  Promise.all(imgs.slice(0, page).map(i => i.decode().catch(() => {}))).then(() => {
    const im = imgs[page - 1];
    if (im) zone.scrollTop = im.offsetTop + Math.max(0, y - 0.02) * im.offsetHeight, zone.scrollLeft = x * im.offsetWidth;
  });
}

function vueReglages() {
  const P = etat.P, r = P.reglages, B = P.banques;
  const noms = Object.keys(P.lignes);
  const opt = (obj, v) => Object.entries(obj).map(([k, t]) => `<option value="${k}" ${k === v ? 'selected' : ''}>${esc(t)}</option>`).join('');
  const lent = (r.vitesses || [1]).find(v => v !== 1);
  const pli = petitEcran() ? '' : 'open';
  vue().innerHTML = `
    <h1>Réglages — ${esc(P.titre)}</h1>
    <div class="carte">
      <h2>Voix</h2>
      <p class="doux petit">Choisis la voix et le timbre de chaque piste. L'octave se règle quand la partition est écrite à l'octave
      (par exemple sopranos notées en clé de sol 8) ou pour rester dans la tessiture de la voix.</p>
      <div class="ligne-champs petit" style="margin-bottom:.5rem">Extrait à écouter : mesures
        <input type="number" id="ap-m1" value="1" min="1" max="${P.mesures}"> à <input type="number" id="ap-m2" value="${Math.min(8, P.mesures)}" min="1" max="${P.mesures}"></div>
      <table class="table-voix"><thead><tr><th>Piste</th><th>Tessiture chantée</th><th>Voix</th><th>Timbre</th><th>Octave</th><th>Clair / sombre</th><th>Volume</th><th></th></tr></thead>
      <tbody id="voix"></tbody></table>
    </div>
    <div class="grille">
      <details class="carte pli" ${pli}>
        <summary><h2>Prononciation</h2></summary>
        <div class="champ"><span>Langues des paroles</span><div>${Object.entries(LANGUES).map(([k, t]) => `<label class="case"><input type="checkbox" class="r-langue" value="${k}" ${r.langues.includes(k) ? 'checked' : ''}>${t}</label>`).join('')}</div>
          <span class="petit">Plusieurs langues : chaque phrase est attribuée automatiquement.</span></div>
        <div class="ligne-champs">
          <label class="champ" data-si="la"><span>Latin</span><select id="r-latin">${opt({ romain: 'Romain (à l\'italienne)', allemand: 'À l\'allemande', francais: 'À la française', restitue: 'Restitué (classique)' }, r.latin)}</select></label>
          <label class="champ" data-si="en"><span>Anglais</span><select id="r-anglais">${opt({ us: 'Américain', gb: 'Britannique' }, r.anglais)}</select></label>
          <label class="champ" data-si="fr"><span>Français</span><select id="r-rroule">${opt({ oui: 'R roulé (chant)', non: 'R grasseyé (parlé)' }, r.r_roule ? 'oui' : 'non')}</select></label>
          <label class="champ"><span>Accent</span><select id="r-accent">${opt(ACCENTS, r.accent)}</select></label>
          ${P.couplets.length > 1 ? `<label class="champ"><span>Couplet</span><select id="r-couplet">${opt({ auto: 'Selon les reprises', ...Object.fromEntries(P.couplets.map(c => [String(c), `Couplet ${c}`])) }, String(r.couplet))}</select></label>` : ''}
        </div>
        <button id="voir-pron">Voir la transcription mot par mot</button>
        <div id="pron"></div>
      </details>
      <details class="carte pli carte-tempo" ${pli}>
        <summary><h2>Tempo</h2></summary>
        <div id="t-original" hidden></div>
        ${r.tempo_lu ? '<p class="doux petit">Tempos lus dans la partition (ceux que joue le logiciel d\'édition).</p>' : '<p class="alerte petit">Aucun tempo lu dans la partition : vérifie celui-ci.</p>'}
        <table class="table-tempo"><thead><tr><th>Mesure</th><th>Pulsation</th><th>Progressif</th><th></th></tr></thead><tbody id="tempos"></tbody></table>
        <div id="t-autres" hidden></div>
        <p class="doux petit">Progressif : la pulsation glisse jusqu'au changement suivant (ritardando, accelerando), vers la valeur indiquée ou, à défaut, vers celle du changement suivant.</p>
        <div class="actions" style="margin-top:.5rem"><button class="mini" id="ajout-tempo">+ Changement de tempo</button></div>
        <h3>Vitesses</h3>
        <label class="case"><input type="checkbox" id="r-lent" ${lent ? 'checked' : ''}>Ajouter une version lente à</label>
        <input type="number" id="r-lent-pc" value="${Math.round((lent || 0.75) * 100)}" min="40" max="95" step="5"> %
        ${P.points_orgue ? `<h3>Points d'orgue</h3><div class="ligne-champs">
          <label class="champ"><span>Allongement</span><span><input type="number" id="r-po" value="${r.points_orgue}" min="1" max="4" step="0.1"> ×</span></label>
          <label class="champ"><span>Respiration après</span><span><input type="number" id="r-pause" value="${r.pause_po}" min="0" max="2" step="0.05"> s</span></label></div>` : ''}
      </details>
      <details class="carte pli" ${pli}>
        <summary><h2>Chant</h2></summary>
        <label class="champ"><span>Qualité du rendu</span><select id="r-qualite">${opt(SITE ? { 4: 'Brouillon', 8: 'Rapide', 20: 'Meilleure qualité (plus long)', 40: 'Maximale (bien plus long)' }
          : { 4: 'Rapide (brouillon)', 20: 'Standard', 40: 'Maximale (plus lent)' }, String(!SITE && r.qualite === 8 ? 20 : r.qualite))}</select></label>
        <label class="champ"><span>Vibrato sur les notes longues</span><input type="range" id="r-vibrato" min="0" max="2" step="0.1" value="${r.vibrato}"></label>
        <label class="case"><input type="checkbox" id="r-resp" ${r.respirations ? 'checked' : ''}>Respirations audibles avant les phrases</label>
        ${noms.length > 1 ? `<label class="champ"><span>Voix chantées</span><select id="r-seulement"><option value="">Toutes les lignes</option>${noms.map(n => `<option value="${esc(n)}" ${n === r.seulement ? 'selected' : ''}>Seulement « ${esc(n)} » (les autres au piano)</option>`).join('')}</select></label>` : ''}
      </details>
      <details class="carte pli" ${pli}>
        <summary><h2>Mixage</h2></summary>
        <div class="ligne-champs">
          <label class="champ"><span>Métronome</span><select id="r-metro">${opt({ decompte: 'Décompte au début', continu: 'Pendant toute la pièce', aucun: 'Aucun' }, r.metronome)}</select></label>
          <label class="champ"><span>Temps de décompte</span><input type="number" id="r-decompte" value="${r.decompte ?? ''}" placeholder="1 mesure" min="1" max="16"></label>
        </div>
        <label class="champ"><span>Les autres voix, derrière la tienne : <b id="v-autres">${r.autres_db} dB</b></span><input type="range" id="r-autres" min="-30" max="0" step="1" value="${r.autres_db}"></label>
        <div class="ligne-champs">
          <label class="champ"><span>Piano qui double ta ligne</span><select id="r-piano">${opt({ '': 'Non', '-18': 'Discret', '-12': 'Moyen', '-6': 'Fort' }, r.piano_db == null ? '' : String(r.piano_db))}</select></label>
          ${P.structure.some(s => !s.chante && s.piano !== false && P.portees[s.index].jouable) ? `<label class="champ"><span>Instruments, joués au piano</span><select id="r-instruments">${opt({ '': 'Non', '-12': 'Discrets', '-6': 'Moyens', '-3': 'Forts' }, r.instruments_db === null ? '' : String(r.instruments_db ?? -6))}</select></label>` : ''}
          <label class="champ"><span>Stéréo</span><select id="r-stereo">${opt({ spatial: 'Chœur réparti, ta voix au centre', separe: 'Ta voix à gauche, le chœur à droite' }, r.stereo)}</select></label>
          <label class="champ"><span>Qualité MP3</span><select id="r-debit">${opt({ 128: '128 kb/s', 160: '160 kb/s', 192: '192 kb/s', 256: '256 kb/s' }, String(r.debit))}</select></label>
        </div>
        <div class="champ"><span>Fichiers à produire</span><div>
          ${[['avec_choeur', 'Ta ligne + le chœur'], ['seule', 'Ta ligne seule'], ['tutti', 'Tout le chœur']].map(([k, t]) => `<label class="case"><input type="checkbox" class="r-sortie" value="${k}" ${r.sorties.includes(k) ? 'checked' : ''}>${t}</label>`).join('')}</div></div>
      </details>
    </div>
    ${window.CHORUS_SITE?.estimeGeneration ? '<div id="seule-voix" class="alerte" role="status" hidden></div>' : ''}
    <div class="actions suite"><button data-va="2">← Vérification</button><span class="espace"></span>
      <span class="doux petit" id="pistes-chantees"></span>
      <button class="principal" id="lancer">Générer les pistes →</button></div>
    ${window.CHORUS_SITE?.estimeGeneration ? '<p class="doux petit" id="estimation" role="status" style="text-align:right"></p>' : ''}`;
  majPistesChantees();
  majEstimation();

  // voix
  const corps = $('#voix');
  const rendVoix = () => {
    corps.innerHTML = noms.map(n => {
      const v = r.voix[n], L = P.lignes[n], b = B[v.banque] || Object.values(B)[0];
      const lo = L.min + v.transpose, hi = L.max + v.transpose, c = CONFORT[v.banque] || [0, 127];
      const hors = lo < c[0] - 2 || hi > c[1] + 2;
      return `<tr data-n="${esc(n)}">
        <td class="colonne-nom">${esc(n)}</td>
        <td data-l="Tessiture" class="${hors ? 'hors' : ''}" title="${hors ? 'En dehors de la tessiture confortable de cette voix' : ''}">${nomNote(lo)} – ${nomNote(hi)}</td>
        <td data-l="Voix"><select class="v-banque" aria-label="Voix">${Object.entries(B).map(([k, x]) => `<option value="${k}" ${k === v.banque ? 'selected' : ''}>${esc(x.nom.replace(/ v\d+$/, ''))}</option>`).join('')}</select></td>
        <td data-l="Timbre"><select class="v-style" aria-label="Timbre">${(b ? b.styles : []).map(s => `<option ${s === v.style ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select></td>
        <td data-l="Octave"><select class="v-oct" aria-label="Octave">${[-2, -1, 0, 1, 2].map(k => `<option value="${12 * k}" ${12 * k === v.transpose ? 'selected' : ''}>${k > 0 ? '+' + k : k}</option>`).join('')}</select></td>
        <td data-l="Sombre / clair"><input type="range" class="v-gender" aria-label="Timbre plus sombre ou plus clair" min="-0.6" max="0.6" step="0.1" value="${v.gender}" title="Timbre plus sombre ← → plus clair"></td>
        <td data-l="Volume"><input type="number" class="v-vol" aria-label="Volume en décibels" value="${v.volume}" min="-12" max="12" step="1" style="width:4.2rem"> dB</td>
        <td class="cv-ecoute"><button class="mini v-ecoute">▶ Extrait</button></td></tr>`;
    }).join('');
    $$('tr', corps).forEach(tr => {
      const n = tr.dataset.n, v = r.voix[n];
      const maj = () => sauveReglages({ voix: r.voix });
      $('.v-banque', tr).onchange = e => { v.banque = e.target.value; v.style = B[v.banque].styles.includes(v.style) ? v.style : B[v.banque].styles[0]; maj(); rendVoix(); };
      $('.v-style', tr).onchange = e => { v.style = e.target.value; maj(); };
      $('.v-oct', tr).onchange = e => { v.transpose = +e.target.value; maj(); rendVoix(); };
      $('.v-gender', tr).onchange = e => { v.gender = +e.target.value; maj(); };
      $('.v-vol', tr).onchange = e => { v.volume = +e.target.value; maj(); };
      $('.v-ecoute', tr).onclick = e => ecouteExtrait(n, e.target);
    });
  };
  rendVoix();

  // prononciation
  const majSi = () => $$('[data-si]').forEach(el => el.hidden = !r.langues.includes(el.dataset.si));
  majSi();
  $$('.r-langue').forEach(c => c.onchange = () => {
    const l = $$('.r-langue').filter(x => x.checked).map(x => x.value);
    if (!l.length) { c.checked = true; return toast('Il faut au moins une langue'); }
    r.langues = l; majSi(); sauveReglages({ langues: l });
  });
  $('#r-latin').onchange = e => sauveReglages({ latin: r.latin = e.target.value });
  $('#r-anglais').onchange = e => sauveReglages({ anglais: r.anglais = e.target.value });
  $('#r-rroule').onchange = e => sauveReglages({ r_roule: r.r_roule = e.target.value === 'oui' });
  $('#r-accent').onchange = e => sauveReglages({ accent: r.accent = e.target.value });
  if ($('#r-couplet')) $('#r-couplet').onchange = e => sauveReglages({ couplet: r.couplet = e.target.value === 'auto' ? 'auto' : +e.target.value });
  $('#voir-pron').onclick = () => montrePrononciation(r);

  // tempo (pos : fraction de noire écrite « 3/2 »)
  const evalPos = p => { const [a, b] = String(p || '0').split('/'); return +a / (+b || 1); };
  const corpsT = $('#tempos');
  let reperes = null;  // ce qui est écrit sur l'original, arrivé après l'affichage des réglages
  const ecrits = n => (reperes?.indications || []).filter(x => x.mesure === n).map(x => `« ${esc(x.texte)} »`).join(' ');
  // sous un changement de tempo : la bande de l'original où il est écrit (celle du début est dans l'en-tête)
  const original = (t, i) => {
    const pl = i && reperes?.mesures[t.mesure - 1], mots = ecrits(t.mesure);
    if (!pl && !mots) return '';
    return `<tr class="t-extrait"><td colspan="4">${mots ? `<span class="petit">Écrit : ${mots}</span>` : ''}${pl ? bandeOriginal(bandeMesure(pl), `Mesure ${t.mesure} sur l'original`) : ''}</td></tr>`;
  };
  const rendT = () => {
    corpsT.innerHTML = r.tempos.map((t, i) => {
      const m = P.mesures_info[Math.min(Math.max(t.mesure, 1), P.mesures) - 1], u = uniteTempo(m.ts);
      return `<tr data-i="${i}"><td><input type="number" class="t-m" value="${t.mesure}" min="1" max="${P.mesures}" ${i === 0 ? 'disabled' : ''}>
        ${m.num !== String(m.n) ? `<span class="petit doux">(m. ${esc(m.num)}${m.passage > 1 ? `, ${m.passage}e fois` : ''})</span>` : ''}</td>
        <td><input type="number" class="t-bpm" value="${Math.round(t.qpm / u.f * 10) / 10}" min="20" max="400" step="1"> à la ${u.nom}</td>
        <td><input type="checkbox" class="t-prog" aria-label="Progressif" ${t.progressif ? 'checked' : ''}>${t.progressif ? ` → <input type="number" class="t-fin" value="${t.qpm_fin ? Math.round(t.qpm_fin / u.f * 10) / 10 : ''}" placeholder="${r.tempos[i + 1] ? Math.round(r.tempos[i + 1].qpm / u.f * 10) / 10 : ''}" min="20" max="400" step="1" title="Pulsation atteinte au changement suivant (vide : celle du changement suivant)">` : ''}</td>
        <td>${i ? '<button class="mini t-sup" aria-label="Supprimer">✕</button>' : ''}</td></tr>${original(t, i)}`;
    }).join('');
    const reste = (reperes?.indications || []).filter(x => !r.tempos.some(t => t.mesure === x.mesure));
    $('#t-autres').hidden = !reste.length;
    $('#t-autres').innerHTML = reste.length ? `<h3>Aussi écrit dans la partition</h3>${reste.map(x => {
      const pl = reperes.mesures[x.mesure - 1];
      return `<div class="t-ecrit">Mesure ${x.mesure} : « ${esc(x.texte)} » <button class="mini" data-m="${x.mesure}">+ Changer le tempo ici</button>
        ${pl ? bandeOriginal(bandeMesure(pl), `Mesure ${x.mesure} sur l'original`) : ''}</div>`;
    }).join('')}` : '';
    $$('[data-m]', $('#t-autres')).forEach(b => b.onclick = () => {
      const n = +b.dataset.m, avant = r.tempos.filter(t => t.mesure < n).pop() || r.tempos[0];
      r.tempos.push({ mesure: n, pos: '0', qpm: avant.qpm });
      r.tempos.sort((a, b) => a.mesure - b.mesure || evalPos(a.pos) - evalPos(b.pos));
      sauveReglages({ tempos: r.tempos }); rendT();
    });
    $$('tr[data-i]', corpsT).forEach(tr => {
      const t = r.tempos[+tr.dataset.i];
      const maj = () => { r.tempos.sort((a, b) => a.mesure - b.mesure || evalPos(a.pos) - evalPos(b.pos)); sauveReglages({ tempos: r.tempos }); rendT(); };
      $('.t-m', tr).onchange = e => { t.mesure = +e.target.value; t.pos = '0'; maj(); };
      $('.t-bpm', tr).onchange = e => { const m = P.mesures_info[t.mesure - 1]; t.qpm = +e.target.value * uniteTempo(m.ts).f; maj(); };
      $('.t-prog', tr).onchange = e => { if (e.target.checked) t.progressif = true; else { delete t.progressif; delete t.qpm_fin; } maj(); };
      if ($('.t-fin', tr)) $('.t-fin', tr).onchange = e => { const m = P.mesures_info[t.mesure - 1]; if (e.target.value) t.qpm_fin = +e.target.value * uniteTempo(m.ts).f; else delete t.qpm_fin; maj(); };
      if ($('.t-sup', tr)) $('.t-sup', tr).onclick = () => { r.tempos.splice(+tr.dataset.i, 1); maj(); };
    });
  };
  rendT();
  const projetT = etat.id;
  api.get(`/api/projets/${projetT}/tempo/reperes`).then(x => {
    const el = $('#t-original');
    if (etat.id !== projetT || !el || !corpsT.isConnected) return;
    reperes = x;
    if (x.pages) {
      el.hidden = false;
      el.innerHTML = `${x.entete ? `<span class="dp-legende">Début de la partition d'origine</span>${bandeOriginal({ x0: 0, x1: 1, ...x.entete }, 'Début de la partition')}` : ''}
        <button class="mini" id="t-pages">Voir toute la partition d'origine</button>`;
      $('#t-pages').onclick = () => ouvreOriginal(x.pages);
      $('.carte-tempo').addEventListener('click', e => {
        const b = e.target.closest('.to-bande');
        if (b) ouvreOriginal(x.pages, +b.dataset.page, +b.dataset.y, +b.dataset.x);
      });
    }
    // une valeur en cours de saisie n'est pas effacée : les bandes viendront au prochain changement
    if (corpsT.contains(document.activeElement)) document.activeElement.addEventListener('blur', () => setTimeout(() => corpsT.isConnected && rendT()), { once: true });
    else rendT();
  }).catch(() => {});  // sans repères, le réglage reste possible
  $('#ajout-tempo').onclick = () => { const d = r.tempos[r.tempos.length - 1]; r.tempos.push({ mesure: Math.min(P.mesures, d.mesure + 8), pos: '0', qpm: d.qpm }); sauveReglages({ tempos: r.tempos }); rendT(); };
  const majVit = () => sauveReglages({ vitesses: r.vitesses = $('#r-lent').checked ? [1, +$('#r-lent-pc').value / 100] : [1] });
  $('#r-lent').onchange = majVit; $('#r-lent-pc').onchange = majVit;
  if ($('#r-po')) { $('#r-po').onchange = e => sauveReglages({ points_orgue: r.points_orgue = +e.target.value }); $('#r-pause').onchange = e => sauveReglages({ pause_po: r.pause_po = +e.target.value }); }

  // chant et mixage
  $('#r-qualite').onchange = e => sauveReglages({ qualite: r.qualite = +e.target.value, qualite_choisie: r.qualite_choisie = true });
  $('#r-vibrato').onchange = e => sauveReglages({ vibrato: r.vibrato = +e.target.value });
  $('#r-resp').onchange = e => sauveReglages({ respirations: r.respirations = e.target.checked });
  if ($('#r-seulement')) $('#r-seulement').onchange = e => choisitSeulement(e.target.value || null);
  $('#r-metro').onchange = e => sauveReglages({ metronome: r.metronome = e.target.value });
  $('#r-decompte').onchange = e => sauveReglages({ decompte: r.decompte = e.target.value ? +e.target.value : null });
  $('#r-autres').oninput = e => $('#v-autres').textContent = e.target.value + ' dB';
  $('#r-autres').onchange = e => sauveReglages({ autres_db: r.autres_db = +e.target.value });
  $('#r-piano').onchange = e => sauveReglages({ piano_db: r.piano_db = e.target.value === '' ? null : +e.target.value });
  if ($('#r-instruments')) $('#r-instruments').onchange = e => sauveReglages({ instruments_db: r.instruments_db = e.target.value === '' ? null : +e.target.value });
  $('#r-stereo').onchange = e => sauveReglages({ stereo: r.stereo = e.target.value });
  $('#r-debit').onchange = e => sauveReglages({ debit: r.debit = +e.target.value });
  $$('.r-sortie').forEach(c => c.onchange = () => {
    const s = $$('.r-sortie').filter(x => x.checked).map(x => x.value);
    if (!s.length) { c.checked = true; return toast('Il faut au moins un type de fichier'); }
    sauveReglages({ sorties: r.sorties = s });
  });
  $('#lancer').onclick = async () => {
    await lanceGeneration(etat.id, () => sauveReglages(r, true));
    va(4);
  };
}

let extrait = null;
async function ecouteExtrait(nom, btn) {
  if (extrait) { extrait.pause(); extrait = null; }
  await sauveReglages(etat.P.reglages, true);
  const t = btn.textContent; btn.disabled = true; btn.textContent = '… calcul';
  try {
    const r = await fetch(`/api/projets/${etat.id}/apercu`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ligne: nom, m1: +$('#ap-m1').value, m2: +$('#ap-m2').value }) });
    if (!r.ok) throw await message(r);
    extrait = new Audio(URL.createObjectURL(await r.blob())); extrait.play();
  } catch (e) { toast(e instanceof TypeError ? SANS_REPONSE : e.message, true); }
  btn.disabled = false; btn.textContent = t;
}

async function montrePrononciation(r) {
  const el = $('#pron');
  await sauveReglages(r, true);
  el.innerHTML = '<div class="spinner"></div>';
  let mots;
  try { mots = await api.get(`/api/projets/${etat.id}/prononciation`); } catch (e) { el.innerHTML = blocErreur(e.message, e.detail); return; }
  el.innerHTML = `<p class="doux petit">Prononciation en alphabet phonétique, syllabe par syllabe. Si un mot sonne faux,
    écris dans « Lire comme » une orthographe qui se prononce comme il faut (dans la même langue).</p>
    <div style="max-height:24rem;overflow:auto"><table><thead><tr><th>Mot</th><th>Langue</th><th>Prononciation</th><th>Lire comme</th></tr></thead><tbody>
    ${mots.map(m => `<tr><td>${esc(m.mot)}</td><td class="petit">${esc(LANGUES[m.langue] || m.langue)}</td><td class="api">${esc(m.api)}</td>
      <td><input type="text" data-cle="${esc(m.cle)}" value="${esc(r.lexique[m.cle] || '')}" size="10"></td></tr>`).join('')}</tbody></table></div>`;
  $$('input[data-cle]', el).forEach(inp => inp.onchange = () => {
    if (inp.value.trim()) r.lexique[inp.dataset.cle] = inp.value.trim(); else delete r.lexique[inp.dataset.cle];
    sauveReglages({ lexique: r.lexique });
  });
}

// --- étape 4 : pistes -----------------------------------------------------------------

// Bouton « Annuler la génération », hors de la zone redessinée chaque seconde (un appui ne doit pas se perdre). La
// question remplace le bouton, avec « Non, continuer » en premier : un double appui ne peut pas tout arrêter. Pas de
// confirm() : son bouton « Annuler » voudrait dire « continuer ».
function boutonArret(box, id) {
  const repos = () => {
    box.innerHTML = '<div class="actions"><button class="mini" id="gen-annule">Annuler la génération</button></div>';
    $('#gen-annule').onclick = demande;
  };
  const demande = () => {
    box.innerHTML = `<div class="arret-question" role="alertdialog" aria-labelledby="gen-question"><p id="gen-question"><b>Arrêter la génération des pistes ?</b><br>
      <span class="petit">Il faudra la relancer pour avoir ces pistes. La partition et les réglages sont gardés.</span></p>
      <div class="actions"><button class="principal" id="gen-continue">Non, continuer</button><span class="espace"></span><button id="gen-arrete">Oui, arrêter</button></div></div>`;
    $('#gen-continue').onclick = repos;
    $('#gen-continue').focus();
    $('#gen-arrete').onclick = async () => {
      box.innerHTML = '';
      try { await api.envoie('DELETE', `/api/projets/${id}/travail`); } catch (e) { toast(e.message, true); if (box.isConnected) repos(); }
    };
  };
  repos();
}

async function vuePistes() {
  const P = etat.P;
  let arretVu = false;
  vue().innerHTML = `<h1>Pistes — ${esc(P.titre)}</h1><div id="pistes"><div class="spinner"></div></div>`;
  // iPhone : la page est tombée pendant ce chant et il a repris seul ; dit une fois les pistes faites aussi, pour comprendre
  const chutes = () => {
    const t = window.CHORUS_SITE?.trace?.(P.id);
    return t ? `<details class="petit doux" id="gen-chutes"><summary>La page s’est fermée pendant le dernier chant</summary><pre style="white-space:pre-wrap;user-select:text">${esc(t)}</pre></details>` : '';
  };
  const suivre = async () => {
    if (etat.etape !== 4) return;
    let j;
    const el = $('#pistes'); if (!el) return;
    try { j = await api.get(`/api/projets/${P.id}/travail`); }
    catch (e) { el.innerHTML = `<div class="carte">${blocErreur(e.message)}<p class="doux petit">Nouvel essai dans quelques secondes…</p></div>`; sondage = setTimeout(suivre, 4000); return; }
    if (arretVu && j.etat !== 'en cours') {
      arretVu = false;
      if (j.etat === 'aucun') toast('Génération annulée');
      else if (j.etat === 'fini' && !j.message) toast('Génération annulée : voici les pistes d’avant');
    }
    if (j.etat === 'aucun') {
      el.innerHTML = `<div class="carte"><p>Aucune piste générée pour l'instant.</p>${chutes()}
        <div class="actions"><button data-va="3">← Réglages</button><button class="principal" id="gen">Générer les pistes</button></div></div>`;
      $('#gen').onclick = async () => {
        await lanceGeneration(P.id);
        suivre();
      };
      return;
    }
    if (j.etat === 'en cours') {
      veilleGeneration(P.id);  // génération retrouvée en rouvrant la page
      const lignes = Object.entries(j.lignes || {});
      const fait = lignes.length ? lignes.reduce((s, [, v]) => s + v, 0) / lignes.length : 0;
      const ecoule = Math.round(Date.now() / 1000 - j.debut);
      const est = derniereEstimation?.id === P.id ? derniereEstimation : window.CHORUS_SITE?.estimation?.(P.id) ?? null;
      // assemblage (mélange des voix et MP3) après le chant : sa durée annoncée s'ajoute à ce que dit l'avancement du chant
      const x = j.assemblage || 0, A = est?.assemblage || 0;
      const chante = Math.max(0, ecoule - A * x);
      const reste = fait > 0.03 && (fait < 1 || A) ? Math.round((est
        // au début, le temps écoulé est surtout celui du démarrage : la durée annoncée compte d'abord, puis l'avancement réel
        ? (1 - fait) * ((1 - fait) * Math.max(0, est.secondes - A) + chante) : chante * (1 - fait) / fait) + A * (1 - x)) : null;
      const avance = A && fait > 0.03 ? ecoule / Math.max(1, ecoule + reste) : 0.9 * fait + 0.1 * x;
      const resteEst = reste == null && est ? Math.max(0, est.secondes - ecoule) : null;
      if (!$('#gen-suivi')) {
        el.innerHTML = '<div class="carte"><div id="gen-suivi"></div><div id="gen-arret"></div></div>';
        if (!j.annule) boutonArret($('#gen-arret'), P.id);
      }
      if (j.annule) { arretVu = true; $('#gen-arret').innerHTML = ''; }
      $('#gen-suivi').innerHTML = j.annule ? '<h2>Arrêt en cours…</h2><p class="doux petit">Le calcul s’arrête dans quelques instants.</p>' : j.attente ? `<h2>En attente</h2><p>${esc(j.message.replace(/^En attente : l/, 'L'))}</p>
        <p class="doux petit">Une seule génération à la fois : celle-ci commencera toute seule. Garde cette page ouverte ; tu peux aller voir une autre partition pendant ce temps.</p>` : `<h2>${esc(j.message)}</h2>
        <div class="barre-prog" style="margin:.5rem 0 1rem"><div style="width:${(avance * 100).toFixed(1)}%"></div></div>
        <p class="doux petit">${Math.floor(ecoule / 60)} min ${ecoule % 60} s écoulées${reste != null ? ` · environ ${Math.max(1, Math.ceil(reste / 60))} min restantes` : resteEst != null ? ` · environ ${Math.max(1, Math.ceil(resteEst / 60))} min restantes (estimation)` : ''}.
        Le calcul se fait sur ton appareil ; les lignes déjà chantées avec les mêmes réglages sont reprises telles quelles.</p>
        ${ecran ? `<p class="petit" id="gen-ecran">${ecran.allume ? 'L’écran reste allumé pendant le calcul.' : 'Touche l’écran une fois pour qu’il reste allumé : s’il s’éteint, le calcul se met en pause.'} Garde cette page ouverte : si tu quittes le navigateur, le calcul peut s’arrêter.</p>` : ''}
        ${window.CHORUS_SITE?.trace?.(P.id) ? '<p class="petit">La page s’est fermée pendant le chant : il a repris où il en était.</p>' : ''}
        ${(lignes.length ? [...lignes, ['Assemblage des pistes', x]] : []).map(([n, v]) => `<div class="prog-ligne"><span>${esc(n)}</span><div class="barre-prog"><div style="width:${v * 100}%"></div></div><span class="petit doux">${Math.round(v * 100)} %</span></div>`).join('')}`;
      sondage = setTimeout(suivre, 1000);
      return;
    }
    if (j.etat === 'erreur') {
      el.innerHTML = `<div class="carte"><h2>${j.coupee ? 'La génération s’est arrêtée' : 'La génération a échoué'}</h2>${blocErreur(j.message, j.detail ?? (j.coupee ? window.CHORUS_SITE?.trace?.(P.id) : null))}
        <div class="actions"><button data-va="3">← Réglages</button>${j.coupee ? '<button class="principal" id="gen-reprend">Continuer la génération</button>' : ''}</div></div>`;
      if (j.coupee) $('#gen-reprend').onclick = async () => { await lanceGeneration(P.id, null, true); suivre(); };
      return;
    }
    const f = j.fichiers || [];
    const url = x => `/api/projets/${P.id}/pistes/${encodeURIComponent(x)}`;
    repetition?.quitte(); repetition = null;
    // pistes d'avant le lecteur : une nouvelle génération le prépare, sans rechanter les lignes inchangées ; pistes
    // lentes seulement (lecteur : false) : pas de lecteur, qui joue la vitesse normale
    const prepare = j.lecteur ? '' : `<div class="carte"><h2>Répéter</h2><p>${j.lecteur === false
      ? "Pour répéter ici avec la partition, coche la vitesse normale dans les réglages, puis génère à nouveau."
      : 'Écoute ta voix avec la partition qui suit. Ces pistes datent d’avant le lecteur : il faut le préparer une fois. Les voix déjà chantées avec les mêmes réglages sont reprises.'}</p>
      ${j.lecteur === false ? '' : '<div class="actions"><button class="principal" id="rep-prepare">Préparer le lecteur</button></div>'}</div>`;
    el.innerHTML = `<div id="repetition">${prepare}</div><div class="carte">
      <div class="actions" style="margin-top:0"><h2 style="margin:0">${f.length} fichiers prêts</h2><span class="espace"></span>
        ${j.zip ? `<a class="bouton principal" href="${url(j.zip)}">Tout télécharger (.zip)</a>` : ''}</div>
      <p class="doux petit">${esc(j.message || (j.quand ? 'Générées le ' + j.quand : ''))}. Chaque piste commence par le décompte.${j.lecteur ? ' La partition suit celle que tu écoutes.' : ''}</p>
      ${chutes()}
      ${f.map(x => `<div class="piste"><span>${esc(x.replace(/\.mp3$/, '').replace(P.titre + ' - ', ''))}</span>
        <audio controls preload="none" src="${url(x)}"></audio><a class="bouton mini" href="${url(x)}" download>MP3</a></div>`).join('')}
      <p class="petit doux" style="margin-top:1rem">Voix : Albus Korde from LUNAI Project et Llane Crow from LUNAI Project (lunaiproject.github.io) — usage non commercial, crédits à mentionner si tu partages. Piano : Salamander Grand Piano, Alexander Holm (CC BY 3.0).</p>
      <div class="actions"><button data-va="3">← Modifier les réglages</button><span class="espace"></span><button class="mini" id="purge" title="Les pistes et les lignes chantées gardées sont effacées ; elles se recalculent en générant à nouveau">Effacer les pistes</button></div></div>`;
    veilleEnregistrements($$('.piste audio', el));  // avant « relie » : le mélange ne rend l'écran qu'une fois l'enregistrement parti
    if (j.lecteur) {
      repetition = new LecteurRepetition($('#repetition'), P.id, ecranAllume);
      // la partition suit aussi les enregistrements ci-dessous ; vitesse d'une version lente : dans son nom (projet.genere)
      repetition.relie($$('.piste', el).map((x, i) => ({ audio: $('audio', x), nom: $('span', x).textContent, vitesse: +(/\(lent x([\d.]+)\)\.mp3$/.exec(f[i])?.[1] || 1) })));
      repetition.ouvre();
    }
    if ($('#rep-prepare')) $('#rep-prepare').onclick = async () => {
      await lanceGeneration(P.id);
      suivre();
    };
    $('#purge').onclick = async () => {
      if (!confirm('Effacer les pistes de cette partition ? Il faudra les générer à nouveau pour les écouter.')) return;
      try { const r = await api.envoie('DELETE', `/api/projets/${P.id}/pistes`); toast(`Pistes effacées : ${mo(r.liberes)} libérés`); suivre(); } catch (e) { toast(e.message, true); }
    };
  };
  suivre();
}
