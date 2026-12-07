"""Diagnostic du jeu de RÉGLAGE externe (chantier 06d) : chaque mesure fausse, par pupitre, classée par famille.

Refuse le jeu B1 (contrôle pur) : JEU_EXTERNE doit valoir ext_reglage. Le PDF est lu par le lecteur vectoriel et
comparé à sa vérité (`banc_externe.verite`), pupitre par pupitre (association de `banc_externe.par_voix`), mesure
par mesure (k-ième mesure de la source contre k-ième mesure lue, instants depuis le début de la mesure).

Familles d'une mesure fausse :
  vide lu       la source a des notes, la lecture rien
  en trop       la lecture a des notes, la source rien
  altération    mêmes attaques et durées, une hauteur à ±1 ou ±2 demi-tons
  octave        mêmes attaques et durées, hauteurs à ±12
  hauteur       mêmes attaques et durées, autres écarts de hauteur
  rythme        mêmes hauteurs (dans l'ordre), attaques ou durées différentes
  rythme+haut.  le reste
Une partition dont le nombre de mesures diffère est notée « décalage » (mesures lues / source).

Usage (depuis la racine) :
  JEU_EXTERNE=ext_reglage python -X utf8 essais/diag_externe.py tout [-j 6]     -> bilan par famille et par PDF
  JEU_EXTERNE=ext_reglage python -X utf8 essais/diag_externe.py <id> [...]      -> détail des mesures fausses
Résultat de `tout` : livraisons/ext_reglage/diag[_<B1_ETIQUETTE>].json
"""
import json
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as F
from pathlib import Path

if os.environ.get('JEU_EXTERNE', 'b1') in ('b1', 'ext_logiciels_ctrl'):
    sys.exit('jeu de contrôle pur (B1, ext_logiciels_ctrl) : on ne le diagnostique pas (JEU_EXTERNE=ext_reglage ou ext_logiciels)')

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))
import banc_externe as B  # noqa: E402


def _notes_par_rang(portee, modele):
    """{rang: [(début dans la mesure, durée, hauteur), ...] triés} pour le premier passage."""
    mes = [m for m in modele['mesures'] if m.get('passage', 1) == 1]
    bornes = [(F(m['debut']), F(m['debut']) + F(m['duree'])) for m in mes]
    out = {k: [] for k in range(len(mes))}
    if portee is None:
        return out, mes
    for n in portee['notes']:
        if n.get('passage', 1) != 1:
            continue
        t = F(n['t'])
        for k, (a, b) in enumerate(bornes):
            if a <= t < b:
                out[k].append((t - a, F(n['dur']), n['pitch']))
                break
    for k in out:
        out[k].sort()
    return out, mes


def famille(r, l):
    if r and not l:
        return 'vide lu'
    if l and not r:
        return 'en trop'
    if [(a, d) for a, d, _ in r] == [(a, d) for a, d, _ in l]:
        ecarts = {abs(x[2] - y[2]) for x, y in zip(r, l) if x[2] != y[2]}
        if ecarts <= {1, 2}:
            return 'altération'
        if ecarts == {12}:
            return 'octave'
        return 'hauteur'
    if [h for _, _, h in r] == [h for _, _, h in l]:
        return 'rythme'
    return 'rythme+haut.'


