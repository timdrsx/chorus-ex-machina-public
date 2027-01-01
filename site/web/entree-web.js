// Entrée de l'interface complète (07a) dans le site public, page /chanter/ (site/assemble.mjs --appli web).
// Chargé avant /chanter/api.js : celui-ci appelle CHORUS_AVANT_MOTEUR avant de lancer le moteur (Worker, Pyodide),
// donc le site est prêt à marcher hors ligne (service worker aux commandes, fichiers lourds en cache, avec
// progression) avant le premier calcul. Un fichier et non un script en ligne : la CSP du site l'interdit.
'use strict';
// la carte d'installation va dans #preparation, que app.js remet dans chaque vue tant que le site n'est pas prêt
const PREPARATION_SITE = document.getElementById('preparation');
// partage d'un chant par lien : carte de l'étape « Pistes » et liste de l'accueil (app.js)
window.CHORUS_PARTAGE = import('/site/partage.mjs');
window.CHORUS_AVANT_MOTEUR = () => import('/site/site.mjs').then((m) => m.pret(PREPARATION_SITE));
