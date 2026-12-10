// Page du prototype : choisir une partition (PDF numérique, MusicXML) ou un projet déjà lu, la chanter dans le
// navigateur, écouter et télécharger les MP3. Le calcul tourne dans un Web Worker (moteur_page.mjs) ; ?worker=0 le
// garde dans la page (pour comparer la fluidité).
// Essai automatique : ?auto=1&projet=<id>&ep=webgpu|wasm&fils=4&graine=0&depot=<variante> (serveur --depot :
// lignes brutes, MP3 et journal déposés dans livraisons/04/synthese/<id>/<variante>/) ; ?auto=1&pdf=<chemin dans
// la base> (ou &fichier=<adresse>) lit d'abord la partition dans le navigateur ; &dossier=<id> dépose alors les
// résultats sous ce projet (pour les comparer à sa lecture native).
import { moteurPage, moteurWorker } from './moteur_page.mjs';

const q = new URLSearchParams(location.search);
const $ = (id) => document.getElementById(id);
const PROJETS = '/livraisons/projets/';
const etat = (s) => { $('etat').textContent = s; console.log(s); };
const nomFichier = (s) => s.replace(/[^\p{L}\p{N} \-_()]/gu, '_');
const progres = { f: null };
const moteur = (q.get('worker') === '0' ? moteurPage : moteurWorker)({ etat, progres });
let demarre = null;

async function projets() {
  const fichiers = await (await fetch(PROJETS + '?liste')).json();
  return [...new Set(fichiers.filter((f) => f.endsWith('/partition.pkl')).map((f) => f.split('/')[0]))].sort();
}

function barres(noms) {
  $('lignes').innerHTML = '';
  const b = {};
  for (const nom of noms) {
    const d = document.createElement('div');
    d.className = 'prog-ligne';
    d.innerHTML = '<span></span><div class="barre-prog"><div style="width:0"></div></div><span class="doux petit">0 %</span>';
    d.children[0].textContent = nom;
    $('lignes').append(d);
    b[nom] = d;
  }
  return (nom, i, n) => {
    const d = b[nom];
    if (!d) return;
    d.children[1].firstChild.style.width = `${(100 * i) / n}%`;
    d.children[2].textContent = `${Math.round((100 * i) / n)} %`;
  };
}

function montre(mp3) {
  $('pistes').innerHTML = '';
  for (const f of mp3) {
    const url = URL.createObjectURL(new Blob([f.octets], { type: 'audio/mpeg' }));
    const d = document.createElement('div');
    d.className = 'piste';
    d.innerHTML = `<span></span><audio controls preload="none" src="${url}"></audio><a class="bouton mini" download>MP3</a>`;
    d.children[0].textContent = f.nom.replace(/\.mp3$/, '');
    d.children[2].href = url;
    d.children[2].download = f.nom;
    $('pistes').append(d);
  }
  $('resultats').hidden = false;
}

// Fluidité de la page : un minuteur de 20 ms ; tout retard est un moment où la page ne répondait pas.
function sonde() {
  let avant = performance.now(), max = 0, gels100 = 0, gels500 = 0;
  const h = setInterval(() => {
    const t = performance.now(), ecart = t - avant - 20;
    avant = t;
    max = Math.max(max, ecart);
    if (ecart > 100) gels100 += 1;
    if (ecart > 500) gels500 += 1;
  }, 20);
  return () => { clearInterval(h); return { retard_max_ms: Math.round(max), gels_100ms: gels100, gels_500ms: gels500 }; };
}

async function depose(variante, dossier, r, stats, fluidite) {
  const envoie = (f, corps) => fetch(`/depot/${encodeURIComponent(dossier)}/${variante}/${encodeURIComponent(f)}`,
    { method: 'POST', body: corps }).then((x) => { if (!x.ok) throw new Error(`dépôt refusé : ${f}`); });
  for (const [nom, a] of Object.entries(r.stems)) await envoie(`${nomFichier(nom)}.f32`, a);
  for (const f of r.mp3) await envoie(f.nom, f.octets);
  await envoie('journal.json', JSON.stringify({ ...r.journal, variante, navigateur: stats, secondes_page: r.secondes,
                                                fluidite, worker: q.get('worker') !== '0' }));
}

