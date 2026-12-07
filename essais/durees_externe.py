"""Réglage externe : mesures dont la durée lue diffère de la source (contenu juste, suite décalée).

Usage : JEU_EXTERNE=ext_reglage python -X utf8 essais/durees_externe.py <id> [...]
"""
import os
import sys
from fractions import Fraction as F
from pathlib import Path

if os.environ.get('JEU_EXTERNE', 'b1') in ('b1', 'ext_logiciels_ctrl'):
    sys.exit('jeu de contrôle pur (B1, ext_logiciels_ctrl) : on ne le diagnostique pas (JEU_EXTERNE=ext_reglage ou ext_logiciels)')
sys.path.insert(0, str(Path(__file__).resolve().parent))
import banc_externe as B  # noqa: E402

jeu = {e['id']: e for e in B.jeu()}
for i in sys.argv[1:]:
    e = jeu[i]
    from moteur import vectoriel
    ref, lu = B.verite(e), vectoriel.lire_modele(str(B.RACINE / e['pdf']))
    mr = [m for m in ref['mesures'] if m.get('passage', 1) == 1]
    ml = [m for m in lu['mesures'] if m.get('passage', 1) == 1]
    print(i, len(mr), 'mesures source,', len(ml), 'lues')
    for k, (a, b) in enumerate(zip(mr, ml)):
        if F(a['duree']) != F(b['duree']) or a.get('ts') != b.get('ts'):
            print(f'  rang {k} source n{a.get("num")} {a.get("ts")} {a["duree"]}  lu n{b["n"]} p{b["page"]} {b["ts"]} {b["duree"]}')
