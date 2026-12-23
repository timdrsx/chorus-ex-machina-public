"""PDF « partition puis parties séparées » : les pages de chaque voix, à la suite, ne se chantent pas une seconde fois."""
from fractions import Fraction as F

import graveur as G
import pymupdf
import pytest
from graveur import Mesure, Note as N

from moteur import vectoriel

DESSUS = [('C5', 'D5'), ('E5', 'F5')]
BASSE = [('C3', 'G3'), ('A3', 'F3')]
MOTS = [('ky', 'ri'), ('e', 'lé')]


def _voix(hauteurs, mots):
    return [[N((h,), F(2), paroles={1: (t, 'single')}) for h, t in zip(hs, ts)] for hs, ts in zip(hauteurs, mots)]


def _partition(voix, noms):
    mesures = [Mesure([[v[i]] for v in voix]) for i in range(len(voix[0]))]
    return G.Partition([G.Portee(nom, cle) for nom, cle in noms], [G.Systeme(list(range(len(voix))), mesures)])


@pytest.fixture
def lit_pages(tmp_path):
    """Grave chaque partition sur sa page, les réunit en un PDF et le lit."""
    def _lit(*parts):
        doc = pymupdf.open()
        for i, p in enumerate(parts):
            f = tmp_path / f'{i}.pdf'
            G.grave(p, f)
            doc.insert_pdf(pymupdf.open(f))
        doc.save(tmp_path / 'tout.pdf')
        return vectoriel.lire_modele(str(tmp_path / 'tout.pdf'))
    return _lit


S, B = ('Soprano', 'G'), ('Basse', 'F')


def _choeur():
    return _partition([_voix(DESSUS, MOTS), _voix(BASSE, MOTS)], [S, B])


def test_parties_separees_ne_se_chantent_pas(lit_pages):
    m = lit_pages(_choeur(), _partition([_voix(DESSUS, MOTS)], [S]), _partition([_voix(BASSE, MOTS)], [B]))
    assert len(m['mesures']) == 2
    assert [[n['pitch'] for n in p['notes']] for p in m['portees']] == [[72, 74, 76, 77], [48, 55, 57, 53]]


def test_couplet_a_une_voix_se_chante(lit_pages):
    """Un second couplet confié au soprano seul, même mélodie mais autres paroles : il reste."""
    m = lit_pages(_choeur(), _partition([_voix(DESSUS, [('chris', 'te'), ('é', 'lé')])], [S]))
    assert len(m['mesures']) == 4


def test_reprise_a_toutes_les_voix_se_chante(lit_pages):
    assert len(lit_pages(_choeur(), _choeur())['mesures']) == 4


def test_suite_differente_se_chante(lit_pages):
    m = lit_pages(_choeur(), _partition([_voix([('G4', 'A4'), ('B4', 'C5')], MOTS)], [S]))
    assert len(m['mesures']) == 4
