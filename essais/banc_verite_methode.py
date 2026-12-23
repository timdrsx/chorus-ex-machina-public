"""Justesse des mesures certifiées (chantier 08, portes A et C) sur les faux scans à vérité connue.

Usage : python -X utf8 essais/banc_verite_methode.py [reglage|controle] [--chants=0,6,12] [--page=1] [--cache-seul]
        [--ecarts] [-j=3]
  --ecarts : liste les mesures certifiées qui contredisent la vérité (réglage seulement).
Une mesure d'une portée compte si la portée lue a sa portée dans la vérité.
"""
import json
import os
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import verite_scans as V

os.chdir(V.DONNEES)  # la base et les bancs sont dans le dossier principal
from moteur import vectoriel  # noqa: E402


def juge(certifiees, vraies):
    """Compteur des mesures : total, certifiées et justes, pour les notes et pour les paroles ; et les écarts."""
    c, ecarts = Counter(), []
    par_systeme = {}
    for si, k, ms in certifiees:
        par_systeme.setdefault(si, []).append((k, ms))
    systemes = sorted(par_systeme)
    if len(systemes) != len(vraies):
        c['systemes_differents'] += 1
    for si, vrai in zip(systemes, vraies):
        lues = par_systeme[si]
        lien = V.apparie([[x['A'] for x in ms] for _, ms in lues], vrai)
        for r, (k, ms) in enumerate(lues):
            if r not in lien:
                c['portees_sans_verite'] += 1
                continue
            kv, o = lien[r]
            if len(ms) != len(vrai[kv]):
                c['portees_mesures_differentes'] += 1
            c['mesures'] += len(vrai[kv])
            c['mesures_paroles'] += sum(1 for y in vrai[kv] if y['syl'])
            for x, y in zip(ms, vrai[kv]):
                notes = V.decale(x['A']['notes'], o)
                if x['notes']:
                    c['notes_certifiees'] += 1
                    c['notes_justes'] += notes == y['notes']
                    if notes != y['notes']:
                        ecarts.append((k, y['n'], 'notes', sorted(notes - y['notes']), sorted(y['notes'] - notes)))
                if x['paroles'] and (y['syl'] or x['A']['syl']):
                    c['paroles_certifiees'] += 1
                    c['paroles_justes'] += x['A']['syl'] == y['syl']
                    if x['A']['syl'] != y['syl']:
                        ecarts.append((k, y['n'], 'paroles', sorted(x['A']['syl'] - y['syl']),
                                       sorted(y['syl'] - x['A']['syl'])))
                for q in 'AB':
                    if x[q]:
                        c['justes_' + q] += V.decale(x[q]['notes'], o) == y['notes'] or x[q]['notes'] == y['notes']
    return c, ecarts


def texte(e):
    k, n, quoi, trop, manque = e

    def f(l):
        return ' '.join(f'{x[0]}/{x[1]}' + (f'/{x[2]}' if len(x) > 2 else '') for x in
                        (y[0] if y and isinstance(y[0], tuple) else y for y in l))
    return f'portée {k} mesure {n} {quoi} : lu [{f(trop)}] vérité [{f(manque)}]'


def ligne(c):
    def part(a, b):
        return f'{a}/{b} = {a / max(1, b):.1%}'
    return (f"notes : certifiées {part(c['notes_certifiees'], c['mesures'])}, justes "
            f"{part(c['notes_justes'], c['notes_certifiees'])} | paroles : certifiées "
            f"{part(c['paroles_certifiees'], c['mesures_paroles'])}, justes "
            f"{part(c['paroles_justes'], c['paroles_certifiees'])} | A seule {part(c['justes_A'], c['mesures'])}, "
            f"B seule {part(c['justes_B'], c['mesures'])}")


if __name__ == '__main__':
    opt = dict(a.lstrip('-').split('=', 1) for a in sys.argv[1:] if a.startswith('-') and '=' in a)
    jeu = 'controle' if 'controle' in sys.argv[1:] else 'reglage'
    seul = '--cache-seul' in sys.argv
    if jeu == 'controle' and '--ecarts' in sys.argv:
        sys.exit('le contrôle ne se regarde pas mesure par mesure')
    R = json.load(open(f"essais/banc_scans{'_controle' if jeu == 'controle' else ''}.json", encoding='utf-8'))
    chants = [int(x) for x in opt['chants'].split(',')] if 'chants' in opt else range(0, 72, 6)
    rang_page = int(opt.get('page', 1)) - 1
    pages = [(i, R[i], R[i]['pages'][rang_page]) for i in chants if len(R[i]['pages']) > rang_page]

    def lit(x):
        i, r, p = x
        png = V.Path(p['lecteurs']['homr']['xml']).parent.parent / 'scan.png'
        return x, V.lecture_a(png, seul), V.lecture_b(png, seul)

    total = Counter()
    with ThreadPoolExecutor(min(3, int(opt.get('j', 3)))) as ex:  # au plus 3 appels à la fois (DEMARRER.md)
        for (i, r, p), (ra, ca), (rb, cb) in ex.map(lit, pages):
            if ra is None or rb is None:
                print(f"{i:3d} p{p['page']} pas de lecture : A {ca.get('erreur')} B {cb.get('erreur')} "
                      f"{(cb.get('stderr') or '')[-120:]}", flush=True)
                continue
            cert = V.certifie(ra, rb)
            c, ecarts = juge(cert, V.verite_page(vectoriel.lire_modele(r['f']), p['mesures']))
            total += c
            total['pages'] += 1
            na, nb = len(V.portees_lues(ra)), len(V.portees_lues(rb))
            if jeu == 'reglage':
                print(f"{i:3d} p{p['page']} {p['dpi']} dpi portées {na}/{nb} | {ligne(c)} | "
                      f"{cb.get('secondes')} s {cb.get('sortie')} jetons "
                      f"{ {k: v for k, v in c.items() if 'diff' in k or 'sans' in k} }", flush=True)
                if '--ecarts' in sys.argv:
                    for e in ecarts:
                        print('      ', texte(e))
    print(f"TOTAL {jeu} {total['pages']} pages | {ligne(total)}")
