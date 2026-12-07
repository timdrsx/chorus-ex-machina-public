"""Syllabes faibles du réglage rangées par cause (chantier I).

Entrée : mesures par syllabe de controle_paroles.py (base chantée, ou rendus de banc_juge.py), réglage seulement,
hors chants appris par l'oreille. Une syllabe est faible sous controle_paroles.SEUIL. Chaque syllabe faible reçoit
toutes les causes qui la concernent, et une cause principale (la première de la liste ci-dessous qui s'applique) :

  texte      : texte sans voyelle écrite ou illisible (« m », « kg », « b.f. ») : défaut de lecture, pas de chant ;
  transcription : paroles.py d'aujourd'hui transcrit la syllabe autrement que les sons chantés (corrigé depuis
               par A, B ou ce chantier) ; anglais hors du dictionnaire CMU (lu par espeak-ng) ;
  liaison    : la syllabe commence par une voyelle et suit, dans la phrase, un mot terminé par une consonne écrite
               (liaison ou enchaînement possible), ou paroles.py d'aujourd'hui lui ajoute une consonne d'attaque ;
  diphtongue : noyau diphtongue anglaise (ay, aw, oy, ey, ow) ;
  courte     : note (syllabe) de moins de 0,3 s ;
  extreme    : note hors de la tessiture confortable du pupitre (trop aiguë ou trop grave) ;
  grappe     : deux consonnes ou plus en attaque ou en finale, dont une faible ;
  hiatus     : syllabe sans consonne d'attaque après une syllabe finie par une voyelle (deux voyelles se suivent) ;
  voix       : la voyelle (ou la consonne) faible est un son que la voix rend mal partout (taux de faibles de ce
               jeton au moins 1,5 fois celui de la langue) ;
  autre      : aucune des causes ci-dessus.

Usage : python -X utf8 essais/causes_prononciation.py [mesures.json | banc_juge] [--exemples=8] [--sortie=f.json]
"""
import collections
import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import paroles  # noqa: E402
import jeux  # noqa: E402

SEUIL = 0.25
CORPUS = Path('livraisons/A/corpus_prononciation.json')
DIPHTONGUES_EN = {'en/ay', 'en/aw', 'en/oy', 'en/ey', 'en/ow'}
COURTE = 0.3
# tessiture confortable (midi) par pupitre ; au-delà : « extrême »
TESSITURE = {'soprano': (60, 74), 'alto': (55, 69), 'ténor': (48, 64), 'basse': (41, 57)}
CAUSES = ('texte', 'transcription', 'liaison', 'diphtongue', 'courte', 'extreme', 'grappe', 'hiatus', 'voix',
          'autre')


def pupitre(nom, hauteurs):
    n = nom.lower()
    for p, mots in (('soprano', ('sop', 'dessus', 's1', 's2')), ('alto', ('alto', 'contralto', 'mezzo')),
                    ('ténor', ('tén', 'ten', 't1', 't2')), ('basse', ('bass', 'bar', 'b1', 'b2'))):
        if any(m in n for m in mots):
            return p
    med = float(np.median(hauteurs)) if hauteurs else 60
    return min(TESSITURE, key=lambda p: abs(sum(TESSITURE[p]) / 2 - med))


def mesures_banc_juge():
    """Rendus sains de banc_juge.py jugés par le juge courant, au format de controle_paroles.py base."""
    import pickle
    import banc_juge as bj
    import controle_paroles as cp
    import oreille_chant as oc
    oreille = oc.Oreille('mel')
    out = {}
    for f in sorted(bj.DOSSIER.glob('*.pkl')):
        rec = pickle.loads(f.read_bytes())
        a = np.load(bj.DOSSIER / 'audio' / rec['variantes']['sain']['audio'])
        m = cp.mesure_ligne(oreille, a, cp.SR, rec['evts'], rec['syl'], rec['tmap'], rec['reglages'], rec['respirer'],
                            rec['langues'], garder=set(rec['phrase']))
        out.setdefault(rec['fichier'], {})[f"{rec['ligne']}#{f.stem}"] = m
    return out


def charge(entree, appris):
    res = mesures_banc_juge() if entree == 'banc_juge' else json.loads(Path(entree).read_text(encoding='utf-8'))
    S = []
    for f, lignes in res.items():
        if f in appris or jeux.jeu(f) != 'reglage':
            continue
        for nom, r in lignes.items():
            syls = sorted(r.get('syllabes', []), key=lambda s: s['i'])
            h = [s['hauteur'] for s in syls]
            pu = pupitre(nom, h)
            for k, s in enumerate(syls):
                S.append(dict(s, f=f, ligne=nom, pupitre=pu, prec=syls[k - 1] if k else None))
    return S


def actuelles(S):
    """{(f, ligne): {i: jetons}} : transcription de paroles.py d'aujourd'hui pour les lignes du corpus."""
    corpus = json.loads(CORPUS.read_text(encoding='utf-8'))
    out = {}
    for f, ligne in {(s['f'], s['ligne']) for s in S}:
        r = corpus.get(f, {})
        evts = r.get('lignes', {}).get(ligne.split('#')[0])
        if not evts:
            continue
        ev = [{'pitch': None} if e is None else {'pitch': 60, **e} for e in evts]
        try:
            syl, _ = paroles.Prononciation({'langues': r['langues']}).ligne(ev)
        except Exception:  # noqa: BLE001
            continue
        out[(f, ligne)] = ({i: list(t) for i, (t, _, _) in syl.items()}, ev)
    return out


