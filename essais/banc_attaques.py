"""Banc des attaques chantées (chantier L) : chaque note écrite sans liaison doit être rechantée, une note liée tenue.

Jeux externes dont on a la source de l'éditeur (vérité lue par `lecture.lire`, liaisons de prolongation fondues) :
`livraisons/ext_reglage` (réglage) et `livraisons/b1` (contrôle pur : on n'y regarde jamais un fichier, on n'y règle
rien). Pour chaque PDF lu par le lecteur vectoriel, les lignes chantées (`lignes.structure_auto` puis `lignes.toutes`)
sont comparées à celles de la vérité, faites par le `lignes.py` de ce dépôt (la vérité ne dépend pas de la version
mesurée) :
  (portée par portée : PDF lus avec autant de portées que la source, portées chantées des deux côtés)
  attaques : part des attaques (portée, instant, hauteur) de la vérité qui sont chantées ;
  repetees : la même chose pour les notes qui répètent la précédente de leur ligne sans syllabe (cause 3 b) ;
  en_trop  : attaques chantées au milieu d'une note tenue de la vérité, même hauteur (liaison non vue).

Usage (depuis la racine, ~6 min sur le portable en x64 émulé pour les deux jeux) :
  python -X utf8 essais/banc_attaques.py [--appli=<dossier appli d'une autre révision>] [--etiquette=nom] [-j=N]
                                         [--echantillon=k]   (un PDF sur k de chaque jeu)
  -> essais/banc_attaques_<etiquette>.json et le bilan réglage / contrôle.
Mesurer la révision d'avant : git archive <rév> appli | tar -x -C <dossier>, puis --appli=<dossier>/appli.
"""
import json
import os
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from fractions import Fraction as F
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
JEUX = {'reglage': RACINE / 'livraisons' / 'ext_reglage', 'controle': RACINE / 'livraisons' / 'b1'}


def _frac(m):
    for me in m['mesures']:
        me['debut'], me['duree'] = F(me['debut']), F(me['duree'])
    for p in m['portees']:
        for n in p['notes'] + p['silences']:
            n['t'], n['dur'] = F(n['t']), F(n['dur'])
            if isinstance(n.get('paroles'), dict):
                n['paroles'] = {int(k) if str(k).isdigit() else k: v for k, v in n['paroles'].items()}
    return m


def _lignes(lignes, m):
    return lignes.toutes(m, lignes.structure_auto(m))


def _attaques(L):
    """{(portée, t, hauteur)} chantées, et les notes tenues [(portée, début, fin, hauteur)]."""
    att, tenues, rep = set(), [], set()
    for x in L.values():
        prev = None
        i = x['portee']
        for e in x['evts']:
            if e['pitch'] is not None:
                att.add((i, e['t'], e['pitch']))
                tenues.append((i, e['t'], e['t'] + e['dur'], e['pitch']))
                if prev is not None and prev['pitch'] == e['pitch'] and prev['t'] + prev['dur'] == e['t'] \
                        and not e.get('texte'):
                    rep.add((i, e['t'], e['pitch']))
            prev = e
    return att, tenues, rep


