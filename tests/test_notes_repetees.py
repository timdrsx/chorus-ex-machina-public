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


# --- « ten-ta-tions », « am-bi-tion », « pas-sions » : une seule attaque sur la voyelle tenue --------
def _chante(m, couplet='auto'):
    (L,) = lignes.toutes(m, lignes.structure_auto(m), couplet).values()
    return [(e.get('texte'), F(e['dur'])) for e in L['evts'] if e['pitch']]


def _deux_couplets(liaison='pointillé', arrivee='A4'):
    # couplet 1 : « bi-tion » tenu sur la troisième note ; couplet 2 : une syllabe par note
    return G.Partition([G.Portee('Soprano')], [G.Systeme([0], [Mesure([[[
        N(('G4',), F(1), paroles={1: ('bi', 'begin'), 2: ('la', 'single')}),
        N(('A4',), F(1), paroles={1: ('tion', 'end'), 2: ('nuit', 'single')}, liaison=liaison),
        N((arrivee,), F(1), paroles={2: ('de', 'single')}),
        N(('B4',), F(1), paroles={1: ('se', 'single'), 2: ('tes', 'single')})]]])])])


def test_liaison_en_pointille_tenue_dans_les_couplets_sans_syllabe(tmp_path, lire):
    from moteur import lecture
    m = lire(_deux_couplets())
    lignes.musicxml_portees(m, tmp_path / 'p.musicxml')
    for lu in (m, lecture.lire(tmp_path / 'p.musicxml', tmp_path / 'lu', reprises=False)):  # et après l'éditeur
        assert _chante(lu, 1) == [('bi', 1), ('tion', 2), ('se', 1)]
        assert _chante(lu, 2) == [('la', 1), ('nuit', 1), ('de', 1), ('tes', 1)]


def test_pointille_entre_deux_hauteurs_n_est_pas_une_tenue(lire):
    m = lire(_deux_couplets(arrivee='C5'))
    assert not any(n.get('liee') for n in m['portees'][0]['notes'])
    assert _chante(m, 1) == [('bi', 1), ('tion', 1), (None, 1), ('se', 1)]


def test_syllabe_sous_l_arrivee_d_une_liaison_chantee_au_depart(lire):
    def chant(mot):
        m1 = Mesure([[[N(('G4',), F(1), paroles={1: ('pas', 'begin')}), N(('A4',), F(1), liaison=True),
                       N(('A4',), F(1), paroles={1: (mot, 'end')}), N(('B4',), F(1), paroles={1: ('se', 'single')})]]])
        return _chante(lire(G.Partition([G.Portee('Soprano')], [G.Systeme([0], [m1])])))
    # mot large, qui commence avant le milieu des deux têtes ; mot court, écrit sous la seconde
    assert chant('sionsionsions') == [('pas', 1), ('sionsionsions', 2), ('se', 1)]
    assert chant('my') == [('pas', 1), (None, 1), ('my', 1), ('se', 1)]


def test_depart_deja_sous_le_mot_d_avant():
    # mot d'avant si long qu'il couvre le départ de la liaison : le départ n'est pas vide, la syllabe suivante reste
    from moteur import vectoriel

    def place(avant):
        d = {'t': F(1), 'dur': F(1), 'pitch': 69, 'voix': '1', '_x': 100.0, 'paroles': {}}
        a = {'t': F(2), 'dur': F(1), 'pitch': 69, 'voix': '1', '_x': 140.0, 'liee': True, '_bords': {1: (115.0, avant)},
             'paroles': {1: {'texte': 'sions', 'syl': 'end'}}}
        vectoriel._syllabes_au_depart([d, a])
        return 'depart' if d['paroles'] else 'arrivee'
    assert place(90.0) == 'depart'
    assert place(108.0) == 'arrivee'
