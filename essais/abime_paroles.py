"""Validation de la mesure de prononciation (controle_paroles.py) sur des pistes abîmées exprès.

Des phrases de lignes des chants « validation » (partage du réglage d'oreille_chant.py, jamais vus par la sonde ;
déjà chantées par controle_chant.py base) sont rechantées par la vraie voix avec des paroles abîmées, puis
mesurées contre les paroles prévues :
  - echange   : syllabes voisines échangées deux à deux (environ 40 % des syllabes) ;
  - decalage  : paroles décalées d'une note (chaque syllabe chantée sur la note suivante) ;
  - voyelle   : voyelle remplacée par une voyelle lointaine (a -> i, o -> i, e -> u...) sur 40 % des syllabes ;
  - langue    : phrase prononcée selon les règles d'une autre langue (latin -> anglais, français -> anglais,
                anglais -> français, allemand / italien / espagnol -> français).
Seules comptent comme « abîmées » les syllabes dont les sons changent vraiment (familles de sons) ; on distingue
celles dont la voyelle change. Les mêmes phrases saines (audio de la base) donnent la référence : le score
« normal ». Rendus sains autrement (ce que fera le chantier 02) : la même phrase rechantée telle quelle
(« sain_rendu », variation naturelle du rendu) et avec 8 passes de diffusion au lieu de 20 (« sain_8passes ») ;
leur score doit rester normal.
Résultat : livraisons/03/abime.json, puis le résumé (part des syllabes abîmées sous le seuil, part des
syllabes saines sous le seuil, aire sous la courbe ROC), par type et par langue.

Usage : python -X utf8 essais/controle_paroles.py abime N [graine]   (N lignes des chants « validation »)
        python -X utf8 essais/controle_paroles.py remesure entree.json --oreille=c6   (mêmes phrases, autre oreille)
        python -X utf8 essais/abime_paroles.py [abime.json]           (résumé seul)
"""
import functools
import hashlib
import json
import random
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant, paroles  # noqa: E402
import oreille_chant as oc  # noqa: E402

AUDIO = Path('livraisons/03/abime_audio')
TYPES = ('echange', 'decalage', 'voyelle', 'langue')
SAINS = {'sain_rendu': None, 'sain_8passes': 8}
AUTRE_LANGUE = {'la': 'en', 'fr': 'en', 'en': 'fr', 'de': 'fr', 'it': 'fr', 'es': 'fr'}
VOYELLE_LOINTAINE = {'a': 'i', 'e': 'u', 'i': 'a', 'o': 'i', 'u': 'a', 'y': 'a', 'ə': 'i', 'ɑ̃': 'i', 'ɔ̃': 'i',
                     'ɛ̃': 'u'}


def _cp():
    import controle_paroles
    return controle_paroles


def familles_syl(s):
    cp = _cp()
    if s is None:
        return ()
    out = []
    for t in s[0]:
        a = cp.ipa_de(t)
        f = cp.famille(a) if a else None
        if f and f not in cp.MUETS:
            out.append(f)
    return tuple(out)


def voyelle_syl(s):
    cp = _cp()
    a = cp.ipa_de(s[0][s[1]])
    return cp.famille(a) if a else None


def voyelle_lointaine(s):
    """Syllabe (jetons, noyau, voyelles) avec sa voyelle remplacée par une voyelle lointaine de la même table."""
    cp = _cp()
    toks, nuc, voy = list(s[0]), s[1], set(s[2])
    table = toks[nuc].split('/')[0]
    fa = cp.famille(cp.ipa_de(toks[nuc]) or 'a')
    cible = VOYELLE_LOINTAINE.get(fa, 'a')
    nouv = next((f'{table}/{v}' for k, v in paroles.TABLES.get(table, {}).items() if cp.famille(k) == cible), None)
    if nouv is None:
        return s
    toks[nuc] = nouv
    return (tuple(toks), nuc, tuple(sorted(voy | {nouv})))


