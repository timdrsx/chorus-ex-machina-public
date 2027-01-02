'use strict';
// Outils communs à l'appli (app.js) et à la page d'écoute d'un partage (site/web/ecoute.mjs) : requêtes et messages
// d'erreur, réglages retenus, affichage d'une partition par Verovio. Chargé avant repetition.js, qui s'en sert aussi.

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const vue = () => $('#vue');

// messages d'erreur : toujours en français simple, jamais un code ou un message technique du navigateur
const sansReponse = () => (window.CHORUS_SITE ? 'Le site ne répond pas. Rechargez la page : vos partitions sont gardées.'
  : "L'appli ne répond pas : vérifiez qu'elle est toujours lancée (fenêtre « Chorus ex machina » ouverte), puis réessayez.");
const PAR_CODE = {
  400: "L'appli a refusé cette demande. Vérifiez ce que vous avez saisi ou choisi, puis réessayez.",
  403: "Cette action n'est pas permise.",
  404: "Ce qui est demandé n'existe plus (partition supprimée ?). Retournez à l'accueil.",
  409: 'Un calcul est déjà en cours pour cette partition : attendez qu\'il se termine.',
  413: 'Le fichier est trop lourd pour être envoyé.',
  422: "La demande envoyée à l'appli est incomplète. Rechargez la page et réessayez.",
  500: "L'appli a rencontré un problème inattendu. Réessayez ; si cela recommence, rechargez la page.",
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
  try { r = await fetch(u, options); } catch { throw Object.assign(new Error(sansReponse()), { status: 0 }); }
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

// ce qui vient d'aller mal part avec « Signaler un problème » (site/web/signale.mjs ; sans effet dans l'appli locale)
const noteErreur = (message, detail = null) => dispatchEvent(new CustomEvent('chorus-erreur', { detail: { message, detail } }));

let toastT;
function toast(t, erreur = false) {
  if (erreur) noteErreur(t);
  const el = $('#toast'); el.textContent = t; el.classList.add('vu'); el.classList.toggle('t-erreur', erreur);
  clearTimeout(toastT); toastT = setTimeout(() => el.classList.remove('vu'), erreur ? 7000 : 2200);
}
// filet de sécurité : une action qui échoue sans être prise en charge s'affiche quand même, en clair
window.addEventListener('unhandledrejection', e => { toast(e.reason?.message || PAR_CODE[500], true); });

// message d'erreur, avec le détail technique replié ; sur le site, un bouton pour le signaler
const blocErreur = (msg, detail) => (noteErreur(msg, detail), `<p class="erreur">${esc(msg)}</p>${detail ? `<details class="petit doux"><summary>Détail technique</summary><pre class="technique">${esc(detail)}</pre></details>` : ''}${$('.pied-site [data-signale]') ? '<p><button class="mini" data-signale>Signaler un problème</button></p>' : ''}`);

// téléphone : l'éditeur ne s'ouvre pas de lui-même en plein écran, les réglages secondaires sont repliés
const petitEcran = () => matchMedia('(max-width: 720px)').matches;

// réglage retenu dans ce navigateur (plein écran, taille, mesure en grand) ; sans stockage, la valeur par défaut
function preference(nom, defaut, valeur) {
  try {
    if (valeur !== undefined) { localStorage.setItem('chorus.' + nom, valeur); return valeur; }
    return localStorage.getItem('chorus.' + nom) ?? defaut;
  } catch { return valeur ?? defaut; }
}

let tk = null;
function verovioPret() {
  return new Promise((res, rej) => {
    if (tk) return res(tk);
    if (!window.verovio) return rej(new Error("L'afficheur de partition (Verovio) n'a pas pu être chargé : vérifiez la connexion internet."));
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

// unité de la pulsation pour un chiffrage [temps, unité] : son nom, et sa durée en noires
function uniteTempo(ts) {
  const [num, den] = ts;
  if (den >= 8 && num % 3 === 0 && num > 3) return { nom: 'noire pointée', f: 1.5 * 8 / den };
  return { nom: { 1: 'ronde', 2: 'blanche', 4: 'noire', 8: 'croche', 16: 'double croche' }[den] || `1/${den}`, f: 4 / den };
}
