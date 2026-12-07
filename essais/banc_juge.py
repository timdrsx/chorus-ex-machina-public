"""Fiabilité du juge de prononciation (controle_paroles.py) par langue : français, latin, anglais (chantier I).

Des phrases dont la bonne prononciation est connue (les sons demandés par paroles.py) sont chantées par la vraie
voix quatre fois :
  - sain      : telles quelles ;
  - sain_bis  : telles quelles, second tirage (le rendu de DiffSinger varie d'un tirage à l'autre) ;
  - voyelle   : voyelle remplacée par une voyelle lointaine de la même table (a -> i, o -> i...) sur ~40 % des
                syllabes ;
  - consonne  : première consonne de la syllabe remplacée par une consonne lointaine (autre mode d'articulation :
                occlusive -> fricative ou nasale...) sur ~40 % des syllabes.
Chaque rendu est jugé contre les sons de la phrase saine : une syllabe abîmée doit avoir un score bas (le juge
« voit » la faute), une syllabe saine un score haut (pas de fausse alarme). Par langue : score moyen des syllabes
saines, part des saines sous le seuil (fausses alarmes), part des abîmées sous le seuil et ROC (sain contre abîmé).

Phrases : partitions du réglage seulement, chants « validation » du partage d'oreille_chant.jeu_oreille (jamais
appris par l'oreille, ni par une oreille réapprise sur les chants « apprentissage »). Français et latin : base de
la chorale ; anglais : base et jeu externe de réglage (MusicXML sources, livraisons/ext_reglage). Une phrase compte
pour une langue si au moins 80 % de ses syllabes sont dans cette langue. Projets relus dans livraisons/A/projets.
L'audio (16 kHz) et tout ce qu'il faut pour le rejuger sont gardés dans livraisons/I/juge : on rejuge en quelques
secondes avec une autre oreille ou une autre règle (mesure).

Usage (depuis la racine) :
  python -X utf8 essais/banc_juge.py rend fr,la,en N [--graine=1] [--fils=4]   N phrases par langue (reprenable)
  python -X utf8 essais/banc_juge.py mesure [--oreille=mel] [--detail]        juge les rendus gardés
Variables : CP_API=ancien (table jeton -> son d'avant le chantier I), CORRIGE_* de controle_paroles.
Durée : ~40 s par phrase sur le portable (quatre rendus), ~1 s pour la mesure de 100 phrases.
"""
import json
import pickle
import random
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant, paroles, projet  # noqa: E402
import abime_paroles as ap  # noqa: E402
import controle_paroles as cp  # noqa: E402
import jeux  # noqa: E402
import oreille_chant as oc  # noqa: E402

DOSSIER = Path('livraisons/I/juge')
RACINE = Path('livraisons/A/projets')
CORPUS_BASE = Path('livraisons/A/corpus_prononciation.json')
LIGNES_B = Path('livraisons/B/lignes.json')
PART_LANGUE = 0.8
PAR_FICHIER = 2  # phrases au plus par partition (diversité)
VARIANTES = ('sain', 'sain_bis', 'voyelle', 'consonne')
TAUX = 0.4
# consonne lointaine : autre mode d'articulation (famille cible, cherchée dans la table de la voix)
CONSONNE_LOINTAINE = {'p': 's', 'b': 'z', 't': 'm', 'd': 'l', 'k': 'l', 'ɡ': 'm', 'f': 'k', 'v': 'd', 's': 'm',
                      'z': 'k', 'ʃ': 'n', 'ʒ': 'p', 'm': 's', 'n': 'k', 'l': 't', 'r': 'm', 'j': 's', 'w': 't',
                      'θ': 'm', 'ð': 'k', 'tʃ': 'm', 'dʒ': 'l', 'ts': 'm', 'dz': 'l', 'h': 'n'}


def candidats(langue):
    """[fichier] du réglage, chants « validation », où la langue est présente."""
    out = set()
    base = json.loads(CORPUS_BASE.read_text(encoding='utf-8'))
    for f, r in base.items():
        if r.get('jeu') == 'reglage' and 'lignes' in r and langue in r.get('langues', ()):
            out.add(f)
    for f, r in json.loads(LIGNES_B.read_text(encoding='utf-8')).items():
        if r['jeu'] == 'reglage' and r['origine'] == 'ext_reglage' and r.get('langue_notee') == langue:
            out.add(f)
    return sorted(f for f in out if oc.jeu_oreille(f) == 'validation' and not jeux.controle(f))


def projet_de(f, memo):
    if f in memo:
        try:
            return projet.Projet(memo[f])
        except (KeyError, FileNotFoundError):
            pass
    P = projet.Projet.creer(Path(f).name, Path(f).read_bytes())
    P.lire()
    memo[f] = P.id
    return P


