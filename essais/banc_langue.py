"""Banc du choix de la langue des paroles (chantier B).

Vérités, sans relecture humaine :
- « pièce » : pièces d'une seule langue connue. Jeux externes : ext_reglage (réglage) et B1 (contrôle), paroles lues
  dans le MusicXML source, langue notée par collecte_externe.langue (mots courants, liste indépendante de celle de
  paroles.py). Base : PDF numériques (eval_vect.json), langue notée par la même règle sur les mots lus. Les mots
  communs à plusieurs langues chantées (alleluia, amen, hosanna...) ne comptent pas. Une pièce n'entre que si la
  règle la note nettement (score de la langue notée >= 2 fois celui de la suivante).
- « mélange » : cas mixtes construits. Dans une pièce d'une langue X, une fenêtre de temps reçoit dans toutes ses
  voix le même passage d'une pièce d'une autre langue Y (du même jeu). Vérité exacte : Y dans la fenêtre, X ailleurs.
- « accord » : sans vérité, part des mots chantés au même instant avec le même texte par plusieurs voix qui
  reçoivent des langues différentes.

Usage (depuis la racine) :
  python -X utf8 essais/banc_langue.py extrait [-j=8]   lit les partitions une fois (livraisons/B/lignes.json)
  python -X utf8 essais/banc_langue.py mesure [revision|courant] [--controle] [--sortie=f.json]
Le contrôle ne s'affiche que sur option (mesure finale).
"""
import json
import os
import random
import re
import sys
import tempfile
from collections import Counter, defaultdict
from fractions import Fraction as F
from pathlib import Path

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
import jeux  # noqa: E402

SORTIE = Path('livraisons/B/lignes.json')
CODES = {'italien': 'it', 'latin': 'la', 'français': 'fr', 'anglais': 'en', 'allemand': 'de', 'espagnol': 'es'}
# mots chantés tels quels dans toutes les langues : pas d'indice, pas de vérité
NEUTRES = {'alleluia', 'alleluja', 'halleluja', 'hallelujah', 'amen', 'hosanna', 'osanna', 'kyrie', 'eleison',
           'christe', 'gloria', 'ave', 'maria', 'jesu', 'jesus', 'noel', 'noël', 'nowell', 'o', 'oh', 'ah', 'la', 'lo',
           'gloria', 'emmanuel', 'israel', 'sion', 'zion', 'hallelu', 'hm', 'mm', 'ooh', 'a'}


# --- extraction ------------------------------------------------------------------------

def _evts_compacts(evts):
    return [[str(e['t']), str(e['dur']), e['pitch'], e.get('texte'), e.get('syl')] for e in evts]


def _lit_un(job):
    f, origine, langue_notee = job
    os.environ.setdefault('PYTHONWARNINGS', 'ignore')
    from moteur import lecture, lignes as mlignes
    try:
        if f.lower().endswith('.pdf'):
            # lecture exacte seule : un PDF qu'elle ne lit pas n'irait qu'à la reconnaissance optique (lente)
            part = lecture._vectoriel_ou_rien(Path(f), None, [])
            if not part:
                raise RuntimeError('lecture exacte impossible')
        else:
            with tempfile.TemporaryDirectory() as t:
                part = lecture.lire(f, t, reprises=True, enchainer=1)
        st = mlignes.structure_auto(part)
        L = mlignes.toutes(part, st)
        return f, {'origine': origine, 'jeu': jeux.jeu(f), 'langue_notee': langue_notee,
                   'lignes': {k: _evts_compacts(v['evts']) for k, v in L.items()}}
    except Exception as e:  # noqa: BLE001 - une partition illisible ne compte pas
        return f, {'origine': origine, 'jeu': jeux.jeu(f), 'erreur': f'{type(e).__name__}: {e}'}


def travaux():
    out = []
    for x in json.loads(Path('essais/eval_vect.json').read_text(encoding='utf-8')):
        if Path(x['f']).exists():
            out.append((x['f'], 'base', None))
    for nom in ('ext_reglage', 'b1'):
        for x in json.loads(Path(f'livraisons/{nom}/jeu.json').read_text(encoding='utf-8')):
            src = Path(x.get('source', '').replace('\\', '/'))
            if x.get('garde') and x.get('langue') in CODES and src.exists():
                out.append((str(src).replace('\\', '/'), nom, CODES[x['langue']]))
    # les PDF des mêmes jeux, lus par le lecteur exact comme ceux de la base : mêmes défauts de lecture (traits
    # d'union perdus, indications d'interprétation lues comme paroles...)
    for nom in ('ext_reglage', 'ext_logiciels', 'b1', 'ext_logiciels_ctrl'):
        for x in json.loads(Path(f'livraisons/{nom}/jeu.json').read_text(encoding='utf-8')):
            pdf = Path(x.get('pdf', '').replace('\\', '/'))
            if x.get('garde') and x.get('langue') in CODES and pdf.exists():
                out.append((str(pdf).replace('\\', '/'), nom + '_pdf', CODES[x['langue']]))
    return out


