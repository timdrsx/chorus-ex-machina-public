"""Courbe de hauteur prédite par le modèle de hauteur de la voix (DiffSinger « dspitch »), tenue juste.

Chaque voix LUNAI livre, à côté du modèle acoustique, un modèle de hauteur en deux temps :
  - linguistic-pitch.onnx : tokens, languages, ph_dur (trames) -> encoder_out (1, n_tokens, 384) ;
  - pitch.onnx : encoder_out, ph_dur, note_midi (1, n_notes), note_dur (trames), pitch (courbe de départ, MIDI),
    expr (expressivité, 0 à 1 par trame), retake (trames à refaire), spk_embed (timbre du modèle de hauteur, pas
    celui de l'acoustique), steps (passes du flot rectifié) -> pitch_pred (1, n_frames), en demi-tons MIDI.
Même pas d'images que l'acoustique (512 / 44 100 Hz) et même table de phonèmes : le plan de phonèmes de la phrase
(chant.plan_phonemes, durées comprises) sert tel quel. Les silences d'avant et d'après la phrase sont des notes
« repos » qui prennent la hauteur de la note voisine (use_note_rest: false), comme dans OpenUtau.

Le modèle chante comme un chanteur : glissés, préparations, dépassements, vibrato, mais aussi des notes un peu
basses ou hautes. Une piste de répétition doit rester juste ; garde_justesse borne donc ce qu'il fait :
  1. recentrage : sur le cœur de chaque note (attaque et préparation de la suivante écartées), la hauteur médiane
     est ramenée sur la note de la partition (à quelques cents près) ;
  2. dans le cœur, l'écart à la note est borné (BORNE_COEUR, vibrato compris, adouci par une tangente hyperbolique
     pour ne pas faire d'angle) ;
  3. aux transitions (fin de la note, début de la suivante), la courbe reste entre les deux notes, à DEPASSEMENT
     demi-ton près : préparations et dépassements, pas de détours ;
  4. l'attaque reste sur le temps : le cœur commence au plus ARRIVEE s après le début de la note.
"""

import numpy as np
import yaml

from . import chant

ARRIVEE = 0.10      # s : au plus tard, la note est atteinte (ou ARRIVEE_PART de la note si elle est brève)
ARRIVEE_PART = 0.25
PREPARATION = 0.06  # s : au plus tôt, la courbe quitte la note pour la suivante (ou PREPARATION_PART de la note)
PREPARATION_PART = 0.12
BORNE_COEUR = 0.6   # demi-ton : écart au plus dans le cœur d'une note (vibrato compris ; 0,4 avant le chantier voix 3)
BREVE = 0.8         # s : une note plus brève a une borne réduite à proportion (0 : même borne pour toutes)
DEPASSEMENT = 0.8   # demi-ton : au-delà des deux notes d'une transition (0,5 avant le chantier voix 3)
RACCORD = 0.04      # s : la correction d'un cœur s'efface sur cette durée de part et d'autre
LISSAGE = 0.015     # s : écart type du lissage de la correction des transitions
EXPR = 1.0          # expressivité demandée au modèle (0 à 1)
PASSES = 10         # passes du flot rectifié du modèle de hauteur
DOSAGE = 1.0        # part du modèle (1) dans le mélange avec la courbe faite main (0)

# Tessiture où le modèle de hauteur suit les notes (mesurée, Albus et Llane : médiane à 0,3 demi-ton près de 44 à
# 84 ; en dessous de 42 il chante une octave plus haut, au-dessus de 86 il chante bas). Une phrase qui en sort est
# prédite transposée d'octaves entières, puis ramenée.
TESSITURE = (44, 84)

_MODELES = {}


class ModeleHauteur:
    def __init__(self, ident, style='standard', threads=0):
        root = chant.VOIX_DIR / ident / 'configs' / 'dspitch'
        cfg = yaml.safe_load(open(root / 'dsconfig.yaml', encoding='utf-8'))
        self.linguistique = chant.session(root / cfg['linguistic'], threads, 'hauteur')
        self.hauteur = chant.session(root / cfg['pitch'], threads, 'hauteur')
        emb = next((s for s in cfg['speakers'] if s.split('/')[-1] == style), cfg['speakers'][0])
        self.spk = np.fromfile(root / (emb + '.emb'), dtype=np.float32)


def modele(ident, style='standard', threads=0):
    cle = (ident, style, threads)
    if cle not in _MODELES:
        _MODELES[cle] = ModeleHauteur(ident, style, threads)
    return _MODELES[cle]


