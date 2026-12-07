"""Mesures qui débordent leur chiffrage dans les lectures de scans (chantier K).

La durée d'une mesure du modèle est celle de sa portée la plus longue : une mesure plus longue que son chiffrage
donne à toutes les voix un silence qui n'est pas écrit (lecture.recale_mesures la ramène au chiffrage quand une
portée le remplit). Compte, par lecteur et pour la page retenue par l'arbitre, les mesures du modèle plus longues
que leur chiffrage, et le temps qu'elles ajoutent.

Usage : python -X utf8 essais/debordements.py faux [banc.json] [lecteurs]   (faux scans, défaut banc_scans.json ;
            le vrai contrôle est banc_scans_controle.json : totaux seulement)
        python -X utf8 essais/debordements.py vrais [controle]   (vrais scans de campagne_arbitre : lu.musicxml et
            fusion.musicxml gardés dans campagne_travail/arb*/omr)
"""
import json
import sys
from collections import Counter
from fractions import Fraction as F
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
from moteur import arbitre, lecture  # noqa: E402


def debordent(modele):
    """(mesures plus longues que leur chiffrage, temps ajouté en noires, mesures)."""
    n, temps = 0, F(0)
    for me in modele['mesures']:
        theor = F(4 * me['ts'][0], me['ts'][1])
        if F(me['duree']) > theor:
            n += 1
            temps += F(me['duree']) - theor
    return n, temps, len(modele['mesures'])


def ajoute(c, nom, x):
    c[nom + ' débordent'] += x[0]
    c[nom + ' temps'] += x[1]
    c[nom + ' mesures'] += x[2]


def faux(banc, lecteurs):
    R = json.load(open(banc, encoding='utf-8'))
    c = Counter()
    for r in R:
        for p in r['pages']:
            try:
                lus = {k: lecture.lire_musicxml(Path(p['lecteurs'][k]['xml']), 'omr', reprises=False)
                       for k in lecteurs if 'xml' in p['lecteurs'].get(k, {})}
            except Exception:  # noqa: BLE001
                continue
            for k, m in lus.items():
                ajoute(c, k, debordent(m))
            m, _ = arbitre.fusionne(lus, arbitre.POIDS_3 if len(lus) > 2 else arbitre.POIDS)
            if m:
                ajoute(c, 'arbitre', debordent(m))
    return c


def vrais(controle):
    c = Counter()
    for d in sorted((ICI / 'campagne_travail').glob(f"arb{'c' if controle else 'r'}*")):
        for nom in ('lu', 'fusion'):
            x = d / 'omr' / f'{nom}.musicxml'
            if not x.exists():
                x = d / 'omr' / 'lu.musicxml'  # l'arbitre n'a rien changé : la lecture retenue est celle d'Audiveris
            if x.exists():
                try:
                    ajoute(c, nom, debordent(lecture.lire_musicxml(x, 'Scan (reconnaissance optique)', reprises=False)))
                except Exception:  # noqa: BLE001
                    c[nom + ' illisibles'] += 1
    return c


if __name__ == '__main__':
    if sys.argv[1] == 'faux':
        banc = sys.argv[2] if len(sys.argv) > 2 else ICI / 'banc_scans.json'
        lecteurs = tuple(sys.argv[3].split(',')) if len(sys.argv) > 3 else ('audiveris', 'homr')
        c = faux(banc, lecteurs)
        noms = lecteurs + ('arbitre',)
    else:
        c = vrais('controle' in sys.argv[2:])
        noms = ('lu', 'fusion')
    for k in noms:
        print(f"{k}: {c[k + ' débordent']} mesures sur {c[k + ' mesures']} débordent, "
              f"{float(c[k + ' temps']):g} noires ajoutées" + (f", {c[k + ' illisibles']} illisibles" if c[k + ' illisibles'] else ''))
