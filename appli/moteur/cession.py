"""Rendre la main pendant les longs calculs (site public : le moteur tourne dans un Worker, en tâches coopératives).

Sur le site, une lecture est une tâche coopérative de Pyodide : tant qu'elle ne rend pas la main, le Worker ne répond
plus aux requêtes de la page (progression, liste des projets…). Les boucles longues du moteur (pages et systèmes du
lecteur vectoriel, images des pages, recherche des parties…) appellent donc `cede()` à chaque pas. Hors du site
(appli locale, bancs), rien n'est installé et `cede()` ne fait rien. Sur le site, la vraie cession
(navigateur/py/site_web.cede) n'est faite qu'au plus toutes les PAS secondes : un appel fréquent ne coûte presque rien.
"""
import time

PAS = 0.1  # secondes de calcul au plus entre deux cessions (quand les pas sont assez fins)
_CEDE = [None]
_DERNIERE = [0.0]


def installe(f):
    """f() rend la main (None : plus de cession)."""
    _CEDE[0] = f
    _DERNIERE[0] = time.monotonic()


def cede():
    f = _CEDE[0]
    if f is None:
        return
    t = time.monotonic()
    if t - _DERNIERE[0] < PAS:
        return
    f()
    _DERNIERE[0] = time.monotonic()


class LectureArretee(BaseException):
    """La partition en cours de lecture vient d'être supprimée. Pas une Exception : les « au pire, on garde ce qu'on a »
    du moteur ne doivent pas la rattraper."""


class GenerationArretee(BaseException):
    """La génération des pistes vient d'être annulée (api.annule_generation) ; pas une Exception, comme LectureArretee."""


ARRET = [None]  # f() lève LectureArretee si la lecture en cours doit s'arrêter ; posé par api.lance_lecture


def verifie():
    """À appeler seulement depuis une lecture (une requête de la page peut passer pendant qu'elle cède la main)."""
    if ARRET[0] is not None:
        ARRET[0]()


def actif():
    return _CEDE[0] is not None


_ENVELOPPES = set()


def enveloppe(classe, nom):
    """Fait céder la méthode `nom` de `classe` (code d'une bibliothèque, music21…) à chaque appel, une fois pour
    toutes. Seulement quand la cession est installée (site) : ailleurs, la bibliothèque reste intacte. Le résultat
    ne change pas : l'enveloppe cède puis appelle la méthode d'origine."""
    if not actif() or (classe, nom) in _ENVELOPPES:
        return
    _ENVELOPPES.add((classe, nom))
    f = getattr(classe, nom)

    def g(*a, **k):
        cede()
        return f(*a, **k)

    g.__name__, g.__doc__, g.__wrapped__ = f.__name__, f.__doc__, f
    setattr(classe, nom, g)