def abime(type_, idx, syl, autre, rng):
    """Nouvelles syllabes des évènements idx (dans l'ordre de la phrase) pour ce type de dégât."""
    new = {i: syl[i] for i in idx}
    if type_ == 'echange':
        k = 0
        while k + 1 < len(idx):
            if rng.random() < 0.4:
                a, b = idx[k], idx[k + 1]
                new[a], new[b] = syl[b], syl[a]
                k += 2
            else:
                k += 1
    elif type_ == 'decalage':
        for k in range(1, len(idx)):
            new[idx[k]] = syl[idx[k - 1]]
    elif type_ == 'voyelle':
        for i in idx:
            if rng.random() < 0.4:
                new[i] = voyelle_lointaine(syl[i])
    elif type_ == 'langue':
        for i in idx:
            if i in autre:
                new[i] = autre[i]
    return new


def phrases_candidates(evts, syl, tmap):
    """[(indices des syllabes de la phrase)] : phrases de 4 syllabes ou plus, d'au plus 15 s."""
    out, cur = [], []
    for i, e in enumerate(evts + [{'pitch': None}]):
        if e['pitch'] is None:
            if cur:
                idx = [k for k in cur if k in syl]
                if len(idx) >= 4 and tmap(evts[cur[-1]]['t'] + evts[cur[-1]]['dur']) - tmap(evts[cur[0]]['t']) <= 15:
                    out.append(cur)
            cur = []
        else:
            cur.append(i)
    return out


def nom_audio(cle):
    return hashlib.sha1(repr(cle).encode('utf-8')).hexdigest()[:16] + '.npy'


def rendu(bank, evts, syl, tmap, p, garder, cle):
    """Audio 16 kHz de la phrase qui contient garder, rendue seule avec le vrai silence qui la précède, gardé dans
    AUDIO (la mesure se refait sans rechanter). La clé contient la ligne, les réglages et les syllabes chantées :
    un autre tirage ne reprend jamais un audio qui ne lui correspond pas."""
    f = AUDIO / nom_audio(cle)
    if f.exists():
        return np.load(f), f.name
    a = _cp().rend_phrase_seule(bank(), evts, syl, tmap, p, garder)
    a16 = (np.clip(resample_poly(a.astype(np.float64), 160, 441), -1, 1) * 32767).astype(np.int16)
    AUDIO.mkdir(parents=True, exist_ok=True)
    np.save(f, a16)
    return a16, f.name


