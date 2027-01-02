'use strict';
// Lecteur de répétition (chantier 11) : les voix séparées d'un projet, mélangées dans la page, et la partition qui suit.
// D'abord des fonctions pures, testées par tests/test_repetition_js.py (Deno) ; puis le son (MoteurRepetition) et
// l'affichage (LecteurRepetition), appelé par app.js (vuePistes). Données : /api/projets/<id>/lecteur/repere.json,
// partition.musicxml et voix-<n>.mp3, écrits à chaque génération (projet._lecteur, mixage.repere).

const VERSION_REPERE = 1;
// adresse de ce fichier : le module de ralenti est à côté, dans l'appli comme sur le site
const ADRESSE_REPETITION = typeof document === 'undefined' ? '' : document.currentScript?.src || location.href;
const RETRAIT_DB = -10;       // les autres voix derrière la mienne : comme les pistes « avec le chœur » (autres_db)
const ECHELLE = 38, ECHELLE_MIN = 24;  // taille de la gravure : celle de l'appli, et la plus petite encore lisible
const SUIVI_SUSPENDU = 8000;  // ms sans défilement automatique après un défilement à la main
const GAIN_CHOEUR = 0.6;      // tout le chœur : comme le Tutti
// silence que l'encodeur puis le décodeur MP3 ajoutent devant le son (mesuré dans Chrome : navigateur/essais/banc_repetition.py)
const RETARD_MP3 = 1105 / 44100;
const VITESSE_MIN = 0.5, VITESSE_MAX = 2;  // tempo le plus lent et le plus rapide, en part du tempo des pistes
const PAS_TEMPO = 5;          // touches + et −, en pulsations par minute
const RESPIRATION = 0.6;      // secondes gardées avant la première mesure (Projet.avance : décompte + 0,6 s)

// rang de la mesure jouée à l'instant t (secondes) : la dernière commencée ; avant la première (décompte), la première
// mesure rendue ; les mesures d'introduction non rendues (debut nul) ne sont jamais jouées
function mesureA(mesures, t) {
  let a = mesures.findIndex(m => m.debut != null);
  if (a < 0) return -1;
  let b = mesures.length - 1;
  while (a < b) {
    const k = (a + b + 1) >> 1;
    if (mesures[k].debut <= t + 1e-6) a = k; else b = k - 1;
  }
  return a;
}

// instant où commence la mesure de rang i ; une mesure non rendue renvoie à la première qui l'est
function debutMesure(mesures, i) {
  const m = mesures.slice(Math.max(0, i)).find(x => x.debut != null);
  return m ? m.debut : 0;
}

// Cadre de la partition (pixels) : toutes les voix d'un système (le plus haut) y tiennent, sans dépasser la place que laissent
// les commandes ; des systèmes bas gardent un cadre plus grand, qui en montre plusieurs. Si la place manque, la gravure
// rapetisse (echelle), jusqu'à ECHELLE_MIN ; au-delà, le cadre prend presque tout l'écran.
function cadrePartition(systeme, place, ecran, echelle) {
  const voulu = systeme + 24;  // un peu d'air au-dessus et au-dessous
  return { hauteur: Math.round(Math.min(Math.max(voulu, Math.min(0.62 * ecran, place)), Math.max(place, 0.85 * ecran))),
    echelle: voulu <= place ? echelle : Math.min(echelle, Math.max(ECHELLE_MIN, Math.floor(echelle * place / voulu))) };
}

// « mesure 12 (2e fois) » : numéro imprimé dans la partition
function nomMesure(m) {
  return m ? `mesure ${m.num}${m.passage > 1 ? ` (${m.passage}e fois)` : ''}` : '';
}

const enClair = s => `${Math.floor(Math.max(0, s) / 60)}:${String(Math.floor(Math.max(0, s) % 60)).padStart(2, '0')}`;

// Volume de chaque voix (gain) et place dans la stéréo, selon l'équilibre choisi :
// 'devant' : ma voix au centre, les autres en retrait ; 'choeur' : toutes pareilles ; 'sans' : tout sauf la mienne.
// reglages : {nom: {db, muet}}, ce que le choriste a réglé voix par voix, ajouté à l'équilibre.
function equilibre(voix, ma, mode, reglages = {}) {
  const r = {};
  for (const v of voix) {
    const mienne = v.nom === ma;
    let gain = mode === 'devant' ? (mienne ? 1 : 10 ** (RETRAIT_DB / 20)) : GAIN_CHOEUR;
    if (mode === 'sans' && mienne) gain = 0;
    const x = reglages[v.nom] || {};
    gain = x.muet ? 0 : gain * 10 ** ((x.db || 0) / 20);
    r[v.nom] = { gain, place: mode === 'devant' && mienne ? 0 : v.place };
  }
  return r;
}

// Décompte avant la mesure de rang i : n clics espacés de pas secondes (à la vitesse normale). Une levée se compte comme
// la mesure entière qui la suit ; un temps allongé (point d'orgue, « rit. ») ne ralentit pas le décompte.
function decompteDe(mesures, i) {
  const m = mesures[i], suivante = mesures[i + 1];
  const q = suivante && suivante.temps.length > m.temps.length ? suivante : m;
  const pas = q.temps.slice(1).map((x, k) => x - q.temps[k]);
  return { n: q.temps.length, pas: pas.length ? Math.min(...pas) : q.fin - q.debut };
}

// Chiffrage [temps, unité] de chaque mesure du MusicXML affiché (première partie), dans l'ordre du repère
function chiffrages(xml) {
  const partie = /<part\s[^>]*>([\s\S]*?)<\/part>/.exec(xml)?.[1] || '';
  let ts = [4, 4];
  return partie.split(/<measure\b/).slice(1).map(m => {
    const x = /<beats>\s*(\d+)\s*<\/beats>\s*<beat-type>\s*(\d+)\s*<\/beat-type>/.exec(m);
    return ts = x ? [+x[1], +x[2]] : ts;
  });
}

// Tempo auquel les pistes ont été chantées : { bpm, ts }, pulsations par minute au départ (celles du décompte) et le
// chiffrage qui en donne l'unité. Lu dans le repère : les réglages ont pu changer depuis la génération.
function tempoPistes(mesures, ts) {
  const i = Math.max(0, mesures.findIndex(m => m.debut != null));
  return { bpm: Math.round(600 / decompteDe(mesures, i).pas) / 10, ts: ts[i] || [4, 4] };
}

