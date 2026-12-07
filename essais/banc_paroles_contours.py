"""Banc des paroles dessinées en contours : un PDF bien lu avec ses paroles est converti en PDF sans aucune police
(tout en contours, comme essais/banc_sans_police.py) ; le lecteur doit y retrouver les paroles de la lecture
d'origine.

Mesures, par jeu (sommes sur les PDF) :
- trouvées : syllabes d'origine (portée, couplet, instant) qui ont une syllabe dans la lecture en contours ;
- exactes : les mêmes, au texte identique ;
- lettres : 1 - distance d'édition / longueur, sur le texte de chaque portée et couplet mis bout à bout (ne dépend
  pas des notes : une syllabe posée sur une note voisine compte quand même) ;
- liaisons : syllabes exactes dont le type (début, milieu, fin de mot ou mot seul) est aussi le même.

Usage : python -X utf8 essais/banc_paroles_contours.py [nb par jeu] [reglage|controle]   (écrit
essais/paroles_contours.json). CHOIX : lecture de référence d'où tirer l'échantillon (comme banc_sans_police.py).
CACHE : dossier où garder les PDF convertis (sinon un dossier temporaire, refait à chaque fois).
"""
import hashlib
import json
import os
import random
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

import numpy as np
import pymupdf

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from jeux import jeu  # noqa: E402
from justesse import compare  # noqa: E402
from moteur import vectoriel as V  # noqa: E402


def en_contours(f, dossier):
    """Le PDF f converti sans police (texte et symboles en contours), gardé dans dossier."""
    c = Path(dossier) / (hashlib.sha1(f.encode()).hexdigest()[:16] + '.pdf')
    if c.exists() and c.stat().st_mtime >= os.path.getmtime(f):
        return c
    d, out = pymupdf.open(f), pymupdf.open()
    for p in d:
        o = pymupdf.open(stream=p.get_svg_image(text_as_path=True).encode(), filetype='svg')
        out.insert_pdf(pymupdf.open(stream=o.convert_to_pdf(), filetype='pdf'))
    out.save(c)
    out.close()
    return c


def syllabes(m):
    """{(portée, couplet): {instant: (texte, type)}} : une syllabe par instant (un accord la répète sur ses notes)."""
    out = defaultdict(dict)
    for k, p in enumerate(m['portees']):
        for n in p['notes']:
            for v, s in n['paroles'].items():
                t = ' '.join([s['texte']] + [x[0] for x in s.get('suite', [])])
                out[(k, int(v))][n['t']] = (t, s['syl'])
    return out


def edition(a, b):
    """Distance d'édition (Levenshtein) entre deux textes, ligne par ligne vectorisée."""
    if not a or not b:
        return max(len(a), len(b))
    bb = np.frombuffer(b.encode('utf-32-le'), np.uint32)
    j = np.arange(len(b) + 1)
    prec = j.copy()
    for i, ca in enumerate(a, 1):
        t = np.empty(len(b) + 1, np.int64)
        t[0] = i
        t[1:] = np.minimum(prec[1:] + 1, prec[:-1] + (bb != ord(ca)))
        prec = np.minimum.accumulate(t - j) + j
    return int(prec[-1])


def compte(a, b):
    """Comptes de la lecture en contours b contre la lecture d'origine a."""
    sa, sb = syllabes(a), syllabes(b)
    r = dict.fromkeys(('ref', 'trouvees', 'exactes', 'liaisons', 'car', 'err'), 0)
    r['fautes'] = []  # (syllabe d'origine, syllabe lue) qui diffèrent, pour le diagnostic
    for cle, ref in sa.items():
        lu = sb.get(cle, {})
        for t, (txt, typ) in ref.items():
            r['ref'] += 1
            if t in lu:
                r['trouvees'] += 1
                r['exactes'] += lu[t][0] == txt
                r['liaisons'] += lu[t] == (txt, typ)
                if lu[t][0] != txt and len(r['fautes']) < 200:
                    r['fautes'].append((txt, lu[t][0]))
        ta = ' '.join(x[0] for _, x in sorted(ref.items()))
        tb = ' '.join(x[0] for _, x in sorted(lu.items()))
        r['car'] += len(ta)
        r['err'] += min(len(ta), edition(ta, tb))
    return r


def resume(lignes):
    s = {k: sum(r[k] for r in lignes) for k in ('ref', 'trouvees', 'exactes', 'liaisons', 'car', 'err')}
    return (f"syllabes {s['ref']} | trouvées {s['trouvees'] / max(1, s['ref']):.1%} | exactes "
            f"{s['exactes'] / max(1, s['ref']):.1%} | liaisons {s['liaisons'] / max(1, s['ref']):.1%} | lettres "
            f"{1 - s['err'] / max(1, s['car']):.1%}")


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    jeux = [sys.argv[2]] if len(sys.argv) > 2 else ['reglage', 'controle']
    ev = [x for x in json.load(open(os.environ.get('CHOIX') or 'essais/eval_vect.json', encoding='utf-8'))
          if (x.get('fiab') or 0) >= 0.98 and x['paroles'] > 0 and x['mesures'] <= 80]
    random.seed(1)
    random.shuffle(ev)
    cache = os.environ.get('CACHE')
    tmp = None if cache else tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    dossier = cache or tmp.name
    os.makedirs(dossier, exist_ok=True)
    res = []
    for j in jeux:
        for x in [y for y in ev if jeu(y['f']) == j][:n]:
            a = V.lire_modele(x['f'])
            b = V.lire_modele(str(en_contours(x['f'], dossier)))
            r = compte(a, b) if a and b else dict.fromkeys(('ref', 'trouvees', 'exactes', 'liaisons', 'car', 'err'), 0)
            r.update(f=x['f'], jeu=j, note=compare(a, b)[0] if a and b else 0)
            res.append(r)
            if j == 'reglage':
                print(f"{r['exactes'] / max(1, r['ref']):6.1%} {1 - r['err'] / max(1, r['car']):6.1%} "
                      f"(notes {r['note']:6.1%}) {x['f'][-50:]}", flush=True)
            json.dump(res, open('essais/paroles_contours.json', 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    for j in jeux:
        print(j, len([r for r in res if r['jeu'] == j]), 'PDF |', resume([r for r in res if r['jeu'] == j]))
    if tmp:
        tmp.cleanup()


if __name__ == '__main__':
    main()
