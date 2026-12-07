"""Pour un chant de la campagne : score de chaque enregistrement contre chaque ligne lue."""
import json
import sys
from pathlib import Path

import numpy as np

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import campagne as C  # noqa: E402
import verif_audio as V  # noqa: E402
from moteur import lecture, lignes  # noqa: E402

res = json.load(open(ICI / 'campagne_resultats.json', encoding='utf-8'))
liste = json.load(open(ICI / 'echantillon' / 'campagne.json', encoding='utf-8'))
for nom in sys.argv[1:]:
    r = next(x for x in res if x['nom'].startswith(nom))
    d = ICI / 'campagne_travail' / f"{liste.index(r['pdf']):03d}"
    part = lecture.lire(d / 'omr' / 'lu.musicxml', d)
    L = lignes.toutes(part, lignes.structure_auto(part))
    print('==', r['nom'], [(p['nom'], p['cle']) for p in part['portees']])
    for k, v in L.items():
        ps = [e['pitch'] for e in v['evts'] if e['pitch']]
        print(f'   ligne {k:22s} {len(ps):4d} notes  médiane {int(np.median(ps)) if ps else 0}')
    for f in sorted(Path(r['pdf']).parent.iterdir()):
        if f.suffix.lower() not in C.AUDIO or not C.pupitre_audio(f.stem):
            continue
        n = V.notes_audio(V.yin(V.charge(f)))
        sc = '  '.join(f'{k[:10]}:{V.score(L[k]["evts"], n)[0]:.0%}' for k in L)
        print(f'   {f.name[:34]:34s} médiane {int(np.median(n)) if n else 0:3d}  {sc}')