// tempo demandé, ramené dans les bornes ; null : celui des pistes
function tempoPermis(bpm, base) {
  if (!(bpm > 0)) return null;
  bpm = Math.max(Math.ceil(base * VITESSE_MIN), Math.min(Math.floor(base * VITESSE_MAX), Math.round(bpm * 10) / 10));
  return Math.abs(bpm - base) < 0.05 ? null : bpm;
}

const nombre = x => String(x).replace('.', ',');

// passage à boucler entre deux mesures choisies dans n'importe quel ordre, sans l'introduction non rendue
function bornesBoucle(mesures, i, j) {
  const premiere = mesures.findIndex(m => m.debut != null), dans = x => Math.min(Math.max(x, premiere), mesures.length - 1);
  return { a: dans(Math.min(i, j)), b: dans(Math.max(i, j)) };
}

// Un tour d'écoute, en secondes d'horloge : clics, puis musique de t0 à fin (secondes de la partition) à la vitesse
// donnée. debut : silence rendu avant la première mesure (la respiration du chanteur), joué sous le dernier clic.
// Rend { duree, jeu : départ du son depuis le début du tour, de : où le son est pris, musique : instant de t0, clics }.
function prepareTour({ t0, fin, vitesse, compte = null, debut = 0 }) {
  const n = compte ? compte.n : 0, pas = compte ? compte.pas / vitesse : 0;
  const avant = Math.max(n * pas, debut / vitesse);
  return { duree: avant + (fin - t0) / vitesse, jeu: avant - debut / vitesse, de: t0 - debut, musique: avant,
    clics: Array.from({ length: n }, (_, k) => avant - (n - k) * pas) };
}

// valeur en x d'une ligne brisée [[x, y], …] (x croissants), tenue avant le premier point et après le dernier
function interpole(points, x) {
  let k = points.findIndex(p => p[0] > x);
  if (k < 0) k = points.length;
  if (!k) return points[0][1];
  const [a, b] = [points[k - 1], points[k]];
  return !b || b[0] <= a[0] ? a[1] : a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0]);
}

// Correspondance [[instant de la piste, instant du repère], …] d'un enregistrement de vitesse v. Les débuts de mesure
// d'une version lente sont dans le repère (lents) : la pause après un point d'orgue ne s'étire pas. Pour des pistes
// d'avant, tout s'étire sauf la respiration du début.
function correspondance(repere, v) {
  const M = repere.mesures, instants = [...M.map(m => m.debut), M[M.length - 1].fin];
  const lents = repere.lents?.[String(v)] || instants.map(s => s == null ? null : RESPIRATION + (s - RESPIRATION) / v);
  return [[0, 0], ...instants.map((s, i) => [lents[i], s]).filter(([a, b]) => a != null && b != null)];
}

// Trait de lecture dans une mesure : [[instant, place], …] ; notes : [[noires depuis le début de la mesure, place]] dans
// l'ordre, place de 0 (bord gauche) à 1 (barre) ; duree en noires. Les temps battus donnent l'allure (« rit. ») quand ils
// partagent la mesure également ; sinon (levée incomplète), allure égale du début à la fin.
function pointsTrait(m, duree, notes) {
  const n = m.temps.length, pas = duree / n, egal = [0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4].includes(pas);
  const allure = [...(egal ? m.temps.map((t, k) => [k * pas, t]) : [[0, m.debut]]), [duree, m.fin]];
  const points = [];
  for (const [q, x] of [...(notes[0]?.[0] > 0 || !notes.length ? [[0, 0]] : []), ...notes, [duree, 1]]) {
    const d = points[points.length - 1];
    if (!d || (q > d[2] + 1e-6 && x > d[1])) points.push([interpole(allure, q), x, q]);  // jamais en arrière
  }
  return points.map(([t, x]) => [t, x]);
}

// voix proposée au premier passage : la dernière choisie si elle existe encore, sinon la première voix chantée
function maVoixDepart(voix, retenue) {
  return (voix.find(v => v.nom === retenue && !v.instruments) || voix.find(v => !v.piano) || voix[0])?.nom;
}

// rang du rectangle ({x0, x1, y0, y1}) sous un point ; les portées d'un même système se chevauchent peu en largeur :
// le plus proche en hauteur l'emporte ; -1 hors de toute mesure
function rectangleSous(rects, x, y, marge = 12) {
  let mieux = -1, dist = Infinity;
  rects.forEach((r, i) => {
    if (!r || x < r.x0 || x > r.x1) return;
    const d = y < r.y0 ? r.y0 - y : y > r.y1 ? y - r.y1 : 0;
    if (d <= marge && d < dist) { mieux = i; dist = d; }
  });
  return mieux;
}

// --- son ------------------------------------------------------------------------------------------------------------
// Une source et un volume par voix, toutes démarrées au même instant de l'horloge audio : elles ne se décalent pas.

class MoteurRepetition {
  constructor(repere, adresse) {
    this.repere = repere; this.adresse = adresse;
    this.sons = null; this.tours = []; this.enMarche = false; this.position = 0;
    this.volumes = {}; this.vitesse = 1; this.boucle = null; this.compte = false;
    this.surEcoute = () => {};  // appelé avec vrai quand l'écoute part, faux quand elle s'arrête
  }

  // téléchargement et décodage, une voix à la fois (mémoire) ; progres(fait, total). À appeler depuis un clic.
  async charge(progres = () => {}) {
    if (this.sons) return;
    if (!this.ctx) {
      const ctx = this.ctx = new AudioContext({ sampleRate: 44100 });
      // limiteur : la somme des voix peut dépasser le maximum
      const c = this.sortie = ctx.createDynamicsCompressor();
      c.threshold.value = -3; c.knee.value = 0; c.ratio.value = 20; c.attack.value = 0.003; c.release.value = 0.15;
      c.connect(ctx.destination);
      this.melange = ctx.createGain();  // toutes les voix ; va au limiteur, ou d'abord à l'étirement (vitesse changée)
      this.clics = ctx.createGain(); this.clics.gain.value = 0.2; this.clics.connect(ctx.destination);
      // mêmes clics que les pistes (mixage.clic) : aigu sur le premier temps
      this.sonsClic = [2000, 1500].map(f => {
        const b = ctx.createBuffer(1, 2205, 44100), x = b.getChannelData(0);
        for (let i = 0; i < x.length; i++) x[i] = Math.sin(2 * Math.PI * f * i / 44100) * Math.exp(-i / 44100 * 60) * 0.5;
        return b;
      });
    }
    const sons = [];
    for (const [i, v] of this.repere.voix.entries()) {
      progres(i, this.repere.voix.length);
      const r = await appel(this.adresse(v.fichier));
      const octets = await r.arrayBuffer();
      if (this.ferme) return;
      sons.push(await this.ctx.decodeAudioData(octets));
      if (this.ferme) return;
    }
    this.canaux = this.repere.voix.map(() => {
      const g = this.ctx.createGain(), p = this.ctx.createStereoPanner();
      g.connect(p).connect(this.melange);
      return { g, p };
    });
    this.sons = sons;
    this.regle(this.volumes);
  }

