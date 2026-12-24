"""Deux mots chantés sur une même note (« te‿es-pan-te ») : dans le PDF, le petit arc est un dessin et le texte n'a
qu'une espace ; aucune des deux syllabes ne doit se perdre."""
from fractions import Fraction as F

import graveur as G
import pytest
from graveur import Mesure, Note as N
from moteur import langue
from moteur import paroles as P

UNE = [G.Portee('Soprano', 'G')]


def _lues(lire, *textes):
    """Paroles lues, une par note : chaque texte est gravé d'un bloc, centré sous sa noire (« - » final = tiret)."""
    notes = [N(('C5',), F(1), paroles={1: (t.rstrip('-'), 'begin' if t.endswith('-') else 'single')}) for t in textes]
    mesures = [Mesure([[notes[i:i + 4]]]) for i in range(0, len(notes), 4)]
    m = lire(G.Partition(UNE, [G.Systeme([0], mesures)]))
    return [(n['paroles'][1]['texte'], n['paroles'][1]['syl']) if 1 in n['paroles'] else None
            for n in sorted(m['portees'][0]['notes'], key=lambda n: n['t'])]


@pytest.mark.parametrize('textes,attendu', [
    # mot seul puis début de mot : la note porte les deux et le mot continue
    (('na-', 'da', 'te es-', 'pan-', 'te', 'Quien', 'a', 'Dios'), {2: ('te‿es', 'begin'), 3: ('pan', 'middle')}),
    # fin de mot puis début de mot, puis fin de mot et mot seul
    (('la', 'gloi-', 're im-', 'mor-', 'tel-', 'le', 'du', 'ciel'), {2: ('re‿im', 'middle'), 3: ('mor', 'middle')}),
    (('chant', 'de', 'ter-', 're et', 'des', 'cieux', 'pour', 'nous'), {3: ('re‿et', 'end'), 4: ('des', 'single')}),
])
def test_deux_mots_sur_une_note(lire, textes, attendu):
    lues = _lues(lire, *textes)
    assert None not in lues
    assert {i: lues[i] for i in attendu} == attendu


@pytest.mark.parametrize('textes', [
    ('nous', 'il te', 'des', 'cieux', 'chant', 'de', 'ter-', 're'),   # consonne contre consonne
    ('nous', 'A. O', 'des', 'cieux', 'chant', 'de', 'ter-', 're'),       # étiquette d'assemblée, phrase finie
])
def test_pas_d_elision_sans_voyelles_qui_se_touchent(lire, textes):
    assert not any(x and '‿' in x[0] for x in _lues(lire, *textes))


def test_un_mot_imprime_deux_fois_ne_se_chante_pas_deux_fois(lire):
    # « mière » corrigé par-dessus « miere », puis « et » : le doublon ne rejoint pas « et »
    notes = [N(('C5',), F(1), paroles={1: (t, 'single')}) for t in ('la', 'mie', 'et', 'nous')]
    notes[1].annotations = ((0.45, 7.2, 'mia', 'helv', 10.0),)
    lues = [n['paroles'][1]['texte'] for n in lire(G.Partition(UNE, [G.Systeme([0], [Mesure([[notes]])])]))
            ['portees'][0]['notes']]
    assert not any('‿' in x for x in lues), lues


def test_un_texte_serre_ne_se_colle_pas(lire):
    # psaume : plus de mots que de notes, plusieurs mots perdus de suite
    assert not any(x and '‿' in x[0] for x in _lues(lire, 'il a eu une amie et', 'il a une idee a offrir', 'il', 'a'))


def _api(langue, *syls):
    evts = [{'pitch': 60, 'texte': t, 'syl': s, 'langue': langue} for t, s in syls]
    return ' '.join(r['api'] for r in P.Prononciation({'langues': [langue]}).ligne(evts)[1])


def test_le_e_muet_s_elide_en_francais():
    assert _api('fr', ('gloi', 'begin'), ('re‿im', 'middle'), ('mor', 'middle'), ('tel', 'end')).startswith('ɡlwa | rim |')
    assert _api('fr', ('ter', 'begin'), ('re‿et', 'end')) == 'tɛ | re'
    # pas devant un h écrit, et un seul mot garde son « e »
    assert 'ə' in _api('fr', ('gran', 'begin'), ('de‿haie', 'end'))
    assert _api('fr', ('ter', 'begin'), ('re', 'end')) == 'tɛ | rə'


def test_les_deux_voyelles_se_chantent_en_espagnol():
    assert _api('es', ('te‿es', 'begin'), ('pan', 'middle'), ('te', 'end')) == 'tees | pan | te'


def test_la_langue_se_decide_sur_le_mot_principal():
    evts = [{'pitch': 60, 'texte': t, 'syl': s} for t, s in
            (('te‿es', 'begin'), ('pan', 'middle'), ('te', 'end'), ('ter', 'begin'), ('re‿et', 'end'))]
    assert [m['mot'] for m in langue.mots_ligne(evts)] == ['espante', 'terre']
