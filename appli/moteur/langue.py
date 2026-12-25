"""Langue de chaque mot chanté, décidée sur le texte de toute la pièce (chantier B).

Avant : une langue par « phrase » d'une seule voix (passage entre deux silences de cette voix), d'où des phrases
de deux ou trois mots sans indice, et des voix qui chantent le même texte dans des langues différentes.

Ici :
1. Les mots de toutes les voix forment un seul texte : un mot chanté au même instant avec le même texte par
   plusieurs voix n'y compte qu'une fois, et toutes ces voix reçoivent la même langue.
2. Le texte est rangé dans le temps, et on cherche la suite de langues la plus probable (Viterbi) : chaque mot
   apporte ses indices (paroles.score_langue), et changer de langue coûte, moins cher à une fin de phrase
   (ponctuation forte, silence de toutes les voix, majuscule) qu'au milieu.
3. Le latin, s'il n'est pas une langue de la pièce, reste possible (phrase latine dans un chant français) mais y
   entrer coûte plus cher.

Tout est fait de calculs simples sur des listes : transposable tel quel en JavaScript pour le navigateur.
"""
import re

from . import paroles

COUT_CHANGE = 3.0        # changer de langue au milieu d'une phrase (réglé par essais/banc_langue.py grille)
COUT_CHANGE_BORD = 2.0   # ... à une fin de phrase
COUT_HORS_LATIN = 1.0    # en plus, pour entrer dans le latin quand il n'est pas une langue de la pièce
COUT_HORS = 2.0          # ... dans une autre langue qui n'est pas de la pièce
PENALITE_HORS = 0.0      # par mot d'une langue hors de la pièce
HORS_POSSIBLES = ('la', 'en', 'fr', 'de', 'it', 'es')
HORS_TOUTES = 1.0        # 0 : seul le latin peut s'ajouter aux langues de la pièce
SOLIDES_MIN = 1.0        # passage hors de la pièce : nombre minimal de vrais mots (sans_passages_fragiles)
MARGE_SOLIDE = 1.0
INDICE_SOLIDE_COURT = 1.0   # indice à la main minimal d'un vrai mot de 3 lettres
PLAUS_SOLIDE = -2.2
LATIN_ACCENTUE = 1.0     # 1 : accents aigus et ligatures ramenés aux lettres simples pour le latin
RECOLLE_NEUTRES = 1.0    # 1 : morceaux d'un mot neutre (« al le lu ia ») neutres aussi (marque_morceaux_neutres)
PAR_VOIX = 1.0           # 1 : chaque voix décodée sur sa propre suite de mots, puis vote des voix par mot
DEVINE_TEXTE = 1.0       # 1 : langues de la pièce devinées sur le texte entier (devine) ; 0 : paroles.devine_langues
# mots chantés tels quels dans toutes les langues (et leurs morceaux : « al-le-lu-ia » coupé, « luia ») : aucun
# indice, la langue du contexte décide
NEUTRE = re.compile(r"((?=[^uú]*[uú])h?al+(?:[eéuú]+l+)*[eéuú]*[iyj]a[hs]?|h?al+[eé]?l*[uú]+|"
                    r"(?=[^uú]*[uú])l(?:[eéuú]+l+)*[eéuú]*[iy]a|amen|h?osann?a|kyri[eé]|"
                    r"[eé]l[eé]i?son|chri+st[eé]|no[eë]l|nowell|oh?|ah|hm+|m+)", re.I)


def neutre(mot):
    return bool(NEUTRE.fullmatch(mot))


REPLI_ECART = 2.0        # langue sans modèle de n-grammes : voir emissions
LETTRES_VOTE = 3          # devine : un mot plus court ne vote pas
MARGE_VOTE = 1.0         # devine : un mot ne vote que si sa langue devance la suivante d'au moins cela
FIN_PHRASE = re.compile(r'[.;:!?»"…]\s*$')