  // Tempo changé : les sources jouent moins vite (donc plus grave) ou plus vite (plus aigu) et signalsmith-stretch ramène
  // la hauteur du mélange. Chargé au premier changement, comme fichier (la CSP du site refuse le worklet « blob: » que le module fabrique sinon).
  async prepareEtirement() {
    if (!this.etire) {
      const { default: Etirement } = await import('./signalsmith-stretch.js');
      Etirement.moduleUrl = new URL('signalsmith-stretch.js', ADRESSE_REPETITION).href;
      const n = await Etirement(this.ctx, { numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [2] });
      this.retardEtire = await n.latency();
      this.sortieEtire = this.ctx.createGain();
      n.connect(this.sortieEtire).connect(this.sortie);
      this.etire = n;
    }
    await this.etire.schedule({ active: true, semitones: -12 * Math.log2(this.vitesse) });
  }

  // volumes : equilibre(...) ; pendant l'écoute, sans craquement (rampe de 20 ms) ; à l'arrêt, tout de suite (sans
  // source, Chrome ne fait pas avancer une rampe : elle s'entendrait à la reprise)
  regle(volumes) {
    this.volumes = volumes;
    if (!this.canaux) return;
    this.repere.voix.forEach((v, i) => {
      const x = volumes[v.nom] || { gain: 1, place: v.place }, { g, p } = this.canaux[i], t = this.ctx.currentTime;
      for (const a of [g.gain, p.pan]) a.cancelScheduledValues(0);
      if (!this.enMarche) { g.gain.value = x.gain; p.pan.value = x.place; return; }
      g.gain.setTargetAtTime(x.gain, t, 0.02); p.pan.setTargetAtTime(x.place, t, 0.02);
    });
  }

  // horloge de ce que l'on entend maintenant : retards de l'étirement et de la carte son déduits
  entendu() { return this.ctx.currentTime - this.retard - (this.ctx.outputLatency || 0); }
  tourEntendu() {
    const x = this.entendu();
    return this.tours.findLast(y => y.debut <= x) || this.tours[0];
  }

  // instant de la partition que l'on entend maintenant
  instant() {
    if (!this.enMarche) return this.position;
    const y = this.tourEntendu();
    return Math.min(y.de + Math.max(0, this.entendu() - y.jeu) * this.vitesse, y.fin);
  }

  // en écoute, ou sur le point d'y être (l'étirement se prépare) : un clic à ce moment-là ne doit pas se perdre
  get actif() { return !!this.essai; }

  // en train de compter avant de commencer (ou de reprendre la boucle) ?
  enDecompte() { return this.enMarche && this.compte && this.entendu() < this.tourEntendu().musique; }

  // Joue à partir de t (secondes de la partition). boucle : { de, a } en secondes, ou null ; compte : décompte avant de
  // partir et avant chaque tour. Avec un décompte, on part du début de la mesure.
  async joue(t = this.position, { boucle = this.boucle, compte = false } = {}) {
    this.coupe();
    const M = this.repere.mesures, premiere = debutMesure(M, 0);
    this.boucle = boucle;
    if (boucle && (t < boucle.de || t >= boucle.a - 0.02)) t = boucle.de;
    t = Math.max(premiere, Math.min(t, this.repere.duree));
    this.compte = compte;
    if (compte) t = Math.max(M[mesureA(M, t)].debut, boucle ? boucle.de : 0);
    this.position = t;
    const essai = this.essai = {};
    this.surEcoute(true);
    await this.ctx.resume();
    if (this.vitesse !== 1) await this.prepareEtirement();
    if (this.essai !== essai || this.ferme) return;  // une autre demande est arrivée entre-temps
    const etire = this.vitesse !== 1;
    this.retard = etire ? this.retardEtire : 0;
    this.melange.disconnect(); this.melange.connect(etire ? this.etire : this.sortie);
    const depart = this.ctx.currentTime + 0.06;
    // ce que l'étirement garde du passage précédent ne s'entend pas
    if (this.sortieEtire) { const g = this.sortieEtire.gain; g.cancelScheduledValues(0); g.setValueAtTime(0, 0); g.setValueAtTime(1, depart + this.retard - 0.02); }
    const tour = (t0) => {
      const debut = t0 <= premiere + 1e-6 && (compte || !boucle) ? Math.min(RESPIRATION, t0) : 0;
      return prepareTour({ t0, fin: boucle ? boucle.a : this.repere.duree, vitesse: this.vitesse, debut,
        compte: compte ? decompteDe(M, mesureA(M, t0)) : null });
    };
    const premier = tour(t);
    this.pose(premier, depart);
    if (boucle) {
      // chaque tour est placé depuis le même instant de départ : aucune dérive d'un tour à l'autre
      const suivant = tour(boucle.de), base = depart + premier.duree;
      let k = 0;
      this.planifie = () => {
        while (base + k * suivant.duree < this.ctx.currentTime + 12) this.pose(suivant, base + k++ * suivant.duree);
        const x = this.entendu();
        while (this.tours.length > 1 && this.tours[1].debut < x - 1) this.tours.shift();
      };
      this.planifie();
      this.minuteur = setInterval(this.planifie, 1000);
    }
    this.enMarche = true;
  }

