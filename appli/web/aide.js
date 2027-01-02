'use strict';
// Aide pour qui n'a jamais utilisé l'appli : un cadre « que faire ici » en tête de chaque étape (bandeAide), et le bouton
// « Aide » de la barre, toujours là, qui ouvre le mode d'emploi en bref et les questions courantes (ouvreAide).
// Règle : des phrases courtes, aucun mot technique, et le nom exact des boutons tels qu'ils sont écrits à l'écran.
const AIDE_SITE = () => !!window.CHORUS_SITE;

const ETAPES_AIDE = {
  1: { titre: 'Comment ça marche ?', points: () => [
    '<b>Choisissez votre partition</b> avec le bouton rouge « Choisir un fichier ». L’appli la lit toute seule.',
    '<b>Vérifiez</b> les quelques mesures dont l’appli doute, s’il y en a.',
    '<b>Créez les pistes</b> : tout est déjà réglé, un bouton suffit.',
    `<b>Écoutez</b>${AIDE_SITE() ? ', téléchargez ou envoyez un lien à votre chœur.' : ' et téléchargez.'}`] },
  2: { titre: 'Étape 2 sur 4 : vérifier. Que faire ici ?', points: () => [
    '<b>Regardez le cadre de couleur juste dessous.</b> Vert : il n’y a rien à relire. Orange : l’appli n’est pas sûre de quelques mesures.',
    '<b>S’il est orange</b>, appuyez sur son bouton « Relire ». Comparez la mesure à votre partition : si c’est pareil, appuyez sur « ✓ Juste » ; sinon, choisissez la note fausse et corrigez-la.',
    `<b>Ensuite</b>, appuyez sur « ${SUITE_VOIX} » pour passer à la suite. Vous pourrez revenir corriger quand vous voulez.`] },
  3: { titre: 'Étape 3 sur 4 : les voix. Que faire ici ?', points: () => [
    '<b>Tout est déjà réglé.</b> Vous pouvez appuyer tout de suite sur « Créer les pistes », en bas de la page.',
    '<b>Pour entendre une voix avant</b>, appuyez sur « ▶ Extrait » à côté de son nom.',
    '<b>Chant trop rapide, mal prononcé ?</b> Ouvrez la rubrique qui porte ce nom (Tempo, Prononciation…). Sinon, laissez-les fermées.'] },
  4: { titre: 'Étape 4 sur 4 : écouter. Que faire ici ?', points: () => [
    '<b>Pendant que les pistes se créent</b>, laissez cette page ouverte. Le temps restant est affiché.',
    '<b>Pour répéter</b> : choisissez votre voix dans « Ma voix », puis appuyez sur « ▶ Écouter ». La partition suit le chant.',
    ...(AIDE_SITE() ? ['<b>Pour votre chœur</b> : appuyez sur « Créer le lien », puis collez ce lien dans un message. Les choristes n’ont rien à installer.'] : []),
    '<b>Pour garder les fichiers</b> : appuyez sur « Télécharger ». Ils arrivent dans le dossier « Téléchargements » de votre appareil.'] },
};
const SUITE_VOIX = 'Continuer : les voix →';

// un guillemet ne reste pas seul en bout de ligne
const insecables = s => s.replace(/« /g, '«\u00a0').replace(/ »/g, '\u00a0»');
const listeAide = n => insecables(`<ol>${ETAPES_AIDE[n].points().map(x => `<li>${x}</li>`).join('')}</ol>`);

// cadre replié par la personne : il le reste, étape par étape ; le bouton « Aide » redit la même chose
function bandeAide(n) {
  return `<details class="aide-etape" data-aide-etape="${n}" ${preference(`aide-${n}`, '1') === '1' ? 'open' : ''}><summary>${ETAPES_AIDE[n].titre}</summary>${listeAide(n)}</details>`;
}
document.addEventListener('click', e => {
  const s = e.target.closest?.('.aide-etape > summary');
  if (s) preference(`aide-${s.parentElement.dataset.aideEtape}`, null, s.parentElement.open ? '0' : '1');  // « open » d'avant le clic
});

