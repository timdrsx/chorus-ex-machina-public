"""Lecture complète canonisée d'un PDF (pour chercher ce qui diffère entre natif et Pyodide)."""
import json
import sys

sys.path.insert(0, 'navigateur/faisabilite')
import lecture_empreinte as L  # noqa: E402


def canon_un(f):
    m = L.V.lire_modele(f)
    return json.dumps(L.canon({'mesures': m['mesures'], 'portees': m['portees'], 'tempos': m['tempos'],
                               'alertes': m['alertes']}), sort_keys=True, ensure_ascii=False, indent=0)


if __name__ == '__main__':
    open(sys.argv[2], 'w', encoding='utf-8').write(canon_un(sys.argv[1]))
