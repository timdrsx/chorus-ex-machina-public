// Partage d'un chant par lien (site public). Ce que lit le lecteur de répétition (repère, partition, une piste par voix) est
// réuni en un seul paquet, chiffré ici (AES-GCM, clé neuve à chaque partage), puis déposé à /partage (site/functions/partage.js).
// La clé n'est que dans le lien, après le « # » : un navigateur n'envoie jamais cette partie au serveur.
//   carte(el, projet)   étape « Pistes » : créer le lien, l'envoyer, le supprimer (app.js)
//   liste(el)           accueil : les liens créés dans ce navigateur, même si la partition n'y est plus
//   ouvre(lien, avance) page /ecoute/ : télécharge et déchiffre (ecoute.mjs)
const CLE_STOCKAGE = 'chorus.partages';  // { <projet> : { id, cle, suppression, fin, titre, quand } }
const MARQUE = 'CHX1';

export const enB64 = (o) => btoa(String.fromCharCode(...o)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
export const deB64 = (s) => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), (c) => c.charCodeAt(0));
const hasard = (n) => crypto.getRandomValues(new Uint8Array(n));

// ---- paquet : « CHX1 », longueur de l'en-tête (4 octets), en-tête JSON { titre, fichiers: [{ nom, taille }] }, fichiers bout à bout ----
export function emballe(titre, fichiers) {
  const tete = new TextEncoder().encode(JSON.stringify({ titre, fichiers: fichiers.map((f) => ({ nom: f.nom, taille: f.octets.length })) }));
  const r = new Uint8Array(8 + tete.length + fichiers.reduce((s, f) => s + f.octets.length, 0));
  r.set(new TextEncoder().encode(MARQUE));
  new DataView(r.buffer).setUint32(4, tete.length);
  r.set(tete, 8);
  let i = 8 + tete.length;
  for (const f of fichiers) { r.set(f.octets, i); i += f.octets.length; }
  return r;
}

export function deballe(octets) {
  if (new TextDecoder().decode(octets.subarray(0, 4)) !== MARQUE) throw new Error('Ce partage vient d’une autre version du site : rechargez la page.');
  const n = new DataView(octets.buffer, octets.byteOffset).getUint32(4);
  const { titre, fichiers } = JSON.parse(new TextDecoder().decode(octets.subarray(8, 8 + n)));
  let i = 8 + n;
  return { titre, fichiers: new Map(fichiers.map((f) => [f.nom, octets.subarray(i, i += f.taille)])) };
}

// ---- chiffrement : 12 octets tirés au hasard, puis le contenu chiffré et son contrôle ----
const cleAes = (cle, usage) => crypto.subtle.importKey('raw', cle, 'AES-GCM', false, [usage]);
export async function chiffre(octets, cle) {
  const iv = hasard(12);
  return new Blob([iv, await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, await cleAes(cle, 'encrypt'), octets)]);
}
export async function dechiffre(octets, cle) {
  return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: octets.subarray(0, 12) }, await cleAes(cle, 'decrypt'), octets.subarray(12)));
}

export const adresse = (p) => `${location.origin}/ecoute/#${p.id}.${p.cle}`;
export function lisAdresse(diese) {
  const m = /^#?([A-Za-z0-9_-]{22})\.([A-Za-z0-9_-]{43})$/.exec(diese);
  return m && { id: m[1], cle: m[2] };
}

// ---- requêtes ----
const COUPEE = 'La connexion a été coupée. Vérifiez qu’internet fonctionne, puis réessayez.';
const PANNE = 'Le partage n’est pas disponible en ce moment. Réessayez dans quelques minutes.';
const detail = (texte) => { try { return JSON.parse(texte).detail; } catch { return null; } };

// XMLHttpRequest : fetch ne dit pas où en est un envoi
const envoie = (corps, empreinte, avance) => new Promise((ok, non) => {
  const x = new XMLHttpRequest();
  x.open('POST', '/partage');
  x.setRequestHeader('x-suppression', empreinte);
  x.upload.onprogress = (e) => avance(e.loaded / e.total);
  x.onload = () => (x.status === 201 ? ok(JSON.parse(x.responseText)) : non(new Error(detail(x.responseText) ?? PANNE)));
  x.onerror = () => non(new Error(COUPEE));
  x.send(corps);
});

