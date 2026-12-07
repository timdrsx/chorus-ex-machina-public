"""Courbe de hauteur du modèle de la voix (`hauteur.py`) tenue juste, sans faire tourner DiffSinger : recentrage de
chaque note, bornes du cœur et des transitions, attaque sur le temps, entrées « notes » du modèle, tessiture. Un
dernier test, court, fait prédire la vraie voix quand elle est installée (`outil/voix`, hors git)."""
import numpy as np
import pytest

from moteur import chant, hauteur

FPS = chant.FPS


def _notes(spec, t=0.25):
    out = []
    for midi, d in spec:
        out.append({'t0': t, 't1': t + d, 'midi': midi, 'ph': None})
        t += d
    return out


def _marches(notes, n, t0=0.0):
    return hauteur.notes_trames(notes, t0, n)[2]


def _coeur(y, nt, t0=0.0):
    (c, e), = hauteur.coeurs(hauteur.bornes_notes([nt], t0, len(y)))
    return y[c:e]


def test_recentrage_ramene_chaque_note_sur_la_partition():
    # un « chanteur » trop haut de 40 cents sur la première note, trop bas de 30 sur la seconde, avec un vibrato
    notes = _notes([(60, 1.0), (64, 1.0), (62, 0.5)])
    n = int(2.8 * FPS)
    t = np.arange(n) / FPS
    y = _marches(notes, n) + 0.12 * np.sin(2 * np.pi * 5.5 * t)
    y[(t >= 0.25) & (t < 1.25)] += 0.4
    y[(t >= 1.25) & (t < 2.25)] -= 0.3
    j = hauteur.garde_justesse(y, notes, 0.0)
    for nt in notes:
        assert abs(float(np.median(_coeur(j, nt))) - nt['midi']) < 0.03  # 3 cents
    # le vibrato est gardé (l'écart type du cœur ne s'effondre pas)
    assert np.std(_coeur(j, notes[0])) > 0.05


def test_ecart_borne_dans_le_coeur_mais_libre_aux_transitions():
    notes = _notes([(57, 1.0), (62, 1.0)])
    n = int(2.5 * FPS)
    t = np.arange(n) / FPS
    y = _marches(notes, n)
    y[(t > 0.6) & (t < 0.7)] += 2.0                       # écart de 2 demi-tons au milieu de la note
    y[(t > 1.25) & (t < 1.29)] = 63.6                     # dépassement d'1,6 demi-ton juste après l'attaque
    j = hauteur.garde_justesse(y, notes, 0.0)
    assert np.max(np.abs(_coeur(j, notes[0]) - 57)) <= hauteur.BORNE_COEUR + 0.05
    # transition : borné à DEPASSEMENT au-delà de la note d'arrivée
    tr = j[(t > 1.2) & (t < 1.3)]
    assert 62 + 0.5 * hauteur.DEPASSEMENT < np.max(tr) <= 62 + hauteur.DEPASSEMENT + 0.05


def test_attaque_sur_le_temps():
    # le modèle arrive en retard (300 ms) sur la seconde note : au plus ARRIVEE après le début, la note est là
    notes = _notes([(55, 1.0), (60, 1.0)])
    n = int(2.5 * FPS)
    t = np.arange(n) / FPS
    y = _marches(notes, n)
    y[(t >= 1.25) & (t < 1.55)] = 55
    j = hauteur.garde_justesse(y, notes, 0.0)
    apres = j[(t >= 1.25 + hauteur.ARRIVEE + 0.03) & (t < 2.0)]
    assert np.max(np.abs(apres - 60)) <= hauteur.BORNE_COEUR + 0.05


def test_courbe_continue():
    # aucune marche créée par le recentrage ni les bornes (la courbe d'entrée est lisse)
    notes = _notes([(48, 0.5), (50, 0.5), (52, 1.0)])
    n = int(2.3 * FPS)
    y = np.convolve(np.pad(_marches(notes, n), 6, mode='edge'), np.ones(13) / 13, mode='valid') + 0.35
    j = hauteur.garde_justesse(y, notes, 0.0)
    assert np.max(np.abs(np.diff(j))) < 0.5


def test_notes_du_modele_couvrent_la_phrase():
    notes = _notes([(60, 0.5), (62, 0.5)], t=0.3)
    n = int(1.6 * FPS)
    midi, dur, marches = hauteur.notes_trames(notes, 0.0, n)
    assert dur.sum() == n and (dur > 0).all()
    assert list(midi) == [60, 60, 62, 62]  # repos du début et de la fin à la hauteur de la note voisine
    assert marches[0] == 60 and marches[-1] == 62


def test_tessiture_du_modele():
    assert hauteur.octaves([60, 64, 67]) == 0
    assert hauteur.octaves([38, 40, 43]) == 12   # basses très graves : prédites une octave plus haut
    assert hauteur.octaves([86, 88, 91]) == -12


def test_reglage_hauteur_dans_la_cle_des_phrases():
    tmap = chant.CarteTemps(4, [{'t': 0, 'qpm': 60}])
    evts = [{'t': 0, 'dur': 1, 'pitch': 60}, {'t': 1, 'dur': 1, 'pitch': 62}]
    a = chant.phrases_ligne(evts, {}, tmap, {'transpose': 0})
    b = chant.phrases_ligne(evts, {}, tmap, {'transpose': 0, 'hauteur': 'modele'})
    assert a[0][0] != b[0][0]


@pytest.mark.voix
def test_modele_de_hauteur_d_une_vraie_voix():
    voix = sorted(chant.banques())
    if not voix:
        pytest.skip('aucune voix DiffSinger installée (outil/voix, hors git : licence LUNAI)')
    bank = chant.Banque(voix[0], threads=1)
    notes = _notes([(57, 0.6), (62, 0.6), (40, 0.8)], t=0.3)
    seq = [('SP', 0.0, 0.3), ('it/a', 0.3, 0.9), ('it/a', 0.9, 1.5), ('it/a', 1.5, 2.3), ('SP', 2.3, 2.5)]
    durs = [round((e - s) * FPS) for _, s, e in seq]
    tok = [bank.token(p) for p, _, _ in seq]
    f0 = chant.f0_courbe(notes, sum(durs), 0.0)
    hz = hauteur.courbe_modele(bank, [a for a, _ in tok], [b for _, b in tok], durs, notes, 0.0, f0,
                               {'passes_hauteur': 4})
    y = 69 + 12 * np.log2(hz / 440)
    for nt in notes:
        assert abs(float(np.median(_coeur(y, nt))) - nt['midi']) < 0.05
