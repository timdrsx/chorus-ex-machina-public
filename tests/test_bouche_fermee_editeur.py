"""Case « bouche fermée » de l'éditeur de paroles : fredonne.MARQUE sous chaque note du passage, chantée « m »."""
from test_edition import _edition, _paroles
from test_fredonne_couplets import note, partition, portee, syl

from moteur import fredonne, lecture, lignes, paroles

M = fredonne.MARQUE


def _chante(E, couplet=1):
    part = lecture.lire_musicxml(E.fichier, 'corrigé')
    return [(e['pitch'], e.get('texte') or e.get('fredonne') or '~') for x in
            lignes.toutes(part, lignes.structure_auto(part), couplet).values() for e in x['evts'] if e['pitch']]


def _coche(E, a=1, cibles=((0, '1'),), **kw):
    tete = E.index()['portees'][0][0]['id']
    return E.applique('paroles_passage', tete, cibles=[list(c) for c in cibles], de=0, a=a, **kw)


def test_case_cochee_puis_decochee(tmp_path):
    E = _edition(tmp_path)
    r = _coche(E, couplets={'1': 'texte gardé dans la page'}, fermees=['1'])
    # chaque note du passage, rien au-delà ; l'alto ne change pas
    assert _paroles(E) == [M, M, M, 'reste'] and _paroles(E, voix='2') == ['alto']
    assert r[0]['couplets']['1'] == {'syllabes': 3, 'posees': 3}
    _coche(E, couplets={'1': 'Glo-ri-a'})
    assert _paroles(E) == ['Glo-', 'ri-', 'a', 'reste']


def test_case_posee_aussi_sur_une_autre_voix(tmp_path):
    E = _edition(tmp_path)
    _coche(E, cibles=[(0, '1'), (0, '2')], fermees=['1'])
    assert _paroles(E) == [M, M, M, 'reste'] and _paroles(E, voix='2') == [M]


def test_passage_chante_bouche_fermee_puis_paroles(tmp_path):
    E = _edition(tmp_path)
    _coche(E, fermees=['1'])
    sons = [s for _, s in _chante(E)]
    assert sons.count('m') >= 3 and 'reste' in sons and 'alto' in sons and M not in sons


def test_marque_ne_deborde_pas_sur_la_suite_sans_paroles():
    # trois marques de suite, puis des notes sans paroles : ces notes ne sont pas fredonnées
    p = portee([note(t, 60 + t, {1: syl(M)}) for t in range(3)] + [note(3, 65), note(4, 67)])
    part = partition([p])
    fredonne.applique(part)
    assert [n.get('fredonne') for n in p['notes']] == [None] * 5
    evts = [e for e in lignes.construit(p, 1)[0] if e['pitch']]
    assert [(e.get('texte'), e.get('fredonne')) for e in evts] == [(None, 'm')] * 3 + [(None, None)] * 2
    out, _ = paroles.Prononciation({'langues': ['fr']}).ligne(evts[:3])
    assert [out[i][0] for i in range(3)] == [list(fredonne.SONS['m'][0])] * 3


def test_marque_jamais_reprise_par_une_autre_voix():
    # soprano : « glo » tenu sur trois notes ; l'alto de la même portée fredonne : le mélisme reste un mélisme
    haut = [dict(note(t, 72 + t, {1: syl('glo')} if t == 0 else {}), sens=1) for t in range(3)]
    bas = [dict(note(t, 60 + t, {1: syl(M)}), voix='2', sens=-1) for t in range(3)]
    S, A = lignes.construit(portee(sorted(haut + bas, key=lambda n: n['t'])), 2)
    assert [e.get('texte') or e.get('fredonne') for e in S] == ['glo', None, None]
    assert [e.get('fredonne') for e in A] == ['m'] * 3
    # ni par une portée qui emprunte ses paroles
    seule = lignes.construit(portee([note(t, 60) for t in range(3)]), 1, emprunt=bas)[0]
    assert not any(e.get('texte') or e.get('fredonne') for e in seule)


def test_un_couplet_sur_deux(tmp_path):
    E = _edition(tmp_path)
    _coche(E, couplets={'1': 'Glo-ri-a'}, fermees=['2'])
    assert _paroles(E) == ['Glo-', 'ri-', 'a', 'reste'] and _paroles(E, couplet='2') == [M, M, M, '']
    assert 'm' not in [s for _, s in _chante(E, 1)] and [s for _, s in _chante(E, 2)].count('m') >= 3


def test_marque_disparait_avec_sa_note(tmp_path):
    E = _edition(tmp_path)
    tete = E.index()['portees'][0][0]['id']
    E.applique('paroles', tete, texte=M, couplet='1')
    E.applique('silence', tete)
    assert M not in _paroles(E)


def test_bouche_fermee_lue_montree_dans_l_editeur(tmp_path):
    p = portee([note(t, 60 + t) for t in range(3)] + [note(3, 65, {1: syl('la')})],
               textes=[{'t': 0, 'texte': 'Bouche fermée'}])
    part = dict(partition([p], 1), source='PDF')
    fredonne.applique(part)
    f = tmp_path / 'lu.musicxml'
    lignes.musicxml_portees(part, f)
    assert f.read_text(encoding='utf-8').count(f'<text>{M}</text>') == 3
    relue = lecture.lire_musicxml(f, 'corrigé')
    assert [e.get('texte') or e.get('fredonne') for e in lignes.construit(relue['portees'][0], 1)[0] if e['pitch']] \
        == ['m', 'm', 'm', 'la']
