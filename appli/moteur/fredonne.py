"""Passages chantés sans paroles : « Bouche fermée » (fredonnement) et vocalises écrites (« Ah », « Oh », « Ou »).

Une portée qui porte une indication de fredonnement (« Bouche fermée », « à bouche fermée », « b.f. », « Humming »,
« hum », « mmm », « Summen », « a bocca chiusa », « closed mouth ») la chante bouche fermée à partir de cette
indication et jusqu'à sa prochaine parole ou sa prochaine indication. Une vocalise écrite comme seule syllabe (« Ah »
sous une note suivie de notes sans paroles) donne sa voyelle aux notes suivantes, jusqu'à la prochaine parole.

L'indication vient :
- d'un texte posé sur la portée (<words> d'un MusicXML ; bande de texte d'un scan que le lecteur de paroles n'a pas
  prise pour des paroles, place_paroles.relit_et_place) : portee['textes'] = [{t, texte}] ;
- ou des paroles elles-mêmes (« Bou-che fer-mée » lu comme des syllabes sous les notes) : ces syllabes sont retirées.

Résultat : portee['modes'] = [{t, mode}] trié, mode = 'm' (bouche fermée) ou une voyelle ('a', 'o', 'u'), ou None
(retour aux paroles écrites). Dans l'éditeur, la case « bouche fermée » écrit MARQUE sous chaque note du passage, couplet
par couplet : ces notes-là seulement, et aucune autre voix ne les reprend. lignes.py marque les notes concernées (« fredonne ») ; paroles.py les chante avec
SONS (réglé par essais/banc_fredonne.py).
"""
import difflib
import re
import unicodedata

# indications de fredonnement, sans accents ni espaces ni ponctuation
BOUCHE_FERMEE = ('bouchefermee', 'abouchefermee', 'aboccachiusa', 'boccachiusa', 'summen', 'humming', 'closedmouth',
                 'mitgeschlossenemmund', 'geschlossenermund')
COURTES = re.compile(r'(bf|hum+|hm+|m{2,}|mh?m+)')  # « b.f. », « hum », « hmm », « mmm » : forme exacte
SEUIL_FLOU = 0.8  # ressemblance (difflib) d'un texte lu par la reconnaissance de caractères avec une indication
AFFICHE = {'m': '(m)', 'a': '(a)', 'o': '(o)', 'u': '(ou)'}  # partition de contrôle
MARQUE = AFFICHE['m']  # « syllabe » d'une note chantée bouche fermée, écrite par l'éditeur (la même dans web/app.js)
# jetons de la voix (et indice du noyau) chantés pour chaque mode : réglés par essais/banc_fredonne.py
SONS = {'m': (('fr/m',), 0), 'a': (('it/a',), 0), 'o': (('it/o',), 0), 'u': (('fr/ou',), 0)}
VOCALISES = {'a': 'a', 'ah': 'a', 'aa': 'a', 'aah': 'a', 'o': 'o', 'oh': 'o', 'oo': 'u', 'ooh': 'u', 'ou': 'u',
             'u': 'u', 'uh': 'u'}


def _norme(texte):
    t = unicodedata.normalize('NFD', texte.lower())
    return ''.join(c for c in t if c.isalpha() and not unicodedata.combining(c))


def _sans_accents(texte):
    t = unicodedata.normalize('NFD', texte.lower())
    return ''.join(c for c in t if not unicodedata.combining(c))


# dans une indication plus longue (« A.T.B. B.F. (bouche fermée) », « Choeur facultatif, b.f. », « en B.F. ») : formes
# longues, ou « b.f. » entre deux non-lettres
DANS_PHRASE = re.compile(r'bouche\s*ferm|bocca\s*chius|\bsummen\b|\bhumming\b|closed\s*mouth|'
                         r'(?<![a-z])b\s*\.\s*f\b\.?|(?<![a-z])bf(?![a-z])')
VOYELLE_PHRASE = re.compile(r'\b(?:en|sur|on)\s*["«“”\']\s*(ah|oh|ou|oo|a|o)\s*["»“”\']')  # « en "Ou" »


def mode_texte(texte, flou=False, phrase=False):
    """Mode d'un texte : 'm' (bouche fermée), une voyelle ('a', 'o', 'u' : « en "Ou" », phrase seulement) ou None.
    Sans option, le texte entier doit être l'indication (paroles). phrase : texte écrit sur la portée, l'indication
    peut en être une partie. flou : texte lu par la reconnaissance de caractères (lettres perdues ou collées,
    « ouchefermée »), comparé avec une marge."""
    if not texte or len(texte) > 60 or (phrase and re.search(r'^\s*-|-\s*$', texte)):
        return None  # « hum- » : début d'un mot coupé (« hum-ble »), pas une indication
    n = _norme(texte)
    if not n:
        return None
    if n in BOUCHE_FERMEE or COURTES.fullmatch(n):
        return 'm'
    if phrase:
        t = _sans_accents(texte)
        if DANS_PHRASE.search(t):
            return 'm'
        v = VOYELLE_PHRASE.search(t)
        if v:
            return VOCALISES[v.group(1)]
    if flou and len(n) >= 6:
        if max(difflib.SequenceMatcher(None, n, b).ratio() for b in BOUCHE_FERMEE) >= SEUIL_FLOU:
            return 'm'
    return None


