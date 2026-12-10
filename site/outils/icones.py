"""Icônes PNG du site public (manifeste PWA), tirées de appli/web/icone.svg avec PyMuPDF.
Lancer depuis la racine : .venv/Scripts/python.exe -X utf8 site/outils/icones.py
Écrit site/web/icone-192.png, icone-512.png et icone-masquable-512.png (fond plein, dessin dans la zone sûre)."""
import re
from pathlib import Path

import pymupdf as fitz

SVG = Path('appli/web/icone.svg').read_text(encoding='utf-8')
SORTIE = Path('site/web')


def rend(svg, taille, nom):
    doc = fitz.open(stream=svg.encode('utf-8'), filetype='svg')
    page = doc[0]
    pix = page.get_pixmap(matrix=fitz.Matrix(taille / page.rect.width, taille / page.rect.height), alpha=True)
    pix.save(SORTIE / nom)
    print(nom, pix.width, pix.height)


rend(SVG, 192, 'icone-192.png')
rend(SVG, 512, 'icone-512.png')
interieur = re.search(r'<svg[^>]*>(.*)</svg>', SVG, re.S).group(1)
interieur = re.sub(r'<rect[^>]*/>', '', interieur, count=1)
masquable = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1100 1100"><rect width="1100" height="1100" fill="#14213D"/>'
             f'<g transform="translate(165 165) scale(0.7)">{interieur}</g></svg>')
rend(masquable, 512, 'icone-masquable-512.png')
