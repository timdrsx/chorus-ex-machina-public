// Attente pendant un long calcul sur le site : écran gardé allumé (lecture, génération, écoute des pistes), et temps restant
// de la lecture d'un scan d'après la vitesse mesurée sur cet appareil (un téléphone peut être bien plus lent
// que le portable qui a donné la valeur de départ).
'use strict';

const CLE_VITESSE = 'chorus-secondes-par-page';
const mediane = l => { const t = [...l].sort((a, b) => a - b), m = t.length >> 1; return t.length % 2 ? t[m] : (t[m - 1] + t[m]) / 2; };

// {page, total} du texte de progression, ou null hors d'une page (préparation, assemblage)
function pageLue(texte) {
  const m = /^Lecture (?:du scan|des paroles) : page (\d+) sur (\d+)/.exec(texte || '');
  return m && { page: +m[1], total: +m[2] };
}

// Secondes restantes : la page en cours, puis les suivantes. Une page déjà plus longue que prévu allonge l'estimation.
function resteScan({ page, total }, parPage, ecoule) {
  const p = Math.max(parPage, ecoule);
  return (total - page) * p + Math.max(p - ecoule, p * 0.1);
}

class SuiviScan {
  constructor(defaut, stock = null) {
    this.defaut = defaut; this.stock = stock; this.cours = null;
    try { this.mesures = (JSON.parse(stock?.getItem(CLE_VITESSE)) || []).filter(x => x > 0); } catch { this.mesures = []; }
  }
  get mesuree() { return this.mesures.length > 0; }
  get parPage() { return this.mesuree ? mediane(this.mesures) : this.defaut; }
  // à chaque nouvelle de la lecture ; t : secondes. Une page n'est mesurée que vue du début à la fin, sans coupure.
  suit(id, texte, t) {
    const p = pageLue(texte), c = this.cours;
    if (c && c.id === id && p?.page === c.page) return { ...p, reste: resteScan(p, this.parPage, t - c.debut) };
    const suite = !!c && c.id === id && (p ? p.page === c.page + 1 : /^Dernière étape/.test(texte || ''));
    if (suite && c.entiere) {
      this.mesures = [...this.mesures, Math.round(t - c.debut)].filter(x => x > 0).slice(-5);
      try { this.stock?.setItem(CLE_VITESSE, JSON.stringify(this.mesures)); } catch { /* stockage refusé */ }
    }
    // la première page vue a pu commencer avant l'ouverture de cette vue : elle n'est pas mesurée, sauf si on a vu
    // l'étape d'avant
    const entiere = suite || (this.avant === id && !c);
    this.avant = p ? null : id;
    this.cours = p && { id, ...p, debut: t, entiere };
    return p && { ...p, reste: resteScan(p, this.parPage, 0) };
  }
  // page cachée puis revue : le calcul a pu être gelé, le temps passé ne dit plus rien de la vitesse
  coupe(t) { if (this.cours) { this.cours.debut = t; this.cours.entiere = false; } }
}

// Garde l'écran allumé tant qu'une raison au moins le demande (lecture, génération, écoute des pistes). Le navigateur retire
// ce droit dès que la page est cachée : il est redemandé à son retour. Sans effet si le navigateur ne le permet pas (ou l'économie d'énergie).
// Safari n'accorde la première demande qu'à la suite d'un geste : refusée, elle est refaite au prochain appui.
class EcranAllume {
  constructor(nav = navigator, doc = document) {
    this.nav = nav; this.doc = doc; this.raisons = new Set(); this.verrou = null; this.attente = null;
    doc.addEventListener('visibilitychange', () => this.accorde());
    for (const e of ['click', 'touchend']) doc.addEventListener(e, () => this.accorde());  // iPhone : pas de « click » hors d'un bouton
  }
  get voulu() { return this.raisons.size > 0; }
  get allume() { return !!this.verrou && !this.verrou.released; }
  garde(voulu, raison = 'lecture') { this.raisons[voulu ? 'add' : 'delete'](raison); return this.accorde(); }
  accorde() { return this.attente ??= this._accorde().finally(() => { this.attente = null; }); }
  async _accorde() {
    if (!this.voulu) { const v = this.verrou; this.verrou = null; await v?.release().catch(() => {}); if (!this.voulu) return; }  // redemandé pendant qu'on le rendait
    if (this.allume || !this.nav.wakeLock || this.doc.visibilityState !== 'visible') return;
    try { this.verrou = await this.nav.wakeLock.request('screen'); } catch { this.verrou = null; return; }
    if (!this.voulu) await this._accorde();  // le calcul a fini pendant la demande
  }
}