def main(oreille, n, graine, racine, sortie='livraisons/03/abime.json', par_ligne=2):
    cp = _cp()
    rng = random.Random(graine)
    chants = json.loads(Path('livraisons/03/controle_chant.json').read_text(encoding='utf-8'))
    lignes = [(f, r['projet'], nom) for f, r in chants.items()
              if r.get('lignes') and oc.jeu_oreille(f) == 'validation' for nom in r['lignes']]
    rng.shuffle(lignes)
    sortie = Path(sortie)
    tout = json.loads(sortie.read_text(encoding='utf-8')) if sortie.exists() else []
    faites = {(x['projet'], x['ligne']) for x in tout}
    banques = {}
    for f, pid, nom in lignes:
        if len({(x['projet'], x['ligne']) for x in tout}) >= n:
            break
        if (pid, nom) in faites:
            continue
        t0 = time.time()
        P = cp._projet(pid, racine)
        tmap, taches = P.taches(1.0)
        x = next(t for t in taches if t['nom'] == nom)
        evts, syl, p = x['evts'], x['syl'], x['p']
        stem = P.dir / 'stems16' / f"{x['cle']}.npy"
        if not stem.exists():
            continue
        sain = np.load(stem)
        reg = P.etat['reglages']
        _, rap = paroles.Prononciation(reg).ligne(evts)
        langues = {i: r['langue'] for r in rap for i in r['idx']}
        cand = phrases_candidates(evts, syl, tmap)
        if not cand:
            continue
        L0 = max(set(langues.values()), key=list(langues.values()).count) if langues else 'la'
        reg_autre = dict(reg, langues=[AUTRE_LANGUE.get(L0, 'en')])
        autre, _ = paroles.Prononciation(reg_autre).ligne(evts)
        autre = {i: (tuple(t), k, tuple(sorted(v))) for i, (t, k, v) in autre.items()}
        cle_b = (x['banque'], x['style'])

        def bank():
            if cle_b not in banques:
                banques.clear()
                banques[cle_b] = chant.Banque(*cle_b, 2)
            return banques[cle_b]
        for ph in rng.sample(cand, min(par_ligne, len(cand))):
            keep = set(ph)
            idx = [i for i in ph if i in syl]
            # temps calculés sur toute la ligne (vrai silence avant la phrase), seule cette phrase est mesurée
            mesure = functools.partial(cp.mesure_ligne, oreille, sr=cp.SR, evts=evts, syl=syl, tmap=tmap,
                                       reglages=reg, respirer=p['respirations'], langues=langues, garder=keep)
            sc_sain = {s_['i']: [s_['score'], s_['voyelle']] for s_ in mesure(sain)['syllabes']}
            base_cle = (x['cle'], idx[0], sorted(p.items()))
            for type_, passes in SAINS.items():
                audio, fa = rendu(bank, evts, syl, tmap, dict(p, steps=passes or p['steps']), keep,
                                  base_cle + (type_,))
                tout.append({'projet': pid, 'ligne': nom, 'type': type_, 'langue': L0, 'audio': fa, 'gap_reel': True,
                             'syllabes': [dict(s_, abimee=False, sain=sc_sain.get(s_['i']))
                                          for s_ in mesure(audio)['syllabes']]})
            for type_ in TYPES:
                new = abime(type_, idx, syl, autre, rng)
                touchees = {i for i in idx if familles_syl(new[i]) != familles_syl(syl[i])}
                if not touchees:
                    continue
                voy = {i for i in touchees if voyelle_syl(new[i]) != voyelle_syl(syl[i])}
                audio, fa = rendu(bank, evts, {**syl, **new}, tmap, p, keep,
                                  base_cle + (type_, sorted(new.items())))
                tout.append({'projet': pid, 'ligne': nom, 'type': type_, 'langue': L0, 'audio': fa, 'gap_reel': True,
                             'syllabes': [dict(s_, abimee=s_['i'] in touchees, voyelle_changee=s_['i'] in voy,
                                               sain=sc_sain.get(s_['i'])) for s_ in mesure(audio)['syllabes']]})
        print(f"{len({(x['projet'], x['ligne']) for x in tout})}/{n} {nom} ({L0}) {time.time() - t0:.0f} s",
              flush=True)
        sortie.write_text(json.dumps(tout, ensure_ascii=False), encoding='utf-8')
    resume(tout)


