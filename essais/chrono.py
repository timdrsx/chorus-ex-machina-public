"""Durée de lecture vectorielle de chaque PDF numérique (pour trouver un fichier qui s'emballe)."""
import json
import sys
import time

sys.path.insert(0, 'appli')
from moteur import vectoriel as V  # noqa: E402

inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
for x in inv:
    if not x.get('genre', '').startswith('vectoriel') or x['pages'] > 12:
        continue
    t = time.time()
    print(f'... {x["f"][-50:]}', flush=True)
    try:
        V.lire_modele(x['f'])
    except Exception as e:  # noqa: BLE001
        print('   erreur', e)
    if time.time() - t > 3:
        print(f'   LENT {time.time() - t:.0f} s', flush=True)
