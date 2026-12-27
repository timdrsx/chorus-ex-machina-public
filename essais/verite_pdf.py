"""Vérité des bancs lue par une autre révision du moteur que celle qu'on mesure (apres_fusion.py --verite=<appli>).

La vérité des faux scans est la lecture de leur PDF par notre propre lecteur, celle des notes répétées passe par
`lignes.py` : un chantier qui les améliore déplace la vérité, et le chiffre des scans recule sans que la lecture des
scans ait changé (rapports 25 et 34). CHORUS_VERITE=<dossier appli d'une révision d'avant> garde l'ancienne vérité : un
recul qui disparaît alors vient de la vérité, un recul qui reste vient de la lecture.
"""
import importlib
import importlib.util
import os
import sys
from pathlib import Path


def module(nom, defaut=None):
    """Module `nom` du moteur qui fait la vérité, chargé sous le paquet « moteur_verite » : celui de CHORUS_VERITE, sinon
    de `defaut` (dossier appli) ; sans l'un ni l'autre, celui du moteur mesuré."""
    appli = os.environ.get('CHORUS_VERITE') or defaut
    if not appli:
        return importlib.import_module(f'moteur.{nom}')
    if 'moteur_verite' not in sys.modules:
        d = Path(appli) / 'moteur'
        spec = importlib.util.spec_from_file_location('moteur_verite', d / '__init__.py',
                                                      submodule_search_locations=[str(d)])
        sys.modules['moteur_verite'] = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sys.modules['moteur_verite'])
    return importlib.import_module(f'moteur_verite.{nom}')


def lire(pdf):
    """Modèle de référence d'un PDF numérique."""
    return module('vectoriel').lire_modele(pdf)
