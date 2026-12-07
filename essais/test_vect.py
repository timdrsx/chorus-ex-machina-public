"""Lecture vectorielle d'un ou plusieurs PDF : résumé (mesures, fiabilité, portées, alertes)."""
import sys
import time

sys.path.insert(0, 'appli')
from moteur import vectoriel as V  # noqa: E402

for f in sys.argv[1:]:
    t = time.time()
    try:
        m = V.lire_modele(f)
    except Exception as e:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print(f[-45:], 'ERREUR', e)
        continue
    if m is None:
        print(f[-45:], 'illisible en vectoriel')
        continue
    print(f'{f[-45:]:45s} {time.time() - t:4.1f}s  {len(m["mesures"]):3d} mesures  fiabilité {V.fiabilite(m):.0%}  '
          f'{[(p["nom"][:10], p["cle"], len(p["notes"]), sum(1 for n in p["notes"] if n["paroles"])) for p in m["portees"]]}'
          f'  tempos {[round(t["qpm"]) for t in m["tempos"]][:3]}')
    for a in m['alertes'][:4]:
        print('      !', a)
