// « Signaler un problème », au pied de chaque page, dans l'aide et sous les messages d'erreur (tout élément [data-signale]).
// Le premier appui suffit : il envoie où en est la personne (functions/signale.js). Le détail et la partition viennent ensuite, s'ils
// viennent. Module chargé seul, sans rien attendre du moteur ni de site.mjs : il doit marcher quand eux ne marchent plus.
// Ne partent jamais : le titre du chant, le nom du fichier, la fin de l'adresse (elle contient la clé d'un chant partagé).
const FORMATS = '.pdf,.mscz,.mscx,.musicxml,.xml,.mxl,.png,.jpg,.jpeg,.tif,.tiff,.chorus';
const FICHIER_MAX = 60e6;  // comme functions/signale.js
const COUPEE = 'L’envoi n’a pas marché. Vérifiez votre connexion internet, puis réessayez.';

const gestes = [], erreurs = [];
const garde = (liste, x) => { if (x.texte && x.texte === liste.at(-1)?.texte) return; liste.push({ t: Math.round(performance.now() / 1000), ...x }); if (liste.length > 12) liste.shift(); };
document.addEventListener('click', (e) => {
  // les boutons, jamais la liste des chants (leurs titres)
  const b = e.target.closest?.('button, summary, a.bouton, .etapes a');
  if (b && !b.closest('dialog.signale') && !b.matches('[data-signale]')) garde(gestes, { bouton: (b.textContent.trim() || b.title || b.getAttribute('aria-label') || b.id).replace(/\s+/g, ' ').slice(0, 60) });
}, true);
addEventListener('error', (e) => garde(erreurs, { texte: `${e.message} (${(e.filename ?? '').split(/[?#]/)[0]}:${e.lineno})` }));
addEventListener('unhandledrejection', (e) => garde(erreurs, { texte: String(e.reason?.stack ?? e.reason).slice(0, 800) }));
addEventListener('chorus-erreur', (e) => garde(erreurs, { texte: [e.detail.message, e.detail.detail].filter(Boolean).join(' | ').slice(0, 1200) }));  // commun.js

// l'appli (app.js) n'est là que sur /chanter/ ; projet : la partition ouverte
const appli = () => (typeof etat === 'undefined' ? null : etat);  // eslint-disable-line no-undef
const projet = () => { const a = appli(); return a?.id ? { id: a.id, P: a.P?.id === a.id ? a.P : null } : null; };

async function versionSite() {
  try { return (await (await caches.match('/site/fichiers.json') ?? await fetch('/site/fichiers.json')).json()).version; } catch { return null; }
}

async function ouEnEst() {
  const p = projet(), P = p?.P;
  const noms = [P?.titre, P?.fichier, P?.fichier?.replace(/\.[^.]+$/, ''), p?.id, p && encodeURIComponent(p.id)]
    .filter((x) => x?.length > 2).sort((a, b) => b.length - a.length);
  const sansNom = (x) => noms.reduce((s, n) => s.replaceAll(n, '[chant]'), String(x));
  const visibles = [...document.querySelectorAll('.erreur, pre.technique')].map((x) => x.textContent.trim().slice(0, 1200));
  const e = {
    page: location.pathname, site: await versionSite(),
    etape: appli()?.etape ?? null, onglet: document.querySelector('.onglets .actif')?.textContent.trim() ?? null,
    editeur_ouvert: document.body.classList.contains('atelier-ouvert'),
    depuis_s: Math.round(performance.now() / 1000), en_ligne: navigator.onLine,
    partition: P && { type: (P.fichier?.match(/\.[^.]+$/)?.[0] ?? '').toLowerCase(), statut: P.statut, erreur: P.erreur ?? null, detail: P.erreur_detail ?? null,
      voix: Object.keys(P.lignes ?? {}).length, alertes: (P.alertes ?? []).slice(0, 8).map((a) => a.texte),
      ...Object.fromEntries(Object.entries(P).filter(([, v]) => ['number', 'boolean'].includes(typeof v))) },
    messages: visibles.slice(0, 5), erreurs, gestes,
    appareil: { navigateur: navigator.userAgent, langue: navigator.language, fenetre: `${innerWidth}x${innerHeight}`, ecran: `${screen.width}x${screen.height}`,
      memoire_go: navigator.deviceMemory ?? null, coeurs: navigator.hardwareConcurrency ?? null, carte_graphique: !!navigator.gpu, isole: globalThis.crossOriginIsolated },
  };
  // chaque texte est nettoyé ; trop long, le moins utile s'en va
  const propre = (x) => (typeof x === 'string' ? sansNom(x) : Array.isArray(x) ? x.map(propre)
    : x && typeof x === 'object' ? Object.fromEntries(Object.entries(x).map(([k, v]) => [k, propre(v)])) : x);
  for (const sans of [[], ['gestes'], ['erreurs'], ['messages'], ['partition']]) {
    for (const k of sans) delete e[k];
    const s = JSON.stringify(propre(e));
    if (s.length < 15_000) return s;
  }
  return JSON.stringify({ page: e.page, etape: e.etape });
}

