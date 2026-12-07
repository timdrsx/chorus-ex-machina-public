"""Classe les PDF d'un dossier : scan ou vectoriel, logiciel, polices musicales, nombre de pages.

Usage : python -X utf8 essais/inventaire.py "base" essais/inventaire.json
"""
import json
import sys
from collections import Counter
from pathlib import Path

import pymupdf

MUSIQUE = {'Leland': 'MuseScore 4', 'Bravura': 'Dorico/MuseScore', 'Emmentaler': 'MuseScore 3', 'MScore': 'MuseScore 2',
           'Maestro': 'Finale', 'Petrucci': 'Finale', 'Opus': 'Sibelius', 'Helsinki': 'Sibelius', 'Reprise': 'Sibelius',
           'Inkpen': 'Sibelius', 'Emmentaler-': 'LilyPond', 'feta': 'LilyPond', 'Sonata': 'Sonata', 'Jazz': 'Finale',
           'Finale': 'Finale', 'Engraver': 'Finale', 'Broadway': 'Finale', 'Musescore': 'MuseScore'}
out = []
for f in sorted(Path(sys.argv[1]).rglob('*')):
    if f.suffix.lower() != '.pdf':
        continue
    try:
        d = pymupdf.open(str(f))
    except Exception as e:  # noqa: BLE001
        out.append({'f': str(f), 'err': str(e)})
        continue
    p = d[0]
    fonts = sorted({x[3].split('+')[-1] for pg in list(d)[:2] for x in pg.get_fonts()})
    imgs = p.get_images()
    nd = len(p.get_drawings())
    txt = len(p.get_text().strip())
    logiciel = d.metadata.get('creator', '') + ' / ' + d.metadata.get('producer', '')
    mus = next((v for k, v in MUSIQUE.items() if any(k.lower() in x.lower() for x in fonts)), None)
    if imgs and nd < 50 and not mus:
        genre = 'scan'
    elif mus:
        genre = 'vectoriel:' + mus
    elif nd >= 50:
        genre = 'vectoriel:autre'
    else:
        genre = 'texte/inconnu'
    w, h = p.rect.width, p.rect.height
    dpi = None
    if imgs:
        xref = imgs[0][0]
        try:
            info = d.extract_image(xref)
            dpi = round(info['width'] / (w / 72))
        except Exception:  # noqa: BLE001
            pass
    out.append({'f': str(f), 'pages': len(d), 'genre': genre, 'fonts': fonts[:8], 'logiciel': logiciel.strip(' /'),
                'dpi': dpi, 'texte': txt})
json.dump(out, open(sys.argv[2], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print(Counter(x.get('genre') for x in out))
print(Counter(x.get('pages') for x in out).most_common(8))
print('dpi des scans', Counter((x['dpi'] // 50 * 50) if x.get('dpi') else None for x in out if x.get('genre') == 'scan'))
print(Counter(x.get('logiciel', '')[:40] for x in out).most_common(15))
