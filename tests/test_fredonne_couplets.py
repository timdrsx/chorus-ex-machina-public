"""Chantier O : « bouche fermée » et vocalises (fredonne.py), couplets superposés sans reprise (couplets.py)."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N
from moteur import couplets, fredonne, lignes, paroles


def note(t, pitch, paroles_=None, mesure=None):
    return {'t': F(t), 'dur': F(1), 'pitch': pitch, 'voix': '1', 'accord': 1, 'paroles': dict(paroles_ or {}),
            'po': False, 'mesure': mesure or 1 + int(t) // 4, 'passage': 1}


def syl(texte, s='single'):
    return {'texte': texte, 'syl': s}


def portee(notes, textes=()):
    return {'nom': 'Soprano', 'cle': 'G', 'armure': 0, 'notes': notes, 'silences': [], 'instrument': '',
            'textes': list(textes)}


def partition(portees, n_mesures=2):
    return {'titre': 't', 'mesures': [{'n': i + 1, 'num': str(i + 1), 'orig': i, 'passage': 1, 'debut': F(4 * i),
                                       'duree': F(4), 'ts': [4, 4]} for i in range(n_mesures)],
            'portees': portees, 'tempos': [], 'indications': [], 'alertes': []}


# --- indications --------------------------------------------------------------------------------------------------

def test_indications_reconnues():
    for t in ('Bouche fermée', 'à bouche fermée', 'b.f.', 'Humming', 'hum', 'mmm', 'Summen', 'a bocca chiusa'):
        assert fredonne.mode_texte(t) == 'm', t
    for t in ('A.T.B. B.F. (bouche fermée)', 'Choeur facultatif, b.f.', 'S. & T. en B.F.'):
        assert fredonne.mode_texte(t, phrase=True) == 'm', t
    assert fredonne.mode_texte('S. & A. en "Ou"', phrase=True) == 'u'
    # lu par la reconnaissance de caractères d'un scan : lettres perdues ou collées
    for t in ('ouchefermée', 'oucheermée', 'ouchefr ée', '1Bouchefermée'):
        assert fredonne.mode_texte(t, flou=True, phrase=True) == 'm', t


def test_paroles_ordinaires_pas_prises_pour_une_indication():
    for t in ('ma bouche', 'fermée', 'on a', 'en avant', 'Hum-', 'humble', 'bouchée'):
        assert fredonne.mode_texte(t, flou=True, phrase=True) is None, t


def test_bouche_fermee_jusqu_a_la_prochaine_parole():
    p = portee([note(t, 60) for t in range(4)] + [note(4, 62, {1: syl('la')}), note(5, 64)],
               textes=[{'t': F(0), 'texte': 'Bouche fermée'}])
    fredonne.applique(partition([p]))
    assert [n.get('fredonne') for n in p['notes']] == ['m'] * 4 + [None, None]


def test_indication_ecrite_en_paroles_retiree():
    p = portee([note(0, 60, {1: syl('Bou', 'begin')}), note(1, 62, {1: syl('che', 'end')}),
                note(2, 64, {1: syl('fer', 'begin')}), note(3, 65, {1: syl('mée', 'end')}), note(4, 67)])
    fredonne.applique(partition([p]))
    assert all(not n['paroles'] for n in p['notes'])
    assert [n.get('fredonne') for n in p['notes']] == ['m'] * 5


def test_vocalise_ah():
    p = portee([note(0, 60, {1: syl('Ah')}), note(1, 62), note(2, 64), note(3, 65, {1: syl('glo', 'begin')})])
    fredonne.applique(partition([p]))
    assert [n.get('fredonne') for n in p['notes']] == [None, 'a', 'a', None]
    # « ou- » début de mot (« ou-vert ») n'est pas une vocalise
    q = portee([note(0, 60, {1: syl('ou', 'begin')}), note(1, 62), note(2, 64, {1: syl('vert', 'end')})])
    fredonne.applique(partition([q]))
    assert not any(n.get('fredonne') for n in q['notes'])


def test_ligne_fredonnee_sans_emprunt_et_rechantee():
    chant = portee([note(t, 60) for t in range(4)], textes=[{'t': F(0), 'texte': 'b.f.'}])
    soliste = portee([note(t, 70, {1: syl(s)}) for t, s in enumerate(('a', 'b', 'c', 'd'))])
    fredonne.applique(partition([chant, soliste]))
    evts = lignes.construit(chant, 1, emprunt=soliste['notes'])[0]
    # quatre attaques de la même hauteur : chacune rechantée, aucune parole empruntée à la soliste
    assert [(e.get('texte'), e.get('fredonne')) for e in evts] == [(None, 'm')] * 4


def test_fredonnement_chante_le_son_regle():
    evts = [{'t': F(0), 'dur': F(1), 'pitch': 60, 'fredonne': 'm'},
            {'t': F(1), 'dur': F(1), 'pitch': 62, 'fredonne': 'u'}]
    out, _ = paroles.Prononciation({'langues': ['fr']}).ligne(evts)
    assert out[0][0] == list(fredonne.SONS['m'][0]) and out[1][0] == list(fredonne.SONS['u'][0])


def test_bouche_fermee_lue_dans_un_pdf(lire):
    m1 = Mesure([[[N(('C5',), F(1), annotations=((0.0, 7.5, 'Bouche fermée', 'helv', 10.0),)), N(('D5',), F(1)),
                   N(('E5',), F(2))]]])
    m2 = Mesure([[[N(('F5',), F(2), paroles={1: ('la', 'single')}), N(('G5',), F(2))]]])
    part = G.Partition([G.Portee('Soprano', 'G')], [G.Systeme([0], [m1, m2])])
    m = lire(part)
    assert [n.get('fredonne') for n in m['portees'][0]['notes']] == ['m', 'm', 'm', None, None]


# --- couplets superposés --------------------------------------------------------------------------------------------

def _cantique():
    """Mesure 1 : refrain (couplet 1 seul) ; mesures 2-3 : trois couplets superposés."""
    notes = [note(t, 60 + t, {1: syl(f'r{t}')}) for t in range(4)]
    for t in range(4, 12):
        notes.append(note(t, 60 + t, {k: syl(f'c{k}{t}') for k in (1, 2, 3)}))
    return partition([portee(notes)], n_mesures=3)


def test_passage_a_couplets_trouve():
    assert couplets.passages(_cantique()) == [{'de': 1, 'a': 2, 'n': 3, 'duree': F(8)}]


def test_passage_chante_une_fois_par_couplet():
    d = couplets.deroule(_cantique())
    assert [m['passage'] for m in d['mesures']] == [1, 1, 1, 2, 2, 3, 3]
    st = lignes.structure_auto(d)
    textes = [e['texte'] for e in lignes.toutes(d, st)['Soprano']['evts'] if e.get('texte')]
    assert textes[:4] == ['r0', 'r1', 'r2', 'r3']
    assert textes[4:] == [f'c{k}{t}' for k in (1, 2, 3) for t in range(4, 12)]


def test_reprises_developpees_non_touchees():
    p = _cantique()
    p['mesures'][2]['passage'] = 2
    assert couplets.passages(p) == []
