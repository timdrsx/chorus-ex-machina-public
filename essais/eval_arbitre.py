"""Arbitre de bout en bout sur le banc de faux scans : pour chaque page, arbitre.fusionne combine les lectures
d'Audiveris et de homr (appariement des portées et recalage compris), et la page obtenue est comparée à la vérité
comme une lecture de plus (notes justes moins notes en trop).

Usage : python -X utf8 essais/eval_arbitre.py [premiers] [banc.json] [lecteurs]
  chants < premiers = « réglage » (ceux qui ont servi à régler l'arbitre), les autres = « contrôle » ; avec
  banc_scans.json, ces « contrôle » sont des chants du jeu de réglage : le vrai contrôle est
  banc_scans_controle.json (premiers = 0). lecteurs : noms séparés par des virgules, le premier garde la page
  sauf écart net (défaut : audiveris,homr). poids : réglages de l'arbitre à essayer à la place de arbitre.POIDS
  (arbitre.POIDS_3 avec trois lecteurs),
  « nom=valeur » séparés par des virgules (ex. mesures=2,marge=0, sortis de regle_fusion.py).
"""
import json
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
from moteur import arbitre, lecture, vectoriel  # noqa: E402

LECTEURS = ('audiveris', 'homr')


def utile(portees):
    return sum(max(0, x['hauteur'] - x['en_trop']) for x in portees)


def rythme(portees):
    """Notes justes en hauteur et en durée (chantier L)."""
    return sum(x['rythme'] for x in portees)


def complet(portees):
    """Notes justes en hauteur et en durée, moins les notes en trop."""
    return sum(x['rythme'] - x['en_trop'] for x in portees)


if __name__ == '__main__':
    SANS_DUREES = '--sans-durees' in sys.argv  # l'arbitre d'avant le chantier L (sans durees_par_mesure)
    if '--plus-de-notes' in sys.argv:  # variante essayée : arbitre.PLUS_DE_NOTES
        arbitre.PLUS_DE_NOTES = True
    if '--sans-garde' in sys.argv:  # durees_par_mesure sans le garde-fou de tessiture (chantier R)
        arbitre.HORS_TESSITURE = False
    if '--sans-doubles' in sys.argv:  # lecture sans lecture.double_croches (chantier R)
        lecture.CROCHES_DOUBLEES = False
    sys.argv = [a for a in sys.argv if a not in ('--sans-durees', '--plus-de-notes', '--sans-garde', '--sans-doubles')]
    if SANS_DUREES:
        arbitre.durees_par_mesure = lambda m, base, lectures: (m, [])
    premiers = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    R = json.load(open(sys.argv[2] if len(sys.argv) > 2 else ICI / 'banc_scans.json', encoding='utf-8'))
    if len(sys.argv) > 3:
        LECTEURS = tuple(sys.argv[3].split(','))
    # comme lecture._seconde_lecture : poids à trois lecteurs seulement sur les pages lues par les trois
    reglages = dict(x.split('=') for x in sys.argv[4].split(',')) if len(sys.argv) > 4 else {}
    poids_de = {n: dict(base, **{k: float(v) for k, v in reglages.items()})
                for n, base in ((2, arbitre.POIDS), (3, arbitre.POIDS_3))}
    if reglages:
        print('poids', poids_de[3 if len(LECTEURS) > 2 else 2])
    som = {j: {k: 0 for k in LECTEURS + ('arbitre', 'notes', 'arbitre_r') + tuple(x + '_r' for x in LECTEURS)
                  + ('arbitre_c',) + tuple(x + '_c' for x in LECTEURS)}
           for j in ('réglage', 'contrôle')}
    mesures_prises = 0
    remplacees = 0
    for i, r in enumerate(R):
        jeu = 'réglage' if i < premiers else 'contrôle'
        ref = None
        for p in r['pages']:
            try:
                # homr : la lecture du homr de l'appli (0.7.0 ou 617, banc_scans.xml_homr)
                xs = {k: B.xml_homr(p['lecteurs']) if k == 'homr' else p['lecteurs'].get(k, {}).get('xml')
                      for k in LECTEURS}
                lus = {k: lecture.lire_musicxml(Path(x), 'omr', reprises=False) for k, x in xs.items() if x}
            except Exception:  # noqa: BLE001
                continue
            ref = ref or vectoriel.lire_modele(r['f'])
            m, journal = arbitre.fusionne(lus, poids_de[3 if len(lus) > 2 else 2])
            remplacees += len(journal.get('remplacees', []))
            mesures_prises += len(journal.get('mesures', []))
            s = som[jeu]
            s['notes'] += p['notes']
            cp = B.compare_page(ref, set(p['mesures']), m) if m else []
            s['arbitre'] += utile(cp)
            s['arbitre_r'] += rythme(cp)
            s['arbitre_c'] += complet(cp)
            for k in LECTEURS:
                s[k] += utile(p['lecteurs'].get(k, {}).get('portees', []))
                s[k + '_r'] += rythme(p['lecteurs'].get(k, {}).get('portees', []))
                s[k + '_c'] += complet(p['lecteurs'].get(k, {}).get('portees', []))
    for jeu, s in som.items():
        if s['notes']:
            print(f"{jeu}: {s['notes']} notes | " + ' '.join(f"{k} {s[k] / s['notes']:.1%}" for k in LECTEURS + ('arbitre',)))
            print(f"{jeu}: notes justes en hauteur et en durée | " + ' '.join(
                f"{k} {s[k + '_r'] / s['notes']:.1%}" for k in LECTEURS + ('arbitre',)))
            print(f"{jeu}: hauteur et durée moins notes en trop | " + ' '.join(
                f"{k} {s[k + '_c'] / s['notes']:.2%}" for k in LECTEURS + ('arbitre',)))
    print("portées remplacées par celles de l'autre lecteur :", remplacees, '; mesures prises (durées) :', mesures_prises)
