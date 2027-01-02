// Page /ecoute/ : un chant partagé par lien, dans le lecteur de répétition de l'appli (appli/web/repetition.js). Ni moteur, ni
// voix de synthèse, ni service worker : le choriste ne télécharge que le chant et l'afficheur de partition.
import { lisAdresse, ouvre } from '/site/partage.mjs';

class LecteurPartage extends LecteurRepetition {
  constructor(el, id, ecran, fichiers) {
    super(el, id, ecran);
    this.adresses = new Map([...fichiers].map(([nom, octets]) => [nom, URL.createObjectURL(new Blob([octets]))]));
  }
  adresse(f) { return this.adresses.get(f); }
}

const el = $('#partage');
// explications repliées par le choriste : elles le restent au chant suivant
const aide = $('#aide-ecoute');
aide.open = preference('aide-ecoute', '1') === '1';
aide.ontoggle = () => preference('aide-ecoute', null, aide.open ? '1' : '0');
// iPhone : sans cela, le bouton « silencieux » du téléphone coupe aussi le chant
if (navigator.audioSession) navigator.audioSession.type = 'playback';
// un autre lien ouvert dans le même onglet ne change que la fin de l'adresse : la page ne se rechargerait pas
addEventListener('hashchange', () => location.reload());

async function demarre() {
  el.innerHTML = '<div class="carte"><p role="status" id="part-etat">Le chant arrive…</p><div class="barre-prog"><div style="width:0"></div></div></div>';
  try {
    const lien = lisAdresse(location.hash);
    if (!lien) throw new Error('Ce lien est incomplet : recopiez-le en entier, ou demandez qu’on vous le renvoie.');
    const barre = $('.barre-prog > div', el);
    const { titre, fichiers } = await ouvre(lien, (x) => { barre.style.width = `${(x * 100).toFixed(0)}%`; });
    $('#titre').textContent = document.title = titre;
    const lecteur = new LecteurPartage(el, lien.id, new EcranAllume(), fichiers);
    await lecteur.ouvre();
  } catch (e) {
    el.innerHTML = `<div class="carte" role="alert">${blocErreur(e.message)}<div class="actions"><button class="principal" id="part-recharge">Réessayer</button></div></div>`;
    $('#part-recharge', el).onclick = demarre;
  }
}
await demarre();
