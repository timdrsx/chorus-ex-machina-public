"""Projets du banc de synthèse navigateur / Python : PDF numériques du réglage, lus par le chemin normal de l'appli
(projet.Projet.creer puis lire), dans livraisons/04/projets/. Affiche ce qui fait leur variété (langues, lignes,
divisions, couplets, durée) pour choisir au moins 5 projets variés.

  .venv/Scripts/python.exe -X utf8 navigateur/essais/projets_essai.py "<PDF>" ...
  .venv/Scripts/python.exe -X utf8 navigateur/essais/projets_essai.py "<fichier dérivé>=<fichier de la base>"
La seconde forme lit un fichier tiré d'une partition de la base (MusicXML exporté d'un .mscz par MuseScore) ;
le partage réglage / contrôle est celui du fichier de la base.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from jeux import jeu  # noqa: E402
from moteur import projet  # noqa: E402

projet.RACINE = Path('livraisons/04/projets').resolve()
projet.RACINE.mkdir(parents=True, exist_ok=True)


def projet_de(pdf):
    for d in projet.RACINE.iterdir():
        e = d / 'etat.json'
        if e.exists() and json.loads(e.read_text(encoding='utf-8')).get('fichier') == Path(pdf).name:
            return projet.Projet(d.name)
    P = projet.Projet.creer(Path(pdf).name, Path(pdf).read_bytes())
    P.lire()
    return projet.Projet(P.id)


def resume(P):
    tmap, taches = P.taches(1.0)
    couplets = max((len(n.get('paroles') or {}) for p in P.partition['portees'] for n in p['notes']), default=0)
    passages = max((m.get('passage', 1) for m in P.partition['mesures']), default=1)
    return {'id': P.id, 'statut': P.etat.get('statut'), 'langues': P.etat['reglages']['langues'],
            'lignes': [(t['nom'], t['banque'], t['style']) for t in taches],
            'divisions': [pu['divisions'] for s in P.etat['structure'] if s['chante'] for pu in s['pupitres']],
            'duree_s': round(tmap.total, 1), 'couplets_max': couplets, 'passages': passages,
            'reglage_couplet': P.etat['reglages'].get('couplet')}


if __name__ == '__main__':
    for arg in sys.argv[1:]:
        fichier, _, source = arg.partition('=')
        if jeu(source or fichier) != 'reglage':
            print('hors réglage, ignoré :', arg)
            continue
        print(json.dumps(resume(projet_de(fichier)), ensure_ascii=False), flush=True)
