"""Justesse de la lecture par la forme, sur toute la variété de la base : un PDF bien lu grâce à sa police est converti
en PDF sans aucune police (tout en contours) ; le lecteur doit y retrouver les mêmes notes.
Usage : python -X utf8 essais/banc_sans_police.py [nb par jeu]   (écrit essais/sans_police.json)"""
import json
import os
import random
import sys
import tempfile
from pathlib import Path

import pymupdf

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from jeux import jeu  # noqa: E402
from justesse import compare  # noqa: E402
from moteur import vectoriel as V  # noqa: E402

n = int(sys.argv[1]) if len(sys.argv) > 1 else 30
# CHOIX : lecture de référence d'où tirer l'échantillon (par défaut eval_vect.json) ; pour comparer avant / après une
# correction, tirer les deux fois du même fichier, sinon l'échantillon change avec la lecture
ev = [x for x in json.load(open(os.environ.get('CHOIX') or 'essais/eval_vect.json', encoding='utf-8'))
      if (x.get('fiab') or 0) >= 0.98 and x['paroles'] > 0 and x['mesures'] <= 80]
random.seed(1)
random.shuffle(ev)
res = []
for j in ('reglage', 'controle'):
    for x in [y for y in ev if jeu(y['f']) == j][:n]:
        d, out = pymupdf.open(x['f']), pymupdf.open()
        for p in d:
            o = pymupdf.open(stream=p.get_svg_image(text_as_path=True).encode(), filetype='svg')
            out.insert_pdf(pymupdf.open(stream=o.convert_to_pdf(), filetype='pdf'))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
            c = Path(t) / 'c.pdf'
            out.save(c)
            a, b = V.lire_modele(x['f']), V.lire_modele(str(c))
            out.close()
        r = compare(a, b) if b else (0, 0, 0, 0)
        res.append({'f': x['f'], 'jeu': j, 'note': r[0], 'hauteur': r[1], 'n': r[2], 'fiab': V.fiabilite(b) if b else None})
        if j == 'reglage':
            print(f"{r[0]:6.1%} {r[1]:6.1%} {x['f'][-50:]}", flush=True)
        json.dump(res, open('essais/sans_police.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
for j in ('reglage', 'controle'):
    l = [r for r in res if r['jeu'] == j]
    print(j, len(l), 'moyenne note', sum(r['note'] for r in l) / max(1, len(l)),
          'exacts ≥ 99 %', sum(r['note'] >= 0.99 for r in l), 'illisibles', sum(r['fiab'] is None for r in l))
