"""Lexique des paroles : fréquence des syllabes et des mots chantés, appris sur les PDF numériques du **réglage**
seulement (lecture vectorielle). Sert à départager les lectures d'une syllabe de scan (moteur/ocr_paroles.py).

Usage : python -X utf8 essais/lexique_paroles.py [--sans-banc] [sortie.json]
  --sans-banc : sans les chants du banc des faux scans (banc_scans.json), pour mesurer honnêtement sur ce banc.
Sortie par défaut : appli/moteur/paroles_lexique.json ({"syllabes": {texte: n}, "mots": {texte: n}}).
"""
import json
import sys
from collections import Counter
from pathlib import Path, PureWindowsPath

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import jeux  # noqa: E402


def textes(f):
    """Syllabes et mots d'un PDF (minuscules, lettres et apostrophes)."""
    import warnings
    warnings.filterwarnings('ignore')
    from moteur import ocr_paroles, vectoriel
    try:
        m = vectoriel.lire_modele(f)
    except Exception:  # noqa: BLE001
        m = None
    syl, mots = Counter(), Counter()
    if not m:
        return syl, mots
    for p in m['portees']:
        en_cours = {}
        # une syllabe par instant et par couplet (les notes d'un accord, ou de deux voix, portent la même)
        par_instant = {}
        for n in sorted(p['notes'], key=lambda n: n['t']):
            for c, v in (n.get('paroles') or {}).items():
                par_instant.setdefault((n['t'], c), v)
        for (_, c), v in sorted(par_instant.items(), key=lambda kv: kv[0][0]):
            t = ocr_paroles.forme(v['texte'])
            if not t:
                continue
            syl[t] += 1
            mot = en_cours.get(c, '') + t
            if v.get('syl', 'single') in ('begin', 'middle'):
                en_cours[c] = mot
            else:
                mots[mot] += 1
                en_cours.pop(c, None)
    return syl, mots


if __name__ == '__main__':
    sans_banc = '--sans-banc' in sys.argv
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    sortie = Path(args[0]) if args else ICI.parent / 'appli' / 'moteur' / 'paroles_lexique.json'
    ev = json.load(open(ICI / 'eval_vect.json', encoding='utf-8'))
    exclus = set()
    if sans_banc:
        exclus = {str(PureWindowsPath(r['f']).parent) for r in json.load(open(ICI / 'banc_scans.json', encoding='utf-8'))}
    fichiers = [e['f'] for e in ev if jeux.jeu(e['f']) == 'reglage' and str(PureWindowsPath(e['f']).parent) not in exclus]
    assert not any(jeux.controle(f) for f in fichiers)
    syl, mots = Counter(), Counter()
    for s, m in map(textes, fichiers):
        syl += s
        mots += m
    sortie.write_text(json.dumps({'fichiers': len(fichiers), 'syllabes': dict(syl.most_common()),
                                  'mots': dict(mots.most_common())}, ensure_ascii=False, indent=0), encoding='utf-8')
    print(f'{len(fichiers)} PDF du réglage : {len(syl)} syllabes, {len(mots)} mots -> {sortie}')