def remesure(oreille, entree, sortie, racine):
    """Les mêmes phrases abîmées (audio gardé dans AUDIO, étiquettes d'entree) mesurées par une autre oreille."""
    cp = _cp()
    tout = json.loads(Path(entree).read_text(encoding='utf-8'))
    out, projets, sautees = [], {}, 0
    t0 = time.time()
    for x in tout:
        if x['projet'] not in projets:
            P = cp._projet(x['projet'], racine)
            projets.clear()
            projets[x['projet']] = (P, *P.taches(1.0))
        P, tmap, taches = projets[x['projet']]
        t = next(t for t in taches if t['nom'] == x['ligne'])
        evts, syl, p = t['evts'], t['syl'], t['p']
        if not x['syllabes']:
            continue
        i0 = min(s['i'] for s in x['syllabes'])
        ph = next(c for c in phrases_candidates(evts, syl, tmap) if i0 in c)
        keep = set(ph)
        idx = [i for i in ph if i in syl]
        reg = P.etat['reglages']
        _, rap = paroles.Prononciation(reg).ligne(evts)
        langues = {i: r['langue'] for r in rap for i in r['idx']}
        commun = dict(sr=cp.SR, tmap=tmap, reglages=reg, respirer=p['respirations'], langues=langues)
        # la référence (ligne entière chantée) se mesure avec les temps de toute la ligne ; un rendu de phrase seule
        # ancien (sans 'gap_reel') a été chanté après un long silence : ses temps sont ceux de la phrase isolée
        mesure_ref = functools.partial(cp.mesure_ligne, oreille, evts=evts, syl=syl, garder=keep, **commun)
        if x.get('gap_reel'):
            mesure = mesure_ref
        else:
            ev_m = [e if i in keep else dict(e, pitch=None) for i, e in enumerate(evts)]
            mesure = functools.partial(cp.mesure_ligne, oreille, evts=ev_m, syl={i: syl[i] for i in idx}, **commun)
        stem = P.dir / 'stems16' / f"{t['cle']}.npy"
        if not stem.exists():  # paroles.py a changé la ligne depuis le rendu : l'audio ne correspond plus
            sautees += 1
            continue
        ref = mesure_ref(np.load(stem))
        sc_sain = {s_['i']: [s_['score'], s_['voyelle']] for s_ in ref['syllabes']}
        f = AUDIO / x.get('audio', nom_audio((x['projet'], x['ligne'], idx[0], x['type'])))
        r = mesure(np.load(f))
        lab = {s_['i']: s_ for s_ in x['syllabes']}
        out.append(dict(x, syllabes=[dict(s_, abimee=lab.get(s_['i'], {}).get('abimee', False),
                                          voyelle_changee=lab.get(s_['i'], {}).get('voyelle_changee', False),
                                          sain=sc_sain.get(s_['i'])) for s_ in r['syllabes']]))
    print(f'{len(out)} phrases remesurées, {sautees} sautées (ligne changée par paroles.py) '
          f'({time.time() - t0:.0f} s)')
    Path(sortie).write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')
    return resume(out)


def auc(pos, neg):
    """Probabilité qu'une syllabe abîmée ait un score plus bas qu'une saine (1 = séparation parfaite)."""
    if not pos or not neg:
        return None
    a, b = np.array(pos), np.array(neg)
    return float(np.mean(a[:, None] < b[None, :]) + 0.5 * np.mean(a[:, None] == b[None, :]))


def _cle(x):
    return (x['projet'], x['ligne'], min(s['i'] for s in x['syllabes']) if x['syllabes'] else -1)


