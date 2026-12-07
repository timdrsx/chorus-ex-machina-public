"""Choix du fournisseur d'onnxruntime (chantier H) : carte graphique par DirectML si elle est disponible, sinon
processeur, avec retour au processeur si la carte échoue (à la création de la session ou pendant un calcul).

Mesuré sur le portable Snapdragon X Elite (GPU Adreno X1-85, onnxruntime-windowsml ARM64, essais/acceleration.py) :
mêmes sorties que le processeur à la tolérance numérique près (modèle acoustique : mel log ±2e-5 en moyenne, contre
±0,5 d'un tirage du hasard à l'autre ; vocodeur : onde à 1e-4 près en relatif ; PP-OCR : même décodage). Le hasard
des modèles (RandomNormalLike...) reste calculé sur le processeur : mêmes tirages qu'avec le processeur seul.

CHORUS_ACCELERATEUR = auto (défaut : la carte si onnxruntime la propose) | cpu (processeur seul) | dml (la carte).
CHORUS_CARTE_MODELES : rôles des modèles envoyés sur la carte (défaut MODELES : aucun), séparés par des virgules.
Rien ne change sur une machine dont l'onnxruntime n'a que le processeur (Ryzen x64, futur onnxruntime-web).
"""
import os
import sys

import onnxruntime as ort

DML = 'DmlExecutionProvider'
CPU = 'CPUExecutionProvider'


# Rôles des modèles qui vont sur la carte (chant.session : 'acoustique', 'vocodeur' ; ocr_paroles : 'ppocr').
# Aucun par défaut. Un processus seul y gagne (acoustique 5,5 s contre 21 à 27 s, PP-OCR 1,8 s contre 9 s), mais la
# synthèse répartit ses phrases sur tous les cœurs et la carte, partagée, devient le goulot : 12 processus avec
# l'acoustique sur la carte rendent une partie de messe en 253 s, contre 195 s au processeur seul (chantier H). Le
# processus qui attend la carte occupe d'ailleurs son cœur. Utile seulement si les cœurs sont pris par autre chose :
# CHORUS_CARTE_MODELES=acoustique.
MODELES = ()


def modeles():
    m = os.environ.get('CHORUS_CARTE_MODELES')
    return MODELES if m is None else tuple(x.strip() for x in m.split(',') if x.strip())


def mode():
    m = os.environ.get('CHORUS_ACCELERATEUR', 'auto').strip().lower()
    return m if m in ('auto', 'cpu', 'dml') else 'auto'


def carte():
    """La carte graphique sera-t-elle demandée pour les sessions créées ensuite ?"""
    return mode() != 'cpu' and DML in ort.get_available_providers()


def _session(chemin, so, providers):
    return ort.InferenceSession(str(chemin), so, providers=providers)


class Session:
    """Session onnxruntime sur la carte (DirectML), qui repasse d'elle-même sur le processeur si la carte échoue.
    Même interface que ort.InferenceSession pour ce qu'en fait le moteur (run, get_inputs...)."""

    def __init__(self, chemin, so_cpu, s):
        self.chemin, self.so_cpu, self.s = chemin, so_cpu, s

    def __getattr__(self, nom):
        return getattr(self.s, nom)

    def run(self, noms, feed, options=None):
        if DML in self.s.get_providers()[:1]:
            # les options d'appel du moteur (chant.RUN : rendre la mémoire de l'arène « cpu:0 ») ne valent que pour
            # le processeur ; DirectML les refuse (pas d'arène processeur enregistrée)
            options = None
        try:
            return self.s.run(noms, feed, options)
        except Exception as e:  # noqa: BLE001 — la carte a échoué : processeur pour la suite
            if CPU in self.s.get_providers()[:1]:
                raise
            print(f'accelerateur : la carte a échoué ({type(e).__name__}: {str(e)[:200]}), retour au processeur',
                  file=sys.stderr, flush=True)
            self.s = _session(self.chemin, self.so_cpu(), [CPU])
            return self.s.run(noms, feed, options)


def session(chemin, options=None, role=None):
    """Session sur la carte si carte() et que le rôle du modèle est dans modeles(), sinon (ou si la carte refuse
    le modèle) sur le processeur. options : fonction qui renvoie de nouvelles ort.SessionOptions (fils, réglages),
    appelée pour chaque essai."""
    options = options or ort.SessionOptions
    if carte() and role in modeles():
        so = options()
        so.enable_mem_pattern = False  # exigé par DirectML
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        try:
            return Session(chemin, options, _session(chemin, so, [DML, CPU]))
        except Exception as e:  # noqa: BLE001
            print(f'accelerateur : carte refusée pour {chemin} ({type(e).__name__}), processeur',
                  file=sys.stderr, flush=True)
    return _session(chemin, options(), [CPU])
