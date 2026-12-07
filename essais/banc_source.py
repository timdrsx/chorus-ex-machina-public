"""Justesse contre la vérité : PDF lu comparé au fichier MuseScore dont il est issu (ou voisin)."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from justesse import compare  # noqa: E402
from moteur import lecture, vectoriel as V  # noqa: E402

paires = []
for mz in Path('base').rglob('*.mscz'):
    paires += [(p, mz) for p in mz.parent.glob('*.pdf')]
for pdf, mz in paires:
    if not (pdf.exists() and mz.exists()):
        print('absent', pdf, mz)  # (la paire « Nearer » n'est que sur la machine de l'utilisateur)
        continue
    with tempfile.TemporaryDirectory() as t:
        ref = lecture.lire(mz, t, reprises=False)
    m = V.lire_modele(str(pdf))
    if m is None:
        print('illisible', pdf)
        continue
    a, h, na, nb = compare(ref, m)
    print(f'son commun {a:.1%}  attaques {h:.1%}  source {na} lues {nb}  fiab {V.fiabilite(m):.1%}  {pdf.name}')
