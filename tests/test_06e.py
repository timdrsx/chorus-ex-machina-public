"""Chantier 06e : règles du lecteur de PDF tirées du jeu de réglage externe (PDMX), chacune sur une petite partition
gravée dont la vérité est connue."""
from fractions import Fraction as F


import graveur as G
from graveur import Mesure, Note as N

from test_06d import hauteurs  # noqa: F401


def test_chiffrage_au_milieu_d_une_mesure_sur_toutes_les_portees(lire):
    # en cours de morceau, MuseScore grave un changement de chiffrage au milieu d'une mesure, sur toutes les portées,
    # sans barre (barre invisible de la source) : deux temps en 4/4, puis une levée en 6/8
    S = G.Silence
    m1 = Mesure([[[N(('C5',), F(4))]], [[N(('A4',), F(4))]]])
    m2 = Mesure([[[N(('D5',), F(1)), N(('E5',), F(1))]], [[S(F(2))]]], sans_barre_fin=True)
    m3 = Mesure([[[N(('F5',), F(1)), S(F(1, 2))]], [[N(('C5',), F(1)), S(F(1, 2))]]], chiffrage=(6, 8))
    m4 = Mesure([[[N(('G5',), F(1), points=1), N(('A5',), F(1), points=1)]],
                 [[N(('B4',), F(1), points=1), N(('C5',), F(1), points=1)]]])
    part = G.Partition([G.Portee('Soprano'), G.Portee('Alto')], [G.Systeme([0, 1], [m1, m2, m3, m4])])
    m = lire(part)
    assert [x['ts'] for x in m['mesures']] == [[4, 4], [4, 4], [6, 8], [6, 8]], [x['ts'] for x in m['mesures']]
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_etiquette_en_double_ne_contredit_pas_l_ordre(lire):
    # mêmes portées qu'au premier système, mais le chantre est abrégé « T » comme le ténor : une étiquette portée par
    # deux portées du système ne désigne aucune des deux, les portées gardent leur ordre
    def mes(c, s, t):
        return Mesure([[[N((c,), F(4))]], [[N((s,), F(4))]], [[N((t,), F(4))]]])
    s1 = G.Systeme([0, 1, 2], [mes('C5', 'E5', 'G3'), mes('D5', 'F5', 'A3')], noms=('Cantor', 'Soprano', 'Tenor'))
    s2 = G.Systeme([0, 1, 2], [mes('E5', 'G5', 'B3'), mes('F5', 'A5', 'C4')], noms=('T', 'S', 'T'))
    part = G.Partition([G.Portee('Cantor'), G.Portee('Soprano'), G.Portee('Tenor', 'F')], [s1, s2])
    m = lire(part)
    assert [p['nom'] for p in m['portees']] == ['Cantor', 'Soprano', 'Tenor'], [p['nom'] for p in m['portees']]
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_mesures_libres_sans_chiffrage_avec_deux_voix_au_meme_rythme(lire):
    # musique sans chiffrage gravé (Kyrie) : mesures longues et irrégulières ; la portée S./A. porte deux voix au même
    # rythme, tantôt en accords sur une hampe, tantôt en voix séparées (hampes opposées), le ténor une ligne dont les
    # hampes changent de sens ; toutes font la même durée : c'est la durée de la mesure
    def sa(hs, ha, ds, accords):
        v1, v2 = [], []
        for h, b, d, acc in zip(hs, ha, ds, accords):
            if acc:
                v1.append(N((h, b), d, hampe='haut'))
                v2.append(N((b,), d, trace=False))
            else:
                v1.append(N((h,), d, hampe='haut'))
                v2.append(N((b,), d, hampe='bas'))
        return [v1, v2]

    def ligne(hs, ds):
        return [[N((h,), d, hampe='bas' if h >= 'D3' else 'haut') for h, d in zip(hs, ds)]]
    d1 = [F(1), F(1), F(1), F(2), F(1), F(1)]
    d2 = [F(1), F(2), F(1), F(1)]
    m1 = Mesure([sa(('C5', 'D5', 'E5', 'F5', 'E5', 'D5'), ('A4', 'B4', 'C5', 'D5', 'C5', 'B4'), d1,
                    (True, True, False, False, True, False)),
                 ligne(('F3', 'G3', 'A3', 'B3', 'A3', 'G3'), d1)])
    m2 = Mesure([sa(('C5', 'D5', 'E5', 'C5'), ('A4', 'B4', 'C5', 'A4'), d2, (False, True, False, True)),
                 ligne(('F3', 'D4', 'A3', 'F3'), d2)])
    part = G.Partition([G.Portee('S. A.'), G.Portee('T.', 'F')], [G.Systeme([0, 1], [m1, m2])], chiffrage=None)
    m = lire(part)
    assert [x['duree'] for x in m['mesures']] == [7, 5], [x['duree'] for x in m['mesures']]
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))
