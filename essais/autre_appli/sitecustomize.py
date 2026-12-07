"""Mesurer une autre révision du moteur sans toucher aux bancs (essais/apres_fusion.py --appli=<dossier>).

Ce dossier est mis en tête de PYTHONPATH avec CHORUS_APPLI=<dossier appli> : Python importe ce fichier au démarrage
(et dans chaque processus fils des bancs parallèles, qui héritent de l'environnement), et le paquet `moteur` est
alors pris dans <dossier appli>/moteur, quel que soit le chemin que le banc a mis dans sys.path.
"""
import importlib.machinery
import os
import sys

_APPLI = os.environ.get('CHORUS_APPLI')


class _MoteurAilleurs:
    @staticmethod
    def find_spec(nom, chemin=None, cible=None):
        if nom != 'moteur':
            return None  # les sous-modules suivent moteur.__path__, donc le dossier choisi
        return importlib.machinery.PathFinder.find_spec(nom, [_APPLI])


if _APPLI:
    sys.meta_path.insert(0, _MoteurAilleurs())
