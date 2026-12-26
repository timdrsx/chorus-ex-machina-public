"""Lettres d'une police sans table de caractères, dans un PDF imprimé par macOS (Quartz) : un bloc de texte par lettre,
une copie de la police par page, les traits d'union dessinés. Un « l » à pied y ressemble plus à un « f » qu'à un « l » :
seuls les mots entiers, et les autres pages, disent que c'est un « l » (rapport 26)."""
import pymupdf
import pytest

from moteur import lettres, texte_pdf


@pytest.fixture
def l_a_pied(monkeypatch):
    """Le dessin du « l » ressemble davantage à un « f », celui du « y » à un « g » (écarts mesurés sur Proxima Nova
    Condensed)."""
    vrai = lettres.Bibliotheque.scores

    def scores(self, d):
        s = dict(vrai(self, d))
        if min(s, key=s.get) in 'lI1' and s.get('l', 9) < 0.3:
            s = {'f': 0.186, 'l': 0.339, 'L': 0.358}
        elif min(s, key=s.get) == 'y':
            s = {'g': 0.406, 'q': 0.486, 'y': 0.541}
        return s
    monkeypatch.setattr(lettres.Bibliotheque, 'scores', scores)


def page_quartz(lignes, par_lettre=True, tirets='traits'):
    """Un document d'une page ; lignes : mots en syllabes (« e-lei-son »), une ligne chacun."""
    doc = pymupdf.open()
    page = doc.new_page()
    police = pymupdf.Font('tiro')
    page.insert_font(fontname='P', fontbuffer=police.buffer)
    for n, mots in enumerate(lignes):
        x, y = 60, 100 + 30 * n
        for mot in mots.split():
            for i, syl in enumerate(mot.split('-')):
                if i:
                    if tirets == 'traits':
                        page.draw_line((x + 5, y - 3), (x + 8, y - 3), width=0.6)
                    x += 14
                for bloc in syl if par_lettre else [syl]:
                    page.insert_text((x, y), bloc, fontname='P', fontsize=12)
                    x += police.text_length(bloc, 12)
            x += 20
    return doc


def lu(*docs):
    """Syllabes de chaque page, une fois les tables de caractères retirées et les pages réunies."""
    tout = pymupdf.open()
    for d in docs:
        tout.insert_pdf(pymupdf.open(stream=d.tobytes()))
    for xref in range(1, tout.xref_length()):
        if tout.xref_get_key(xref, 'ToUnicode')[0] != 'null':
            tout.xref_set_key(xref, 'ToUnicode', 'null')
    tout = pymupdf.open(stream=tout.tobytes())
    assert any(lettres._illisible(c[0]) for t in tout[0].get_texttrace() for c in t['chars'])
    return [[s['t'] for s in sorted(texte_pdf.syllabes_page(p), key=lambda s: (s['y'], s['x']))] for p in tout]


KYRIE = ['Ky-ri-e e-lei-son', 'Chri-ste e-lei-son', 'Ky-ri-e e-lei-son']


def test_l_a_pied_lu_par_les_mots_entiers(l_a_pied):
    assert lu(page_quartz(KYRIE)) == [['Ky', 'ri', 'e', 'e', 'lei', 'son', 'Chri', 'ste', 'e', 'lei', 'son',
                                       'Ky', 'ri', 'e', 'e', 'lei', 'son']]


def test_une_page_profite_des_autres(l_a_pied):
    # « tof-fis » : trop peu de mots pour trancher ; la page du Kyrie, dans une autre copie de la police, le fait
    page = ['A-gnus De-i qui tol-lis pec-ca-ta mun-di']
    assert 'tof' in lu(page_quartz(page))[0]
    assert lu(page_quartz(KYRIE), page_quartz(page))[1] == page[0].replace('-', ' ').split()


def test_lettres_posees_une_par_une_reunies():
    def bloc(t, x, y=10.0):
        return {'size': 10, 'chars': tuple((0xFFFD, ord(c), (x + 5 * i, y), (x + 5 * i, y - 8, x + 5 * i + 5, y + 2))
                                           for i, c in enumerate(t))}

    def textes(*blocs):
        return [''.join(chr(c[1]) for c in t['chars']) for t, _ in lettres._reunit_lettres(blocs)]
    assert textes((bloc('l', 0), 1), (bloc('e', 5), 1), (bloc('i', 10), 1)) == ['lei']
    assert textes((bloc('l', 0), 1), (bloc('e', 9), 1)) == ['l', 'e']  # un blanc
    assert textes((bloc('l', 0), 1), (bloc('e', 5, 20.0), 1)) == ['l', 'e']  # une autre ligne
    assert textes((bloc('l', 0), 1), (bloc('e', 5), 2)) == ['l', 'e']  # une autre police
    assert textes((bloc('son,', 0), 1), (bloc('Il', 20), 1)) == ['son,', 'Il']  # deux syllabes collées


def test_copies_d_une_police():
    class P:
        def __init__(self, dessins):
            self.d = dessins

        def contours(self, g):
            return self.d[g] and [[(self.d[g], 0.0), (1.0, 1.0), (0.0, 1.0)]]
    ouvertes = {1: ('Prox', 1, P({1: .1, 2: .2, 3: .3, 9: None})), 2: ('Prox', 2, P({1: .3, 2: .1, 5: .5})),
                3: ('Autre', 3, P({1: .1, 2: .2, 3: .3})), 4: ('Prox', 4, P({1: .7, 2: .8, 3: .9}))}
    ou, dessins = lettres._memes_polices({1: {1, 2, 3, 9}, 2: {1, 2, 5}, 3: {1, 2, 3}, 4: {1, 2, 3}}, ouvertes)
    assert ou[1, 1] == ou[2, 2] and ou[1, 3] == ou[2, 1]  # mêmes dessins, autres numéros
    assert ou[1, 9][1] is None  # espace
    assert len({ou[1, 1][0], ou[3, 1][0], ou[4, 1][0]}) == 3  # un autre nom, ou d'autres dessins : une autre police
    assert len(dessins[ou[1, 1][0]]) == 4
