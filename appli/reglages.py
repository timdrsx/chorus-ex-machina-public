"""Réglages propres à une machine (appli/reglages_locaux.txt, hors git), lus par serveur.py au lancement."""
import os


def reglages_locaux(fichier):
    """Réglages propres à cette machine (fichier hors git, facultatif) : une ligne NOM=valeur par variable
    d'environnement, # pour un commentaire. Exemple : CHORUS_LECTURE_IA=mixte. Une variable déjà définie
    au lancement l'emporte. Seule l'appli les lit : les bancs d'essai n'en dépendent pas."""
    if not fichier.exists():
        return {}
    lus = {}
    for ligne in fichier.read_text(encoding='utf-8-sig').splitlines():
        ligne = ligne.split('#', 1)[0].strip()
        if '=' in ligne:
            nom, valeur = (x.strip() for x in ligne.split('=', 1))
            if nom:
                lus[nom] = valeur
                os.environ.setdefault(nom, valeur)
    return lus
