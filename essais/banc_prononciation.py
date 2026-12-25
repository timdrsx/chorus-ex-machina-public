"""Banc rapide de la transcription des paroles (paroles.py), sans voix ni audio : ce que paroles.py demande de chanter
est-il vraisemblable ? (controle_paroles.py, lui, vérifie que la voix chante ce qu'on lui demande.)

Corpus : les lignes chantées des PDF numériques de la base (essais/corpus_prononciation.py, hors git). Pour chaque
jeu (réglage, contrôle), sur toutes les lignes :
  - abandons : mots de plusieurs syllabes dont les phonèmes n'ont pas pu être répartis sur les syllabes (chaque
    syllabe est alors transcrite seule : « par bouts de mots ») ;
  - arbitre : mots aux voyelles trop nombreuses pour leurs syllabes, que repartit regroupait à l'aveugle et que le
    calage sur les syllabes transcrites seules répartit mieux ;
  - enchaînements : consonnes finales passées en attaque du mot suivant (français) ;
  - coupés : suites de syllabes isolées (« single ») qui forment un mot connu, écrit ailleurs avec ses traits
    d'union et la même coupe (trait d'union perdu à la lecture) ; « recollés » : ceux que paroles.py recolle ;
  - phrases (français) : transcrites d'un bloc, ou gardées mot à mot faute d'accord entre les deux pistes ;
  - écart : syllabes dont les phonèmes changent quand la phrase est transcrite d'un bloc (liaisons, homographes,
    enchaînements) par rapport à la transcription mot à mot (indicateur de l'effet, pas une justesse) ;
  - repli : syllabes chantées « a » faute de transcription (erreur dans un mot).
La justesse elle-même est jugée par la liste de pièges de tests/test_prononciation.py.

Usage (depuis la racine) :
  python -X utf8 essais/banc_prononciation.py [--avant] [--exemples=N] [--sortie=f.json]
    --avant : paroles.py sans les nouveautés (ni phrase d'un bloc, ni recollage, ni arbitre, ni enchaînement)
      pour comparer ; seule la suppression des marqueurs (en)…(fr) d'espeak-ng, sans réglage, reste active
    --exemples=N : N exemples d'abandons et de mots coupés, réglage seulement (le contrôle n'est jamais montré)
  python -X utf8 essais/banc_prononciation.py --stable [--corpus=f.json] [--appli=dossier]
    deux passes du même code sur tout le corpus, les PDF dans un autre ordre et répartis autrement entre les
    processus : aucune syllabe ne doit changer (code de retour 1 sinon). ~20 s.
Durée : ~1 à 2 min sur le portable ARM.
"""
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

APPLI = next((a[8:] for a in sys.argv if a.startswith('--appli=')), 'appli')
sys.path.insert(0, APPLI)
sys.path.insert(0, 'essais')
from moteur import paroles  # noqa: E402

CORPUS = Path('livraisons/A/corpus_prononciation.json')
AVANT = {'phrase': False, 'recollage': False, 'calage': False, 'enchainement': False}


def coupes_du_corpus(corpus):
    """Détecteur du banc (mesure seulement, rien n'est appris ni réglé) : coupes écrites avec traits d'union au moins
    deux fois dans tout le corpus, plus souvent qu'en syllabes isolées, et dont un morceau au moins est plus souvent
    une syllabe de mot qu'un mot isolé."""
    from collections import Counter
    coupe, seul = Counter(), Counter()
    for r in corpus.values():
        for evts in r.get('lignes', {}).values():
            cur = []
            for e in evts + [None]:
                if e is None or not e['texte']:
                    cur = []
                    continue
                t = paroles.nettoie_syllabe(e['texte'])
                if e['syl'] == 'single':
                    seul[t] += 1
                    cur = []
                    continue
                if e['syl'] == 'begin':
                    cur = []
                cur.append(t)
                if e['syl'] == 'end':
                    coupe['-'.join(cur)] += 1
                    cur = []
    dans = Counter()
    for c, n in coupe.items():
        for x in c.split('-'):
            dans[x] += n
    sep = Counter()
    for r in corpus.values():
        for evts in r.get('lignes', {}).values():
            t = [paroles.nettoie_syllabe(e['texte']) if e and e['texte'] and e['syl'] == 'single' else None
                 for e in evts]
            for L in range(2, 6):
                for k in range(len(t) - L + 1):
                    if all(t[k:k + L]):
                        sep['-'.join(t[k:k + L])] += 1
    return {c for c, n in coupe.items() if n >= 2 and n > sep[c] and any(seul[x] < dans[x] for x in c.split('-'))}