def mots_ligne(evts):
    """[{'idx': [indices], 'brut': texte avec ponctuation, 'mot': mot nettoyé, 't': début, 'fin': fin}] d'une
    ligne : syllabes regroupées par les traits d'union, comme Prononciation.ligne."""
    out, cur = [], None
    for i, e in enumerate(evts):
        if e['pitch'] is None:
            cur = None
            continue
        if not e.get('texte'):
            continue
        syl = e.get('syl', 'single')
        t = e.get('t', i)  # évènements sans temps (tests) : leur rang
        if cur is None or syl in ('begin', 'single'):
            cur = {'idx': [], 'brut': '', 'mot': '', 't': t, 'fin': t}
            out.append(cur)
        cur['idx'].append(i)
        cur['brut'] += e['texte']
        # « te‿es-pan-te », deux mots sur une note : celui que le trait d'union continue (comme Prononciation.ligne)
        bouts = re.split(r'[‿~_]', e['texte'])
        fin = t + e.get('dur', 1 if 't' not in e else 0)
        cur['fin'] = fin
        if cur['mot'] and len(bouts) > 1 and syl == 'middle':
            # « Ver-be‿é-gal » : fin d'un mot et début du suivant (comme paroles.separe)
            cur['brut'] = cur['brut'][:-len(e['texte'])] + bouts[0]
            cur['mot'] += paroles.nettoie_syllabe(bouts[0])
            cur = {'idx': [i], 'brut': bouts[-1], 'mot': paroles.nettoie_syllabe(bouts[-1]), 't': t, 'fin': fin}
            out.append(cur)
            continue
        cur['mot'] += paroles.nettoie_syllabe(bouts[0] if cur['mot'] else bouts[-1])
        if syl in ('end', 'single'):
            cur = None
    return out


def texte(lignes):
    """Mots de toutes les voix rangés dans le temps, ceux chantés ensemble avec le même texte réunis :
    [{'mot', 'brut', 't', 'fin', 'membres': [(ligne, idx)]}]."""
    groupes = {}
    for nom, evts in lignes.items():
        for m in mots_ligne(evts):
            cle = (m['t'], m['mot'].lower())
            g = groupes.get(cle)
            if g is None:
                g = groupes[cle] = {'mot': m['mot'], 'brut': m['brut'], 't': m['t'], 'fin': m['fin'], 'membres': []}
            g['membres'].append((nom, m['idx']))
            g['fin'] = max(g['fin'], m['fin'])
            if FIN_PHRASE.search(m['brut']):
                g['brut'] = m['brut']
    return sorted(groupes.values(), key=lambda g: (g['t'], g['mot']))


def marque_morceaux_neutres(suite, n_max=4, long_max=4):
    """Mots courts qui se suivent dans une voix et qui, recollés, forment un mot neutre (« al le lu ia », « e lei son »,
    « chri iste » : traits d'union perdus à la lecture) : marqués neutres eux aussi (m['neutre'])."""
    for k in range(len(suite)):
        for j in range(2, n_max + 1):
            bloc = suite[k:k + j]
            if len(bloc) < j or any(len(m['mot']) > long_max for m in bloc):
                break
            if neutre(''.join(m['mot'] for m in bloc)):
                for m in bloc:
                    m['neutre'] = True


def solide(mot, L, etats, langues=()):
    """Vrai mot de la langue L : pas neutre, et soit d'au moins 3 lettres avec un indice à la main pour L plus fort que
    pour les langues de la pièce (« the », « ist », « cum »), soit d'au moins 4 lettres avec un indice à la main pour L
    ou des trigrammes qui préfèrent L nettement (MARGE_SOLIDE) sur un mot plausible (PLAUS_SOLIDE par lettre)."""
    if len(mot) < 3 or neutre(mot):
        return False
    i = indices(mot, L, etats)
    if i >= INDICE_SOLIDE_COURT and i > max((indices(mot, x, etats) for x in langues), default=0):
        return True
    if len(mot) < 4:
        return False
    if i > 0:
        return True
    lv = {x: log_vrais(mot, x) for x in etats}
    if lv.get(L) is None or lv[L] / (len(mot) + 1) < PLAUS_SOLIDE:
        return False
    autres = [v for x, v in lv.items() if x != L and v is not None]
    return not autres or lv[L] - max(autres) >= MARGE_SOLIDE


