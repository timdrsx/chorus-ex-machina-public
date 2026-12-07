"""Lit un scan avec la reconnaissance optique et compare à la vérité (MusicXML de référence) si fournie.

Usage : python -X utf8 essais/test_omr.py scan.pdf dossier_travail [reference.musicxml]
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'appli'))
from moteur import lecture  # noqa: E402

t = time.time()
travail = Path(sys.argv[2])
travail.mkdir(parents=True, exist_ok=True)
r = lecture.lire(sys.argv[1], travail, progres=lambda m: print(f'{time.time() - t:6.0f}s {m}', flush=True))
print(f'lu en {time.time() - t:.0f} s : {len(r["mesures"])} mesures, portées', [p['nom'] for p in r['portees']])
for a in r['alertes'][:15]:
    print('  !', a)
if len(sys.argv) > 3:
    # comparaison mesure par mesure (une mesure en trop ou en moins ne fausse pas toute la suite)
    ref = lecture.lire(sys.argv[3], travail)

    def par_mesure(part, p):
        debut = {m['n']: m['debut'] for m in part['mesures']}
        out = {}
        for n in p['notes']:
            k = n['mesure']
            out.setdefault(k, {'n': set(), 'l': set()})
            out[k]['n'].add((n['t'] - debut[k], n['pitch'], n['dur']))
            ly = n['paroles'].get(1, {}).get('texte', '').lower().strip('-,.;!?')
            if ly:
                out[k]['l'].add((n['t'] - debut[k], ly))
        return out
    print(f'{"pupitre":10s} {"notes justes":>14s} {"en trop":>8s} {"syllabes justes":>16s}')
    for p, q in zip(r['portees'], ref['portees']):
        A, B = par_mesure(r, p), par_mesure(ref, q)
        tot_n = sum(len(v['n']) for v in B.values()); tot_l = sum(len(v['l']) for v in B.values())
        ok_n = ok_l = trop = 0
        for k, v in B.items():
            cands = [A.get(j) for j in range(k - 3, k + 4) if A.get(j)]
            best = max(cands, key=lambda c: len(c['n'] & v['n']), default={'n': set(), 'l': set()})
            ok_n += len(best['n'] & v['n']); ok_l += len(best['l'] & v['l']); trop += len(best['n'] - v['n'])
        print(f'{q["nom"]:10s} {ok_n:5d}/{tot_n:<5d} {ok_n / max(1, tot_n):4.0%} {trop:8d} {ok_l:6d}/{tot_l:<5d} {ok_l / max(1, tot_l):4.0%}')