def mots_coupes(evts, syllabations):
    """Suites de syllabes isolées qui forment un mot connu avec la même coupe (au plus 5 syllabes)."""
    s = [None if e is None else (paroles.nettoie_syllabe(e['texte']) if e['texte'] else '', e['syl']) for e in evts]
    out, k = [], 0
    while k < len(s):
        trouve = None
        for L in range(5, 1, -1):
            bloc = s[k:k + L]
            if len(bloc) < L or any(x is None or not x[0] or x[1] != 'single' for x in bloc):
                continue
            cle = '-'.join(x[0] for x in bloc)
            if cle in syllabations:
                trouve = (L, cle)
                break
        if trouve:
            out.append(trouve[1])
            k += trouve[0]
        else:
            k += 1
    return out


def evalue(corpus, reglages_suppl, syllabations, exemples=0):
    res = defaultdict(Counter)
    ex = defaultdict(Counter)
    for f, r in corpus.items():
        if 'lignes' not in r:
            continue
        jeu = r['jeu']
        reg = dict({'langues': r['langues']}, **reglages_suppl)
        P = paroles.Prononciation(reg)
        P0 = paroles.Prononciation(dict(reg, phrase=False, recollage=reglages_suppl.get('recollage', True)))
        Pav = paroles.Prononciation(dict(reg, **AVANT))
        for nom, evts in r['lignes'].items():
            ev = [{'pitch': None} if e is None else {'pitch': 60, **e} for e in evts]
            c = res[jeu]
            c['lignes'] += 1
            c['syllabes'] += sum(1 for e in evts if e and e['texte'])
            P.journal = []
            try:
                out, rap = P.ligne(ev)
            except Exception as e:  # noqa: BLE001
                c['erreurs'] += 1
                print('ERREUR', jeu, type(e).__name__, e)
                continue
            for x in P.journal:
                if x[0] == 'repartit':
                    c['mots_multi'] += 1
                    if not x[2]:
                        c['abandons'] += 1
                        ex[jeu, 'abandon'][x[1]] += 1
                elif x[0] == 'phrase':
                    c['phrases_fr'] += 1
                    c['phrases_fr_divergentes'] += x[2] is None
                    if x[2] is None:
                        ex[jeu, 'divergente'][' '.join(x[1])] += 1
                elif x[0] == 'arbitre':
                    c['arbitre'] += 1
                    ex[jeu, 'arbitre'][f'{x[1]}: {x[2]} -> {x[3]}'] += 1
                elif x[0] == 'enchaine':
                    c['enchainements'] += x[1]
                elif x[0] == 'repli':
                    c['repli'] += x[2]
                    ex[jeu, 'repli'][x[1]] += 1
                elif x[0] == 'recolle':
                    c['recolles'] += 1
                    ex[jeu, 'recolle'][x[1]] += 1
            for cle in mots_coupes(evts, syllabations):
                c['coupes'] += 1
                ex[jeu, 'coupe'][cle] += 1
            if P.phrase:
                outav, _ = Pav.ligne(ev)
                c['syllabes_changees'] += sum(1 for i in out if outav.get(i, (None,))[0] != out[i][0])
                out0, _ = P0.ligne(ev)
                ch = [i for i in out if out0.get(i, (None,))[0] != out[i][0]]
                c['syllabes_changees_phrase'] += len(ch)
                if exemples and jeu == 'reglage':
                    for x in rap:
                        if any(i in ch for i in x['idx']):
                            av = ' '.join(''.join(t.split('/')[1] for t in out0[i][0]) for i in x['idx'] if i in out0)
                            ap = ' '.join(''.join(t.split('/')[1] for t in out[i][0]) for i in x['idx'])
                            ex[jeu, 'phrase'][f"{x['mot']}: {av} -> {ap}"] += 1
    if exemples:
        for (jeu, quoi), cnt in sorted(ex.items()):
            if jeu == 'reglage':
                print(f'-- {quoi} (réglage) : ' + ', '.join(f'{w} ×{n}' for w, n in cnt.most_common(exemples)))
    return res