def sans_passages_fragiles(suite, choix, langues, etats, hors):
    """Un passage dans une langue hors de la pièce sans au moins SOLIDES_MIN vrais mots de cette langue (morceaux de
    mots mal lus « al ia ni ra », texte illisible « kgrie efeison ») reprend la langue que lui donne le décodage
    limité aux langues de la pièce."""
    out, k, repli = list(choix), 0, None
    while k < len(out):
        L = out[k]
        j = k
        while j < len(out) and out[j] == L:
            j += 1
        if L in hors and sum(solide('' if m.get('neutre') else m['mot'], L, etats, langues)
                             for m in suite[k:j]) < SOLIDES_MIN:
            if repli is None:
                repli = viterbi(suite, list(langues)) if len(langues) > 1 else [langues[0]] * len(suite)
            out[k:j] = repli[k:j]
        k = j
    return out


def bords(mots):
    """bords[k] : vrai si une phrase peut finir entre le mot k-1 et le mot k."""
    out, fin = [True], None
    for k, m in enumerate(mots):
        if k:
            prec = mots[k - 1]
            out.append(bool(FIN_PHRASE.search(prec['brut'])) or m['t'] >= fin
                       or (m['mot'][:1].isupper() and len(m['mot']) > 1))
        fin = m['fin'] if fin is None else max(fin, m['fin'])
    return out


_SCORES = {}


ACCENTS_LATINS = str.maketrans({'á': 'a', 'é': 'e', 'í': 'i', 'ó': 'o', 'ú': 'u', 'ý': 'y', 'Á': 'A', 'É': 'E',
                                'Í': 'I', 'Ó': 'O', 'Ú': 'U', 'ǽ': 'ae', 'æ': 'ae', 'Æ': 'Ae', 'œ': 'oe', 'Œ': 'Oe',
                                'ë': 'e', 'ï': 'i'})


def latin_sans_accents(mot):
    """Le latin liturgique marque l'accent tonique (« Dómine », « únigénite », « Jésu ») et écrit æ, œ, ë (« cœli »,
    « Michaël ») : pour reconnaître le latin, ces marques sont ramenées aux lettres simples."""
    return mot.translate(ACCENTS_LATINS) if LATIN_ACCENTUE else mot


def indices(mot, langue, etats):
    """Indices d'un mot pour une langue (plus c'est haut, plus c'est elle)."""
    w = mot.lower()
    s = _SCORES.get((mot, langue))
    if s is None:
        s = _SCORES[(mot, langue)] = paroles.score_langue(latin_sans_accents(mot) if langue == 'la' else mot, langue)
    if langue == 'fr' and 'la' in etats and not ({'es', 'it'} & set(etats)) and w in paroles.PRONOMS_FR_LA:
        s += 1.5  # « qui me fait danser » : pronom français plutôt que latin, sauf contre l'espagnol et l'italien
    return s


def emissions(mot, etats, hors=()):
    """{langue: indices du mot} : liste à la main, plus, si le modèle de n-grammes est pesé, l'écart de
    log-vraisemblance à la langue la plus vraisemblable. Une langue sans modèle (trop peu de paroles pour
    l'apprendre) reçoit celle de la plus vraisemblable moins REPLI_ECART (ou la moyenne si REPLI_ECART < 0) :
    les indices à la main la départagent."""
    if not mot or neutre(mot):
        return {L: -(PENALITE_HORS if L in hors else 0) for L in etats}
    e = {L: indices(mot, L, etats) - (PENALITE_HORS if L in hors else 0) for L in etats}
    if POIDS_NGRAMMES and len(mot) > LONGUEUR_MIN_NGRAMMES:
        lv = {L: log_vrais(latin_sans_accents(mot) if L == 'la' else mot, L) for L in etats}
        connus = [v for v in lv.values() if v is not None]
        # mot improbable dans toutes les langues (lecture fautive : « kgrie efeison ») : les trigrammes se taisent
        if len(connus) > 1 and max(connus) / (len(mot) + 1) >= PLAUSIBLE_MIN:
            repli = sum(connus) / len(connus) if REPLI_ECART < 0 else max(connus) - REPLI_ECART
            lv = {L: (repli if v is None else v) for L, v in lv.items()}
            m = max(lv.values())
            for L in etats:
                # zone morte : une langue à moins de ZONE_MORTE de la plus vraisemblable n'est pas pénalisée (les
                # trigrammes hésitent : la langue de la pièce et le contexte décident)
                e[L] += POIDS_NGRAMMES * max(min(lv[L] - m + ZONE_MORTE, 0), -PLAFOND_NGRAMMES)
    return e


