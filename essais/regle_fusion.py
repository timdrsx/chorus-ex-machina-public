"""Réglage des poids de l'arbitre (appli/moteur/arbitre.py) avec la fusion réelle (arbitre.fusionne : choix de la
lecture de base, marge du premier lecteur, remplacement portée par portée, clés octaviées), sur un banc de faux
scans, pour n'importe quelle liste de lecteurs. regle_arbitre.py, lui, ne simule que le choix portée par portée et
ne connaît que deux lecteurs.

Les lectures sont lues une fois puis gardées en mémoire ; les poids sont réglés par descente coordonnée (un poids à
la fois, deux tours) sur les pages où tous les lecteurs ont une lecture. Sur le réglage seulement : le contrôle se
mesure ensuite une fois avec eval_arbitre.py et les poids retenus.

Usage : python -X utf8 essais/regle_fusion.py banc.json audiveris,homr,homr465 [premiers]
        (premiers : seulement les chants de rang < premiers ; banc_scans.json est entièrement du réglage)
"""
import json
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
from moteur import arbitre, lecture, vectoriel  # noqa: E402

GRILLE = {'portees': (0, 1, 2, 4, 8), 'mesures': (0, 0.5, 1, 2, 4), 'tessiture': (0, 1, 2, 4),
          'desequilibre': (0, 0.5, 1, 2), 'armure': (0, 0.5, 1, 2), 'marge': (0, 0.05, 0.1, 0.2, 0.4, 1.0)}


def utile(portees):
    return sum(max(0, x['hauteur'] - x['en_trop']) for x in portees)


def pages(banc, lecteurs, premiers):
    R = json.load(open(banc, encoding='utf-8'))
    out = []
    for i, r in enumerate(R[:premiers]):
        ref = None
        for p in r['pages']:
            if not all('xml' in p['lecteurs'].get(k, {}) for k in lecteurs):
                continue
            try:
                lus = {k: lecture.lire_musicxml(ICI.parent / p['lecteurs'][k]['xml'], 'omr', reprises=False)
                       for k in lecteurs}
            except Exception:  # noqa: BLE001
                continue
            ref = ref or vectoriel.lire_modele(r['f'])
            out.append((ref, set(p['mesures']), lus, p['notes']))
    return out


def evalue(P, poids):
    tot = notes = 0
    for ref, mesures, lus, n in P:
        m, _ = arbitre.fusionne(lus, poids)
        tot += utile(B.compare_page(ref, mesures, m)) if m else 0
        notes += n
    return tot / max(1, notes)


if __name__ == '__main__':
    banc, lecteurs = sys.argv[1], sys.argv[2].split(',')
    premiers = int(sys.argv[3]) if len(sys.argv) > 3 else None
    P = pages(banc, lecteurs, premiers)
    print(f'{len(P)} pages, {sum(p[3] for p in P)} notes, lecteurs {lecteurs}', flush=True)
    poids = dict(arbitre.POIDS)
    meilleur = evalue(P, poids)
    print(f'poids actuels {poids} : {meilleur:.2%}', flush=True)
    for tour in range(2):
        for nom, valeurs in GRILLE.items():
            for v in valeurs:
                if v == poids[nom]:
                    continue
                essai = dict(poids, **{nom: v})
                s = evalue(P, essai)
                if s > meilleur + 1e-9:
                    meilleur, poids = s, essai
                    print(f'  tour {tour + 1} : {nom} = {v} -> {s:.2%}', flush=True)
    print(f'poids retenus {poids} : {meilleur:.2%}', flush=True)