def un(args):
    pdf, vfich, appli = args
    sys.path.insert(0, appli)
    from moteur import vectoriel  # noqa: E402  (révision mesurée)
    from moteur import lignes as lignes_mes  # noqa: E402
    import importlib
    import importlib.util
    # le paquet moteur de ce dépôt chargé sous un autre nom (lignes.py fait des imports relatifs : « from . import »)
    if 'moteur_verite' not in sys.modules:
        pk = importlib.util.spec_from_file_location('moteur_verite', RACINE / 'appli' / 'moteur' / '__init__.py',
                                                    submodule_search_locations=[str(RACINE / 'appli' / 'moteur')])
        sys.modules['moteur_verite'] = importlib.util.module_from_spec(pk)
        pk.loader.exec_module(sys.modules['moteur_verite'])
    try:
        m = vectoriel.lire_modele(str(RACINE / pdf))
    except Exception as ex:  # noqa: BLE001
        return {'pdf': pdf, 'erreur': repr(ex)}
    if m is None:
        return {'pdf': pdf, 'illisible': True}
    # vérité : lignes.py de ce dépôt, chargé à part (il n'importe rien du moteur)
    lv = importlib.import_module('moteur_verite.lignes')
    v = _frac(json.loads(Path(vfich).read_text(encoding='utf-8')))
    if len(v['portees']) != len(m['portees']):
        return {'pdf': pdf, 'portees_differentes': True}  # comparaison portée par portée impossible
    av, tv, rv = _attaques(_lignes(lv, v))
    al, _, _ = _attaques(_lignes(lignes_mes, m))
    # portées chantées des deux côtés seulement (une portée de piano sans nom chantée à tort n'est pas l'affaire ici)
    chantees = {x[0] for x in av} & {x[0] for x in al}
    av, rv, al = ({x for x in s if x[0] in chantees} for s in (av, rv, al))
    par_h = defaultdict(list)
    for i, a, b, h in tv:
        par_h[i, h].append((a, b))
    en_trop = sum(1 for i, t, h in al - av if any(a < t < b for a, b in par_h[i, h]))
    return {'pdf': pdf, 'attaques': len(av), 'trouvees': len(av & al), 'repetees': len(rv),
            'repetees_trouvees': len(rv & al), 'lues': len(al), 'en_trop': en_trop}


def main():
    opts = dict(a.lstrip('-').split('=', 1) for a in sys.argv[1:] if '=' in a)
    appli = str(Path(opts.get('appli', RACINE / 'appli')).resolve())
    etiq = opts.get('etiquette', 'courant')
    travaux = []
    for jeu, d in JEUX.items():
        for e in json.loads((d / 'jeu.json').read_text(encoding='utf-8')):
            vf = d / 'verite' / f"{e['id']}.json"
            pdf = e.get('pdf', '').replace('\\', '/')  # jeu.json écrit sous Windows ; « / » vaut partout (WSL, Linux)
            if e.get('garde', True) and pdf and vf.exists() and (RACINE / pdf).exists():
                travaux.append((jeu, (pdf, str(vf), appli)))
    if opts.get('echantillon'):  # un PDF sur k de chaque jeu (échantillon fixe, essais/apres_fusion.py)
        k = int(opts['echantillon'])
        travaux = [t for jeu in JEUX for i, t in enumerate(x for x in travaux if x[0] == jeu) if i % k == 0]
    res = []
    with ProcessPoolExecutor(int(opts.get('j', max(1, (os.cpu_count() or 2) - 2)))) as ex:
        for (jeu, _), r in zip(travaux, ex.map(un, [a for _, a in travaux], chunksize=4)):
            r['jeu'] = jeu
            res.append(r)
    sortie = ICI / f'banc_attaques_{etiq}.json'
    sortie.write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding='utf-8')
    bilan(res)


def bilan(res):
    for jeu in JEUX:
        rs = [r for r in res if r['jeu'] == jeu and 'attaques' in r]
        ecartes = sum(1 for r in res if r['jeu'] == jeu and r.get('portees_differentes'))
        s = {k: sum(r[k] for r in rs) for k in ('attaques', 'trouvees', 'repetees', 'repetees_trouvees', 'lues',
                                                 'en_trop')}
        print(f"{jeu:9s} {len(rs)} PDF ({ecartes} écartés, autre nombre de portées) : attaques chantées {s['trouvees'] / max(1, s['attaques']):.2%} "
              f"({s['trouvees']}/{s['attaques']}), notes répétées {s['repetees_trouvees'] / max(1, s['repetees']):.2%} "
              f"({s['repetees_trouvees']}/{s['repetees']}), attaques en trop dans une tenue {s['en_trop']} "
              f"(sur {s['lues']} chantées)")


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'bilan':
        bilan(json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')))
    else:
        main()
