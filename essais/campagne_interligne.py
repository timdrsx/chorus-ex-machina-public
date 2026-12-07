"""Campagne audio avant / après la nouvelle mesure d'interligne (nettoyage.interligne), sur les scans du jeu de
réglage dont le traitement change (compare_interligne.json) et qui ont des enregistrements."""
import json
import os
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import campagne as C  # noqa: E402
import compare_interligne as CI  # noqa: E402
import jeux  # noqa: E402
from moteur import nettoyage as N  # noqa: E402

nouvelle = N.interligne
O = json.load(open(ICI / 'compare_interligne.json', encoding='utf-8'))
fs = sorted({o['f'] for o in O if o['fa'] != o['fn'] and not jeux.controle(o['f'])
             and any(x.lower().endswith(C.AUDIO) for x in os.listdir(os.path.dirname(o['f'])))})
sortie = ICI / 'campagne_interligne.json'
tous = json.load(open(sortie, encoding='utf-8')) if sortie.exists() else {}
for i, f in enumerate(fs):
    for nom, fn in (('avant', CI.ancienne), ('apres', nouvelle)):
        cle = f'{nom}|{f}'
        if cle in tous:
            continue
        N.interligne = fn
        d = ICI / 'campagne_travail' / f'il{i:02d}{nom}'
        d.mkdir(parents=True, exist_ok=True)
        tous[cle] = C.un_chant(f, d)
        json.dump(tous, open(sortie, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    v = {nom: ' '.join(f"{x['pupitre'][:3]} {x['score']:.0%}" for x in tous[f'{nom}|{f}'].get('voix', []) if 'score' in x)
         or tous[f'{nom}|{f}'].get('erreur', '?')[:50] for nom in ('avant', 'apres')}
    print(f"[{i + 1}/{len(fs)}] {Path(f).stem[:35]:35s} avant: {v['avant']}  |  après: {v['apres']}", flush=True)
