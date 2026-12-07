"""Compare la lecture sous Pyodide (lecture_pyodide_*.json) à la lecture native (lecture_natif.json).

  .venv/Scripts/python.exe -X utf8 navigateur/faisabilite/compare_lecture.py [navigateur]
« navigateur » : la lecture dans Chrome (livraisons/04/synthese/lecture/navigateur_*.json, essais/lecture_base.html)
au lieu de la lecture sous Pyodide dans Node. Ne nomme que des fichiers du réglage ; pour le contrôle, seulement des
comptes.
"""
import glob
import json
import sys

MOTIF = 'livraisons/04/synthese/lecture/navigateur_*.json' if sys.argv[1:] == ['navigateur']     else 'livraisons/04/lecture_pyodide_*.json'
# rampes, tempos : depuis le chantier 04b (agogique, tempo écrit). sha_tout n'est pas comparé : il n'est pas stable
# d'une lecture à l'autre, même en natif.
CHAMPS = ('fiab', 'mesures', 'portees', 'perdues', 'hors_chiffrage', 'paroles', 'notes', 'sha_notes', 'rampes',
          'tempos')

nat = {x['f']: x for x in json.load(open('livraisons/04/lecture_natif.json', encoding='utf-8'))}
py = {}
for f in sorted(glob.glob(MOTIF)):
    py.update({x['f']: x for x in json.load(open(f, encoding='utf-8'))})
n98 = lambda d: sum(1 for x in d if (x.get('fiab') or 0) >= 0.98)  # noqa: E731
print(f'{len(py)}/{len(nat)} PDF lus sous Pyodide')
for j in ('reglage', 'controle', None):
    a = [nat[f] for f in py if j is None or nat[f]['jeu'] == j]
    b = [py[f] for f in py if j is None or nat[f]['jeu'] == j]
    memes_notes = sum(1 for f in py if (j is None or nat[f]['jeu'] == j)
                      and nat[f].get('sha_notes') == py[f].get('sha_notes'))
    memes_champs = sum(1 for f in py if (j is None or nat[f]['jeu'] == j)
                       and all(nat[f].get(c) == py[f].get(c) for c in CHAMPS))
    ta, tb = sum(x['secondes'] for x in a), sum(x['secondes'] for x in b)
    print(f"{j or 'tout':9s} {len(b):3d} PDF | ≥98 % natif {n98(a)} Pyodide {n98(b)} | mêmes notes {memes_notes} | "
          f"mêmes chiffres d'eval_vect et mêmes notes {memes_champs} | temps natif {ta:.0f} s, Pyodide {tb:.0f} s (x{tb / max(ta, 1):.1f})")
for f in py:
    if nat[f]['jeu'] != 'reglage':
        continue
    a, b = nat[f], py[f]
    if any(a.get(c) != b.get(c) for c in CHAMPS) or 'erreur' in b or 'erreur_empreinte' in b:
        print('  diffère :', f[18:90], [c for c in CHAMPS if a.get(c) != b.get(c)], a.get('fiab'), '->', b.get('fiab'),
              b.get('erreur', '')[:80], b.get('erreur_empreinte', '')[:80])
