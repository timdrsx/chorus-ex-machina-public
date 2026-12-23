"""Conducteur dont les noms sont abrégés à partir du deuxième système : chaque portée garde son rang, même quand une
abréviation ressemble au nom d'une autre partie (« B. » et « Bb-Klarinette »)."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N

PORTEES = [G.Portee('Bb-Klarinette', 'G'), G.Portee('Sopran', 'G'), G.Portee('Bass', 'F')]


def _systeme(hauteurs, noms=()):
    return G.Systeme([0, 1, 2], [Mesure([[[N((h,), F(4))]] for h in hauteurs])], noms=noms)


def _parties(lire, noms, cles=PORTEES):
    m = lire(G.Partition(cles, [_systeme(('G4', 'C5', 'C3')), _systeme(('A4', 'D5', 'D3'), noms)]))
    return {p['nom']: [n['pitch'] for n in p['notes']] for p in m['portees']}


def test_abreviations_imprevues_gardent_le_rang(lire):
    assert _parties(lire, ('Kl. 1 Bb', 'S.', 'B.')) == {'Bb-Klarinette': [67, 69], 'Sopran': [72, 74], 'Bass': [48, 50]}


def test_un_nom_repete_en_entier_laisse_les_autres_changer(lire):
    """« Sopran » en toutes lettres : les noms ne sont pas abrégés, « Solo » est une nouvelle partie."""
    parties = _parties(lire, ('Solo', 'Sopran', 'Bass'))
    assert parties['Bb-Klarinette'] == [67] and parties['Solo'] == [69]


def test_abreviation_d_une_autre_partie(lire):
    """« S. » à la place de la clarinette : l'ordre des portées a changé, chacune suit son nom."""
    parties = _parties(lire, ('S.', 'Kl.', 'B.'))
    assert parties['Sopran'] == [72, 69]
