// Page de passage entre la lecture et le chant, sur iPhone (rapport 29) : servie sans Cross-Origin-Opener-Policy, elle oblige le
// navigateur à quitter le processus de l'appli ; /chanter/ se rouvre ensuite dans un neuf, sans la mémoire de l'ancien.
'use strict';
let retour = '/chanter/';
try {
  const u = JSON.parse(localStorage.getItem('chorus-chant'))?.url;
  if (typeof u === 'string' && u.startsWith('/chanter/')) retour = u;
} catch { /* stockage refusé : l'appli s'ouvre à l'accueil */ }
setTimeout(() => location.replace(retour), 1500);