def extrait(n=8):
    from concurrent.futures import ProcessPoolExecutor
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    tout = json.loads(SORTIE.read_text(encoding='utf-8')) if SORTIE.exists() else {}
    jobs = [j for j in travaux() if j[0] not in tout]
    print(len(jobs), 'partitions à lire', flush=True)
    from concurrent.futures import as_completed
    with ProcessPoolExecutor(n) as ex:
        futs = [ex.submit(_lit_un, j) for j in jobs]
        for k, fu in enumerate(as_completed(futs)):
            f, r = fu.result()
            tout[f] = r
            if k % 20 == 0 or k == len(jobs) - 1:
                print(k + 1, '/', len(jobs), f, r.get('erreur', ''), flush=True)
                SORTIE.write_text(json.dumps(tout, ensure_ascii=False), encoding='utf-8')
    SORTIE.write_text(json.dumps(tout, ensure_ascii=False), encoding='utf-8')


# --- chargement ------------------------------------------------------------------------

def _evts(compact):
    return [{'t': F(t), 'dur': F(d), 'pitch': p, **({'texte': x} if x else {}), **({'syl': s} if s else {})}
            for t, d, p, x, s in compact]


def mots_de(evts, nettoie):
    """[(indices des syllabes, mot nettoyé en minuscules, t)] d'une ligne."""
    out, cur = [], None
    for i, e in enumerate(evts):
        if e['pitch'] is None or not e.get('texte'):
            if e['pitch'] is None:
                cur = None
            continue
        syl = e.get('syl', 'single')
        if cur is None or syl in ('begin', 'single'):
            cur = [[], '', e['t']]
            out.append(cur)
        cur[0].append(i)
        cur[1] += nettoie(e['texte'])
        if syl in ('end', 'single'):
            cur = None
    return [(a, re.sub(r"[^\w']", '', b.lower()), t) for a, b, t in out]


def note_langue(mots):
    """Langue notée d'un texte par la règle de collecte_externe (mots courants), avec sa netteté."""
    import collecte_externe as ce
    mots = [m for m in mots if m and m not in NEUTRES]  # « fa la la » n'est pas du français
    if not mots:
        return None, 0
    sc = {k: sum(w in v.split() for w in mots) / len(mots) for k, v in ce.MOTS.items()}
    tri = sorted(sc.items(), key=lambda x: -x[1])
    (k, a), (_, b) = tri[0], tri[1]
    if a < 0.06 or k not in CODES:
        return None, 0
    return CODES[k], a / max(b, 1e-9)


def charge(controle=False):
    from moteur import paroles
    tout = json.loads(SORTIE.read_text(encoding='utf-8'))
    pieces = []
    for f, r in tout.items():
        if 'lignes' not in r or (r['jeu'] == 'controle' and not controle):
            continue
        lignes = {k: _evts(v) for k, v in r['lignes'].items()}
        mots = [w for L in lignes.values() for _, w, _ in mots_de(L, paroles.nettoie_syllabe)]
        if not mots:
            continue
        lang, nettete = note_langue(mots)
        if r['origine'] != 'base':
            # jeux externes : langue notée sur le premier couplet de la source ; on la garde si la règle la
            # retrouve nettement sur tout le texte lu
            if lang != r['langue_notee']:
                lang = None
        pieces.append({'f': f, 'jeu': r['jeu'], 'origine': r['origine'], 'lignes': lignes,
                       'langue': lang if nettete >= 2 else None})
    return pieces


# --- mélanges construits ------------------------------------------------------------------

