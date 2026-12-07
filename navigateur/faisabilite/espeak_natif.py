"""Phonèmes espeak-ng natifs (paroles.espeak_api) de tout le vocabulaire de mots.json, pour comparaison au WASM.

  .venv/Scripts/python.exe -X utf8 navigateur/faisabilite/espeak_natif.py
"""
import json
import sys

sys.path.insert(0, 'appli')
from moteur import paroles  # noqa: E402

mots = json.load(open('livraisons/04/mots.json', encoding='utf-8'))
out = {}
for jeu, d in mots.items():
    for langue, ws in d.items():
        if langue == 'la':
            continue  # le latin passe par des règles, pas par espeak
        out.setdefault(jeu, {})[langue] = {w: list(paroles.espeak_api(w, langue)) for w in ws}
json.dump(out, open('livraisons/04/espeak_natif.json', 'w', encoding='utf-8'), ensure_ascii=False)
print({j: {lg: len(x) for lg, x in d.items()} for j, d in out.items()})
