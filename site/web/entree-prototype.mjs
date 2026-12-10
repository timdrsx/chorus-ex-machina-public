// Entrée de l'appli dans le site public (page /chanter/) : attend que le site soit prêt à chanter hors ligne
// (service worker aux commandes, Python, moteur et voix en cache, avec progression), puis charge l'appli.
// Aujourd'hui l'appli est le prototype navigateur/index.mjs ; l'interface complète (07a) prendra sa place en
// appelant pret() de la même façon (site/LISEZ-MOI.md, « Point d'entrée pour l'interface »).
import { pret } from '/site/site.mjs';

await pret(document.querySelector('main'));
await import('/chanter/index.mjs');