async function demande(url, options) {
  let r;
  try { r = await fetch(url, options); } catch { throw new Error(COUPEE); }
  if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail ?? COUPEE);
  return r;
}

// la partition ouverte : tout le projet (avec les corrections) ; à défaut, le fichier déposé
async function partitionOuverte(id) {
  for (const f of ['projet.chorus', 'original']) {
    try {
      const r = await fetch(`/api/projets/${encodeURIComponent(id)}/${f}`, { signal: AbortSignal.timeout(20_000) });
      if (!r.ok) continue;
      const nom = decodeURIComponent(r.headers.get('content-disposition') ?? '').match(/\.[A-Za-z]{2,8}(?=["']?\s*(;|$))/)?.[0];
      const blob = await r.blob(), type = f === 'original' ? nom : '.chorus';
      if (type && blob.size && blob.size <= FICHIER_MAX) return { blob, type };
    } catch { /* moteur arrêté ou occupé */ }
  }
  return null;
}

function ouvre() {
  if (document.querySelector('dialog.signale')) return;
  const avant = document.activeElement, p = projet(), ecoute = location.pathname.startsWith('/ecoute');
  const d = document.createElement('dialog');
  d.className = 'aide signale';
  d.setAttribute('aria-labelledby', 'sig-titre');
  d.innerHTML = `<div class="or-tete"><h2 id="sig-titre">Signaler un problème</h2><button class="mini" id="sig-ferme">✕ Fermer</button></div>
    <div class="aide-corps">
      <p id="sig-etat" role="status"></p>
      <button id="sig-encore" hidden>Réessayer</button>
      <label for="sig-texte"><b>Que s’est-il passé ?</b> <span class="doux">(facultatif)</span></label>
      <textarea id="sig-texte" rows="4" maxlength="4000" placeholder="Par exemple : j’ai appuyé sur « Créer les pistes » et rien ne s’est passé."></textarea>
      <div class="actions"><button class="principal" id="sig-envoie" disabled>Envoyer ce détail</button><span id="sig-dit" role="status"></span></div>
      ${ecoute ? '' : `<section class="sig-partition"><h3>Joindre votre partition <span class="doux">(facultatif)</span></h3>
        <p>Avec elle, nous pouvons refaire ce que vous avez fait et trouver le problème. Elle ne sert qu’à cela, et elle est effacée au bout de trois mois au plus.</p>
        <div class="actions">${p ? '<button id="sig-joint">Envoyer la partition ouverte</button>' : ''}
          <label class="bouton" for="sig-fichier">${p ? 'Choisir un autre fichier' : 'Choisir la partition'}</label><input type="file" id="sig-fichier" class="sig-cache" accept="${FORMATS}"></div>
        <p id="sig-joint-dit" role="status"></p></section>`}
      <p class="petit doux">Votre signalement ne contient ni votre nom, ni le titre du chant : seulement la page où vous êtes, les derniers boutons utilisés, les
        messages d’erreur et votre type d’appareil. Nous ne pouvons pas vous répondre par ici. <a href="/vie-privee/" target="_blank" rel="noopener">Vie privée</a></p>
    </div>`;
  const $ = (s) => d.querySelector(s);
  const etatPris = ouEnEst();  // pris au moment de l'appui, même si l'envoi est refait plus tard
  let envoi = null, texteParti = '', prevenu = false;
  // un seul signalement par fenêtre : le détail et la partition s'y rattachent, et le refont partir s'il n'était pas parti
  const signalement = () => (envoi ??= (async () => {
    $('#sig-etat').className = ''; $('#sig-etat').textContent = 'Envoi du signalement…'; $('#sig-encore').hidden = true;
    try {
      const { id } = await (await demande('/signale', { method: 'POST', body: await etatPris, keepalive: true })).json();
      $('#sig-etat').className = 'sig-ok';
      $('#sig-etat').textContent = '✓ Votre signalement est envoyé, merci. Vous pouvez fermer, ou nous en dire plus.';
      return id;
    } catch (e) {
      envoi = null;
      $('#sig-etat').className = 'erreur'; $('#sig-etat').textContent = e.message; $('#sig-encore').hidden = false;
      throw e;
    }
  })());
  const dit = (el, texte, classe = '') => { el.className = classe; el.textContent = texte; };
  const texte = () => $('#sig-texte').value.trim();

  $('#sig-encore').onclick = () => signalement().catch(() => {});
  $('#sig-texte').oninput = () => { prevenu = false; dit($('#sig-dit'), ''); $('#sig-envoie').disabled = !texte() || texte() === texteParti; };
  $('#sig-envoie').onclick = async () => {
    const t = texte();
    $('#sig-envoie').disabled = true; dit($('#sig-dit'), 'Envoi…');
    try {
      await demande(`/signale?id=${await signalement()}`, { method: 'PUT', body: JSON.stringify({ texte: t }) });
      texteParti = t; dit($('#sig-dit'), '✓ Détail envoyé, merci.', 'sig-ok');
    } catch (e) { dit($('#sig-dit'), e.message, 'erreur'); }
    $('#sig-envoie').disabled = !texte() || texte() === texteParti;
  };

  const joint = async (trouve) => {
    const commandes = d.querySelectorAll('.sig-partition button, .sig-partition input'), el = $('#sig-joint-dit');
    commandes.forEach((x) => { x.disabled = true; });
    dit(el, 'Envoi de la partition…');
    try {
      const f = await trouve();
      if (!f) throw new Error('La partition ouverte n’a pas pu être prise ici. Choisissez son fichier avec le bouton « Choisir un autre fichier ».');
      if (f.blob.size > FICHIER_MAX) throw new Error(`Ce fichier est trop lourd (${FICHIER_MAX / 1e6} Mo au plus).`);
      await demande(`/signale?id=${await signalement()}&type=${encodeURIComponent(f.type)}`, { method: 'PUT', body: f.blob });
      dit(el, '✓ Partition envoyée, merci.', 'sig-ok');  // une seule par signalement : les boutons restent éteints
      $('.sig-partition').classList.add('faite');
    } catch (e) {
      dit(el, e.message, 'erreur');
      commandes.forEach((x) => { x.disabled = false; });
      if ($('#sig-fichier')) $('#sig-fichier').value = '';
    }
  };
  if (p) $('#sig-joint').onclick = () => joint(() => partitionOuverte(p.id));
  if (!ecoute) $('#sig-fichier').onchange = (e) => {
    const f = e.target.files[0];
    if (f) joint(async () => ({ blob: f, type: (f.name.match(/\.[^.]+$/)?.[0] ?? '').toLowerCase() }));
  };

  // un détail écrit mais pas envoyé ne se perd pas sans prévenir, une fois
  const ferme = () => {
    if (texte() && texte() !== texteParti && !prevenu) {
      prevenu = true;
      dit($('#sig-dit'), 'Ce détail n’est pas encore envoyé. Fermez encore une fois pour l’abandonner.', 'erreur');
      return $('#sig-envoie').focus();
    }
    d.close();
  };
  $('#sig-ferme').onclick = ferme;
  d.oncancel = (e) => { if (e.target === d) { e.preventDefault(); ferme(); } };  // Échap ; pas le « cancel » du choix de fichier
  d.onclick = (e) => { if (e.target === d) ferme(); };
  d.onclose = () => { d.remove(); avant?.focus?.(); };
  // l'éditeur écoute les lettres : elles ne doivent aller que dans le détail
  d.addEventListener('keydown', (e) => e.stopPropagation());
  document.body.append(d);
  d.showModal();
  $('#sig-ferme').focus();
  signalement().catch(() => {});
}

document.addEventListener('click', (e) => {
  if (e.target.closest?.('[data-signale]')) { e.preventDefault(); ouvre(); }
});