  // place un tour (prepareTour) à l'instant debut de l'horloge audio
  pose(tour, debut) {
    const jeu = debut + tour.jeu, bout = debut + tour.duree, noeuds = [];
    this.sons.forEach((son, i) => {
      const s = this.ctx.createBufferSource(), e = this.ctx.createGain();
      s.buffer = son; s.playbackRate.value = this.vitesse;
      e.gain.setValueAtTime(0, jeu); e.gain.linearRampToValueAtTime(1, jeu + 0.005);
      if (this.boucle) { e.gain.setValueAtTime(1, bout - 0.015); e.gain.linearRampToValueAtTime(0, bout); }
      s.connect(e).connect(this.canaux[i].g);
      s.start(jeu, tour.de + RETARD_MP3); s.stop(bout + 0.02);
      s.onended = () => e.disconnect();
      noeuds.push(s);
    });
    tour.clics.forEach((x, k) => {
      const s = this.ctx.createBufferSource();
      s.buffer = this.sonsClic[k ? 1 : 0]; s.connect(this.clics); s.start(debut + x + this.retard);
      noeuds.push(s);
    });
    const de = tour.de, fin = de + (bout - jeu) * this.vitesse;
    this.tours.push({ debut, jeu, de, fin, musique: debut + tour.musique, noeuds });
  }

  coupe() {
    this.essai = null;
    clearInterval(this.minuteur);
    for (const y of this.tours) for (const s of y.noeuds) { try { s.stop(); } catch { /* pas encore partie */ } s.disconnect(); }
    if (this.sortieEtire) { this.sortieEtire.gain.cancelScheduledValues(0); this.sortieEtire.gain.setValueAtTime(0, 0); }
    this.tours = []; this.enMarche = false;
  }

  pause() { const t = this.instant(); this.coupe(); this.position = t; this.surEcoute(false); }

  libere() { this.ferme = true; this.coupe(); this.surEcoute(false); this.sons = null; this.ctx?.close(); }
}

// --- affichage ------------------------------------------------------------------------------------------------------

class LecteurRepetition {
  static MODES = { devant: 'Ma voix devant', choeur: 'Tout le chœur', sans: 'Sans ma voix' };

  // ecran : EcranAllume (attente.js), qui empêche le téléphone de se verrouiller pendant l'écoute
  constructor(el, id, ecran = null) {
    this.el = el; this.id = id; this.ecran = ecran; this.rang = -1;
    this.pistes = []; this.suivi = null;  // enregistrements de la page ; celui que la partition suit, ou null
    this.choix = { ma: null, mode: 'devant', vue: 'toutes', reglages: {}, tempo: null, compte: true, boucle: null, enBoucle: false };
    try { Object.assign(this.choix, JSON.parse(preference(`lecteur.${id}`, '{}'))); } catch { /* réglage illisible */ }
    if (!LecteurRepetition.MODES[this.choix.mode]) this.choix.mode = 'devant';
  }

  adresse(f) { return `/api/projets/${this.id}/lecteur/${encodeURIComponent(f)}`; }
  veille(oui) { this.ecran?.garde(oui, this); }
  retient() { preference(`lecteur.${this.id}`, null, JSON.stringify(this.choix)); }

  async ouvre() {
    this.el.innerHTML = '<div class="carte"><h2>Répéter</h2><div class="spinner"></div></div>';
    try {
      this.repere = await api.get(this.adresse('repere.json'));
      if (this.repere.version !== VERSION_REPERE) throw new Error('Le lecteur a changé : génère à nouveau les pistes pour répéter ici.');
      this.xml = await api.texte(this.adresse('partition.musicxml'));
    } catch (e) {
      if (!this.ferme) this.el.innerHTML = `<div class="carte"><h2>Répéter</h2>${blocErreur(e.message, e.detail)}</div>`;
      return;
    }
    if (this.ferme) return;
    const { a, b } = this.choix.boucle || {}, n = this.repere.mesures.length;
    if (!(a >= 0 && b >= a && b < n)) { this.choix.boucle = null; this.choix.enBoucle = false; }  // la partition a changé
    const { bpm, ts } = tempoPistes(this.repere.mesures, chiffrages(this.xml));
    this.base = bpm; this.unite = uniteTempo(ts).nom;
    // pistes refaites à un autre tempo : le tempo choisi pour les précédentes ne vaut plus
    this.choix.tempo = this.choix.base === bpm ? tempoPermis(this.choix.tempo, bpm) : null;
    this.choix.base = bpm; delete this.choix.vitesse;  // (« vitesse » : en %, avant le réglage du tempo)
    this.choix.ma = maVoixDepart(this.repere.voix, this.choix.ma);
    this.moteur = new MoteurRepetition(this.repere, f => this.adresse(f));
    this.moteur.surEcoute = oui => this.veille(oui);
    this.dessine();
    this.applique();
    this.montreSuivi();
    await this.dessinePartition();
  }

  // --- enregistrements (MP3) de la page : la partition suit celui qu'on écoute ---

  // pistes : [{ audio, nom, vitesse }]
  relie(pistes) {
    this.pistes = pistes;
    for (const p of pistes) {
      p.audio.addEventListener('play', () => this.suit(p));
      for (const e of ['pause', 'ended']) p.audio.addEventListener(e, () => { if (this.suivi === p) this.montreSuivi(); });
      p.audio.addEventListener('seeked', () => { if (this.suivi === p && this.moteur) { this.libre = 0; this.montre(this.instant()); } });
    }
  }

  suit(p) {
    if (this.ferme) return;
    for (const x of this.pistes) if (x !== p) x.audio.pause();  // une seule écoute à la fois
    this.suivi = p;
    if (!this.moteur) return;  // lecteur pas encore ouvert : ouvre() prendra la suite
    this.moteur.pause();
    this.libre = 0; this.rang = -1;
    this.montreSuivi();
    this.amene();
  }

  // l'écoute commence : la partition entière à l'écran, avec le bouton Pause (les enregistrements sont plus bas dans la page)
  amene() {
    const r = $('#rep-partition', this.el).getBoundingClientRect();
    if (r.top < 60 || r.bottom > innerHeight) $('.rep-lecture', this.el).scrollIntoView({ block: 'start', behavior: 'smooth' });
  }

  // rend la main au mélange des voix, au même endroit
  lache() {
    const p = this.suivi;
    if (!p) return;
    this.moteur.position = this.instant();
    this.suivi = null; p.audio.pause();
    this.montreSuivi();
  }

