"""Réglage et contrôle de l'arbitre (appli/moteur/arbitre.py) sur le banc de faux scans (banc_scans.json).

Pour chaque portée de la vérité, chaque lecteur propose la portée qu'il a lue en face (association faite par le banc).
L'arbitre choisit, portée par portée, d'après des indices calculés sans la vérité ; on compte alors les notes
justes moins les notes en trop (un lecteur qui fusionne plusieurs portées retrouve les notes, mais noyées).
On compare à chaque lecteur seul, au meilleur choix par page et au meilleur choix possible par portée.

Usage : python -X utf8 essais/regle_arbitre.py [premiers]   (portées des « premiers » chants = réglage des poids,
        les suivantes = contrôle ; par défaut 30)
"""
import itertools
import json
import sys
from pathlib import Path


ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
from moteur import arbitre, lecture  # noqa: E402

LECTEURS = ('audiveris', 'homr')
CACHE = ICI / 'regle_arbitre_cache.json'


def utile(x):
    return max(0, x['hauteur'] - x['en_trop'])


def portees():
    """Une entrée par portée de la vérité : indices et notes utiles de chaque lecteur."""
    R = json.load(open(ICI / 'banc_scans.json', encoding='utf-8'))
    cache = json.load(open(CACHE, encoding='utf-8')) if CACHE.exists() else {}
    for i, r in enumerate(R):
        for p in r['pages']:
            cle = f"{r['f']}|{p['page']}"
            if cle in cache:
                continue
            modeles = {}
            for k in LECTEURS:
                try:
                    modeles[k] = lecture.lire_musicxml(Path(p['lecteurs'][k]['xml']), 'omr', reprises=False)
                except Exception:  # noqa: BLE001
                    modeles[k] = None
            attendues = max([arbitre.non_vides(m) for m in modeles.values() if m], default=0)
            entrees = {}
            for k in LECTEURS:
                for x in p['lecteurs'][k].get('portees', []):
                    e = entrees.setdefault(x['portee'], {'chant': i, 'dpi': p['dpi'], 'notes': x['notes'],
                                                         'page': cle, 'ind': {}, 'utile': {}})
                    e['utile'][k] = utile(x)
                    m = modeles[k]
                    e['ind'][k] = arbitre.indices_portee(m, x['lue'], attendues) if m and x['lue'] is not None else None
            cache[cle] = list(entrees.values())
        json.dump(cache, open(CACHE, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return [e for v in cache.values() for e in v]


def note(e, k, poids):
    ind = e['ind'].get(k)
    return arbitre.defaut(ind, poids) if ind else 1e9


def evalue(E, poids):
    return sum(e['utile'].get(min(LECTEURS, key=lambda k: note(e, k, poids)), 0) for e in E) / max(1, sum(
        e['notes'] for e in E))


def bilan(E, poids, titre):
    tot = sum(e['notes'] for e in E)
    seuls = {k: sum(e['utile'].get(k, 0) for e in E) / tot for k in LECTEURS}
    pages = {}
    for e in E:
        for k in LECTEURS:
            pages.setdefault(e['page'], {}).setdefault(k, 0)
            pages[e['page']][k] += e['utile'].get(k, 0)
    par_page = sum(max(v.values()) for v in pages.values()) / tot
    best = sum(max(e['utile'].values(), default=0) for e in E) / tot
    print(f"{titre}: {len(pages)} pages, {len(E)} portées, {tot} notes | "
          + ' '.join(f'{k} {v:.1%}' for k, v in seuls.items())
          + f" | ARBITRE {evalue(E, poids):.1%} | meilleur par page {par_page:.1%}, par portée {best:.1%}")


if __name__ == '__main__':
    premiers = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    E = portees()
    reg = [e for e in E if e['chant'] < premiers]
    ctl = [e for e in E if e['chant'] >= premiers]
    bilan(reg, arbitre.POIDS, 'réglage, poids par défaut')
    grille = {'portees': (0, 1, 4), 'mesures': (0, 0.5, 1, 2, 4), 'tessiture': (0, 2, 8),
              'desequilibre': (0, 0.5, 2, 8), 'armure': (0, 0.5, 1, 2), 'vide': (10,)}
    meilleur = max((dict(zip(grille, v)) for v in itertools.product(*grille.values())), key=lambda w: evalue(reg, w))
    print('poids réglés', meilleur)
    bilan(reg, meilleur, 'réglage, poids réglés')
    if ctl:
        bilan(ctl, arbitre.POIDS, 'contrôle, poids par défaut')
        bilan(ctl, meilleur, 'contrôle, poids réglés')