def viterbi(mots, etats, hors=()):
    """Suite de langues la plus probable pour les mots. etats : langues possibles, celles de la pièce d'abord ;
    hors : celles qui ne sont pas de la pièce (y entrer coûte plus cher)."""
    if not mots:
        return []
    bd = bords(mots)
    em = [emissions('' if m.get('neutre') else m['mot'], etats, hors) for m in mots]
    entree_hors = {L: (COUT_HORS_LATIN if L == 'la' else COUT_HORS) if L in hors else 0 for L in etats}
    # au départ : la première langue de la pièce est préférée (ex aequo)
    score = {L: em[0][L] - (0.01 * etats.index(L)) - entree_hors[L] for L in etats}
    retour = []
    for k in range(1, len(mots)):
        c = COUT_CHANGE_BORD if bd[k] else COUT_CHANGE
        nouv, arg = {}, {}
        for L in etats:
            entree = c + entree_hors[L]
            best = max(etats, key=lambda P: score[P] - (0 if P == L else entree))
            nouv[L] = score[best] - (0 if best == L else entree) + em[k][L]
            arg[L] = best
        retour.append(arg)
        score = nouv
    L = max(etats, key=lambda x: (score[x], -etats.index(x)))
    out = [L]
    for arg in reversed(retour):
        L = arg[L]
        out.append(L)
    return out[::-1]


def langues_lignes(lignes, reglages):
    """{ligne: {indice d'évènement: langue}} pour les syllabes chantées de toutes les lignes d'une pièce.
    lignes : {nom: evts} (ou {nom: {'evts': evts}}). Langues possibles : celles de la pièce (réglage « langues »)
    et, avec l'accent natif, les autres langues reconnues, plus chères (phrase latine dans un chant français)."""
    lignes = {k: (v['evts'] if isinstance(v, dict) else v) for k, v in lignes.items()}
    langues = list(reglages.get('langues') or ['la'])
    hors = []
    if reglages.get('accent', 'natif') == 'natif':
        hors = [L for L in (HORS_POSSIBLES if HORS_TOUTES else ('la',)) if L not in langues]
    etats = langues + hors
    mots = texte(lignes)
    if len(etats) == 1:
        choix = [etats[0]] * len(mots)
    elif PAR_VOIX:
        # chaque voix est décodée sur sa propre suite de mots (en polyphonie, rangés dans le temps, les textes de
        # voix différentes s'entrelacent), puis les voix qui chantent un même mot votent : une seule langue par mot
        votes = [dict() for _ in mots]
        rang = {id(m): k for k, m in enumerate(mots)}
        for nom in lignes:
            suite = [m for m in mots if any(n == nom for n, _ in m['membres'])]
            if RECOLLE_NEUTRES:
                marque_morceaux_neutres(suite)
            choix_v = viterbi(suite, etats, set(hors))
            if SOLIDES_MIN and hors:
                choix_v = sans_passages_fragiles(suite, choix_v, langues, etats, set(hors))
            for m, L in zip(suite, choix_v):
                v = votes[rang[id(m)]]
                v[L] = v.get(L, 0) + 1
        choix = [max(etats, key=lambda L, v=v: (v.get(L, 0), -etats.index(L))) for v in votes]
    else:
        choix = viterbi(mots, etats, set(hors))
    out = {k: {} for k in lignes}
    for m, L in zip(mots, choix):
        for nom, idx in m['membres']:
            for i in idx:
                out[nom][i] = L
    return out


def devine(lignes, part_min=0.15):
    """Langues de la pièce, d'après son texte entier : suite de langues la plus probable sans langue préférée, puis
    les langues qui portent au moins part_min des mots qui ont un indice (les mots sans indice ne votent pas).
    La plus fréquente d'abord."""
    lignes = {k: (v['evts'] if isinstance(v, dict) else v) for k, v in lignes.items()}
    mots = texte(lignes)
    if not mots:
        return ['la']
    etats = list(HORS_POSSIBLES)
    choix = viterbi(mots, etats)
    votes = {}
    for m, L in zip(mots, choix):
        if len(m['mot']) < LETTRES_VOTE:
            continue  # morceau de mot (« en re in do no » mal lu) : ne fait pas entrer une langue dans la pièce
        e = emissions(m['mot'], etats)
        if e[L] - sorted(e.values())[-2] >= MARGE_VOTE or (MARGE_VOTE <= 0 and e[L] > min(e.values())):
            votes[L] = votes.get(L, 0) + 1
    tot = sum(votes.values())
    if not tot:
        return ['la']
    return [L for L, n in sorted(votes.items(), key=lambda x: -x[1]) if n / tot >= part_min] or ['la']


