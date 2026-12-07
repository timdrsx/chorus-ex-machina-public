"""Durées des consonnes prédites par le modèle de durée de la voix (DiffSinger « dsdur », chantier voix 3).

Chaque voix LUNAI livre un modèle de durée en deux temps :
  - linguistic-dur.onnx : tokens, languages, word_div (phonèmes par « mot »), word_dur (trames de chaque mot) ->
    encoder_out, x_masks ;
  - dur.onnx : encoder_out, x_masks, ph_midi (hauteur de chaque phonème), spk_embed -> ph_dur_pred (trames).
Un « mot » de DiffSinger commence à une voyelle : les consonnes d'attaque d'une syllabe ferment le mot d'avant (le
silence de début de phrase pour la première). Même table de phonèmes et même pas d'images que l'acoustique.

On ne garde du modèle que la durée de chaque consonne (attaque et finale) : chant.plan_phonemes les pose dans la
place qu'il leur donne déjà (au plus « room » avant le temps, au plus « cap » en fin de note). Les voyelles restent
sur le temps exact de la note : les attaques ne bougent pas.
"""
import numpy as np
import yaml

from . import chant

DEBUT = 0.5   # s : durée donnée au silence de début de phrase (mot 0)
FIN = 0.2     # s : silence de fin de phrase
CONSONNE_MAX = 0.2  # s : au plus, par consonne (une prédiction aberrante ne mange pas la note)

_MODELES = {}


class ModeleDuree:
    def __init__(self, ident, style='standard', threads=0):
        root = chant.VOIX_DIR / ident / 'configs' / 'dsdur'
        cfg = yaml.safe_load(open(root / 'dsconfig.yaml', encoding='utf-8'))
        self.linguistique = chant.session(root / cfg['linguistic'], threads, 'duree')
        self.duree = chant.session(root / cfg['dur'], threads, 'duree')
        emb = next((s for s in cfg['speakers'] if s.split('/')[-1] == style), cfg['speakers'][0])
        self.spk = np.fromfile(root / (emb + '.emb'), dtype=np.float32)


def modele(ident, style='standard', threads=0):
    cle = (ident, style, threads)
    if cle not in _MODELES:
        _MODELES[cle] = ModeleDuree(ident, style, threads)
    return _MODELES[cle]


def mots(groups):
    """Phonèmes, mots et hauteurs de la phrase pour le modèle de durée.
    Renvoie (phonèmes, word_div, word_dur en s, midi de chaque phonème, places) ; places[k] = (groupe, 'a'|'v'|'f',
    rang) : consonne d'attaque, voyelle ou consonne finale de quel groupe."""
    ph, div, dur, midi, places = ['SP'], [], [DEBUT], [groups[0]['midi']], [None]
    n_mot = 1
    for gi, g in enumerate(groups):
        p, nuc, _ = g['ph']
        for r, c in enumerate(p[:nuc]):  # attaque : ferme le mot d'avant
            ph.append(c)
            midi.append(g['midi'])
            places.append((gi, 'a', r))
            n_mot += 1
        div.append(n_mot)
        n_mot = 0
        ph.append(p[nuc])
        midi.append(g['midi'])
        places.append((gi, 'v', 0))
        n_mot += 1
        for r, c in enumerate(p[nuc + 1:]):
            ph.append(c)
            midi.append(g['midi'])
            places.append((gi, 'f', r))
            n_mot += 1
        dur.append(g['t1'] - g['t0'])
    div.append(n_mot)
    # silence de fin : mot à lui seul
    ph.append('SP')
    midi.append(groups[-1]['midi'])
    places.append(None)
    div.append(1)
    dur.append(FIN)
    return ph, div, dur, midi, places


def predit(md, bank, groups):
    """Durées prédites (s) de chaque phonème de mots(groups), et les places."""
    ph, div, dur, midi, places = mots(groups)
    tok = [bank.token(p) for p in ph]
    wd = np.maximum(1, np.round(np.array(dur) * chant.FPS)).astype(np.int64)
    enc, masque = md.linguistique.run(['encoder_out', 'x_masks'], {
        'tokens': np.array([[a for a, _ in tok]], np.int64), 'languages': np.array([[b for _, b in tok]], np.int64),
        'word_div': np.array([div], np.int64), 'word_dur': wd[None]}, chant.RUN)
    feed = {'encoder_out': enc, 'x_masks': masque, 'ph_midi': np.array([midi], np.int64),
            'spk_embed': np.tile(md.spk, (1, len(ph), 1)).astype(np.float32)}
    names = {i.name for i in md.duree.get_inputs()}
    pred = md.duree.run(['ph_dur_pred'], {k: v for k, v in feed.items() if k in names}, chant.RUN)[0][0]
    return np.asarray(pred, np.float64) / chant.FPS, places


class Durees(list):
    """[(attaque, finales)] de chaque groupe ; repartir : chant.plan_phonemes ne prend que le partage du temps."""
    repartir = False


def durees_consonnes(bank, notes, repartir=False):
    """[(attaque, finales)] (s) de chaque groupe de chant.groupes(notes), pour chant.plan_phonemes(durees=...) ;
    repartir : seules les proportions comptent (temps total des durées fixes)."""
    groups = chant.groupes(notes)
    for g in groups:  # hauteur de la syllabe : celle de sa première note
        g['midi'] = next(n['midi'] for n in notes if n['t0'] >= g['t0'] - 1e-9)
    md = modele(bank.ident, getattr(bank, 'style', 'standard'), getattr(bank, 'threads', 0))
    sec, places = predit(md, bank, groups)
    out = Durees(([0.0] * g['ph'][1], [0.0] * (len(g['ph'][0]) - g['ph'][1] - 1)) for g in groups)
    out.repartir = repartir
    for s, pl in zip(sec, places):
        if pl is None or pl[1] == 'v':
            continue
        gi, role, r = pl
        out[gi][0 if role == 'a' else 1][r] = float(min(CONSONNE_MAX, max(0.0, s)))
    return out
