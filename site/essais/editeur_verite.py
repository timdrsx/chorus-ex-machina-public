"""Notes justes d'une partition corrigée dans l'éditeur du site, contre la vérité d'une page d'un faux scan du réglage.

Usage : python -X utf8 site/essais/editeur_verite.py <rang du chant> <page> <edition.musicxml> [...]
Sortie (JSON) : pour chaque fichier, par portée de la vérité, les notes de la vérité, celles retrouvées (hauteur), et
celles retrouvées avec leur durée, mesure par mesure (même comparaison que essais/banc_scans.compare_page).
"""
import json
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(RACINE / 'essais'))

from moteur import lecture, vectoriel  # noqa: E402
import banc_scans as B  # noqa: E402


def main():
    rang, page, fichiers = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
    chants = json.load(open(RACINE / 'essais' / 'banc_scans.json', encoding='utf-8'))
    f = chants[rang]['f']
    p = next(x for x in chants[rang]['pages'] if x['page'] == page)
    ref = vectoriel.lire_modele(str(RACINE / f))
    out = {'chant': Path(f).stem, 'page': page, 'mesures': p['mesures'], 'lectures': {}}
    for x in fichiers:
        lu = lecture.lire_musicxml(Path(x), 'omr', reprises=False)
        res = B.compare_page(ref, set(p['mesures']), lu)
        out['lectures'][Path(x).name] = {
            'notes': sum(r['notes'] for r in res), 'hauteur': sum(r['hauteur'] for r in res),
            'rythme': sum(r['rythme'] for r in res), 'en_trop': sum(r['en_trop'] for r in res),
            'portees': [{'nom': r['nom'], 'notes': r['notes'], 'hauteur': r['hauteur'], 'rythme': r['rythme'],
                         'mesures': {str(k): v for k, v in r['mesures'].items()}} for r in res]}
    print(json.dumps(out, ensure_ascii=False))


if __name__ == '__main__':
    main()