def diagnostic(e):
    from moteur import vectoriel
    ref = B.verite(e)
    lu = vectoriel.lire_modele(str(B.RACINE / e['pdf']))
    if lu is None:
        return {'id': e['id'], 'erreur': 'illisible'}
    refs = [(k, p, B._cases_portee(p)) for k, p in enumerate(ref['portees']) if p['notes'] and B.chantee(p)]
    lues = [B._cases_portee(p) for p in lu['portees']]
    couples = sorted(((len(c & l) / max(1, len(c | l)), k, j) for k, _, c in refs for j, l in enumerate(lues)),
                     reverse=True)
    choix, pris = {}, set()
    for ok, k, j in couples:
        if k not in choix and j not in pris and ok > 0:
            choix[k] = j
            pris.add(j)
    fautes, total = [], 0
    nref = sum(m.get('passage', 1) == 1 for m in ref['mesures'])
    nlu = sum(m.get('passage', 1) == 1 for m in lu['mesures'])
    for k, p, _ in refs:
        pl = lu['portees'][choix[k]] if k in choix else None
        a, mes_r = _notes_par_rang(p, ref)
        b, mes_l = _notes_par_rang(pl, lu)
        # même règle que le banc (`_alignees`) : cases de la grille, bornées à la mesure (une note liée découpée
        # autrement, ou qui déborde sur la mesure suivante, reste juste)
        ca, cb = B._par_rang(p, ref), B._par_rang(pl, lu)
        for rang in sorted(set(ca) | set(cb)):
            if not ca.get(rang) and not cb.get(rang):
                continue
            total += 1
            r, l = a.get(rang, []), b.get(rang, [])
            if ca.get(rang, set()) != cb.get(rang, set()):
                ml = mes_l[rang] if rang < len(mes_l) else None
                fautes.append({'pupitre': p['nom'], 'lue': None if pl is None else pl['nom'], 'rang': rang,
                               'num_source': mes_r[rang]['num'] if rang < len(mes_r) else None,
                               'n_lu': None if ml is None else ml['n'], 'page': None if ml is None else ml['page'],
                               'famille': famille(r, l), 'source': [(str(t), str(d), h) for t, d, h in r],
                               'lu': [(str(t), str(d), h) for t, d, h in l]})
    return {'id': e['id'], 'pdf': e['pdf'], 'logiciel': e.get('logiciel'), 'mesures_source': nref,
            'mesures_lues': nlu, 'decalage': nref != nlu, 'voix_non_trouvees': sum(k not in choix for k, _, _ in refs),
            'cases': total, 'fausses': len(fautes), 'familles': dict(Counter(f['famille'] for f in fautes)),
            'fautes': fautes}


def _un(e):
    try:
        return diagnostic(e)
    except Exception as ex:  # noqa: BLE001
        return {'id': e['id'], 'erreur': f'{type(ex).__name__}: {ex}'[:300]}


def tout(j):
    jeu = B.jeu()
    with ProcessPoolExecutor(j) as ex:
        res = list(ex.map(_un, jeu))
    etiq = os.environ.get('B1_ETIQUETTE', '')
    (B.B1 / f'diag{"_" + etiq if etiq else ""}.json').write_text(json.dumps(res, ensure_ascii=False, indent=1),
                                                                 encoding='utf-8')
    ok = [r for r in res if 'erreur' not in r]
    fam = Counter()
    pdf_fam = Counter()
    for r in ok:
        fam.update(r['familles'])
        if r['fausses']:
            pdf_fam[max(r['familles'], key=r['familles'].get)] += 1
    justes = sum(r['fausses'] <= 0.02 * max(1, r['cases']) for r in ok)
    print(f'{len(res)} PDF, {len(res) - len(ok)} en erreur ; ≥ 98 % des cases pupitre-mesure justes : {justes}')
    print(f'cases pupitre-mesure : {sum(r["cases"] for r in ok)}, fausses : {sum(r["fausses"] for r in ok)}')
    print(f'décalage du nombre de mesures : {sum(r["decalage"] for r in ok)} PDF ; '
          f'voix non trouvées : {sum(r["voix_non_trouvees"] for r in ok)}')
    print('mesures fausses par famille :', dict(fam.most_common()))
    print('PDF par famille principale :', dict(pdf_fam.most_common()))
    for r in sorted(ok, key=lambda r: -r['fausses'])[:40]:
        print(f'  {r["id"]:28s} {r["fausses"]:4d}/{r["cases"]:4d} {"décalage " if r["decalage"] else ""}'
              f'{r["familles"]}')
    for r in res:
        if 'erreur' in r:
            print('  ERREUR', r['id'], r['erreur'])


def detail(ids):
    jeu = {e['id']: e for e in B.jeu()}
    for i in ids:
        r = _un(jeu[i])
        if 'erreur' in r:
            print(i, r['erreur'])
            continue
        print(f'{i} {r["pdf"]} : {r["fausses"]}/{r["cases"]} fausses, mesures source {r["mesures_source"]}, '
              f'lues {r["mesures_lues"]}, {r["familles"]}')
        for f in r['fautes'][:60]:
            print(f'  {f["famille"]:12s} {f["pupitre"][:14]:14s} -> {str(f["lue"])[:14]:14s} rang {f["rang"]:3d} '
                  f'(source {f["num_source"]}, lu n {f["n_lu"]} p {f["page"]})')
            print(f'      source {f["source"]}')
            print(f'      lu     {f["lu"]}')


if __name__ == '__main__':
    args = [a for a in sys.argv[1:]]
    nj = int(args[args.index('-j') + 1]) if '-j' in args else 6
    if args and args[0] == 'tout':
        tout(nj)
    else:
        detail([a for a in args if a.startswith('pdmx_')])