def melanges(pieces, graine=1, par_piece=1):
    """Pièces d'une langue X dont une fenêtre reçoit, dans toutes les voix, le passage d'une pièce d'une autre langue
    Y du même jeu. Vérité par syllabe : {(ligne, indice): langue}."""
    from moteur import paroles
    rnd = random.Random(graine)
    nettes = [p for p in pieces if p['langue']]
    out = []
    for p in nettes:
        # passage pris dans la même moitié du réglage (validation croisée du modèle de n-grammes)
        autres = [q for q in nettes if q['jeu'] == p['jeu'] and q['langue'] != p['langue'] and pli(q['f']) == pli(p['f'])]
        if not autres:
            continue
        for _ in range(par_piece):
            q = rnd.choice(autres)
            # flux de syllabes de la voix la plus bavarde de q, à partir d'un début de mot pris au hasard
            src = max(q['lignes'].values(), key=lambda L: sum(1 for e in L if e.get('texte')))
            flux = [(e['texte'], e.get('syl', 'single')) for e in src if e.get('texte') and e['pitch'] is not None]
            debuts = [k for k, (_, s) in enumerate(flux) if s in ('begin', 'single')]
            if len(debuts) < 4:
                continue
            k0 = rnd.choice(debuts[:max(1, len(debuts) - 3)])
            nmots = rnd.choice([2, 3, 4, 6, 8, 12])
            fin = k0
            vus = 0
            while fin < len(flux) and vus < nmots:
                if flux[fin][1] in ('end', 'single'):
                    vus += 1
                fin += 1
            passage = flux[k0:fin]
            # fenêtre : à partir d'un début de mot de la voix la plus bavarde de p, en temps
            ref = max(p['lignes'].values(), key=lambda L: sum(1 for e in L if e.get('texte')))
            mref = mots_de(ref, paroles.nettoie_syllabe)
            if len(mref) < 8:
                continue
            j0 = rnd.randrange(1, len(mref) - 1)
            t0 = mref[j0][2]
            lignes, verite = {}, {}
            for nom, L in p['lignes'].items():
                L2 = [dict(e) for e in L]
                ms = mots_de(L2, paroles.nettoie_syllabe)
                # premier mot de la voix à partir de t0 ; on remplace des mots entiers tant que le passage dure
                k = 0
                for idx, w, t in ms:
                    if t < t0:
                        for i in idx:
                            verite[(nom, i)] = p['langue']
                        continue
                    if k < len(passage):
                        # le mot de p reçoit autant de syllabes du passage qu'il en a ; dernier morceau complété
                        for i in idx:
                            if k < len(passage):
                                L2[i]['texte'], L2[i]['syl'] = passage[k]
                                k += 1
                            else:
                                L2[i]['texte'], L2[i]['syl'] = '', 'single'
                            verite[(nom, i)] = q['langue']
                        # mot du passage coupé par la fin du mot de p : on le referme
                        if L2[idx[-1]].get('syl') in ('begin', 'middle'):
                            L2[idx[-1]]['syl'] = 'end' if len(idx) > 1 else 'single'
                            while k < len(passage) and passage[k][1] in ('middle', 'end'):
                                k += 1
                        if len(idx) > 1 and L2[idx[0]].get('syl') in ('middle', 'end'):
                            L2[idx[0]]['syl'] = 'begin'
                    else:
                        for i in idx:
                            verite[(nom, i)] = p['langue']
                for i, e in enumerate(L2):
                    if 'texte' in e and not e['texte']:
                        del e['texte']
                        verite.pop((nom, i), None)
                lignes[nom] = L2
            out.append({'f': p['f'] + f' + {q["langue"]}', 'jeu': p['jeu'], 'origine': p['origine'],
                        'lignes': lignes, 'verite': verite, 'base_langue': p['langue'], 'insere': q['langue']})
    return out


# --- mesure ------------------------------------------------------------------------------

def phrases_app(lignes, mod):
    """Mots par phrase d'une seule voix, comme projet.reglages_defaut (pour devine_langues)."""
    phrases = []
    for L in lignes.values():
        w, cur = '', []
        for e in L:
            if e['pitch'] is None:
                if cur:
                    phrases.append(cur)
                    cur = []
                continue
            if e.get('texte'):
                w += mod.nettoie_syllabe(e['texte'])
                if e.get('syl') in ('end', 'single'):
                    cur.append(w)
                    w = ''
        if cur:
            phrases.append(cur)
    return phrases


