"""Rendu Python natif d'un projet du banc, une ligne à la fois (un seul processus), pour comparer au navigateur.

Variantes :
  python      : l'appli telle quelle (chant.py, modèles d'origine, bruit tiré par onnxruntime) ; deux passes
                (python, python2) donnent l'écart naturel d'un rendu à l'autre ;
  meme_bruit  : le moteur du prototype (py/synthese_web.py) sur onnxruntime processeur : modèles du prototype
                (sans hasard, poids float16) et bruit tiré par numpy avec la graine donnée, le même que le
                navigateur avec la même graine.

  .venv/Scripts/python.exe -X utf8 navigateur/essais/rendu_python.py <projet> <variante> [graine] [fils] [nom]
Écrit livraisons/04/synthese/<projet>/<nom ou variante>/ : <ligne>.npy (audio brut de chaque ligne), journal.json.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, 'appli')
sys.path.insert(0, 'navigateur/py')
import synthese_web as S  # noqa: E402

SORTIE = Path('livraisons/04/synthese')


def nom_fichier(ligne):
    return ''.join(c if c.isalnum() or c in ' -_()' else '_' for c in ligne)


def ecrit(dossier, res, extra):
    dossier.mkdir(parents=True, exist_ok=True)
    for nom, audio in res['stems'].items():
        np.save(dossier / f'{nom_fichier(nom)}.npy', audio.astype(np.float32))
    (dossier / 'journal.json').write_text(json.dumps({**res['journal'], **extra}, ensure_ascii=False),
                                          encoding='utf-8')


if __name__ == '__main__':
    ident, variante = sys.argv[1], sys.argv[2]
    graine = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    fils = int(sys.argv[4]) if len(sys.argv) > 4 else 3
    nom = sys.argv[5] if len(sys.argv) > 5 else variante
    if variante == 'meme_bruit':
        S.installe(S.MoteurNatif(fils=fils), graine)
    from moteur import projet  # noqa: E402
    projet.RACINE = Path('livraisons/04/projets').resolve()
    P = projet.Projet(ident)
    res = S.synthese(P, fils)
    ecrit(SORTIE / ident / nom, res, {'variante': variante, 'graine': graine, 'fils': fils})
    print(ident, nom, res['journal']['secondes'], 's pour', res['journal']['secondes_pistes'], 's de pistes',
          flush=True)
