"""Vocabulaire des paroles de la base (PDF numériques), par jeu et par langue devinée, pour comparer espeak-ng
natif et espeak-ng compilé en WASM mot à mot. Seuls des comptes globaux sont publiés pour le contrôle.

  .venv/Scripts/python.exe -X utf8 navigateur/faisabilite/mots_paroles.py livraisons/04/mots.json
"""
import json
import os
import sys

for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(v, '1')
sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
sys.path.insert(0, 'navigateur/faisabilite')
from jeux import jeu  # noqa: E402
from moteur import paroles, vectoriel as V  # noqa: E402
import lecture_empreinte as L  # noqa: E402


def mots(x):
    try:
        m = V.lire_modele(x['f'])
    except Exception:  # noqa: BLE001
        return x['f'], {}
    if not m:
        return x['f'], {}
    phrases = []
    for p in m['portees']:
        par_couplet = {}
        for n in p['notes']:
            for c, s in n['paroles'].items():
                par_couplet.setdefault(c, []).append(s)
        for syls in par_couplet.values():
            cur, w = [], ''
            for s in syls:
                w += paroles.nettoie_syllabe(s['texte'])
                if s.get('syl') in ('end', 'single', None):
                    if w:
                        cur.append(w)
                    w = ''
            phrases.append(cur)
    if not phrases:
        return x['f'], {}
    langue = paroles.devine_langues(phrases)[0]
    return x['f'], {langue: sorted({w for ph in phrases for w in ph})}


if __name__ == '__main__':
    from concurrent.futures import ProcessPoolExecutor
    out = {'reglage': {}, 'controle': {}}
    n = int(os.environ.get('PROCESSUS', '3'))  # 0 : dans ce processus, un PDF après l'autre (affiché)
    with ProcessPoolExecutor(max(n, 1)) as ex:
        suite = ex.map(mots, L.fichiers(), chunksize=4) if n else map(mots, L.fichiers())
        for f, d in suite:
            if not n:
                print(f, flush=True)
            for lg, ws in d.items():
                out[jeu(f)].setdefault(lg, set()).update(ws)
    out = {j: {lg: sorted(ws) for lg, ws in d.items()} for j, d in out.items()}
    json.dump(out, open(sys.argv[1], 'w', encoding='utf-8'), ensure_ascii=False)
    for j, d in out.items():
        print(j, {lg: len(ws) for lg, ws in d.items()})