const demarreUneFois = () => (demarre ??= moteur.demarre({
  ep: $('ep').value, voc: q.get('voc') ?? 'auto', ht: q.get('ht') ?? 'auto', cache: q.get('cache'),
  tampons: q.get('tampons') ?? 'recycle', fils: Number(q.get('fils') ?? 4), graine: Number(q.get('graine') ?? 0) }));

async function lisEtChante(nom, octets) {
  await demarreUneFois();
  etat(`Lecture de ${nom}…`);
  const t = performance.now();
  const lu = await moteur.lis(nom, octets);
  lu.lecture_s = +((performance.now() - t) / 1000).toFixed(1);
  return { lu, ...(await lance(lu.id, null)) };
}

// source : adresse du dossier du projet, fichiers choisis, ou null si le projet est déjà lu dans le moteur
async function lance(id, source) {
  $('chanter').disabled = true;
  try {
    await demarreUneFois();
    if (source) await moteur.projet(source, id);
    etat('Chant en cours…');
    progres.f = barres(await moteur.lignes(id));
    const fin = sonde();
    const r = await moteur.chante(id);
    const fluidite = fin();
    montre(r.mp3);
    // site public (site/web/site.mjs) : le compteur ne reçoit que ce nombre
    dispatchEvent(new CustomEvent('chorus:pistes', { detail: { n: r.mp3.length } }));
    etat(`Terminé en ${r.secondes} s (${moteur.stats.ep}).`);
    return { r, fluidite };
  } finally {
    $('chanter').disabled = false;
  }
}

$('ep').value = q.get('ep') ?? 'webgpu';
const ids = await projets().catch(() => []);
for (const id of ids) $('projet').append(new Option(id, id));
if (q.get('projet')) $('projet').value = q.get('projet');
$('chanter').onclick = async () => {
  try {
    const choisis = [...$('dossier').files];
    const partition = $('partition').files[0];
    if (partition) {
      await lisEtChante(partition.name, new Uint8Array(await partition.arrayBuffer()));
    } else if (choisis.length) {
      const f = Object.fromEntries(await Promise.all(choisis.filter((x) => ['etat.json', 'partition.pkl'].includes(x.name))
        .map(async (x) => [x.name, new Uint8Array(await x.arrayBuffer())])));
      if (!f['etat.json'] || !f['partition.pkl']) throw new Error('Il faut un dossier de projet avec etat.json et partition.pkl.');
      await lance(JSON.parse(new TextDecoder().decode(f['etat.json'])).id, f);
    } else {
      await lance($('projet').value, PROJETS + $('projet').value + '/');
    }
  } catch (e) {
    etat('Erreur : ' + (e.message ?? e));
    console.error(e);
  }
};

if (q.get('auto')) {
  const res = { worker: q.get('worker') !== '0' };
  try {
    let id = q.get('projet');
    let x;
    if (q.get('pdf') || q.get('fichier')) {
      const f = q.get('fichier') ?? q.get('pdf');
      const rep = await fetch(q.get('fichier') ? f : '/base/' + f);
      if (!rep.ok) throw new Error(`Partition introuvable : ${f}`);
      x = await lisEtChante(f.split('/').pop(), new Uint8Array(await rep.arrayBuffer()));
      id = x.lu.id;
      res.lecture = x.lu;
    } else {
      x = await lance(id, PROJETS + id + '/');
    }
    const { r, fluidite } = x;
    Object.assign(res, { projet: id, secondes: r.secondes, stats: moteur.stats, fluidite,
                         mp3: r.mp3.map((f) => [f.nom, f.octets.length]), secondes_pistes: r.journal.secondes_pistes });
    if (performance.measureUserAgentSpecificMemory) {
      try { res.memoire_mo = Math.round((await performance.measureUserAgentSpecificMemory()).bytes / 1e6); } catch { /* facultatif */ }
    }
    if (q.get('depot')) await depose(q.get('depot'), q.get('dossier') ?? id, r, moteur.stats, fluidite);
  } catch (e) {
    res.erreur = String(e && (e.pile || e.stack) || e);
  }
  window.__resultat = res;
}
