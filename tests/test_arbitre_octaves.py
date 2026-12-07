"""Règle « une portée en clé de sol octaviée lue sans le 8 est descendue d'une octave » (`arbitre.descend_octaves`) :
une portée seule (ténors au-dessus des basses), plusieurs portées octaviées de suite (ténors 1 et 2), et des portées
qui sonnent vraiment haut, qui ne bougent pas."""
import os
import sys
from pathlib import Path

APPLI = os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parent.parent / 'appli')
if APPLI not in sys.path:
    sys.path.insert(0, APPLI)

from moteur import arbitre  # noqa: E402


def portee(cle, mediane):
    """Portée de cinq notes autour de `mediane` (médiane exacte)."""
    return {'cle': cle, 'notes': [{'pitch': mediane + d} for d in (-4, -2, 0, 2, 4)]}


def modele(*portees):
    return {'portees': list(portees)}


def hauteurs(p):
    return [n['pitch'] for n in p['notes']]


def test_tenor_octavie_seul_descendu():
    # soprano, alto, ténor lu sans le 8 (sonne 70 au lieu de 58), basse en clé de fa
    m = modele(portee('G', 67), portee('G', 62), portee('G', 70), portee('F', 50))
    m2, descendues = arbitre.descend_octaves(m)
    assert descendues == [2]
    assert m2['portees'][2]['cle'] == 'G8b'
    assert hauteurs(m2['portees'][2]) == [54, 56, 58, 60, 62]
    assert [p['cle'] for p in m2['portees']] == ['G', 'G', 'G8b', 'F']
    assert hauteurs(m['portees'][2]) == [66, 68, 70, 72, 74]  # le modèle d'entrée n'est pas modifié


def test_deux_tenors_octavies_de_suite_descendus_ensemble():
    # soprano, alto, ténors 1 et 2 lus sans le 8 (72 et 67 au lieu de 60 et 55), basse en clé de fa
    m = modele(portee('G', 69), portee('G', 64), portee('G', 72), portee('G', 67), portee('F', 48))
    m2, descendues = arbitre.descend_octaves(m)
    assert descendues == [2, 3]
    assert [p['cle'] for p in m2['portees']] == ['G', 'G', 'G8b', 'G8b', 'F']
    assert hauteurs(m2['portees'][2]) == [56, 58, 60, 62, 64]
    assert hauteurs(m2['portees'][3]) == [51, 53, 55, 57, 59]


def test_trois_portees_octaviees_sous_une_portee_de_soprano():
    # soprano, puis ténor 1, baryton et basse en clé de sol octaviée lus sans le 8, accompagnement en clé de fa
    m = modele(portee('G', 70), portee('G', 76), portee('G', 69), portee('G', 64), portee('F', 50))
    m2, descendues = arbitre.descend_octaves(m)
    assert descendues == [1, 2, 3]
    assert [p['cle'] for p in m2['portees']] == ['G', 'G8b', 'G8b', 'G8b', 'F']


def test_portees_vraiment_aigues_inchangees():
    # chœur sur deux portées (SA en sol, TB en fa), puis main droite (aiguë) et main gauche du piano
    m = modele(portee('G', 65), portee('F', 50), portee('G', 72), portee('F', 48))
    assert arbitre.descend_octaves(m) == (m, [])
    # deux portées de flûtes au-dessus de la basse : descendues, elles resteraient bien au-dessus d'elle
    m = modele(portee('G', 67), portee('F', 50), portee('G', 79), portee('G', 76))
    assert arbitre.descend_octaves(m) == (m, [])
    # deux voix en clé de sol, puis un piano en deux clés de sol en bas de page : rien sous la suite pour la confirmer
    m = modele(portee('G', 65), portee('G', 62), portee('G', 74), portee('G', 69))
    assert arbitre.descend_octaves(m) == (m, [])


def test_suite_qui_ne_se_range_pas_sous_elle_inchangee():
    # deux portées trop hautes, mais descendues elles tomberaient à plus de 10 demi-tons au-dessus de la basse
    m = modele(portee('G', 69), portee('G', 64), portee('G', 75), portee('G', 74), portee('F', 45))
    assert arbitre.descend_octaves(m) == (m, [])


def test_premiere_portee_et_tenor_deja_octavie_inchanges():
    # la première portée n'est jamais descendue ; une portée déjà en clé de sol octaviée non plus
    m = modele(portee('G', 72), portee('G', 62), portee('G8b', 70), portee('F', 50))
    assert arbitre.descend_octaves(m) == (m, [])