  montreSuivi() {
    if (this.ferme || !this.moteur) return;
    const p = this.suivi, el = $('#rep-suivi', this.el), joue = p ? !p.audio.paused : this.moteur.enMarche;
    el.hidden = !p;
    $('.repetition', this.el).classList.toggle('rep-suit', !!p);  // petit écran : ce qui n'agit pas sur l'enregistrement laisse la place à la partition
    if (p) $('span', el).textContent = `Enregistrement écouté : ${p.nom}`;
    $('#rep-jouer', this.el).textContent = joue ? '❚❚ Pause' : '▶ Écouter';
    if (joue) this.tourne(); else { cancelAnimationFrame(this.image); this.montre(this.instant()); }
  }

  // instant du repère que l'on entend, dans l'enregistrement suivi ou dans le mélange des voix
  instant() {
    const p = this.suivi;
    if (!p) return this.moteur.instant();
    const t = Math.max(0, p.audio.currentTime - RETARD_MP3);
    return p.vitesse === 1 ? t : interpole(p.table ??= correspondance(this.repere, p.vitesse), t);
  }

  vaDansPiste(t) {
    const p = this.suivi;
    if (p.vitesse !== 1) t = interpole((p.table ??= correspondance(this.repere, p.vitesse)).map(([a, b]) => [b, a]), t);
    p.audio.currentTime = t + RETARD_MP3;  // « seeked » remet la partition à l'endroit choisi
  }

  dessine() {
    const { voix, duree } = this.repere, { ma, mode, vue: v } = this.choix;
    this.el.innerHTML = `<div class="carte repetition">
      <div class="rep-haut"><h2>Répéter</h2>
        <label class="rep-champ">Ma voix <select id="rep-ma">${voix.filter(x => !x.instruments).map(x => `<option value="${esc(x.nom)}"${x.nom === ma ? ' selected' : ''}>${esc(x.nom)}${x.piano ? ' (piano)' : ''}</option>`).join('')}</select></label>
        <div class="rep-modes" role="group" aria-label="Équilibre des voix">${Object.entries(LecteurRepetition.MODES).map(([k, t]) => `<button data-mode="${k}" aria-pressed="${k === mode}">${t}</button>`).join('')}</div>
      </div>
      <details class="rep-voix"><summary>Régler chaque voix</summary><div id="rep-voix"></div></details>
      <div class="rep-lecture">
        <button class="principal" id="rep-jouer">▶ Écouter</button>
        <input type="range" id="rep-temps" min="0" max="${duree}" step="0.1" value="0" aria-label="Position dans le chant">
        <span class="petit doux" id="rep-ou"></span>
      </div>
      <div class="rep-suivi petit" id="rep-suivi" hidden><span></span> <button class="mini" id="rep-lache" title="L'équilibre des voix, le tempo et la boucle ne changent pas un enregistrement">Revenir aux voix réglables</button></div>
      <div class="rep-outils">
        <span class="rep-champ rep-tempo">Tempo <input type="range" id="rep-tempo" min="${Math.ceil(this.base * VITESSE_MIN)}" max="${Math.floor(this.base * VITESSE_MAX)}" step="1" aria-label="Tempo">
          <input type="number" id="rep-bpm" min="${Math.ceil(this.base * VITESSE_MIN)}" max="${Math.floor(this.base * VITESSE_MAX)}" step="any" inputmode="decimal" aria-label="Pulsations par minute"> à la ${this.unite}
          <button class="mini" id="rep-origine" title="Le tempo des pistes. Les changements de tempo du chant suivent en proportion.">Revenir à ${nombre(this.base)}</button></span>
        <label class="case"><input type="checkbox" id="rep-compte"${this.choix.compte ? ' checked' : ''}> Décompte</label>
        <button id="rep-boucle" aria-pressed="false">Boucle</button>
        <span id="rep-passage" class="rep-champ" hidden>de la <select id="rep-de" aria-label="Première mesure de la boucle"></select> à la <select id="rep-a" aria-label="Dernière mesure de la boucle"></select>
          <button class="mini" id="rep-choisir" aria-pressed="false">Choisir sur la partition</button></span>
      </div>
      <div class="rep-vue petit"><span class="doux" id="rep-aide"></span><span class="espace"></span>
        <label class="case"><input type="checkbox" id="rep-seule"${v === 'mienne' ? ' checked' : ''}> N'afficher que ma voix</label></div>
      <div class="partition" id="rep-partition" tabindex="0" aria-label="Partition"><div class="spinner"></div></div></div>`;
    $('#rep-ma', this.el).onchange = e => {
      this.choix.ma = e.target.value; this.retient(); this.applique();
      if (this.choix.vue === 'mienne') this.dessinePartition();
    };
    $$('[data-mode]', this.el).forEach(b => b.onclick = () => { this.lache(); this.choix.mode = b.dataset.mode; this.retient(); this.applique(); });
    $('#rep-seule', this.el).onchange = e => { this.choix.vue = e.target.checked ? 'mienne' : 'toutes'; this.retient(); this.dessinePartition(); };
    $('#rep-jouer', this.el).onclick = () => this.bascule();
    $('#rep-lache', this.el).onclick = () => this.lache();
    const temps = $('#rep-temps', this.el);
    temps.oninput = () => { this.glisse = true; this.montre(+temps.value); };
    temps.onchange = () => { this.glisse = false; this.va(+temps.value); };
    const vol = $('#rep-partition', this.el);
    vol.onclick = e => this.clic(e);
    // le choriste fait défiler pour chercher un passage : la partition ne le ramène pas en arrière pendant ce temps
    vol.onscroll = () => { if (Math.abs(vol.scrollTop - (this.defile ?? 0)) > 2) { this.libre = performance.now() + SUIVI_SUSPENDU; this.defile = vol.scrollTop; } };
    const tempo = $('#rep-tempo', this.el), bpm = $('#rep-bpm', this.el);
    tempo.oninput = () => { bpm.value = tempo.value; };
    tempo.onchange = () => this.changeTempo(+tempo.value);
    bpm.onchange = () => this.changeTempo(+bpm.value);
    $('#rep-origine', this.el).onclick = () => this.changeTempo(this.base);
    $('#rep-compte', this.el).onchange = e => { this.choix.compte = e.target.checked; this.retient(); if (this.choix.enBoucle) this.relance(); };
    const options = this.repere.mesures.map((m, i) => m.debut == null ? '' : `<option value="${i}">${esc(nomMesure(m))}</option>`).join('');
    for (const s of ['#rep-de', '#rep-a']) $(s, this.el).innerHTML = options;
    $('#rep-de', this.el).onchange = e => this.poseBoucle(+e.target.value, Math.max(+e.target.value, this.choix.boucle.b));
    $('#rep-a', this.el).onchange = e => this.poseBoucle(Math.min(+e.target.value, this.choix.boucle.a), +e.target.value);
    $('#rep-boucle', this.el).onclick = () => this.basculeBoucle();
    $('#rep-choisir', this.el).onclick = () => { this.choisit = this.choisit ? null : []; this.montreOutils(); };
    // un bouton cliqué à la souris rend la main au clavier : Espace lance l'écoute, pas ce bouton une seconde fois
    this.el.addEventListener('pointerup', e => { const b = e.target.closest('button, input:not([type=number])'); if (b) setTimeout(() => b.blur()); });
    this.touche ??= e => this.clavier(e);
    document.addEventListener('keydown', this.touche);
    this.taille ??= () => this.redimensionne();
    addEventListener('resize', this.taille);
    this.dessineVoix();
    this.montreOutils();
    this.montre(0);
  }

