"""Appli d'une branche lancée à part, pour la faire essayer sans toucher à l'appli principale (port 8642, appli/projets).

- port à part (8643 par défaut) et dossier de projets à part (essais/projets_essai par défaut, hors git) ;
- un scan dont la reconnaissance est en cache (livraisons/G/omr/<nom>, banc_vrais_scans.py) n'est pas relu par
  Audiveris ni homr : seul le reste de la chaîne de l'appli tourne (une lecture prend alors une minute, pas dix) ;
  le cache ne sert qu'au PDF exact dont il vient (même contenu), jamais à un autre fichier ;
- --amorce=nom : crée et lit d'avance le projet de ce scan (--amorce=nom).

    python -X utf8 essais/appli_essai.py [--port=8643] [--projets=dossier] [--amorce=nom]
"""
import hashlib
import shutil
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(RACINE / 'essais'))
import banc_vrais_scans as B  # noqa: E402
from moteur import lecture, projet  # noqa: E402

CACHES = {}  # à remplir avec ses propres fichiers


def _empreinte(f):
    return hashlib.sha1(Path(f).read_bytes()).hexdigest()


def branche_caches():
    """Audiveris et homr remplacés par leur cache pour les seuls PDF de CACHES (reconnus à leur contenu)."""
    connus = {_empreinte(f): nom for nom, f in CACHES.items() if f.exists()}
    vrais = (lecture._audiveris, lecture._homr)
    lecture._vrais_lecteurs = vrais

    def nom_de(dossier):
        src = Path(dossier).parent.parent / 'source.pdf'  # <projet>/omr/essaiN
        return connus.get(_empreinte(src)) if src.exists() else None

    def audiveris(pdf, dossier, pages, total, langues, progres):
        nom = nom_de(dossier)
        if nom is None:
            return vrais[0](pdf, dossier, pages, total, langues, progres)
        B.branche_cache(RACINE / 'livraisons' / 'G' / 'omr' / nom)
        try:
            return lecture._audiveris(pdf, dossier, pages, total, langues, progres)
        finally:
            lecture._audiveris, lecture._homr = audiveris, homr

    def homr(png, programme=None):
        nom = nom_de(Path(png).parent)  # <projet>/omr/homr/pageNNN.png
        if nom is None:
            return vrais[1](png, programme)
        B.branche_cache(RACINE / 'livraisons' / 'G' / 'omr' / nom)
        try:
            return lecture._homr(png, programme)
        finally:
            lecture._audiveris, lecture._homr = audiveris, homr

    lecture._audiveris, lecture._homr = audiveris, homr


def main():
    opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    port = int(opts.get('port', 8643))
    dossier = Path(opts.get('projets', RACINE / 'essais' / 'projets_essai'))
    dossier.mkdir(parents=True, exist_ok=True)
    projet.RACINE = dossier
    branche_caches()
    nom = opts.get('amorce')
    if nom and not any((d / 'etat.json').exists() for d in dossier.iterdir()):
        f = CACHES[nom]
        P = projet.Projet.creer(f.name, f.read_bytes())
        P.lire()
        print(f'Projet {P.id} lu', flush=True)
    sys.argv = [sys.argv[0], '--port', str(port), '--sans-navigateur']
    import runpy
    runpy.run_path(str(RACINE / 'appli' / 'serveur.py'), run_name='__main__')


if __name__ == '__main__':
    main()