def _passe(args):
    """Phonèmes de chaque syllabe des PDF donnés, dans l'ordre donné, dans un seul processus."""
    chemin, fichiers = args
    corpus = json.loads(Path(chemin).read_text(encoding='utf-8'))
    out = {}
    for f in fichiers:
        P = paroles.Prononciation({'langues': corpus[f]['langues']})
        for nom, evts in corpus[f]['lignes'].items():
            sons, _ = P.ligne([{'pitch': None} if e is None else {'pitch': 60, **e} for e in evts])
            for i, (toks, nuc, _) in sons.items():
                out[f, nom, i] = (tuple(toks), nuc)
    return out


def stable(chemin):
    """Deux passes du même code, ordre et répartition différents : nombre de syllabes différentes par jeu."""
    import random
    from concurrent.futures import ProcessPoolExecutor
    corpus = json.loads(Path(chemin).read_text(encoding='utf-8'))
    fichiers = [f for f, r in corpus.items() if 'lignes' in r]
    lots = []
    for graine, n in ((1, 4), (2, 3)):
        ordre = list(fichiers)
        random.Random(graine).shuffle(ordre)
        lots.append([(str(chemin), ordre[k::n]) for k in range(n)])
    with ProcessPoolExecutor(7) as ex:
        res = list(ex.map(_passe, lots[0] + lots[1]))
    a, b = {}, {}
    for r in res[:4]:
        a.update(r)
    for r in res[4:]:
        b.update(r)
    assert a.keys() == b.keys()
    diff = Counter(corpus[c[0]]['jeu'] for c in a if a[c] != b[c])
    pdf = Counter(corpus[f]['jeu'] for f in {c[0] for c in a if a[c] != b[c]})
    print(f"{len(fichiers)} PDF, {len(a)} syllabes ; différentes d'une passe à l'autre : "
          + ', '.join(f'{j} {diff[j]} ({pdf[j]} PDF)' for j in ('reglage', 'controle')))
    return sum(diff.values())


def affiche(res):
    for jeu in ('reglage', 'controle'):
        c = res.get(jeu)
        if not c:
            continue
        print(f"{jeu:9s} {c['lignes']} lignes, {c['syllabes']} syllabes | abandons {c['abandons']}/{c['mots_multi']} "
              f"mots ({c['abandons'] / max(1, c['mots_multi']):.2%}) | arbitre "
              f"(calage préféré) {c['arbitre']} | enchaînements {c['enchainements']} | coupés lus {c['coupes']}, recollés "
              f"{c['recolles']} | phrases fr {c['phrases_fr']} dont mot à mot {c['phrases_fr_divergentes']} | "
              f"syllabes changées par la phrase {c['syllabes_changees_phrase']} "
              f"({c['syllabes_changees_phrase'] / max(1, c['syllabes']):.2%}) | repli « a » {c['repli']} | "
              f"erreurs {c['erreurs']} | syllabes changées en tout (contre --avant) {c['syllabes_changees']} "
              f"({c['syllabes_changees'] / max(1, c['syllabes']):.2%})")


if __name__ == '__main__':
    opts = dict(a[2:].partition('=')[::2] for a in sys.argv[1:] if a.startswith('--'))
    t0 = time.time()
    if 'stable' in opts:
        n = stable(Path(opts.get('corpus') or CORPUS))
        print(f'({time.time() - t0:.0f} s)')
        sys.exit(1 if n else 0)
    corpus = json.loads(CORPUS.read_text(encoding='utf-8'))
    suppl = AVANT if 'avant' in opts else {}
    res = evalue(corpus, suppl, coupes_du_corpus(corpus), int(opts.get('exemples', 0)))
    affiche(res)
    print(f'({time.time() - t0:.0f} s)')
    if opts.get('sortie'):
        Path(opts['sortie']).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
