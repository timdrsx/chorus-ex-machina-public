"""Recalcule les scores de la campagne (après une amélioration du contrôle audio) sans refaire la lecture.

Usage : python -X utf8 essais/recalcule.py essais/campagne_resultats.json
"""
import json
import re
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import campagne as C  # noqa: E402
import verif_audio as V  # noqa: E402
from moteur import lecture, lignes, texte_pdf  # noqa: E402

res = json.load(open(sys.argv[1], encoding='utf-8'))
liste = json.load(open(ICI / 'echantillon' / 'campagne.json', encoding='utf-8'))
for r in res:
    i = liste.index(r['pdf'])
    d = ICI / 'campagne_travail' / f'{i:03d}'
    lu = d / 'omr' / 'lu.musicxml'
    bruts = sorted((d / 'omr').glob('essai*/*.mxl'))
    try:
        if bruts:  # la reconnaissance est faite : on refait seulement le regroupement et les réparations
            lecture.regroupe_parties(bruts[0], lu)
            texte_pdf.pose_paroles(r['pdf'], lu)
            part = lecture.nettoie_noms_omr(lecture.lire(lu, d))
        else:
            part = lecture.lire(r['pdf'], d)
            r.pop('erreur', None)
            r['source'] = part['source']
    except Exception as e:  # noqa: BLE001
        r['erreur'] = f'{type(e).__name__}: {e}'
        print(f"{r['nom'][:38]:38s} ERREUR {r['erreur'][:60]}")
        continue
    if not r.get('voix'):
        r['voix'] = [{'audio': f.name, 'pupitre': C.pupitre_audio(f.stem)} for f in sorted(Path(r['pdf']).parent.iterdir())
                     if f.suffix.lower() in C.AUDIO and C.pupitre_audio(f.stem)]
    L = lignes.toutes(part, lignes.structure_auto(part))
    lignes_txt = []
    for v in r.get('voix', []):
        if 'audio' not in v or 'pupitre' not in v:
            continue
        f = Path(r['pdf']).parent / v['audio']
        notes = V.notes_audio(V.yin(V.charge(f)))
        cand = [k for k in L if re.search(C.PUPITRES[v['pupitre']], k.lower())] or list(L)
        sc = {k: V.score(L[k]['evts'], notes)[0] for k in cand}
        if not sc:
            continue
        k = max(sc, key=sc.get)
        h = V.score(C.melange(L[k]['evts']), notes)[0]
        v.update(score=round(sc[k], 3), hasard=round(h, 3), ligne=k)
        lignes_txt.append(f"{v['pupitre'][:3]} {sc[k]:4.0%} ({h:3.0%})")
    r['structure'] = [(s['nom'], [(p['nom'], p['divisions']) for p in lignes.pupitres_de(s)])
                      for s in lignes.structure_auto(part) if s['chante']]
    print(f"{r['nom'][:38]:38s} {r.get('source', '')[:22]:22s} {r.get('lecture_s', '-'):>4}s  " + ' | '.join(lignes_txt))
json.dump(res, open(sys.argv[1], 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