  dessineVoix() {
    const el = $('#rep-voix', this.el);
    el.innerHTML = this.repere.voix.map((v, i) => {
      const x = this.choix.reglages[v.nom] || {};
      return `<div class="rep-une"><span>${esc(v.nom)}</span>
        <input type="range" min="-24" max="6" step="1" value="${x.db || 0}" data-db="${i}" aria-label="Volume de ${esc(v.nom)}">
        <button class="mini" data-muet="${i}" aria-pressed="${!!x.muet}">Muet</button></div>`;
    }).join('') + '<button class="mini" id="rep-zero">Remettre à zéro</button>';
    const regle = (i, r) => {
      const nom = this.repere.voix[i].nom;
      this.lache();
      this.choix.reglages[nom] = { ...this.choix.reglages[nom], ...r };
      this.retient(); this.applique();
    };
    $$('[data-db]', el).forEach(x => x.oninput = () => regle(+x.dataset.db, { db: +x.value }));
    $$('[data-muet]', el).forEach(b => b.onclick = () => {
      const muet = b.getAttribute('aria-pressed') !== 'true';
      b.setAttribute('aria-pressed', muet); regle(+b.dataset.muet, { muet });
    });
    $('#rep-zero', el).onclick = () => { this.choix.reglages = {}; this.retient(); this.applique(); this.dessineVoix(); };
  }

  applique() {
    const { ma, mode, reglages } = this.choix;
    this.moteur.regle(equilibre(this.repere.voix, ma, mode, reglages));
    $$('[data-mode]', this.el).forEach(b => b.setAttribute('aria-pressed', b.dataset.mode === mode));
  }

  async dessinePartition() {
    const el = $('#rep-partition', this.el);
    const passe = this.passe = {};
    let xml = this.xml;
    if (this.choix.vue === 'mienne') {
      const ma = this.repere.voix.findIndex(v => v.nom === this.choix.ma);
      xml = sansParties(xml, new Set(this.repere.voix.map((_, i) => i).filter(i => i !== ma)));
    }
    try {
      await verovioPret();
      if (this.ferme || this.passe !== passe) return;
      let t, echelle = ECHELLE;
      for (let essai = 0; ; essai++) {
        t = await rendXml(el, xml, { scale: echelle });
        if (this.ferme || this.passe !== passe) return;
        const c = this.cadrePartition(el, echelle);
        el.style.maxHeight = `${c.hauteur}px`;
        if (c.echelle >= echelle || essai === 2) break;  // toutes les voix tiennent, ou plus petit serait illisible
        echelle = c.echelle;
      }
      this.fenetre = [innerWidth, innerHeight];
      this.notes = LecteurRepetition.notesParMesure(t);
    } catch (e) {
      el.innerHTML = blocErreur(e.message);  // le son reste utilisable sans la partition
      this.gMesures = []; return;
    }
    const g = $$('g.measure', el);
    // une mesure affichée par mesure du repère ; sinon, plutôt pas de curseur qu'un curseur faux
    this.gMesures = g.length === this.repere.mesures.length ? g : [];
    if (!this.gMesures.length) console.warn(`lecteur : ${g.length} mesures affichées, ${this.repere.mesures.length} dans le repère`);
    this.trait = document.createElement('div');
    this.trait.className = 'trait-lecture'; this.trait.hidden = true;
    el.append(this.trait);
    this.rang = -1;
    this.montreOutils();
    this.montre(this.instant());
  }

  cadrePartition(el, echelle) {
    const lecture = $('.rep-lecture', this.el), marge = parseFloat(getComputedStyle(lecture).scrollMarginTop) || 0;
    const place = innerHeight - marge - (el.getBoundingClientRect().top - lecture.getBoundingClientRect().top) - 12;
    return cadrePartition(Math.max(0, ...$$('g.system', el).map(g => g.getBoundingClientRect().height)), place, innerHeight, echelle);
  }

  // fenêtre agrandie, téléphone tourné ; sur un téléphone, la barre d'adresse qui se replie ne compte pas
  redimensionne() {
    clearTimeout(this.attente);
    this.attente = setTimeout(() => {
      if (this.ferme || !this.fenetre) return;
      const [l, h] = this.fenetre;
      if (innerWidth !== l || Math.abs(innerHeight - h) > (petitEcran() ? 150 : 20)) this.dessinePartition();
    }, 300);
  }

  // --- tempo, boucle, clavier ---

  get tempo() { return this.choix.tempo ?? this.base; }
  get vitesse() { return this.tempo / this.base; }

  // bpm : pulsations par minute au départ ; un champ vide ou illisible garde le tempo en cours
  changeTempo(bpm) {
    const t = bpm > 0 ? tempoPermis(bpm, this.base) : this.choix.tempo, change = t !== this.choix.tempo;
    this.choix.tempo = t; this.montreOutils();
    if (!change) return;
    this.retient(); this.ou = null;
    this.relance();
  }

  // passage bouclé en secondes, ou null
  boucle() {
    const { enBoucle, boucle: b } = this.choix, M = this.repere.mesures;
    return enBoucle && b ? { de: M[b.a].debut, a: M[b.b].fin } : null;
  }

