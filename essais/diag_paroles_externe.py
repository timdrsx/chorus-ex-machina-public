"""Réglage externe : syllabes de la source non retrouvées dans la lecture (même instant, même couplet), classées.

Familles : « texte » (une syllabe lue au même instant et au même couplet, mais autre texte), « couplet » (même texte
au même instant, autre couplet), « instant » (même texte et couplet, à un autre instant proche), « absente ».

Usage : JEU_EXTERNE=ext_reglage python -X utf8 essais/diag_paroles_externe.py tout [-j 11]   -> bilan par famille
        JEU_EXTERNE=ext_reglage python -X utf8 essais/diag_paroles_externe.py <id> [...]   -> détail
"""
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as F
from pathlib import Path

if os.environ.get('JEU_EXTERNE', 'b1') in ('b1', 'ext_logiciels_ctrl'):
    sys.exit('jeu de contrôle pur (B1, ext_logiciels_ctrl) : on ne le diagnostique pas (JEU_EXTERNE=ext_reglage ou ext_logiciels)')
sys.path.insert(0, str(Path(__file__).resolve().parent))
import banc_externe as B  # noqa: E402


def diag(e):
    from moteur import vectoriel
    ref = B.verite(e)
    lu = vectoriel.lire_modele(str(B.RACINE / e['pdf']))
    if lu is None:
        return e['id'], None
    a, b = B.syllabes(ref), B.syllabes(lu)
    par_t = {}
    for t, c, s in b:
        par_t.setdefault(t, []).append((c, s))
    textes_couplet = {(c, s) for _, c, s in b}
    out = []
    for t, c, s in sorted(a - b):
        ici = par_t.get(t, [])
        if any(cc == c for cc, _ in ici):
            fam = 'texte'
            autre = [ss for cc, ss in ici if cc == c]
        elif any(ss == s for _, ss in ici):
            fam = 'couplet'
            autre = [cc for cc, ss in ici if ss == s]
        elif any(abs(t2 - t) <= 4 and c2 == c and s2 == s for t2, c2, s2 in b):
            fam = 'instant'
            autre = sorted(str(t2 - t) for t2, c2, s2 in b if abs(t2 - t) <= 4 and c2 == c and s2 == s)[:2]
        else:
            fam = 'absente'
            autre = []
        out.append((str(t), c, s, fam, autre))
    return e['id'], {'n': len(a), 'lues': len(b), 'manquees': out}


def tout(j):
    import json
    res = {r['id']: r for r in json.loads((B.B1 / 'resultats_numerique_c9.json').read_text(encoding='utf-8'))}
    jeu = [e for e in B.jeu() if res.get(e['id'], {}).get('voix_mesures_justes', 0) >= 0.98]
    with ProcessPoolExecutor(j) as ex:
        tous = dict(ex.map(diag, jeu))
    fam, n = Counter(), 0
    par_pdf = []
    for i, r in tous.items():
        if not r:
            continue
        n += r['n']
        c = Counter(m[3] for m in r['manquees'])
        fam.update(c)
        if r['manquees']:
            par_pdf.append((len(r['manquees']), i, r['n'], dict(c)))
    print(f'{len(jeu)} PDF aux notes justes ; {n} syllabes ; manquées : {sum(fam.values())} {dict(fam.most_common())}')
    for k, i, nn, c in sorted(par_pdf, reverse=True)[:30]:
        print(f'  {i:24s} {k:4d}/{nn:4d} {c}')


if __name__ == '__main__':
    args = sys.argv[1:]
    if args and args[0] == 'tout':
        tout(int(args[args.index('-j') + 1]) if '-j' in args else 11)
    else:
        jeu = {e['id']: e for e in B.jeu()}
        for i in args:
            _, r = diag(jeu[i])
            print(i, r['n'], 'syllabes,', r['lues'], 'lues')
            for m in r['manquees'][:40]:
                print('  ', m)