def bornes_notes(notes, t0, n):
    """Trames [a, b[ de chaque note dans la phrase (n trames, la trame 0 tombe en t0)."""
    out = []
    for nt in notes:
        a = min(n, max(0, int(round((nt['t0'] - t0) * chant.FPS))))
        b = min(n, max(a, int(round((nt['t1'] - t0) * chant.FPS))))
        out.append((a, b))
    return out


def notes_trames(notes, t0, n):
    """Entrées « notes » du modèle : (note_midi, note_dur) couvrant les n trames, silences de bord compris (notes
    repos à la hauteur de la note voisine), et la courbe en marches correspondante (MIDI par trame)."""
    bn = bornes_notes(notes, t0, n)
    midi, dur = [], []
    marches = np.empty(n)
    x = 0
    for nt, (a, b) in zip(notes, bn):
        a = max(a, x)
        b = max(b, a)
        if a > x:  # silence avant (début de phrase) ou trou entre deux notes : repos à la hauteur de la note
            midi.append(float(nt['midi']))
            dur.append(a - x)
            marches[x:a] = nt['midi']
        if b > a:
            midi.append(float(nt['midi']))
            dur.append(b - a)
            marches[a:b] = nt['midi']
        x = b
    if x < n:
        midi.append(float(notes[-1]['midi']))
        dur.append(n - x)
        marches[x:] = notes[-1]['midi']
    return np.array(midi, np.float32), np.array(dur, np.int64), marches


def octaves(midis, tessiture=TESSITURE):
    """Transposition (demi-tons, multiple de 12) qui met le plus de notes dans la tessiture du modèle."""
    m = np.asarray(midis, np.float64)
    lo, hi = tessiture
    return max((12 * k for k in range(-3, 4)), key=lambda d: (np.sum((m + d >= lo) & (m + d <= hi)), -abs(d)))


def predit(mh, tokens, langues, durs, notes, t0, expr=EXPR, passes=PASSES):
    """Hauteur (MIDI par trame) prédite par le modèle pour la phrase ; durs = trames de chaque phonème."""
    n = int(sum(durs))
    ph_dur = np.array([durs], np.int64)
    enc = mh.linguistique.run(['encoder_out'], {
        'tokens': np.array([tokens], np.int64), 'languages': np.array([langues], np.int64), 'ph_dur': ph_dur},
        chant.RUN)[0]
    midi, ndur, marches = notes_trames(notes, t0, n)
    k = octaves([nt['midi'] for nt in notes])
    feed = {
        'encoder_out': enc, 'ph_dur': ph_dur,
        'note_midi': (midi + k)[None], 'note_dur': ndur[None],
        'pitch': (marches + k).astype(np.float32)[None],
        'expr': np.full((1, n), expr, np.float32),
        'retake': np.ones((1, n), bool),
        'spk_embed': np.tile(mh.spk, (1, n, 1)).astype(np.float32),
        'steps': np.array(passes, np.int64),
    }
    names = {i.name for i in mh.hauteur.get_inputs()}
    pred = mh.hauteur.run(['pitch_pred'], {x: v for x, v in feed.items() if x in names}, chant.RUN)[0][0]
    return pred.astype(np.float64) - k


def coeurs(bn):
    """Cœur [c, d[ de chaque note : attaque et préparation de la suivante écartées ; au moins une trame."""
    out = []
    for a, b in bn:
        d = (b - a) / chant.FPS
        arr = int(round(min(ARRIVEE, ARRIVEE_PART * d) * chant.FPS))
        prep = int(round(min(PREPARATION, PREPARATION_PART * d) * chant.FPS))
        c, e = a + arr, b - prep
        if e <= c:
            c = (a + b) // 2
            e = c + 1 if b > a else c
        out.append((c, e))
    return out


def _doux(x, borne):
    """Bornage adouci : identité près de 0, tend vers ±borne."""
    return borne * np.tanh(x / borne) if borne > 0 else np.zeros_like(x)


def _lisse(x, sigma):
    """Lissage gaussien (sigma en trames), bords prolongés."""
    r = int(np.ceil(3 * sigma))
    if r < 1:
        return x
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    return np.convolve(np.pad(x, r, mode='edge'), k / k.sum(), mode='valid')


def _prolonge(corr, cs, L):
    """Correction nulle hors des cœurs prolongée de L trames de part et d'autre de chaque cœur, en s'effaçant
    (demi-cosinus)."""
    out = corr.copy()
    n = len(corr)
    w = 0.5 * (1 + np.cos(np.pi * np.arange(1, L + 1) / (L + 1)))
    for c, e in cs:
        if e <= c:
            continue
        for k in range(1, L + 1):
            if c - k >= 0:
                out[c - k] += corr[c] * w[k - 1]
            if e - 1 + k < n:
                out[e - 1 + k] += corr[e - 1] * w[k - 1]
    return out