def consonne_lointaine(s, rng):
    """Syllabe dont la première consonne (attaque, sinon finale) est remplacée par une consonne lointaine."""
    toks, nuc, voy = list(s[0]), s[1], set(s[2])
    ordre = list(range(nuc)) + list(range(nuc + 1, len(toks)))
    for k in ordre:
        a = cp.ipa_de(toks[k])
        fa = cp.famille(a) if a else None
        if fa is None or fa in cp.MUETS or cp.est_voyelle_famille(fa) or fa not in CONSONNE_LOINTAINE:
            continue
        table = toks[k].split('/')[0]
        cible = CONSONNE_LOINTAINE[fa]
        nouv = next((f'{table}/{v}' for api, v in paroles.TABLES.get(table, {}).items()
                     if cp.famille(api) == cible), None)
        if nouv:
            toks[k] = nouv
            return (tuple(toks), nuc, tuple(sorted(voy)))
    return s


def variante(nom, idx, syl, rng):
    if nom in ('sain', 'sain_bis'):
        return {}
    new = {}
    for i in idx:
        if rng.random() < TAUX:
            new[i] = ap.voyelle_lointaine(syl[i]) if nom == 'voyelle' else consonne_lointaine(syl[i], rng)
    return new


def rend(langues, n, graine=1, fils=4):
    DOSSIER.mkdir(parents=True, exist_ok=True)
    (DOSSIER / 'audio').mkdir(exist_ok=True)
    projet.RACINE = RACINE.resolve()
    memo_f = RACINE / 'projets.json'
    memo = json.loads(memo_f.read_text(encoding='utf-8')) if memo_f.exists() else {}
    banques, t0 = {}, time.time()
    for L in langues:
        rng = random.Random(f'{graine}:{L}')
        fichiers = candidats(L)
        rng.shuffle(fichiers)
        faites = sorted(DOSSIER.glob(f'{L}_*.pkl'))
        print(f'{L} : {len(fichiers)} partitions candidates, {len(faites)} phrases déjà rendues', flush=True)
        k = len(faites)
        deja = {pickle.loads(f.read_bytes())['fichier'] for f in faites}
        for f in fichiers:
            if k >= n:
                break
            if f in deja:
                continue
            try:
                P = projet_de(f, memo)
                memo_f.write_text(json.dumps(memo, ensure_ascii=False, indent=0), encoding='utf-8')
                tmap, taches = P.taches(1.0)
            except Exception as e:  # noqa: BLE001
                print(Path(f).name, 'ERREUR', type(e).__name__, e, flush=True)
                continue
            reg = P.etat['reglages']
            pris = 0
            rng.shuffle(taches)
            for x in taches:
                if pris >= PAR_FICHIER or k >= n:
                    break
                _, rap = paroles.Prononciation(reg).ligne(x['evts'])
                lang = {i: r['langue'] for r in rap for i in r['idx']}
                cand = [ph for ph in ap.phrases_candidates(x['evts'], x['syl'], tmap)
                        if np.mean([lang.get(i) == L for i in ph if i in x['syl']]) >= PART_LANGUE]
                if not cand:
                    continue
                ph = rng.choice(cand)
                idx = [i for i in ph if i in x['syl']]
                cle_b = (x['banque'], x['style'])
                if cle_b not in banques:
                    banques.clear()
                    banques[cle_b] = chant.Banque(*cle_b, fils)
                rec = {'fichier': f, 'ligne': x['nom'], 'langue': L, 'phrase': ph, 'evts': x['evts'],
                       'syl': {i: x['syl'][i] for i in idx}, 'tmap': tmap, 'reglages': reg,
                       'respirer': x['p']['respirations'], 'langues': lang, 'variantes': {}}
                for v in VARIANTES:
                    new = variante(v, idx, x['syl'], rng)
                    a = cp.rend_phrase_seule(banques[cle_b], x['evts'], {**x['syl'], **new}, tmap, x['p'], ph)
                    a16 = (np.clip(resample_poly(a.astype(np.float64), 160, 441), -1, 1) * 32767).astype(np.int16)
                    nom_a = f'{L}_{k:03d}_{v}.npy'
                    np.save(DOSSIER / 'audio' / nom_a, a16)
                    rec['variantes'][v] = {'audio': nom_a, 'nouvelles': new}
                (DOSSIER / f'{L}_{k:03d}.pkl').write_bytes(pickle.dumps(rec))
                k += 1
                pris += 1
                print(f'{L} {k}/{n} ({time.time() - t0:.0f} s) {Path(f).name[:40]} {x["nom"]}', flush=True)


