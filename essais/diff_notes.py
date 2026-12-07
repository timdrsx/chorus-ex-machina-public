"""Différences de notes lues entre deux moteurs, sur toute la base (PDF numériques).

`eval_vect.py` ne voit que les durées (fiabilité) : une hauteur qui change ne s'y voit pas. Ce banc lit chaque PDF
avec deux moteurs et liste les notes (instant, hauteur, durée) qui diffèrent, portée par portée. Le détail n'est
montré que pour le réglage ; le contrôle n'est donné qu'en totaux.

Usage (depuis la racine) :
  python -X utf8 essais/diff_notes.py lis <étiquette> [<dossier appli>]   -> livraisons/notes_<étiquette>.json
  python -X utf8 essais/diff_notes.py compare <avant> <après>
Moteur d'une autre révision : git archive <rév> appli | tar -x -C <dossier>, puis passer <dossier>/appli.
"""
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'essais'))
from jeux import jeu  # noqa: E402


def _lis(args):
    f, appli = args
    sys.path.insert(0, appli)
    from moteur import vectoriel as V
    try:
        m = V.lire_modele(f)
    except Exception as ex:  # noqa: BLE001
        return f, {'erreur': f'{type(ex).__name__}: {ex}'[:200]}
    if m is None:
        return f, None
    return f, [[p['nom'], sorted((str(n['t']), n['pitch'], str(n['dur'])) for n in p['notes'])] for p in m['portees']]


def lis(etiquette, appli):
    ev = json.loads((RACINE / 'essais' / 'eval_vect.json').read_text(encoding='utf-8'))
    fichiers = [x['f'] for x in ev if x.get('genre', '').startswith('vectoriel')]
    with ProcessPoolExecutor(int(os.environ.get('NJ', '11'))) as ex:
        res = dict(ex.map(_lis, [(f, appli) for f in fichiers], chunksize=2))
    (RACINE / 'livraisons' / f'notes_{etiquette}.json').write_text(json.dumps(res, ensure_ascii=False),
                                                                   encoding='utf-8')
    print(len(res), 'PDF lus')


def compare(avant, apres):
    a = json.loads((RACINE / 'livraisons' / f'notes_{avant}.json').read_text(encoding='utf-8'))
    b = json.loads((RACINE / 'livraisons' / f'notes_{apres}.json').read_text(encoding='utf-8'))
    for j in ('reglage', 'controle'):
        fs = [f for f in a if jeu(f) == j]
        changes, notes = [], 0
        for f in fs:
            pa, pb = a[f], b.get(f)
            if pa == pb:
                continue
            if not isinstance(pa, list) or not isinstance(pb, list) or len(pa) != len(pb):
                changes.append((f, 'structure', None))
                continue
            for (nom, na), (_, nb) in zip(pa, pb):
                sa, sb = {tuple(x) for x in na}, {tuple(x) for x in nb}
                if sa != sb:
                    notes += len(sa ^ sb)
                    changes.append((f, nom, (sorted(sa - sb)[:6], sorted(sb - sa)[:6], len(sa - sb), len(sb - sa))))
        print(f'{j} : {len(fs)} PDF, {len({c[0] for c in changes})} changés, {notes} notes différentes')
        if j == 'reglage':
            for f, nom, d in changes:
                print('  ', f, '|', nom)
                if d:
                    print('      avant', d[2], d[0])
                    print('      après', d[3], d[1])


if __name__ == '__main__':
    if sys.argv[1] == 'lis':
        lis(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else str(RACINE / 'appli'))
    else:
        compare(sys.argv[2], sys.argv[3])