const QUESTIONS = [
  ['fichier', 'Quel fichier choisir ?', () => `
    <p><b>Le plus simple : le PDF de votre partition</b>, celui que vous avez reçu par courriel ou téléchargé. L’appli vous dira s’il lui convient.</p>
    <ul><li><b>PDF fait avec un logiciel de musique</b> (les notes y sont parfaitement nettes, même en zoomant) : très bien lu.</li>
    <li><b>Scan ou photo d’une partition en papier</b> : lu aussi, avec plus d’erreurs à corriger. Posez la feuille bien à plat, en pleine lumière, et cadrez une page entière par photo.</li>
    <li><b>Fichier MusicXML</b>${AIDE_SITE() ? '' : ' ou <b>MuseScore</b>'} : le mieux de tous, si la personne qui a écrit la partition peut vous l’envoyer.</li></ul>
    <p>Une partition manuscrite ou des paroles sans notes ne peuvent pas être lues.</p>`],
  ['trouver', 'Je ne retrouve pas mon fichier', () => `
    <p>Après « Choisir un fichier », une fenêtre montre les dossiers de votre appareil. Un fichier venu d’internet ou d’un courriel est presque toujours dans
    <b>Téléchargements</b>. S’il est encore dans un courriel, ouvrez ce courriel, téléchargez la pièce jointe, puis revenez ici.</p>`],
  ['corriger', 'Comment corriger une note ou une parole ?', () => `
    <p>À l’étape « Vérification », appuyez sur la note : elle devient bleue et les outils s’ouvrent. Vous pouvez alors la monter, la descendre, changer sa durée, la supprimer ou réécrire sa syllabe.</p>
    <p>Une erreur ? « ↶ Annuler » revient en arrière. Tout est enregistré au fur et à mesure : il n’y a pas de bouton pour enregistrer.</p>`],
  ['attente', 'C’est long, est-ce normal ?', () => `
    <p>Oui. Votre appareil fait tout le travail lui-même : selon sa puissance et la longueur du chant, il faut de quelques minutes à une heure. La durée est annoncée avant de commencer.</p>
    <p>${AIDE_SITE() ? 'Laissez la page ouverte et l’appareil branché. ' : ''}Pour aller plus vite, à l’étape « Réglages », ouvrez « Chant » et choisissez une seule voix à chanter : les autres seront jouées au piano.</p>`],
  ['telechargement', 'Où sont les pistes que j’ai téléchargées ?', () => `
    <p>Dans le dossier <b>Téléchargements</b> de votre appareil. Un fichier « .mp3 » s’ouvre comme n’importe quelle musique. Le fichier « .zip » contient toutes les pistes : sur un ordinateur, appuyez deux fois dessus pour l’ouvrir.</p>`],
  ['garder', 'Est-ce que mon travail est gardé ?', () => `
    <p>Oui, ${AIDE_SITE() ? 'dans ce navigateur, sur cet appareil seulement' : 'sur cet ordinateur'}. Vous retrouvez vos chants en bas de la page d’accueil.${AIDE_SITE()
      ? ' Si vous effacez les données du navigateur, ils disparaissent : pour mettre un chant à l’abri, ou le reprendre sur un autre appareil, utilisez « Enregistrer le projet » à l’étape « Vérification ».' : ''}</p>`],
  ['probleme', 'Quelque chose ne marche pas', () => `
    <p>${AIDE_SITE() ? 'Rechargez la page : vos chants sont gardés. Utilisez de préférence <b>Chrome</b> ou <b>Edge</b>, à jour, sur un ordinateur, et pas en navigation privée.'
      : 'Rechargez la page. Si cela recommence, fermez l’appli et relancez-la : vos chants sont gardés.'}</p>
    ${AIDE_SITE() ? '<p>Si cela continue, appuyez sur « Signaler un problème », ici ou tout en bas de la page : nous saurons où vous en êtes, sans rien écrire.</p><p><button data-signale>Signaler un problème</button></p>' : ''}`],
];

// question : celle à ouvrir d'office (bouton « Quel fichier choisir ? » d'un message d'erreur…)
function ouvreAide(question = null) {
  if ($('dialog.aide')) return;
  const n = typeof etat === 'undefined' ? 1 : etat.etape;
  const d = document.createElement('dialog');
  d.className = 'aide';
  d.setAttribute('aria-labelledby', 'aide-titre');
  d.innerHTML = `<div class="or-tete"><h2 id="aide-titre">Aide</h2><button class="mini" id="aide-ferme" autofocus>✕ Fermer</button></div>
    <div class="aide-corps">
      <section class="aide-ici"><h3>${ETAPES_AIDE[n].titre}</h3>${listeAide(n)}</section>
      <h3>Questions courantes</h3>
      ${QUESTIONS.map(([cle, q, r]) => `<details data-question="${cle}" ${cle === question ? 'open' : ''}><summary>${q}</summary>${insecables(r())}</details>`).join('')}
      ${AIDE_SITE() ? '<p><a class="bouton" href="/aide/" target="_blank" rel="noopener">Voir le mode d’emploi en images</a></p>' : ''}
    </div>`;
  document.body.append(d);
  const ferme = () => d.close();
  $('#aide-ferme', d).onclick = ferme;
  d.onclick = e => { if (e.target === d) ferme(); };
  window.addEventListener('hashchange', ferme);
  d.onclose = () => { window.removeEventListener('hashchange', ferme); d.remove(); };
  d.showModal();
  if (question) $(`[data-question="${question}"]`, d)?.scrollIntoView({ block: 'start' });
}
document.addEventListener('click', e => {
  const b = e.target.closest?.('[data-aide]');
  if (b) { e.preventDefault(); ouvreAide(b.dataset.aide || null); }
});
// dans l'éditeur, les lettres sont des raccourcis : rien ne doit partir vers la partition cachée derrière l'aide
document.addEventListener('keydown', e => { if ($('dialog.aide[open]') && e.key !== 'Escape') e.stopPropagation(); }, true);
