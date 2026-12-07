"""Chantier L (cause 3 b de l'inventaire d'un scan) : deux notes de même hauteur sans syllabe ne sont collées en
une note tenue que si une liaison de prolongation est écrite. Le lecteur vectoriel note l'arrivée d'une liaison
(clé « liee »), `lignes.py` la tient, et une note répétée sans liaison est rechantée."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N
from moteur import lignes


def _evts(m):
    return lignes.toutes(m, lignes.structure_auto(m))


def test_liaison_de_prolongation_lue_et_tenue(lire):
    m1 = Mesure([[[N(('G4',), F(1)), N(('A4',), F(1), liaison=True), N(('A4',), F(1)), N(('B4',), F(1))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1])])
    m = lire(part)
    notes = sorted(m['portees'][0]['notes'], key=lambda n: F(n['t']))
    assert [bool(n.get('liee')) for n in notes] == [False, False, True, False]
    (L,) = _evts(m).values()
    assert [(F(e['t']), F(e['dur']), e['pitch']) for e in L['evts'] if e['pitch']] == [
        (F(0), F(1), 67), (F(1), F(2), 69), (F(3), F(1), 71)]


def test_notes_repetees_sans_liaison_rechantees(lire):
    m1 = Mesure([[[N(('G4',), F(1)), N(('A4',), F(1)), N(('A4',), F(1)), N(('A4',), F(1))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1])])
    m = lire(part)
    assert not any(n.get('liee') for n in m['portees'][0]['notes'])
    (L,) = _evts(m).values()
    assert [(F(e['t']), e['pitch']) for e in L['evts'] if e['pitch']] == [(F(0), 67), (F(1), 69), (F(2), 69),
                                                                         (F(3), 69)]


def test_liaison_reecrite_pour_l_edition(tmp_path, lire):
    # partition lue d'un PDF -> MusicXML de base de l'édition (musicxml_portees) -> relue : la liaison survit
    from moteur import lecture
    m1 = Mesure([[[N(('G4',), F(1)), N(('A4',), F(1), liaison=True), N(('A4',), F(1)), N(('A4',), F(1))]]])
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1])])
    m = lire(part)
    lignes.musicxml_portees(m, tmp_path / 'p.musicxml')
    r = lecture.lire(tmp_path / 'p.musicxml', tmp_path / 'lu', reprises=False)
    assert sorted((F(n['t']), F(n['dur']), n['pitch']) for n in r['portees'][0]['notes']) == [
        (F(0), F(1), 67), (F(1), F(2), 69), (F(3), F(1), 69)]