def touchees(rec, v):
    """(syllabes abîmées, dont voyelle changée) : sons vraiment changés (familles)."""
    t, vo = set(), set()
    for i, s in rec['variantes'][v]['nouvelles'].items():
        s0 = rec['syl'][i]
        if ap.familles_syl(s) != ap.familles_syl(s0):
            t.add(i)
            if ap.voyelle_syl(s) != ap.voyelle_syl(s0):
                vo.add(i)
    return t, vo


def juge_tout(oreille):
    """[(langue, variante, indice, score, voyelle, abîmée, voyelle changée, jeton du noyau)]."""
    out = []
    for f in sorted(DOSSIER.glob('*.pkl')):
        rec = pickle.loads(f.read_bytes())
        syl_sain = {i: rec['syl'][i] for i in rec['syl']}
        evts = rec['evts']
        syl_ligne = {i: (s if i not in syl_sain else syl_sain[i]) for i, s in syl_sain.items()}
        for v, d in rec['variantes'].items():
            a = np.load(DOSSIER / 'audio' / d['audio'])
            m = cp.mesure_ligne(oreille, a, cp.SR, evts, syl_ligne, rec['tmap'], rec['reglages'], rec['respirer'],
                                rec['langues'], garder=set(rec['phrase']))
            t, vo = touchees(rec, v) if v not in ('sain', 'sain_bis') else (set(), set())
            for s in m['syllabes']:
                out.append({'phrase': f.stem, 'langue': rec['langue'], 'variante': v, 'i': s['i'],
                            'score': s['score'], 'voyelle': s['voyelle'], 'abimee': s['i'] in t,
                            'voyelle_changee': s['i'] in vo, 'noyau': s['noyau'], 'texte': s['texte'],
                            'phones': s['phones']})
    return out


def resume(res, seuil=cp.SEUIL):
    out = {}
    for L in sorted({r['langue'] for r in res}) + ['tout']:
        g = [r for r in res if L == 'tout' or r['langue'] == L]
        sains = [r['score'] for r in g if r['variante'] in ('sain', 'sain_bis')]
        sv = [r['voyelle'] for r in g if r['variante'] in ('sain', 'sain_bis') and r['voyelle'] is not None]
        o = {'phrases': len({r['phrase'] for r in g}), 'sains': len(sains),
             'moyenne_saine': round(float(np.mean(sains)), 3),
             'fausses_alarmes': round(float(np.mean(np.array(sains) < seuil)), 3)}
        for v, cle in (('voyelle', 'voyelle_changee'), ('consonne', 'abimee')):
            ab = [r['score'] for r in g if r['variante'] == v and r[cle]]
            if ab:
                o[v] = {'n': len(ab), 'moyenne': round(float(np.mean(ab)), 3),
                        'vues': round(float(np.mean(np.array(ab) < seuil)), 3),
                        'roc': round(ap.auc(ab, sains), 3)}
        abv = [r['voyelle'] for r in g if r['variante'] == 'voyelle' and r['voyelle_changee'] and r['voyelle'] is not None]
        if abv and sv:
            o['roc_voyelle_seule'] = round(ap.auc(abv, sv), 3)
        out[L] = o
    return out


def affiche(out):
    print(f"{'langue':6s} {'phr.':>5s} {'saines':>6s} {'moy.':>6s} {'f.al.':>6s} | {'voyelle: vues':>13s} {'ROC':>6s} "
          f"| {'consonne: vues':>14s} {'ROC':>6s} | ROC voy. seule")
    for L, o in out.items():
        vo, co = o.get('voyelle', {}), o.get('consonne', {})
        print(f"{L:6s} {o['phrases']:5d} {o['sains']:6d} {o['moyenne_saine']:6.3f} {o['fausses_alarmes']:6.1%} | "
              f"{vo.get('vues', 0):13.1%} {vo.get('roc', 0):6.3f} | {co.get('vues', 0):14.1%} {co.get('roc', 0):6.3f}"
              f" | {o.get('roc_voyelle_seule', 0):.3f}")


if __name__ == '__main__':
    opts = dict(a[2:].partition('=')[::2] for a in sys.argv[1:] if a.startswith('--'))
    pos = [a for a in sys.argv[1:] if not a.startswith('--')]
    if pos[0] == 'rend':
        rend(pos[1].split(','), int(pos[2]), int(opts.get('graine', 1)), int(opts.get('fils', 4)))
    elif pos[0] == 'mesure':
        res = juge_tout(oc.Oreille(opts.get('oreille', 'mel')))
        out = resume(res)
        affiche(out)
        if 'sortie' in opts:
            Path(opts['sortie']).write_text(json.dumps({'resume': out, 'detail': res}, ensure_ascii=False),
                                            encoding='utf-8')