def annote(lignes, reglages):
    """Note la langue dans chaque évènement chanté des lignes de la pièce (clé 'langue'), pour que
    Prononciation.ligne prenne la décision commune à toutes les voix. Rend les lignes."""
    par = langues_lignes(lignes, reglages)
    for nom, v in lignes.items():
        evts = v['evts'] if isinstance(v, dict) else v
        for i, e in enumerate(evts):
            if i in par[nom]:
                e['langue'] = par[nom][i]
    return lignes


# --- détecteur par n-grammes de lettres --------------------------------------------------
# Modèle appris par essais/banc_langue.py apprend sur les paroles du réglage seulement (langue_ngrammes.json) :
# pour chaque langue, fréquences des trigrammes de lettres des mots (« ^^mot$ »). Léger (quelques centaines de
# Ko), lisible en JavaScript.

MODELE = None
POIDS_NGRAMMES = 0.2   # poids du modèle de n-grammes (0 : détecteur à la main seul)
ORDRE = 3
LONGUEUR_MIN_NGRAMMES = 0  # mot plus court (morceau de mot mal lu « al », « ia ») : pas d'avis des trigrammes
PLAUSIBLE_MIN = -99.0      # log-vraisemblance par lettre de la meilleure langue sous laquelle on ne l'écoute pas
PLAFOND_NGRAMMES = 99.0    # écart de log-vraisemblance compté au plus (avant le poids)
ZONE_MORTE = 0.0           # écart de log-vraisemblance en deçà duquel les trigrammes ne départagent pas
# (LONGUEUR_MIN_NGRAMMES, PLAUSIBLE_MIN, PLAFOND_NGRAMMES, ZONE_MORTE : essayés pour le latin de la base, chacun
# perdait les passages insérés ; laissés inactifs, voir rapport interne)


def _cles(mot):
    w = '^' * (ORDRE - 1) + mot.lower() + '$'
    return [(w[k - ORDRE + 1:k], w[k]) for k in range(ORDRE - 1, len(w))]


def apprend(mots_par_langue, k=0.1):
    """mots_par_langue : {langue: Counter(mot)} -> modèle {langue: {'ctx': {contexte: total}, 'ng': {ngramme:
    nombre}}, 'alphabet': n, 'k': k}."""
    alphabet = set()
    mod = {'langues': {}, 'k': k}
    for L, mots in mots_par_langue.items():
        ng, ctx = {}, {}
        for w, n in mots.items():
            for c, x in _cles(w):
                alphabet.add(x)
                ng[c + x] = ng.get(c + x, 0) + n
                ctx[c] = ctx.get(c, 0) + n
        mod['langues'][L] = {'ng': ng, 'ctx': ctx}
    mod['alphabet'] = len(alphabet) + 1
    return mod


def charge_modele():
    global MODELE
    if MODELE is None:
        import json
        from pathlib import Path
        f = Path(__file__).with_name('langue_ngrammes.json')
        MODELE = json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}
    return MODELE


def log_vrais(mot, langue, mod=None):
    """log P(mot | langue) (somme sur les lettres), ou None si la langue n'a pas de modèle."""
    import math
    mod = mod if mod is not None else charge_modele()
    cle = (id(mod), mot, langue)
    if cle in _LV:
        return _LV[cle]
    m = mod.get('langues', {}).get(langue)
    if not m:
        s = None
    else:
        k, V = mod['k'], mod['alphabet']
        s = sum(math.log((m['ng'].get(c + x, 0) + k) / (m['ctx'].get(c, 0) + k * V)) for c, x in _cles(mot))
    if len(_LV) > 200000:
        _LV.clear()
    _LV[cle] = s
    return s


_LV = {}
