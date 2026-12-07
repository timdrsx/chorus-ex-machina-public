"""Diagnostic de arbitre.durees_par_mesure (chantier L) sur le RÉGLAGE des faux scans seulement (banc_scans.json) :
chaque moitié de la règle séparément, page par page, avec le chiffre qui compte tout (notes justes en hauteur et en
durée, moins les notes en trop).

Usage : python -X utf8 essais/diag_durees.py [sortie.json]   (~10 min sur le portable)
Refuse banc_scans_controle.json : le contrôle ne sert pas au diagnostic.
"""
import json
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
from moteur import arbitre, lecture, vectoriel  # noqa: E402

CONFIGS = {'aucune': (False, False), 'incompletes': (True, False), 'plus': (False, True), 'les_deux': (True, True)}
ORIGINAL = arbitre.durees_par_mesure


def chiffres(cp):
    return {'utile': sum(max(0, x['hauteur'] - x['en_trop']) for x in cp), 'rythme': sum(x['rythme'] for x in cp),
            'en_trop': sum(x['en_trop'] for x in cp)}


def main():
    sortie = Path(sys.argv[1]) if len(sys.argv) > 1 else ICI / 'diag_durees.json'
    R = json.load(open(ICI / 'banc_scans.json', encoding='utf-8'))
    pages = []
    for r in R:
        ref = None
        for p in r['pages']:
            try:
                lus = {k: lecture.lire_musicxml(Path(p['lecteurs'][k]['xml']), 'omr', reprises=False)
                       for k in ('audiveris', 'homr') if 'xml' in p['lecteurs'].get(k, {})}
            except Exception:  # noqa: BLE001
                continue
            ref = ref or vectoriel.lire_modele(r['f'])
            res = {'f': r['f'], 'page': p['page'], 'notes': p['notes']}
            for nom, (inc, plus) in CONFIGS.items():
                arbitre.durees_par_mesure = (lambda inc_, plus_: lambda m, b, l: ORIGINAL(m, b, l, inc_, plus_))(inc, plus)
                m, j = arbitre.fusionne(lus)
                res[nom] = dict(chiffres(B.compare_page(ref, set(p['mesures']), m)) if m else {},
                                prises=len(j.get('mesures', [])) if m else 0)
            pages.append(res)
    arbitre.durees_par_mesure = ORIGINAL
    sortie.write_text(json.dumps(pages, ensure_ascii=False, indent=0), encoding='utf-8')
    bilan(pages)


def bilan(pages):
    n = sum(p['notes'] for p in pages)
    print(f'réglage : {len(pages)} pages, {n} notes')
    for nom in CONFIGS:
        s = {k: sum(p[nom].get(k, 0) for p in pages) for k in ('utile', 'rythme', 'en_trop', 'prises')}
        print(f"  {nom:12s} hauteur−trop {s['utile'] / n:.2%}  hauteur+durée {s['rythme'] / n:.2%}  "
              f"hauteur+durée−trop {(s['rythme'] - s['en_trop']) / n:.2%}  en trop {s['en_trop']}  mesures prises {s['prises']}")


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'bilan':
        bilan(json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')))
    else:
        main()
