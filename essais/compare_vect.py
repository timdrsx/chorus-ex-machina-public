"""Banc d'essai : lecture vectorielle contre reconnaissance d'image, sur les chants de l'échantillon (scores
par l'enregistrement de chaque pupitre, voir verif_audio.py)."""
import json
import re
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import campagne as C  # noqa: E402
import verif_audio as V  # noqa: E402
from moteur import lignes, vectoriel  # noqa: E402

res = json.load(open(ICI / 'campagne_resultats.json', encoding='utf-8'))
for r in res:
    m = vectoriel.lire_modele(r['pdf']) if r['pdf'].lower().endswith('.pdf') else None
    if m is None:
        continue
    L = lignes.toutes(m, lignes.structure_auto(m))
    txt = []
    for v in r.get('voix', []):
        if 'score' not in v:
            continue
        notes = V.notes_audio(V.yin(V.charge(Path(r['pdf']).parent / v['audio'])))
        cand = [k for k in L if re.search(C.PUPITRES[v['pupitre']], k.lower())] or list(L)
        sc = max((V.score(L[k]['evts'], notes)[0] for k in cand), default=0)
        txt.append(f"{v['pupitre'][:3]} {v['score']:4.0%}→{sc:4.0%}")
    print(f"{r['nom'][:34]:34s} fiab {vectoriel.fiabilite(m):4.0%}  {[s['nom'] for s in lignes.structure_auto(m) if s['chante']]}"
          f"  " + ' | '.join(txt), flush=True)
