"""Corpus du banc de prononciation : les lignes chantées de chaque PDF numérique de la base, telles que l'appli les
donne à paroles.py (mêmes lignes que l'étape 2 par défaut : structure_auto, couplet « auto »), avec les langues que
l'appli choisirait pour la pièce. Seuls comptent le texte, la coupe en syllabes (syl) et les silences (fin de
phrase) : le corpus garde les évènements réduits à {texte, syl} et None pour un silence.

Usage (depuis la racine) : python -X utf8 essais/corpus_prononciation.py [N]   (N premiers PDF seulement)
  python -X utf8 essais/corpus_prononciation.py --syllabations : à partir du corpus, coupes de mots du **réglage**
  seulement pour le recollage des mots coupés à tort (appli/moteur/paroles_syllabations.json, des coupes de mots
  isolés, pas de texte suivi) : une coupe « glo-ri-a » est gardée si elle est écrite au moins MIN_VU fois avec ses
  traits d'union, plus souvent qu'en syllabes isolées, et si au plus un de ses morceaux est surtout un mot isolé.
Sortie : livraisons/A/corpus_prononciation.json (hors git) : {pdf: {"jeu", "langues", "lignes": {nom: [evts]}}}
Durée : ~1 min sur un Ryzen 12 cœurs, ~4 min sur le portable ARM (Python x64 émulé).
"""
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(v, '1')
sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
import jeux  # noqa: E402

SORTIE = Path('livraisons/A/corpus_prononciation.json')


def reduit(evts):
    return [None if e['pitch'] is None else {'texte': e.get('texte') or '', 'syl': e.get('syl', 'single')}
            for e in evts]


def lit(f):
    import warnings
    warnings.filterwarnings('ignore')
    from moteur import lignes as mlignes
    from moteur import paroles
    try:
        from moteur import lecture
        part = lecture._vectoriel_ou_rien(Path(f), None, [])
        if not part:
            return f, None
        lig = mlignes.toutes(part, mlignes.structure_auto(part), 'auto')
    except Exception as e:  # noqa: BLE001
        return f, {'erreur': f'{type(e).__name__}: {e}'}
    phrases = []
    for L in lig.values():
        cur, w = [], ''
        for e in L['evts']:
            if e['pitch'] is None:
                if cur:
                    phrases.append(cur)
                    cur = []
                continue
            if e.get('texte'):
                w += paroles.nettoie_syllabe(e['texte'])
                if e.get('syl') in ('end', 'single'):
                    cur.append(w)
                    w = ''
        if cur:
            phrases.append(cur)
    return f, {'jeu': jeux.jeu(f), 'langues': paroles.devine_langues(phrases) if phrases else ['la'],
               'lignes': {k: reduit(L['evts']) for k, L in lig.items()
                          if any(e.get('texte') for e in L['evts'] if e['pitch'] is not None)}}


MIN_VU = 2


def syllabations(corpus):
    from collections import Counter
    from moteur import paroles
    coupe, isole, seul = Counter(), Counter(), Counter()
    for f, r in corpus.items():
        if r.get('jeu') != 'reglage' or 'lignes' not in r:
            continue
        assert not jeux.controle(f)
        for evts in r['lignes'].values():
            s = [None if e is None or not e['texte'] else (paroles.nettoie_syllabe(e['texte']), e['syl'])
                 for e in evts]
            cur = []
            for x in s + [None]:
                if x is None or x[1] in ('begin', 'single') and cur:
                    if len(cur) > 1:
                        coupe['-'.join(cur)] += 1
                    cur = []
                if x is None:
                    continue
                if x[1] == 'single':
                    seul[x[0]] += 1
                else:
                    cur.append(x[0])
                    if x[1] == 'end':
                        if len(cur) > 1:
                            coupe['-'.join(cur)] += 1
                        cur = []
            # suites de syllabes isolées : combien de fois chaque coupe connue apparaît sans traits d'union
            for L in range(2, 6):
                for k in range(len(s) - L + 1):
                    b = s[k:k + L]
                    if all(x and x[1] == 'single' and x[0] for x in b):
                        isole['-'.join(x[0] for x in b)] += 1
    total_syl = Counter()
    for c, n in coupe.items():
        for x in c.split('-'):
            total_syl[x] += n
    garde = {}
    for c, n in coupe.items():
        parts = c.split('-')
        if n < MIN_VU or n <= isole[c] or any(not x for x in parts):
            continue
        # deux morceaux qui sont d'abord des mots isolés (« tu a », « fait en quoi ») : la suite peut être faite de
        # vrais mots ; une apostrophe ailleurs qu'en tête aussi (« fait-en-quoi-t'ai », coupe mal lue)
        if sum(seul[x] > 2 * total_syl[x] for x in parts) > 1 or any("'" in x for x in parts[1:]):
            continue
        garde[c] = n
    return garde


if __name__ == '__main__':
    if '--syllabations' in sys.argv:
        corpus = json.loads(SORTIE.read_text(encoding='utf-8'))
        g = syllabations(corpus)
        out = Path('appli/moteur/paroles_syllabations.json')
        out.write_text(json.dumps({'origine': 'coupes de mots des PDF numériques du réglage '
                                   '(essais/corpus_prononciation.py --syllabations)',
                                   'coupes': dict(sorted(g.items()))}, ensure_ascii=False, indent=0),
                       encoding='utf-8')
        print(f'{len(g)} coupes -> {out}')
        sys.exit()
    inv = json.load(open('essais/inventaire.json', encoding='utf-8'))
    fichiers = [x for x in inv if x.get('genre', '').startswith('vectoriel') and x['pages'] <= 12]
    if len(sys.argv) > 1:
        fichiers = fichiers[:int(sys.argv[1])]
    fichiers.sort(key=lambda x: -x['pages'])
    t0 = time.time()
    with ProcessPoolExecutor(int(os.environ.get('EVAL_COEURS') or max(1, (os.cpu_count() or 2) - 1)),
                             max_tasks_per_child=1) as ex:
        res = dict(ex.map(lit, [x['f'] for x in fichiers], chunksize=1))
    res = {f: r for f, r in sorted(res.items()) if r}
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    SORTIE.write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8')
    ok = [r for r in res.values() if 'lignes' in r]
    print(f"{len(ok)} PDF avec lignes ({sum(len(r['lignes']) for r in ok)} lignes), "
          f"{sum('erreur' in r for r in res.values())} erreurs, {time.time() - t0:.0f} s")