export async function cree(projet, avance = () => {}) {
  const base = `/api/projets/${projet.id}/lecteur/`;
  const lit = async (nom) => {
    const r = await fetch(base + encodeURIComponent(nom));
    if (!r.ok) throw new Error('Les pistes n’ont pas pu être relues. Rechargez la page, puis réessayez.');
    return { nom, octets: new Uint8Array(await r.arrayBuffer()) };
  };
  const repere = await lit('repere.json');
  const fichiers = [repere, await lit('partition.musicxml')];
  for (const v of JSON.parse(new TextDecoder().decode(repere.octets)).voix) fichiers.push(await lit(v.fichier));
  const cle = hasard(32), suppression = enB64(hasard(24));
  const empreinte = [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(suppression)))]
    .map((x) => x.toString(16).padStart(2, '0')).join('');
  const { id, fin } = await envoie(await chiffre(emballe(projet.titre, fichiers), cle), empreinte, avance);
  const p = { id, cle: enB64(cle), suppression, fin, titre: projet.titre, quand: new Date().toISOString() };
  range(projet.id, p);
  return p;
}

export async function supprime(projet, p) {
  let r;
  try { r = await fetch(`/partage?id=${p.id}`, { method: 'DELETE', headers: { 'x-suppression': p.suppression } }); } catch { throw new Error(COUPEE); }
  if (!r.ok) throw new Error(detail(await r.text()) ?? PANNE);
  range(projet, null);
}

export async function ouvre({ id, cle }, avance = () => {}) {
  let r, octets;
  try {
    r = await fetch(`/partage?id=${id}`);
    if (r.ok) {
      const total = Number(r.headers.get('content-length')) || 0, morceaux = [], lecteur = r.body.getReader();
      let fait = 0;
      for (;;) {
        const { done, value } = await lecteur.read();
        if (done) break;
        morceaux.push(value); fait += value.length;
        avance(total ? Math.min(1, fait / total) : 0);
      }
      octets = new Uint8Array(await new Blob(morceaux).arrayBuffer());
    }
  } catch { throw new Error(COUPEE); }
  if (!r.ok) throw new Error(detail(await r.text()) ?? PANNE);
  try { octets = await dechiffre(octets, deB64(cle)); } catch { throw new Error('Ce lien est abîmé : demandez à la personne qui vous l’a envoyé de le renvoyer en entier.'); }
  return deballe(octets);
}

// ---- liens créés dans ce navigateur (le code de suppression n'existe nulle part ailleurs) ----
const memoire = {};  // stockage refusé : au moins pour cette page
function partages() {
  let t = {};
  try { t = JSON.parse(localStorage.getItem(CLE_STOCKAGE)) ?? {}; } catch { /* stockage refusé ou illisible */ }
  const jour = new Date().toISOString().slice(0, 10);
  return Object.fromEntries(Object.entries({ ...memoire, ...t }).filter(([, p]) => p.fin >= jour));
}
function range(projet, p) {
  const t = partages();
  delete t[projet]; delete memoire[projet];
  if (p) t[projet] = memoire[projet] = p;
  try { localStorage.setItem(CLE_STOCKAGE, JSON.stringify(t)); } catch { /* stockage refusé */ }
}

// ---- affichage (outils de commun.js : $, esc, toast, blocErreur) ----
const enDate = (s) => new Date(s).toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' });
const enHeure = (s) => new Date(s).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' });

async function copie(p, champ) {
  try { await navigator.clipboard.writeText(adresse(p)); toast('Lien copié'); } catch {
    champ?.select();
    toast('Le lien n’a pas pu être copié : sélectionnez-le, puis copiez-le.', true);
  }
}
async function demandeSuppression(projet, p) {
  if (!confirm(`Supprimer le lien de « ${p.titre} » ? Il ne marchera plus pour personne. Vos pistes restent sur cet appareil.`)) return false;
  try { await supprime(projet, p); toast('Lien supprimé'); return true; } catch (e) { toast(e.message, true); return false; }
}

