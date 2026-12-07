"""Durées des consonnes prédites par le modèle de durée de la voix (`durees.py`, chantier voix 3) et leur pose par
`chant.plan_phonemes(durees=...)` : les voyelles restent sur le temps, les consonnes gardent les proportions
prédites dans la place qui leur revient. Un dernier test fait prédire la vraie voix quand elle est installée."""
import pytest

from moteur import chant, durees


def _notes():
    # « stra-lus mi » : 3 consonnes d'attaque, une finale, un mélisme
    return [{'t0': 1.0, 't1': 2.0, 'midi': 60, 'ph': (['it/s', 'it/t', 'it/r', 'it/a'], 3, {'it/a'})},
            {'t0': 2.0, 't1': 3.0, 'midi': 62, 'ph': (['it/l', 'it/u', 'it/s'], 1, {'it/u'})},
            {'t0': 3.0, 't1': 3.5, 'midi': 64, 'ph': None},
            {'t0': 3.5, 't1': 4.5, 'midi': 65, 'ph': (['it/m', 'it/i'], 1, {'it/i'})}]


def test_mots_commencent_a_la_voyelle():
    groups = chant.groupes(_notes())
    for g, m in zip(groups, (60, 62, 65)):
        g['midi'] = m
    ph, div, dur, midi, places = durees.mots(groups)
    assert ph == ['SP', 'it/s', 'it/t', 'it/r', 'it/a', 'it/l', 'it/u', 'it/s', 'it/m', 'it/i', 'SP']
    # SP + attaque de la 1re syllabe ; a + l (attaque suivante) ; u s m ; i ; SP final
    assert div == [4, 2, 3, 1, 1] and sum(div) == len(ph)
    assert dur[1:4] == [1.0, 1.5, 1.0] and len(dur) == len(div)
    assert places[1] == (0, 'a', 0) and places[5] == (1, 'a', 0) and places[7] == (1, 'f', 0)
    assert midi[5] == 62  # consonne d'attaque : hauteur de sa syllabe


def test_durees_predites_voyelles_sur_le_temps_proportions_gardees():
    sans = chant.plan_phonemes(_notes(), gap=1.0, respirer=False)
    d = [([0.03, 0.09, 0.03], []), ([0.12], [0.05]), ([0.04], [])]
    seq = chant.plan_phonemes(_notes(), gap=1.0, respirer=False, durees=d)
    assert [p for p, _, _ in seq] == [p for p, _, _ in sans]
    v = {p: a for p, a, _ in seq if p in ('it/a', 'it/u', 'it/i')}
    assert v == {p: a for p, a, _ in sans if p in ('it/a', 'it/u', 'it/i')}   # voyelles sur le temps
    s, t, r = seq[0:3]
    # première syllabe : la place (0,2 s au plus avant la phrase) suffit ; durées prédites telles quelles
    assert t[2] - t[1] == pytest.approx(0.09) and s[2] - s[1] == pytest.approx(0.03) and r[2] == pytest.approx(1.0)
    l_ = next(x for x in seq if x[0] == 'it/l')
    assert l_[2] - l_[1] == pytest.approx(0.12) and l_[2] == pytest.approx(2.0)


def test_durees_predites_tiennent_dans_la_place():
    # attaque prédite trop longue (1 s) : serrée dans la place d'avant (0,2 s au plus avant la première note),
    # proportions gardées
    d = [([0.5, 0.25, 0.25], []), ([0.12], [0.05]), ([0.04], [])]
    seq = chant.plan_phonemes(_notes(), gap=1.0, respirer=False, durees=d)
    s, t, r = seq[0:3]
    assert r[2] == pytest.approx(1.0) and r[2] - s[1] == pytest.approx(0.2)
    assert (s[2] - s[1]) == pytest.approx(2 * (t[2] - t[1]))
    # finales : au plus 30 % de la note (et 0,16 s)
    d = [([0.03, 0.03, 0.03], []), ([0.12], [0.6]), ([0.04], [])]
    seq = chant.plan_phonemes(_notes(), gap=1.0, respirer=False, durees=d)
    s_ = [x for x in seq if x[0] == 'it/s'][-1]
    assert s_[2] - s_[1] <= 0.16 + 1e-9


def test_repartition_garde_le_temps_des_durees_fixes():
    # p['durees'] = 'repartition' : le temps total des consonnes reste celui des durées fixes, seul le partage suit
    # le modèle (les voyelles des notes brèves ne perdent rien)
    sans = chant.plan_phonemes(_notes(), gap=1.0, respirer=False)
    d = durees.Durees([([0.03, 0.09, 0.03], []), ([0.12], [0.05]), ([0.04], [])])
    d.repartir = True
    seq = chant.plan_phonemes(_notes(), gap=1.0, respirer=False, durees=d)
    def voyelles(q):
        return [(p, round(a, 9), round(b, 9)) for p, a, b in q if p in ('it/a', 'it/u', 'it/i')]
    assert voyelles(seq) == voyelles(sans)
    s, t, r = seq[0:3]
    assert r[2] - s[1] == pytest.approx(sans[2][2] - sans[0][1])          # même temps d'attaque au total
    assert (t[2] - t[1]) == pytest.approx(3 * (s[2] - s[1]))                # partagé comme le modèle


@pytest.mark.voix
def test_modele_de_duree_d_une_vraie_voix():
    voix = sorted(chant.banques())
    if not voix:
        pytest.skip('aucune voix DiffSinger installée (outil/voix, hors git : licence LUNAI)')
    bank = chant.Banque(voix[0], threads=1)
    d = durees.durees_consonnes(bank, _notes())
    assert [len(a) for a, _ in d] == [3, 1, 1] and [len(f) for _, f in d] == [0, 1, 0]
    assert all(0.01 < x <= durees.CONSONNE_MAX for a, f in d for x in a + f)
    seq = chant.plan_phonemes(_notes(), gap=1.0, respirer=False, durees=d)
    assert next(a for p, a, _ in seq if p == 'it/u') == 2.0
