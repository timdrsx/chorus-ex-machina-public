"""Diagnostic des paroles d'un vrai scan du banc (essais/banc_vrais_scans.py), réglage seulement : chaque ligne lue
(vue par Audiveris ou bande repérée sur l'image) avec son texte brut, ses syllabes, gardée ou écartée et pourquoi.

Usage : python -X utf8 essais/diag_vrais_scans.py nom [page]   (après un passage du banc sur ce scan)
"""
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_vrais_scans as B  # noqa: E402


def journal(nom):
    from PIL import Image
    from moteur import lecture, ocr_paroles, place_paroles, rattache_paroles
    scan = [s for s in B.tous_scans() if s[0] == nom][0]
    assert scan[3] == 'reglage', 'diagnostic au réglage seulement'
    projets = [d for d in (B.PROJETS_LUS / nom).iterdir() if (d / 'omr').exists()]
    out = projets[0] / 'omr'
    mxl = sorted((out / 'essai0').glob('*.mxl'))
    livre = mxl[0].with_suffix('.omr')
    (B.TRAVAIL / 'diag' / nom).mkdir(parents=True, exist_ok=True)
    lu = lecture.regroupe_parties(mxl[0], B.TRAVAIL / 'diag' / nom / 'lu.musicxml')
    root = ET.parse(lu).getroot()
    rattache_paroles.rattache(root, livre)
    lexique = ocr_paroles.Lexique.charge()
    lecteurs = [ocr_paroles.ppocr_decodeur(lexique)] + ([ocr_paroles.reseau_lignes] if ocr_paroles.MODELE else [])
    j = []
    place_paroles.relit_et_place(root, livre, lambda pg: Image.open(out / f'page{pg:03d}.png'), lecteurs,
                                 lexique=lexique, cherche_bandes=True, journal=j)
    return j


if __name__ == '__main__':
    nom = sys.argv[1]
    page = int(sys.argv[2]) if len(sys.argv) > 2 else None
    for e in journal(nom):
        if isinstance(e, dict) and 'tache' in e:
            if page and e['page'] != page:
                continue
            src = 'AUD' if e['ligne'] is not None else ('BANDE' if e['gardee'] else 'bande-')
            print(f"p{e['page']} s{e['systeme']} r{e['rang']} {src:6s} y={e['boite'][1]}-{e['boite'][3]} "
                  f"c={e.get('confiance', 0):.0f} | {e['brut'][:90]}")
            print(f"{'':22s}syl: {' '.join(e['syllabes'])[:110]}")
            if e['audiveris'] is not None:
                print(f"{'':22s}aud: {' '.join(e['audiveris'])[:110]}")
        elif isinstance(e, dict):
            print(f"   ECARTEE ({e['ecartee']}) s{e['systeme']} {e['cle']}: {' '.join(e['syllabes'])[:90]}")
        elif e[0] == 'placement':
            print(f"   placement : {e[1]} syllabes, {e[2]} posées, {e[3]} attaques")
        else:
            print(f"   LIGNE s{e[0]} {e[1]} couplet {e[2]} : {e[4][:100]}")
