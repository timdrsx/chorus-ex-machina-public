"""Éditions chorales américaines (Finale) : l'étendue des voix gravée avant la musique
(« Ranges: ») n'est pas de la musique, et les pupitres sont écrits au-dessus des portées (« SA », « TB », puis « S », « A »,
« T », « B » quand le chœur passe de deux portées à quatre), le piano sous une accolade sans nom."""
from fractions import Fraction as F

import graveur as G
import pytest
from graveur import Mesure, Note as N
from moteur import lignes


def _voix(*accords, mots=True):
    return [[N(tuple(a.split()), F(1), paroles={1: ('la', 'single')} if mots else {}) for a in accords]]


PIANO = [_voix('G4 D5', 'A4', 'G4 D5', 'A4', mots=False), _voix('G2', 'D3', 'G2', 'D3', mots=False)]
SA, TB = _voix('D4', 'E4 C5', 'F4 D5', 'E4 C5'), _voix('D3', 'E3 C4', 'F3 A3', 'E3 C4')


def _ranges(valeur=1, texte='Ranges:', n=2):
    return G.Systeme([0], [Mesure([[[N((h,), F(valeur)) for h in x]]]) for x in (('C4', 'A5', 'G5')[:n], ('B3', 'D5', 'C5')[:n])],
                     tessiture=texte)


def _piece(*avant, noms=('SA', 'TB', '', '')):
    """Piano seul, puis chœur sur deux portées, puis sur quatre, puis sur deux sans rien d'écrit."""
    portees = [G.Portee('', c) for c in 'GFGFGGFF']
    quatre = [_voix('D5', 'E5', 'F5', 'E5'), _voix('F4', 'G4', 'A4', 'G4'), _voix('D4', 'C4', 'D4', 'C4'), _voix('D3', 'C3', 'D3', 'C3')]
    return G.Partition(portees, list(avant) + [
        G.Systeme([0, 1], [Mesure(PIANO)] * 2, accolade=(0, 1)),
        G.Systeme([2, 3, 0, 1], [Mesure([SA, TB] + PIANO)] * 2, accolade=(2, 3), noms_dessus=noms),
        G.Systeme([4, 5, 6, 7, 0, 1], [Mesure(quatre + PIANO)] * 2, accolade=(4, 5), noms_dessus=('S', 'A', 'T', 'B', '', '')),
        G.Systeme([2, 3, 0, 1], [Mesure([SA, TB] + PIANO)] * 2, accolade=(2, 3), noms_dessus=noms)])


def test_choeur_nomme_au_dessus_des_portees(lire):
    part = _piece(_ranges())
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert [p['nom'] for p in m['portees'][2:]] == ['S/A', 'T/B', 'Soprano', 'Alto', 'Ténor', 'Basse']
    s = lignes.structure_auto(m)
    assert [x['chante'] for x in s] == [False] * 2 + [True] * 6
    # deux notes sur une même hampe : deux pupitres ; et une seule piste par pupitre d'un bout à l'autre
    pistes = lignes.toutes(m, s)
    assert list(pistes) == ['Soprano', 'Alto', 'Ténor', 'Basse']
    au = {nom: [e['pitch'] for e in x['evts'] if e['pitch'] is not None][:4] for nom, x in pistes.items()}
    assert au == {'Soprano': [62, 72, 74, 72], 'Alto': [62, 64, 65, 64], 'Ténor': [50, 60, 57, 60], 'Basse': [50, 52, 53, 52]}


@pytest.mark.parametrize('valeur, texte', [(1, 'Ranges:'), (1, 'Soprano'), (4, 'Ranges:'), (4, 'Ambitus')])
def test_les_tessitures_ne_sont_pas_des_notes(lire, valeur, texte):
    part = _piece(_ranges(valeur, texte))
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert m['tetes_vues'] == sum(len(p['notes']) for p in m['portees'])


@pytest.mark.parametrize('valeur, texte, n', [(4, 'Intro', 2), (1, 'Intonation', 3)])
def test_une_intonation_reste_de_la_musique(lire, valeur, texte, n):
    """Portée seule avant le chœur, sans chiffrage : des rondes sans le mot « Ranges », ou plus de deux notes."""
    m = lire(_piece(_ranges(valeur, texte, n)))
    assert m['tetes_vues'] == 2 * n + sum(len(x) for x in G.attendu(_piece())['notes'].values())


@pytest.mark.parametrize('noms', [('A', '', '', ''), ('A', 'A', '', ''), ('B', 'A', '', '')])
def test_une_lettre_au_dessus_n_est_pas_toujours_un_pupitre(lire, noms):
    """Accord « A », repère, syllabe : rien n'est nommé, et le chœur sur deux portées d'accords reste S/A et T/B."""
    part = _piece(noms=noms)
    part.systemes = [part.systemes[1]]
    m = lire(part)
    assert all(p['nom'].startswith('Portée') for p in m['portees'])
    assert list(lignes.toutes(m, lignes.structure_auto(m))) == ['Soprano', 'Alto', 'Ténor', 'Basse']


def test_noms_dans_la_marge_deux_portees_puis_quatre(lire):
    """« SA » et « TB » puis « S », « A », « T », « B » à gauche des portées : « S » n'est pas la portée « SA »."""
    part = _piece()
    part.systemes[0].etiquettes = False
    for sy, noms in zip(part.systemes[1:], (('SA', 'TB', '', ''), ('S', 'A', 'T', 'B', '', ''), ('SA', 'TB', '', ''))):
        sy.noms_dessus, sy.noms = (), noms
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert [p['nom'] for p in m['portees'][2:]] == ['SA', 'TB', 'S', 'A', 'T', 'B']


def test_etiquette_a_moitie_ecrite_garde_sa_portee(lire):
    """« S. A. » puis « S. » sans aucune portée « A. » : c'est la même portée."""
    part = _piece()
    part.systemes = part.systemes[1:2] + part.systemes[3:]
    part.systemes.append(G.Systeme([2, 0, 1], [Mesure([SA] + PIANO)], accolade=(1, 2), noms=('S.', '', '')))
    for sy in part.systemes[:2]:
        sy.noms_dessus, sy.noms = (), ('S. A.', 'T. B.', '', '')
    m = lire(part)
    assert [p['nom'] for p in m['portees']] == ['S. A.', 'T. B.', 'Portée 3', 'Portée 4']
    assert len(m['portees'][0]['notes']) == 5 * 7