def langues_de(mod, lignes, mlangue=None, reglages=None):
    """{(ligne, indice): langue} donné par une version de paroles.py, comme le fait l'appli : langues de la pièce
    (devine_langues), puis, si mlangue (langue.py) est donné, décision commune notée dans les évènements
    (projet.lignes), puis Prononciation.ligne voix par voix."""
    ph = phrases_app(lignes, mod)
    if mlangue is not None and getattr(mlangue, 'DEVINE_TEXTE', 0):
        reg = dict(reglages or {}, langues=mlangue.devine(lignes))
    else:
        reg = dict(reglages or {}, langues=mod.devine_langues(ph) if ph else ['la'])
    lignes = {k: [dict(e) for e in v] for k, v in lignes.items()}
    if mlangue is not None:
        par = mlangue.langues_lignes(lignes, reg)
        if not VIA_LIGNE:
            # Prononciation.ligne prend la langue de la première syllabe de chaque mot dans cette décision
            # (vérifié par « mesure --via-ligne » et tests/test_langue.py) : le banc s'épargne la transcription
            return {(nom, i): L for nom, d in par.items() for i, L in d.items()}, reg['langues']
        for nom, d in par.items():
            for i, L in d.items():
                lignes[nom][i]['langue'] = L
    P = mod.Prononciation(reg)
    out = {}
    for nom, L in lignes.items():
        _, rap = P.ligne(L)
        for x in rap:
            for i in x['idx']:
                out[(nom, i)] = x['langue']
    return out, reg['langues']


def accord(lignes, lang):
    """(mots partagés, mots partagés en désaccord) : un mot chanté au même instant, avec le même texte, par au moins
    deux voix."""
    from moteur import paroles
    groupes = defaultdict(list)
    for nom, L in lignes.items():
        for idx, w, t in mots_de(L, paroles.nettoie_syllabe):
            if w and (nom, idx[0]) in lang:
                groupes[(t, w)].append(lang[(nom, idx[0])])
    part = [g for g in groupes.values() if len(g) > 1]
    return len(part), sum(len(set(g)) > 1 for g in part)


def mesure(revision='courant', controle=False, sortie=None):
    import diff_paroles
    from moteur import paroles as courant, langue as mlangue
    mod = courant if revision == 'courant' else diff_paroles.module_de(revision)
    if revision != 'courant':
        mlangue = None
    pieces = charge(controle)
    modele_de = None
    if mlangue is not None:
        # réglage : chaque pièce jugée par le modèle appris sur l'autre moitié du réglage (validation croisée) ;
        # contrôle : modèle livré (appris sur tout le réglage)
        livre = mlangue.charge_modele()
        mods = {k: modele_pieces(pieces, exclure_pli=k)[0] for k in (0, 1)}
        modele_de = lambda x: mods[pli(x['f'])] if x['jeu'] == 'reglage' else livre  # noqa: E731
    res = compte(mod, mlangue, pieces, melanges(pieces), modele_de)
    affiche(res, controle)
    if sortie:
        Path(sortie).write_text(json.dumps({'|'.join(k): v for k, v in res.items()}, ensure_ascii=False, indent=1),
                                encoding='utf-8')
    return res


_DONNEES = None


def _essai(params):
    global _DONNEES
    from moteur import paroles as courant, langue as mlangue
    if _DONNEES is None:
        p = charge(False)
        # validation croisée : une pièce est jugée par le modèle appris sur l'autre moitié du réglage
        mods = {k: modele_pieces(p, exclure_pli=k)[0] for k in (0, 1)}
        _DONNEES = (p, melanges(p), mods)
    for k, v in params.items():
        setattr(mlangue, k, v)
    p, mel, mods = _DONNEES
    res = compte(courant, mlangue, p, mel, lambda x: mods[pli(x['f'])])
    return params, resume(res, 'reglage')


def resume(res, j):
    tot = Counter()
    for k in res:
        if k[0] == j and k[1] == 'piece':
            tot['syl'] += res[k]['syl']
            tot['juste'] += res[k]['juste']
    h, i = res.get((j, 'melange', 'hote'), {}), res.get((j, 'melange', 'insere'), {})
    out = {'pieces': tot['juste'] / max(tot['syl'], 1), 'hote': h.get('juste', 0) / max(h.get('syl', 1), 1),
           'insere': i.get('juste', 0) / max(i.get('syl', 1), 1)}
    # suivis à part (affichés, pas dans la somme de la grille)
    for o, L in (('base', 'la'), ('ext_reglage', 'en'), ('ext_reglage', 'es'), ('base', 'fr'), ('ext_logiciels_pdf', 'la'),
                 ('ext_reglage_pdf', 'la')):
        c = res.get((j, 'piece', o, L))
        if c:
            out[f'_{L}_{o}'] = c['juste'] / max(c['syl'], 1)
    return out


