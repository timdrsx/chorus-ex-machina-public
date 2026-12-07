'use strict';
// Écoute d'une mesure dans l'éditeur de notes (chantier T) : la voix douteuse au premier plan, les autres voix en
// retrait, plus bas, pour l'entendre tout en gardant l'harmonie autour. Fonctions pures, testées par
// tests/test_ecoute_js.py (Deno) ; utilisées par app.js.

// volume des voix en retrait, relatif à la voix au premier plan
const VOLUME_RETRAIT = 0.25;

// voix au premier plan dans la mesure mi : [{part, voix}] (voix = null : toute la portée).
// doutes : doutes affichés (au-dessus du seuil choisi), chacun {rang, part, voix: [voix au compte faux]} ;
// partChoisie : partie de la mesure choisie, quand la mesure n'a aucun doute (on écoute alors la voix qu'on corrige).
function voixPremierPlan(doutes, mi, partChoisie) {
  const ici = doutes.filter(d => d.rang === mi);
  if (!ici.length) return partChoisie == null ? [] : [{ part: partChoisie, voix: null }];
  // dans une portée à deux voix, seulement celles dont le compte des temps est faux, quand on le sait
  return ici.map(d => ({ part: d.part, voix: d.voix && d.voix.length ? d.voix.map(String) : null }));
}

// volume d'une note (info : {portee, voix} de l'index de l'édition) : 1 au premier plan, VOLUME_RETRAIT sinon ;
// sans premier plan (rien de connu), tout à 1
function volumeNote(info, premiers) {
  if (!premiers.length || !info) return 1;
  const devant = premiers.some(p => p.part === info.portee && (p.voix == null || p.voix.includes(String(info.voix))));
  return devant ? 1 : VOLUME_RETRAIT;
}