export function carte(el, projet) {
  const p = partages()[projet.id];
  el.className = 'carte partage';
  if (!p) {
    el.innerHTML = `<h2>Partager avec le chœur</h2>
      <p>Créez un lien à envoyer aux choristes. Sur leur téléphone, la partition suit le chant et chacun choisit sa voix, sans rien installer.</p>
      <p class="petit doux">Le chant est envoyé en ligne, chiffré : seules les personnes qui ont le lien peuvent l’ouvrir. Il est effacé au bout de six mois, ou dès que vous supprimez le lien. Ne partagez que des partitions que vous avez le droit de diffuser.</p>
      <div class="actions"><button class="principal" id="part-cree">Créer le lien</button><span class="petit doux" id="part-etat" role="status"></span></div><div id="part-erreur"></div>`;
    const b = $('#part-cree', el), dit = (t) => { $('#part-etat', el).textContent = t; };
    b.onclick = async () => {
      b.disabled = true; $('#part-erreur', el).innerHTML = '';
      dit('Préparation du chant…');
      try {
        await cree(projet, (x) => dit(x < 1 ? `Envoi : ${Math.floor(x * 100)} %. Gardez cette page ouverte.` : 'Dernière étape…'));
        if (el.isConnected) carte(el, projet);
      } catch (e) {
        b.disabled = false; dit('');
        $('#part-erreur', el).innerHTML = blocErreur(e.message);
      }
    };
    return;
  }
  el.innerHTML = `<h2>Partager avec le chœur</h2>
    <p>Envoyez ce lien aux choristes. Toute personne qui l’a peut écouter le chant, jusqu’au ${enDate(p.fin)}.</p>
    <input type="text" class="large" id="part-lien" readonly aria-label="Lien à envoyer" value="${esc(adresse(p))}">
    <div class="actions"><button class="principal" id="part-copie">Copier le lien</button>
      ${navigator.share ? '<button id="part-envoie">Envoyer…</button>' : ''}<a class="bouton" href="${esc(adresse(p))}" target="_blank" rel="noopener">Ouvrir</a>
      <span class="espace"></span><button class="mini" id="part-supprime">Supprimer le lien</button></div>
    <p class="petit doux">Le lien donne les pistes telles qu’elles étaient le ${enDate(p.quand)} à ${enHeure(p.quand)}. Si vous les avez refaites depuis, supprimez-le et créez-en un autre.</p>`;
  const champ = $('#part-lien', el);
  champ.onclick = () => champ.select();
  $('#part-copie', el).onclick = () => copie(p, champ);
  if (navigator.share) $('#part-envoie', el).onclick = () => navigator.share({ title: p.titre, text: `« ${p.titre} » à répéter :`, url: adresse(p) }).catch(() => {});
  $('#part-supprime', el).onclick = async () => { if (await demandeSuppression(projet.id, p) && el.isConnected) carte(el, projet); };
}

export function liste(el) {
  const t = Object.entries(partages()).sort(([, a], [, b]) => b.quand.localeCompare(a.quand));
  el.hidden = !t.length;
  el.className = 'carte partage';
  el.innerHTML = `<h2>Liens partagés</h2>${t.map(([, p], i) => `<div class="partage-ligne"><span>${esc(p.titre)} <span class="petit doux">jusqu’au ${enDate(p.fin)}</span></span>
    <span><button class="mini" data-copie="${i}">Copier le lien</button> <button class="mini" data-efface="${i}">Supprimer</button></span></div>`).join('')}`;
  for (const b of $$('[data-copie]', el)) b.onclick = () => copie(t[+b.dataset.copie][1]);
  for (const b of $$('[data-efface]', el)) b.onclick = async () => { if (await demandeSuppression(...t[+b.dataset.efface])) liste(el); };
}