def grille(n=8, **axes):
    """Toutes les combinaisons des valeurs données (réglage seulement) ; classées par la somme des trois parts."""
    import itertools
    from concurrent.futures import ProcessPoolExecutor
    noms = list(axes)
    combis = [dict(zip(noms, v)) for v in itertools.product(*(axes[k] for k in noms))]
    out = []
    with ProcessPoolExecutor(n) as ex:
        for params, r in ex.map(_essai, combis):
            out.append((sum(v for k, v in r.items() if not k.startswith('_')), params, r))
            print(params, {k: f'{v:.2%}' for k, v in r.items()}, flush=True)
    out.sort(key=lambda x: -x[0])
    print('== meilleures')
    for s_, params, r in out[:10]:
        print(f'{s_:.4f}', params, {k: f'{v:.2%}' for k, v in r.items()})


def compte(mod, mlangue, pieces, mel, modele_de=None):
    from moteur import paroles as courant
    res = defaultdict(Counter)

    def cle(jeu, *x):
        return (jeu,) + x

    for p in pieces:
        if modele_de:
            mlangue.MODELE = modele_de(p)
        lang, _ = langues_de(mod, p['lignes'], mlangue)
        j = p['jeu']
        n, d = accord(p['lignes'], lang)
        res[cle(j, 'accord')]['mots'] += n
        res[cle(j, 'accord')]['desaccords'] += d
        if not p['langue']:
            continue
        for nom, L in p['lignes'].items():
            for idx, w, _ in mots_de(L, courant.nettoie_syllabe):
                if not w or w in NEUTRES or (nom, idx[0]) not in lang:
                    continue
                ok = lang[(nom, idx[0])] == p['langue']
                c = res[cle(j, 'piece', p['origine'], p['langue'])]
                c['syl'] += len(idx)
                c['juste'] += ok * len(idx)
                c['mots'] += 1
        res[cle(j, 'pieces')]['n'] += 1
    for p in mel:
        if modele_de:
            mlangue.MODELE = modele_de(p)
        lang, _ = langues_de(mod, p['lignes'], mlangue)
        j = p['jeu']
        for nom, L in p['lignes'].items():
            for idx, w, _ in mots_de(L, courant.nettoie_syllabe):
                v = p['verite'].get((nom, idx[0]))
                if not w or w in NEUTRES or v is None or (nom, idx[0]) not in lang:
                    continue
                ok = lang[(nom, idx[0])] == v
                c = res[cle(j, 'melange', 'insere' if v == p['insere'] else 'hote')]
                c['syl'] += len(idx)
                c['juste'] += ok * len(idx)
    return res


MIN_MOTS = 2000
VIA_LIGNE = False
CORPUS = Path('livraisons/B/corpus_m21.json')
# Projet Gutenberg (domaine public), téléchargés avec l'accord de l'utilisateur (2026-11-10) dans
# livraisons/B/gutenberg/ : seuls les comptes de trigrammes entrent dans le dépôt (langue_ngrammes.json)
LIVRES = {'pg2000.txt': 'es'}
TAILLE_LIVRE = int(os.environ.get('TAILLE_LIVRE', 4000))  # Don Quijote : https://www.gutenberg.org/cache/epub/2000/pg2000.txt


def mots_livre(f):
    """Mots d'un livre du Projet Gutenberg, sans l'en-tête ni la licence (Counter vide si le fichier manque)."""
    if not f.exists():
        return Counter()
    t = f.read_text(encoding='utf-8', errors='replace')
    a, b = t.find('*** START OF'), t.find('*** END OF')
    t = t[t.find(chr(10), a) + 1 if a >= 0 else 0:b if b >= 0 else len(t)]
    return Counter(w for w in re.findall(r"[^\W\d_]+", t.lower()) if len(w) > 0)


def pli(f):
    """Moitié du réglage d'une pièce (par chant, comme jeux.py) pour la validation croisée du modèle."""
    import hashlib
    from pathlib import PureWindowsPath
    chant = str(PureWindowsPath(f.split(' + ')[0]).parent)
    return int(hashlib.md5(chant.encode('utf-8')).hexdigest()[8:16], 16) % 2


