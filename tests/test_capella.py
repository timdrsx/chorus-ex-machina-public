"""PDF de capella : signes de sa police que la bibliothèque de formes ne connaît pas, et gravures de musique ancienne
(longue finale, « blanche = ronde pointée », incipit après un verset de plain-chant)."""
from fractions import Fraction as F
from types import SimpleNamespace

import graveur as G
import pymupdf
import pytest
from graveur import Mesure, Note as N

from moteur import formes, vectoriel

# (dessins distincts : un même dessin pour deux caractères, et le PDF les donne tous deux pour le premier)
DESSINS = ('cle_sol', 'cle_sol8p', 'crochet_haut', 'crochet_bas', 'becarre', 'demi_soupir')
SIGNES = {'2': 0xE082, '3': 0xE083, 'C': 0xE05C, '∞': 0xE4E2, '˘': 0xE883, 'ı': 0xE0A4}


def _reconnus(nom_police):
    """Codes rendus pour les signes de capella, écrits dans une police de ce nom."""
    doc = pymupdf.open()
    page = doc.new_page()
    # (rectangles que la bibliothèque ne connaît pas : seul le caractère peut les faire reconnaître)
    police = pymupdf.Font(fontbuffer=G._construit(nom_police, {ord(c): d for c, d in zip(SIGNES, DESSINS)}))
    tw = pymupdf.TextWriter(page.rect)
    for i, c in enumerate(SIGNES):
        tw.append((60 + 40 * i, 112), c, font=police, fontsize=4 * G.SP)
    tw.write_text(page)
    page = pymupdf.open('pdf', doc.tobytes())[0]
    st = SimpleNamespace(sp=G.SP, top=100.0, bottom=100.0 + 4 * G.SP, x0=50.0, x1=400.0)
    cars = [(t['font'], c) for t in page.get_texttrace() for c in t['chars']]
    assert len(cars) == len(SIGNES)
    return [r[0] for r in sorted(formes.reconnait_caracteres(page, cars, [st])[0], key=lambda r: r[1])]


def test_signes_de_la_police_capella():
    assert _reconnus('capella3') == list(SIGNES.values())


def test_les_memes_caracteres_d_une_autre_police_ne_sont_pas_des_signes():
    assert not set(_reconnus('Garamond')) & set(SIGNES.values())


@pytest.fixture
def lit_dessine(tmp_path):
    """Lit une partition gravée après y avoir ajouté des dessins (fonction de la première page)."""
    def _lit(part, dessine):
        f, g = tmp_path / 'a.pdf', tmp_path / 'b.pdf'
        G.grave(part, f)
        doc = pymupdf.open(f)
        dessine(doc[0])
        doc.save(g)
        return vectoriel.lire_modele(str(g))
    return _lit


def _portees(page):
    """Haut de chaque portée de la page."""
    ys = sorted({round(d['rect'].y0, 1) for d in page.get_drawings() if d['rect'].height < 1 and d['rect'].width > 50})
    return ys[::5]


def test_queue_d_une_longue_n_est_pas_une_barre(lit_dessine):
    """Barres entre les portées : la longue finale du dessus, queue montante, finit pendant que la basse chante."""
    part = G.Partition([G.Portee('Discantus'), G.Portee('Bassus', 'F')], [G.Systeme([0, 1], [
        Mesure([[[N(('C5',), F(4)), N(('D5',), F(4))]], [[N(('C3',), F(4)), N(('D3',), F(4))]]]),
        Mesure([[[N(('G4',), F(8), carree=True)]], [[N(('E3',), F(4)), N(('F3',), F(4))]]]),
    ], mensurstrich=True)], chiffrage=(4, 2), chiffrage_signe='c_barre')

    def queue(page):
        tete = next(c for t in page.get_texttrace() for c in t['chars'] if c[0] == G.SMUFL['carree'])
        haut = _portees(page)[0]
        x = tete[2][0] + 420 / G.U * G.SP
        page.draw_line((x, haut - 0.6 * G.SP), (x, tete[2][1] + 0.93 * G.SP), width=0.36)
    m = lit_dessine(part, queue)
    assert [x['duree'] for x in m['mesures']] == [8, 8]


def test_egalite_de_tempo_n_est_pas_une_note(lit_dessine):
    """« blanche = ronde » en petit juste au-dessus de la portée : la ronde ne se chante pas."""
    part = G.Partition([G.Portee('Cantus')], [G.Systeme([0], [
        Mesure([[[N(('C5',), F(1)), N(('D5',), F(1)), N(('E5',), F(1)), N(('F5',), F(1))]]])])])

    def egalite(page):
        y = _portees(page)[0] - 1.1 * G.SP
        for code, nom, dx in ((0xECA3, 'blanche', 0.0), (0xE0A2, 'ronde', 3.5)):
            tw = pymupdf.TextWriter(page.rect)
            tw.append((G.X0 + (10.5 + dx) * G.SP, y), chr(code), font=G.police_annexe('Leland', code, nom),
                      fontsize=3.3 * G.SP)
            tw.write_text(page)
    m = lit_dessine(part, egalite)
    assert [n['pitch'] for n in m['portees'][0]['notes']] == [72, 74, 76, 77]


def _verset_puis_polyphonie(incipit):
    verset = G.Systeme([0], [Mesure([[[N(('A4',), F(4))]]])])
    inc = Mesure([[[N(('E5',), F(4))]], [[N(('C5',), F(4))]]], incipit=incipit)
    m1 = Mesure([[[N(('C5',), F(2)), N(('D5',), F(2))]], [[N(('C3' if incipit else 'E4',), F(4))]]],
                cles=((0, 'G'), (1, 'F' if incipit else 'G')))
    return G.Partition([G.Portee('Cantus'), G.Portee('Bassus')], [verset, G.Systeme([0, 1], [inc, m1])])


def test_incipit_apres_un_verset(lit_dessine):
    """Clés changées et chiffrage regravé sur toutes les portées : ce qui précède est un incipit, pas de la musique."""
    def chiffrages(page):
        cles = [c for t in page.get_texttrace() for c in t['chars'] if c[0] in (G.SMUFL['cle_sol'], G.SMUFL['cle_fa'])]
        x = max(c[2][0] for c in cles)
        for haut in _portees(page)[1:]:
            tw = pymupdf.TextWriter(page.rect)
            tw.append((x + 2.6 * G.SP, haut + 2 * G.SP), chr(G.SMUFL['c_barre']), font=G.police('smufl'), fontsize=4 * G.SP)
            tw.write_text(page)
    m = lit_dessine(_verset_puis_polyphonie(True), chiffrages)
    assert len(m['mesures']) == 2 and 76 not in [n['pitch'] for n in m['portees'][0]['notes']]


def test_coda_qui_regrave_ses_cles_se_chante_en_entier(lire):
    m = lire(_verset_puis_polyphonie(False))
    assert len(m['mesures']) == 3 and 76 in [n['pitch'] for n in m['portees'][0]['notes']]


def test_breve_finale_dure_autant_que_les_autres_mesures(lit_dessine):
    """Mesures de huit temps sous un 2/2 : la brève de la fin les dure aussi, ce n'est pas une récitation."""
    huit = [Mesure([[[N(('G4',), F(4)), N(('A4',), F(4))]]]) for _ in range(3)]
    fin = Mesure([[[N(('G4',), F(8), carree=True)]]])
    part = G.Partition([G.Portee('Soprano', 'G')], [G.Systeme([0], huit + [fin])], chiffrage=(2, 2))
    m = lit_dessine(part, lambda page: None)
    assert [n['dur'] for n in m['portees'][0]['notes']] == [4] * 6 + [8]