def attaque_coda(s):
    j = s['jetons'].index(s['noyau']) if s['noyau'] in s['jetons'] else 0
    return j, len(s['jetons']) - 1 - j


def causes(s, act, taux_jeton, taux_langue, cmu_absent):
    out = []
    t = s['texte'] or ''
    if not re.search(r'[aeiouyàâäéèêëîïôöùûüœæáíóú]', t.lower()):
        out.append('texte')
    a = act.get((s['f'], s['ligne']))
    nouv = a[0].get(s['i']) if a else None
    if nouv is not None and nouv != s['jetons']:
        out.append('transcription')
    elif s['langue'] == 'en' and cmu_absent(t):
        out.append('transcription')
    na, nc = attaque_coda(s)
    if a and s['langue'] == 'fr' and na == 0 and s['prec'] is not None:
        ev = a[1]
        p = ev[s['prec']['i']] if s['prec']['i'] < len(ev) else None
        if p and p.get('syl', 'single') in ('end', 'single') and re.search(r'[bcdfgklmnpqrstvxz]$',
                                                                            (p.get('texte') or '').lower()):
            out.append('liaison')
    if nouv is not None and nouv != s['jetons'] and s['jetons'] and nouv[-len(s['jetons']):] == s['jetons']:
        out.append('liaison')  # consonne ajoutée en tête par paroles.py d'aujourd'hui
    if s['noyau'] in DIPHTONGUES_EN:
        out.append('diphtongue')
    if s['duree'] < COURTE:
        out.append('courte')
    lo, hi = TESSITURE[s['pupitre']]
    if s['hauteur'] > hi or s['hauteur'] < lo:
        out.append('extreme')
    cons = [p for p in s['phones'] if not p[2]]
    if (na >= 2 or nc >= 2) and cons and min(p[1] for p in cons) < SEUIL:
        out.append('grappe')
    if na == 0 and s['prec'] is not None and s['prec']['jetons'] and s['prec']['jetons'][-1] == s['prec']['noyau']:
        out.append('hiatus')
    faible = [p for p in s['phones'] if p[1] < SEUIL]
    jetons_faibles = []
    for p in faible:
        if p[2]:
            jetons_faibles.append(s['noyau'])
    if any(taux_jeton.get(j, 0) >= 1.5 * taux_langue[s['langue']] for j in jetons_faibles):
        out.append('voix')
    return list(dict.fromkeys(out)) or ['autre']


def analyse(S, exemples=8):
    act = actuelles(S)
    par_jeton = collections.defaultdict(list)
    par_langue = collections.defaultdict(list)
    for s in S:
        par_jeton[s['noyau']].append(s['score'] < SEUIL)
        par_langue[s['langue']].append(s['score'] < SEUIL)
    taux_jeton = {j: float(np.mean(v)) for j, v in par_jeton.items() if len(v) >= 30}
    taux_langue = {L: float(np.mean(v)) for L, v in par_langue.items()}

    def cmu_absent(t):
        m = paroles.nettoie_syllabe(t).lower()
        return bool(m) and paroles.cmu(m) is None
    faibles = [s for s in S if s['score'] < SEUIL]
    out = {}
    for L in ('fr', 'la', 'en', 'tout'):
        g = [s for s in faibles if L == 'tout' or s['langue'] == L]
        n_tot = sum(1 for s in S if L == 'tout' or s['langue'] == L)
        toutes, princ, ex = collections.Counter(), collections.Counter(), collections.defaultdict(list)
        for s in g:
            c = causes(s, act, taux_jeton, taux_langue, cmu_absent)
            toutes.update(c)
            princ[c[0]] += 1
            if len(ex[c[0]]) < exemples:
                ex[c[0]].append(f"{s['texte']} ({' '.join(x.split('/')[1] for x in s['jetons'])}, {s['score']:.2f}, "
                                f"{s['duree']:.2f} s, midi {s['hauteur']}) [{Path(s['f']).stem[:30]}]")
        out[L] = {'syllabes': n_tot, 'faibles': len(g),
                  'principale': {c: princ[c] for c in CAUSES if princ[c]},
                  'toutes': {c: toutes[c] for c in CAUSES if toutes[c]}, 'exemples': dict(ex)}
        print(f'== {L} : {len(g)} faibles sur {n_tot} syllabes ({len(g) / max(1, n_tot):.1%})')
        for c in CAUSES:
            if toutes[c]:
                print(f'   {c:14s} principale {princ[c]:5d} ({princ[c] / max(1, len(g)):5.1%})   '
                      f'toutes {toutes[c]:5d} ({toutes[c] / max(1, len(g)):5.1%})')
        if L != 'tout':
            for c in CAUSES:
                for e in ex.get(c, [])[:exemples]:
                    print(f'      {c}: {e}')
    jet = sorted(((j, len(par_jeton[j]), v) for j, v in taux_jeton.items()), key=lambda x: -x[2])
    out['jetons'] = {j: {'n': n, 'faibles': round(v, 3)} for j, n, v in jet}
    return out


if __name__ == '__main__':
    opts = dict(a[2:].partition('=')[::2] for a in sys.argv[1:] if a.startswith('--'))
    pos = [a for a in sys.argv[1:] if not a.startswith('--')]
    z = np.load('livraisons/03/modeles/sonde_mel.npz')
    S = charge(pos[0] if pos else 'livraisons/03/controle_paroles_base.json', {str(x) for x in z['chants']})
    out = analyse(S, int(opts.get('exemples', 8)))
    if 'sortie' in opts:
        Path(opts['sortie']).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