def modele_pieces(pieces, exclure_pli=None, plafond=3):
    from moteur import langue as mlangue, paroles
    par = defaultdict(Counter)
    for p in pieces:
        if not p['langue'] or p['jeu'] != 'reglage' or (exclure_pli is not None and pli(p['f']) == exclure_pli):
            continue
        c = Counter(w for L in p['lignes'].values() for _, w, _ in mots_de(L, paroles.nettoie_syllabe)
                    if w and w not in NEUTRES and not mlangue.neutre(w) and not w.isdigit())
        for w, n in c.items():
            par[p['langue']][w] += min(n, plafond)
    # paroles du corpus de music21 (externe : essais/corpus_langue.py)
    if CORPUS.exists():
        for L, c in json.loads(CORPUS.read_text(encoding='utf-8'))['mots'].items():
            par[L].update(c)
    # livres du domaine public pour les langues sans assez de paroles (externes, hors git ; voir LIVRES)
    # mots les plus fréquents du livre seulement, jusqu'à TAILLE_LIVRE occurrences (plafonnées) : un modèle appris
    # sur bien plus de mots que les autres est plus lisse et attire les mots des autres langues
    for nom, L in LIVRES.items():
        tot = 0
        for w, n in mots_livre(Path('livraisons/B/gutenberg') / nom).most_common():
            if tot >= TAILLE_LIVRE:
                break
            par[L][w] += min(n, plafond)
            tot += min(n, plafond)
    # une langue avec trop peu de paroles au réglage n'a pas de modèle (langue.emissions la juge à la main)
    par = {L: c for L, c in par.items() if sum(c.values()) >= MIN_MOTS}
    mod = mlangue.apprend(par)
    # élagage : n-grammes vus une seule fois retirés (taille), contextes recomptés
    for L, m in mod['langues'].items():
        m['ng'] = {k: v for k, v in m['ng'].items() if v > 1}
        ctx = Counter()
        for k, v in m['ng'].items():
            ctx[k[:-1]] += v
        m['ctx'] = dict(ctx)
    return mod, par


def apprend(sortie='appli/moteur/langue_ngrammes.json'):
    """Modèle de n-grammes de lettres appris sur les paroles du RÉGLAGE seulement (pièces d'une langue notée
    nettement) : chaque mot compte au plus 3 fois par pièce (un refrain répété ne pèse pas plus)."""
    mod, par = modele_pieces(charge(controle=False))
    Path(sortie).write_text(json.dumps(mod, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print({L: (sum(c.values()), len(c)) for L, c in par.items()}, Path(sortie).stat().st_size // 1024, 'Ko')


def affiche(res, controle):
    for j in ('reglage', 'controle') if controle else ('reglage',):
        print(f'== {j}')
        tot = Counter()
        for k in sorted(k for k in res if k[0] == j and k[1] == 'piece'):
            c = res[k]
            tot['syl'] += c['syl']
            tot['juste'] += c['juste']
            print(f"  pièce {k[2]:12s} {k[3]}: {c['juste'] / c['syl']:.2%} de {c['syl']} syllabes")
        if tot['syl']:
            print(f"  pièces d'une langue : {tot['juste'] / tot['syl']:.2%} de {tot['syl']} syllabes "
                  f"({res[(j, 'pieces')]['n']} pièces)")
        for part in ('hote', 'insere'):
            c = res.get((j, 'melange', part))
            if c:
                print(f"  mélanges, passage {part} : {c['juste'] / c['syl']:.2%} de {c['syl']} syllabes")
        a = res.get((j, 'accord'))
        if a:
            print(f"  accord des voix : {a['desaccords']} mots en désaccord sur {a['mots']} "
                  f"({a['desaccords'] / max(a['mots'], 1):.2%})")


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('-')]
    opts = dict(a.lstrip('-').split('=', 1) if '=' in a else (a.lstrip('-'), True) for a in sys.argv[1:]
                if a.startswith('-'))
    if args and args[0] == 'extrait':
        extrait(int(opts.get('j', 8)))
    elif args and args[0] == 'grille':
        axes = {k: [float(x) for x in v.split('/')] for k, v in opts.items() if k.isupper()}
        grille(int(opts.get('j', 8)), **axes)
    elif args and args[0] == 'apprend':
        apprend()
    elif args and args[0] == 'mesure':
        VIA_LIGNE = bool(opts.get('via-ligne'))
        from moteur import langue as _ml
        for kv in (opts.get('param') or '').split(','):
            if kv:
                k, v = kv.split(':')
                setattr(_ml, k, float(v))
        mesure(args[1] if len(args) > 1 else 'courant', bool(opts.get('controle')), opts.get('sortie'))
    else:
        print(__doc__)