def resume(tout, seuil=None):
    """Séparation sain / abîmé, par syllabe et par phrase, pour le score complet et pour la voyelle seule. Le
    seuil par défaut laisse 5 % des syllabes saines sous lui (calibration sur les pistes saines)."""
    out = {}
    for k, nom in ((0, 'score'), (1, 'voyelle')):
        sains = {}
        for x in tout:
            for s in x['syllabes']:
                if s['sain'] is not None and s['sain'][k] is not None:
                    sains[(x['projet'], x['ligne'], s['i'])] = (s['sain'][k], x['langue'])
        neg = np.array([v for v, _ in sains.values()])
        if not len(neg):
            continue
        sl = float(np.percentile(neg, 5)) if seuil is None else seuil
        ph_sain = {}
        for x in tout:
            v = [s['sain'][k] for s in x['syllabes'] if s['sain'] is not None and s['sain'][k] is not None]
            if v:
                ph_sain[_cle(x)] = float(np.mean(v))
        print(f"== {nom} : {len(neg)} syllabes saines, moyenne {neg.mean():.3f}, centiles 1/5/10 % "
              f"{np.percentile(neg, 1):.2f} / {np.percentile(neg, 5):.2f} / {np.percentile(neg, 10):.2f} ; "
              f"seuil {sl:.2f} ; {len(ph_sain)} phrases saines, moyenne {np.mean(list(ph_sain.values())):.3f}")
        for L in sorted({L for _, L in sains.values()}):
            v = np.array([s_ for s_, LL in sains.values() if LL == L])
            print(f"   sain {L}: {len(v)} syllabes, moyenne {v.mean():.3f}, sous le seuil {np.mean(v < sl):.1%}")
        res = {}
        for t in tuple(SAINS) + TYPES:
            xs = [x for x in tout if x['type'] == t]
            sk = 'voyelle' if k else 'score'
            pos = [s[sk] for x in xs for s in x['syllabes'] if (s['abimee'] or t in SAINS) and s[sk] is not None]
            pv = [s[sk] for x in xs for s in x['syllabes'] if s.get('voyelle_changee') and s[sk] is not None]
            if not pos:
                continue
            # phrase : moyenne de toutes ses syllabes, comparée à la même phrase saine
            ecarts = [np.mean([s[sk] for s in x['syllabes'] if s[sk] is not None]) - ph_sain[_cle(x)]
                      for x in xs if _cle(x) in ph_sain]
            phr = [np.mean([s[sk] for s in x['syllabes'] if s[sk] is not None]) for x in xs]
            r = {'syllabes': len(pos), 'moyenne': float(np.mean(pos)), 'sous_seuil': float(np.mean(np.array(pos) < sl)),
                 'roc': auc(pos, list(neg)), 'phrases': len(phr), 'ecart_phrase': float(np.mean(ecarts)),
                 'roc_phrase': auc(phr, list(ph_sain.values()))}
            if pv:
                r.update(voyelle_changee=len(pv), sous_seuil_voyelle_changee=float(np.mean(np.array(pv) < sl)),
                         roc_voyelle_changee=auc(pv, list(neg)))
            r['ecarts'] = [float(e) for e in ecarts]
            res[t] = r
            extra = (f", dont voyelle changée {len(pv)} : vues {r['sous_seuil_voyelle_changee']:.1%} ROC "
                     f"{r['roc_voyelle_changee']:.3f}") if pv else ''
            print(f"  {t:12s} {len(pos):5d} syll., moyenne {r['moyenne']:.3f}, sous le seuil {r['sous_seuil']:.1%}, "
                  f"ROC {r['roc']:.3f}{extra} | phrases {len(phr)} : écart à la saine {r['ecart_phrase']:+.3f}, "
                  f"ROC {r['roc_phrase']:.3f}")
        # comparaison appariée (usage du chantier 02) : écart de la phrase à la même phrase saine, rendus sains
        # autrement contre rendus abîmés
        ec_sains = sum((res[t]['ecarts'] for t in SAINS if t in res), [])
        if ec_sains:
            print(f"  écart apparié des rendus sains : centiles 1/5/50 % {np.percentile(ec_sains, 1):+.3f} / "
                  f"{np.percentile(ec_sains, 5):+.3f} / {np.percentile(ec_sains, 50):+.3f}")
            for t in TYPES:
                if t in res:
                    e = res[t]['ecarts']
                    res[t]['roc_apparie'] = auc(e, ec_sains)
                    res[t]['vues_apparie'] = float(np.mean(np.array(e) < np.percentile(ec_sains, 1)))
                    print(f"  {t:12s} écart apparié médian {np.median(e):+.3f}, ROC {res[t]['roc_apparie']:.3f}, "
                          f"sous le 1er centile des sains {res[t]['vues_apparie']:.1%}")
        out[nom] = {'seuil': sl, 'sains': len(neg), 'moyenne_saine': float(neg.mean()), 'types': res}
    return out


if __name__ == '__main__':
    resume(json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else 'livraisons/03/abime.json')
                      .read_text(encoding='utf-8')))