def _decalage(cs, vals, n):
    """Courbe des décalages : vals[j] sur le cœur j, linéaire d'un cœur au suivant, constante aux bords (continue :
    retirer un décalage par note ne fait pas de marche)."""
    xs, ys = [], []
    for (c, e), v in zip(cs, vals):
        if e > c:
            xs += [c, e - 1]
            ys += [v, v]
    if not xs:
        return np.zeros(n)
    return np.interp(np.arange(n), xs, ys)


def recentre(y, notes, cs):
    """Hauteur médiane du cœur de chaque note ramenée sur la note (décalage étalé sur les transitions)."""
    vals = [float(np.median(y[c:e])) - float(nt['midi']) if e > c else 0.0 for nt, (c, e) in zip(notes, cs)]
    return y - _decalage(cs, vals, len(y))


def garde_justesse(courbe, notes, t0, borne=None, depassement=None):
    """Courbe (MIDI par trame) tenue juste : voir l'en-tête du module. Renvoie une nouvelle courbe."""
    borne = BORNE_COEUR if borne is None else borne
    depassement = DEPASSEMENT if depassement is None else depassement
    y = np.array(courbe, dtype=np.float64)
    n = len(y)
    cs = coeurs(bornes_notes(notes, t0, n))
    h = [float(nt['midi']) for nt in notes]
    y = recentre(y, notes, cs)
    # cœurs : écart à la note borné en douceur ; la correction est prolongée hors du cœur en s'effaçant (RACCORD),
    # pour ne pas faire de marche au bord du cœur
    corr = np.zeros(n)
    for j, (c, e) in enumerate(cs):
        b = borne * min(1.0, (notes[j]['t1'] - notes[j]['t0']) / BREVE) if BREVE > 0 else borne
        corr[c:e] = h[j] + _doux(y[c:e] - h[j], b) - y[c:e]
    y = y + _prolonge(corr, cs, int(round(RACCORD * chant.FPS)))
    # transitions (et bords de la phrase) : entre les deux notes, à « depassement » près
    z = y.copy()
    for j, (c, e) in enumerate(cs):
        if j == 0:
            z[:c] = np.clip(z[:c], h[0] - depassement, h[0] + depassement)
        fin = cs[j + 1][0] if j + 1 < len(cs) else n
        voisins = h[j:j + 2]
        z[e:fin] = np.clip(z[e:fin], min(voisins) - depassement, max(voisins) + depassement)
    y = y + _lisse(z - y, LISSAGE * chant.FPS)
    for j, (c, e) in enumerate(cs):  # ce que le lissage a laissé dépasser
        if j == 0:
            y[:c] = np.clip(y[:c], h[0] - depassement, h[0] + depassement)
        fin = cs[j + 1][0] if j + 1 < len(cs) else n
        y[e:fin] = np.clip(y[e:fin], min(h[j:j + 2]) - depassement, max(h[j:j + 2]) + depassement)
    return recentre(y, notes, cs)


def courbe_modele(bank, tokens, langues, durs, notes, t0, f0_main, p):
    """f0 (Hz par trame) de la phrase : modèle de hauteur de la voix tenu juste (bornes p['borne_hauteur'],
    p['depassement_hauteur'], défaut BORNE_COEUR et DEPASSEMENT), mêlé à la courbe faite main (f0_main, Hz) selon
    p['dosage_hauteur'] (DOSAGE par défaut)."""
    mh = modele(bank.ident, getattr(bank, 'style', 'standard'), getattr(bank, 'threads', 0))
    pred = predit(mh, tokens, langues, durs, notes, t0, p.get('expr', EXPR), p.get('passes_hauteur', PASSES))
    juste = garde_justesse(pred, notes, t0, p.get('borne_hauteur'), p.get('depassement_hauteur'))
    a = float(p.get('dosage_hauteur', DOSAGE))
    if a < 1:
        main = 69 + 12 * np.log2(np.asarray(f0_main, np.float64) / 440.0)
        juste = recentre(a * juste + (1 - a) * main, notes, coeurs(bornes_notes(notes, t0, len(juste))))
    return courbe_hz(juste)


def courbe_hz(midi):
    return 440.0 * 2 ** ((np.asarray(midi) - 69) / 12)