def marquee(ly):
    """Cette syllabe ({'texte', 'syl'} ou None) est-elle la marque « bouche fermée » de l'éditeur ?"""
    return bool(ly) and ly['texte'].strip() == MARQUE


def vocalise(texte):
    """Voyelle d'une vocalise écrite comme syllabe (« Ah », « Oh… », « Ou »), sinon None."""
    return VOCALISES.get(_norme(texte or ''))


def _mots(notes, couplet):
    """Mots d'un couplet d'une portée : [(texte du mot, [notes])], syllabes reliées par leur syllabique. Deux voix qui
    chantent la même syllabe au même instant ne la disent qu'une fois (« hum-ble » n'est pas « hum », puis « humble »)."""
    out, cur, avant = [], None, None
    for n in notes:
        ly = n['paroles'].get(couplet)
        if not ly:
            continue
        if marquee(ly):  # déjà note par note : trois marques de suite ne sont pas un « mmm » qui vaut pour la suite
            cur = None
            continue
        syl = ly.get('syl', 'single')
        if out and avant == (n['t'], ly['texte'], syl):
            out[-1][1].append(n)
            continue
        avant = n['t'], ly['texte'], syl
        if cur is None or syl in ('begin', 'single'):
            cur = ['', []]
            out.append(cur)
        cur[0] += ly['texte']
        cur[1].append(n)
        if syl in ('end', 'single'):
            cur = None
    return out


def _indications_paroles(notes):
    """Indications écrites comme des paroles : [(t, mode, notes à vider)]. Un ou deux mots qui se suivent forment
    l'indication (« Bouche » « fermée »)."""
    out = []
    couplets = sorted({k for n in notes for k in n['paroles']})
    for c in couplets:
        mots = _mots(notes, c)
        k = 0
        while k < len(mots):
            for lg in (3, 2, 1):
                if k + lg > len(mots):
                    continue
                grp = mots[k:k + lg]
                if mode_texte(' '.join(m[0] for m in grp)) == 'm':
                    ns = [n for m in grp for n in m[1]]
                    out.append((ns[0]['t'], 'm', ns, c))
                    k += lg
                    break
            else:
                k += 1
    return out


def applique(part, flou=False):
    """Marque n['fredonne'] = mode sur les notes sans paroles des passages chantés bouche fermée ou en vocalise (voir le
    haut du module) : la marque suit la note quand la partition est découpée (parties) ou enchaînée. Renvoie le nombre
    de notes marquées."""
    marquees = 0
    for po in part['portees']:
        notes = sorted(po['notes'], key=lambda n: n['t'])
        debuts = []  # (t, mode)
        for x in po.get('textes', []):
            m = mode_texte(x['texte'], flou=flou, phrase=True)
            if m:
                # le texte commence sous une note : il vaut dès cette note (sa position, ramenée au temps, tombe un
                # peu après l'attaque)
                avant = [n['t'] for n in notes if n['t'] <= x['t']]
                debuts.append((max(avant) if avant else x['t'], m))
        for t, m, ns, c in _indications_paroles(notes):
            for n in ns:
                n['paroles'].pop(c, None)
            debuts.append((t, m))
        # vocalise : une seule syllabe « Ah » suivie de notes sans paroles
        for i, n in enumerate(notes):
            for ly in n['paroles'].values():
                v = vocalise(ly['texte']) if ly.get('syl', 'single') == 'single' else None
                if v and i + 1 < len(notes) and not notes[i + 1]['paroles']:
                    debuts.append((notes[i + 1]['t'], v))
                    break
        if not debuts:
            continue
        # un mode court de son indication à la prochaine note qui porte des paroles (le texte écrit reprend) ou à la
        # prochaine indication
        debuts.sort()
        for k, (t, m) in enumerate(debuts):
            fin = debuts[k + 1][0] if k + 1 < len(debuts) else None
            for n in notes:
                if n['t'] < t or (fin is not None and n['t'] >= fin):
                    continue
                if n['paroles']:
                    break
                n['fredonne'] = m
                marquees += 1
    return marquees


def mode_a(modes, t):
    """Mode actif à l'instant t (None : paroles écrites ou voyelle par défaut)."""
    m = None
    for x in modes or ():
        if x['t'] > t:
            break
        m = x['mode']
    return m