  basculeBoucle() {
    this.choix.enBoucle = !this.choix.enBoucle; this.choisit = null;
    // premier usage : quatre mesures à partir de celle où l'on est
    if (this.choix.enBoucle && !this.choix.boucle) { const i = mesureA(this.repere.mesures, this.instant()); this.choix.boucle = bornesBoucle(this.repere.mesures, i, i + 3); }
    this.retient(); this.montreOutils(); this.relance();
  }

  poseBoucle(i, j) {
    this.choix.boucle = bornesBoucle(this.repere.mesures, i, j); this.choix.enBoucle = true;
    this.retient(); this.montreOutils(); this.relance();
  }

  // applique tout de suite un réglage changé pendant l'écoute, sans perdre l'endroit
  relance() {
    this.lache();
    const b = this.boucle(), t = this.moteur.instant();
    if (this.moteur.actif) return this.lance(t, false);
    if (b && (t < b.de || t >= b.a)) { this.moteur.position = b.de; this.libre = 0; this.rang = -1; }
    this.montre(this.moteur.position);
  }

  montreOutils() {
    const { enBoucle, boucle: b } = this.choix;
    $('#rep-tempo', this.el).value = $('#rep-bpm', this.el).value = this.tempo;
    $('#rep-origine', this.el).hidden = this.choix.tempo == null;
    $('#rep-boucle', this.el).setAttribute('aria-pressed', enBoucle);
    $('#rep-passage', this.el).hidden = !enBoucle;
    if (b) { $('#rep-de', this.el).value = b.a; $('#rep-a', this.el).value = b.b; }
    $('#rep-choisir', this.el).setAttribute('aria-pressed', !!this.choisit);
    $('#rep-aide', this.el).textContent = !this.choisit ? 'Choisissez une mesure sur la partition pour partir de là.' + (matchMedia('(pointer: coarse)').matches ? '' : ' Clavier : Espace, ← →, B (boucle), + et − (tempo).')
      : this.choisit.length ? 'Choisissez la dernière mesure du passage.' : 'Choisissez la première mesure du passage.';
    $$('.mesure-boucle', this.el).forEach(x => x.remove());
    if (enBoucle && b) (this.gMesures || []).slice(b.a, b.b + 1).forEach(g => this.cadre(g, 'mesure-boucle'));
  }

  clavier(e) {
    if (this.ferme || e.ctrlKey || e.altKey || e.metaKey || e.target.closest?.('input, select, textarea, audio')) return;
    const M = this.repere.mesures, t = this.instant(), i = mesureA(M, t + 0.05), k = e.key;
    if (k === ' ') { if (e.target.closest?.('button, summary, a, audio')) return; this.bascule(); }
    else if (k === 'ArrowLeft') this.va(debutMesure(M, t - M[i].debut > 1 ? i : i - 1));  // d'abord au début de celle-ci
    else if (k === 'ArrowRight') { if (i + 1 < M.length) this.va(M[i + 1].debut); }
    else if (k.toLowerCase() === 'b') this.basculeBoucle();
    else if (k === '+' || k === '=') this.changeTempo(this.tempo + PAS_TEMPO);
    else if (k === '-') this.changeTempo(Math.max(1, this.tempo - PAS_TEMPO));
    else if (k === 'Escape' && this.choisit) { this.choisit = null; this.montreOutils(); }
    else return;
    e.preventDefault();
  }

  // --- écoute ---

  async bascule() {
    if (this.suivi) { const a = this.suivi.audio; if (a.paused) a.play().catch(e => toast(e.message, true)); else a.pause(); return; }
    if (this.prepare) return;  // voix en cours de chargement
    if (this.moteur.actif) { this.moteur.pause(); return this.arrete(); }
    const b = $('#rep-jouer', this.el);
    if (!this.moteur.sons) {
      b.disabled = this.prepare = true;
      this.veille(true);  // dès l'appui : après le chargement, Safari le refuserait
      try { await this.moteur.charge((k, n) => { b.textContent = `Chargement des voix… ${k + 1}/${n}`; }); }
      catch (e) {
        b.textContent = '▶ Écouter'; this.veille(false);
        toast(e.status === undefined ? 'Le son n’a pas pu être préparé. Rechargez la page (F5), puis réessayez.' : e.message, true);
        return;
      } finally { b.disabled = this.prepare = false; }
      if (this.ferme || this.suivi) return this.veille(false);
    }
    if (this.moteur.position >= this.repere.duree - 0.05) this.moteur.position = 0;  // fini : on reprend au début
    this.amene();
    await this.lance(this.moteur.position, this.choix.compte);
  }

  // compte : décompte avant de partir ; dans une boucle, le décompte choisi revient à chaque tour
  async lance(t, compte) {
    const m = this.moteur, boucle = this.boucle();
    m.vitesse = this.vitesse;
    try { await m.joue(t, { boucle, compte: compte || !!(boucle && this.choix.compte) }); }
    catch (e) {
      console.warn('changement de tempo indisponible :', e);
      m.pause(); m.vitesse = 1; this.choix.tempo = null; this.retient(); this.montreOutils(); this.arrete();
      toast(`Le changement de tempo ne marche pas dans ce navigateur : retour à ${nombre(this.base)}.`, true);
      return;
    }
    if (this.ferme || !m.enMarche) return;
    this.rang = -1; this.libre = 0;
    $('#rep-jouer', this.el).textContent = '❚❚ Pause';
    this.tourne();
  }

  arrete() { cancelAnimationFrame(this.image); $('#rep-jouer', this.el).textContent = '▶ Écouter'; this.montre(this.instant()); }

  tourne() {
    cancelAnimationFrame(this.image);
    const pas = () => {
      if (this.ferme || !(this.suivi ? !this.suivi.audio.paused : this.moteur.enMarche)) return;
      const t = this.instant();
      if (!this.suivi && !this.moteur.boucle && t >= this.repere.duree - 0.02) { this.moteur.pause(); return this.arrete(); }
      if (!this.glisse) this.montre(t);
      this.image = requestAnimationFrame(pas);
    };
    pas();
  }

