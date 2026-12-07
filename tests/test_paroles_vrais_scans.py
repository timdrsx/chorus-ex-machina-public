"""Paroles des vrais scans (chantier G). Tout est fabriqué ici (pages PDF, images) : aucune partition n'est
nécessaire."""
import os
import sys
from pathlib import Path

import numpy as np

# la copie cassée par tests/outils/mutations.py (CHORUS_APPLI) si elle est donnée, sinon appli/
sys.path.insert(0, os.environ.get('CHORUS_APPLI') or str(Path(__file__).resolve().parents[1] / 'appli'))
from moteur import texte_pdf  # noqa: E402


def _page(scan, invisible):
    """Page A4 : une image de page entière (scan) ou rien, et une ligne de texte visible ou invisible."""
    import pymupdf
    doc = pymupdf.open()
    pg = doc.new_page(width=595, height=842)
    if scan:
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 60, 84), False)
        pix.set_rect(pix.irect, (255,))
        pg.insert_image(pg.rect, pixmap=pix)
    pg.insert_text((100, 400), 'Ky - ri - e e - le - i - son', fontsize=12, render_mode=3 if invisible else 0)
    return doc, pg


def test_couche_ocr_d_un_scan_n_est_pas_des_paroles():
    doc, pg = _page(scan=True, invisible=True)
    assert texte_pdf.page_scannee(pg)
    assert texte_pdf.syllabes_page(pg)  # le texte est bien là...
    assert texte_pdf.syllabes_exactes(pg) == []  # ... mais ce n'est pas un texte exact


def test_texte_visible_ou_pdf_numerique_garde():
    doc, pg = _page(scan=True, invisible=False)
    assert [s['t'] for s in texte_pdf.syllabes_exactes(pg)][:2] == ['Ky', 'ri']
    # PDF converti en contours avec texte invisible cherchable : ce n'est pas un scan, le texte est exact
    doc, pg = _page(scan=False, invisible=True)
    assert not texte_pdf.page_scannee(pg)
    assert [s['t'] for s in texte_pdf.syllabes_exactes(pg)][:2] == ['Ky', 'ri']


# --- bandes de paroles serrées (place_paroles.bandes, recoupe) ----------------------------------------------------

def _zone(lignes):
    """Page blanche avec une portée (bas à y = 60, interligne 16) et, dessous, des lignes de « lettres » : (y0, part des
    pavés noircis). Une ligne fait 27 pixels (1,7 interligne, comme une ligne de paroles avec ses jambages) : deux
    rangées de pavés de 13 pixels liées par une ligne d'encre décalée, pour qu'aucun trait vertical n'ait la hauteur
    d'une hampe."""
    from PIL import Image
    a = np.full((240, 400), 255, np.uint8)
    for y0, part in lignes:
        for k, x in enumerate(range(10, 380, 9)):
            if k % round(1 / part) == 0 or part >= 0.6:
                a[y0:y0 + 13, x:x + 6] = 0
                a[y0 + 13, x + 6:x + 9] = 0
                a[y0 + 14:y0 + 27, x:x + 6] = 0
    return Image.fromarray(a), {'interligne': 16.0, 'portees': [(0, 60, 0, 400)], 'lignes': {}}


def test_deux_couplets_serres_font_deux_bandes():
    from moteur import place_paroles as P
    page, g = _zone([(72, 0.7), (102, 0.7)])  # 3 lignes de pixels vides seulement entre les deux couplets
    b = P.bandes(page, g).get(0, [])
    assert len(b) == 2 and b[0][1] <= 101 <= b[1][0]


def test_ligne_collee_aux_notes_retrouvee():
    from moteur import place_paroles as P
    # encre clairsemée des notes sous la portée, collée à une ligne de paroles dense
    page, g = _zone([(72, 0.2), (99, 0.7)])
    b = P.bandes(page, g).get(0, [])
    assert any(abs(y0 - 99) <= 2 and abs(y1 - 126) <= 2 for y0, y1 in b)


def test_une_ligne_ordinaire_reste_entiere():
    from moteur import place_paroles as P
    page, g = _zone([(72, 0.7)])
    assert P.bandes(page, g).get(0) == [(72, 99)]



def test_hampes_serrees_ne_deplacent_pas_la_bande():
    """Hampes serrées (croches d'un chœur) qui descendent jusqu'aux paroles : sans les retirer, leur encre dépasse le
    creux de la recoupe et la bande remonte jusqu'à la portée."""
    from PIL import Image
    from moteur import place_paroles as P
    il = 20
    a = np.full((400, 1000), 255, np.uint8)
    for k in range(5):
        a[50 + k * il, 50:950] = 0
    for x in range(60, 940, 10):  # une hampe tous les 10 pixels, jusque dans la ligne de paroles
        a[130:190, x:x + 3] = 0
    for x in range(100, 880, 30):  # « lettres » entre y = 180 et 200
        a[180:200, x:x + 18] = 0
    b = P.bandes(Image.fromarray(a), {'interligne': float(il), 'portees': [(50.0, 130.0, 50.0, 950.0)], 'lignes': {}})
    assert len(b.get(0, [])) == 1 and 175 <= b[0][0][0] <= 182