  // va à l'instant t ; hors du passage bouclé, la boucle s'arrête
  async va(t) {
    if (this.suivi) return this.vaDansPiste(t);
    const b = this.boucle();
    if (b && (t < b.de - 1e-6 || t >= b.a)) { this.choix.enBoucle = false; this.retient(); this.montreOutils(); toast('Boucle arrêtée'); }
    if (this.moteur.actif) return this.lance(t, false);
    this.moteur.position = t; this.rang = -1; this.libre = 0; this.montre(t);
  }

  // largeur d'une mesure : celle de ses lignes de portée ; un texte (« 2e fois ») déborde souvent sur la suivante
  static lignes(g) { return g.querySelector('g.staff > path') || g; }

  // rectangle de couleur derrière une mesure
  cadre(g, classe) {
    const b = g.getBBox(), l = LecteurRepetition.lignes(g).getBBox(), r = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    for (const [k, v] of Object.entries({ x: l.x, y: b.y, width: l.width, height: b.height, class: classe })) r.setAttribute(k, v);
    g.insertBefore(r, g.firstChild);
  }

  // notes et silences de chaque mesure affichée, par identifiant de mesure : { duree (noires), notes: [[noires, id]] } ;
  // vide si Verovio ne sait pas les dater (le trait avance alors d'un pas égal)
  static notesParMesure(tk) {
    const r = {};
    try {
      const temps = tk.renderToTimemap({ includeMeasures: true, includeRests: true });
      let m = null, debut = 0;
      for (const x of temps) {
        if (x.measureOn) { if (m) m.duree = x.qstamp - debut; debut = x.qstamp; m = r[x.measureOn] = { duree: 0, notes: [] }; }
        if (!m) continue;
        for (const id of [...(x.on || []), ...(x.restsOn || [])]) m.notes.push([x.qstamp - debut, id]);
        m.duree = Math.max(m.duree, x.qstamp - debut);
      }
    } catch (e) { console.warn('lecteur : notes non datées :', e); }
    return r;
  }

  // points du trait dans la mesure de rang i, calculés à son premier passage
  points(i) {
    const g = this.gMesures[i], m = this.repere.mesures[i];
    if (g.points) return g.points;
    const { duree, notes } = this.notes?.[g.dataset.id || g.id] || { duree: 0, notes: [] };
    const l = LecteurRepetition.lignes(g).getBoundingClientRect(), places = new Map();
    for (const [q, id] of notes) {
      const n = g.querySelector(`[data-id="${id}"], [id="${id}"]`);  // svgHtml5 : data-id
      if (!n || n.closest('g.mRest, g.multiRest, g.graceGrp')) continue;  // une pause est au milieu de sa mesure
      const b = (n.querySelector('g.notehead') || n).getBoundingClientRect(), x = (b.left + b.width / 2 - l.left) / l.width;
      if (b.width && !(places.get(q) <= x)) places.set(q, x);
    }
    return g.points = pointsTrait(m, duree || m.temps.length, [...places].sort((a, b) => a[0] - b[0]));
  }

  // trait rouge à l'instant t dans la mesure de rang i, en travers de toutes ses portées
  poseTrait(i, t) {
    const vol = $('#rep-partition', this.el), v = vol.getBoundingClientRect(), g = this.gMesures[i];
    const p = g.querySelectorAll('g.staff > path'), s = this.trait.style;
    if (!p.length || this.repere.mesures[i].debut == null) { this.trait.hidden = true; return; }
    const l = p[0].getBoundingClientRect(), haut = l.top - 8, bas = p[p.length - 1].getBoundingClientRect().bottom + 8;
    this.trait.hidden = false;
    s.height = `${bas - haut}px`;
    s.transform = `translate(${l.left + interpole(this.points(i), t) * l.width - v.left - vol.clientLeft + vol.scrollLeft - 1}px, ${haut - v.top - vol.clientTop + vol.scrollTop}px)`;
  }

  // affiche l'instant t : curseur de temps, numéro de mesure, mesure surlignée et amenée à l'écran, trait de lecture
  montre(t) {
    const { mesures, duree } = this.repere, i = mesureA(mesures, t);
    if (!this.glisse) $('#rep-temps', this.el).value = t;
    const decompte = this.suivi ? t < debutMesure(mesures, 0) - 0.05 : this.moteur.enDecompte();
    const v = this.suivi ? 1 : this.vitesse;  // durées au tempo choisi
    const ou = `${decompte ? 'décompte' : nomMesure(mesures[i])} · ${enClair(t / v)} / ${enClair(duree / v)}`;
    if (this.ou !== ou) $('#rep-ou', this.el).textContent = this.ou = ou;
    if (!this.gMesures?.[i]) return;
    if (i !== this.rang) this.montreMesure(i);
    this.poseTrait(i, t);
  }

  montreMesure(i) {
    this.rang = i;
    $$('.mesure-jouee', this.el).forEach(x => x.remove());
    const g = this.gMesures[i];
    this.cadre(g, 'mesure-jouee');
    // le système entier, avec toutes ses voix ; défilement seulement quand il sort de ce qu'on voit : la page ne bouge pas à chaque mesure
    const vol = $('#rep-partition', this.el), v = vol.getBoundingClientRect(), m = (g.closest('g.system') || g).getBoundingClientRect();
    if ((m.top < v.top || m.bottom > v.bottom) && performance.now() > (this.libre ?? 0)) {
      vol.scrollTop += m.top - v.top - Math.max(8, Math.min(40, (v.height - m.height) / 2));
      this.defile = vol.scrollTop;  // défilement automatique : pas pris pour celui du choriste
    }
  }

  clic(e) {
    if (!this.gMesures?.length) return;
    const i = rectangleSous(this.gMesures.map(g => {
      const r = g.getBoundingClientRect(), l = LecteurRepetition.lignes(g).getBoundingClientRect();
      return { x0: l.left, x1: l.right, y0: r.top, y1: r.bottom };
    }), e.clientX, e.clientY);
    if (i < 0) return;
    if (!this.choisit) return this.va(debutMesure(this.repere.mesures, i));
    this.choisit.push(i);
    if (this.choisit.length < 2) return this.montreOutils();
    const [a, b] = this.choisit; this.choisit = null;
    this.poseBoucle(a, b);
  }

  quitte() { this.ferme = true; for (const p of this.pistes) p.audio.pause(); document.removeEventListener('keydown', this.touche); removeEventListener('resize', this.taille); clearTimeout(this.attente); cancelAnimationFrame(this.image); this.moteur?.libere(); }
}
