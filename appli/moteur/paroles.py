"""Prononciation des paroles : des syllabes de la partition aux phonèmes de la voix.

1. Les syllabes sont regroupées en mots (traits d'union de la partition).
2. Chaque phrase reçoit une langue (choisie, ou reconnue parmi celles de la pièce).
3. Chaque mot est transcrit en API : latin par règles (romain, allemand, français,
   restitué), anglais par le dictionnaire CMU, les autres langues par espeak-ng.
4. Les phonèmes du mot sont répartis sur ses syllabes (une voyelle par syllabe, les
   consonnes entre deux voyelles réparties d'après l'orthographe ; e muet chanté en français).
5. L'API est convertie dans le jeu de phonèmes de la voix, celui de la langue ou celui
   d'un « accent » choisi (chanter l'anglais avec les sons du français, etc.).
"""
import ctypes
import functools
import json
import re
import threading
import unicodedata
from pathlib import Path

from . import fredonne

# --- API --------------------------------------------------------------------------

VOY = set('aeiouyøœɑɒæɛəɜɪɔʊʌʏɐɘɵɤɯɨɚɝᵻ')


def nettoie_api(p):
    return p.replace('ˈ', '').replace('ˌ', '').replace('-', '').strip()


def est_voyelle(p):
    p = p.replace('ː', '')
    return bool(p) and p[0] in VOY and not p.endswith('̯')


# --- espeak-ng --------------------------------------------------------------------

_esp_lock = threading.Lock()
_esp = None


def _espeak():
    global _esp
    if _esp is None:
        import espeakng_loader as E
        lib = ctypes.cdll.LoadLibrary(E.get_library_path())
        lib.espeak_Initialize.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        lib.espeak_Initialize(2, 0, E.get_data_path().encode(), 0)
        lib.espeak_SetVoiceByName.argtypes = [ctypes.c_char_p]
        lib.espeak_TextToPhonemes.restype = ctypes.c_char_p
        lib.espeak_TextToPhonemes.argtypes = [ctypes.POINTER(ctypes.c_char_p), ctypes.c_int, ctypes.c_int]
        _esp = lib
    return _esp


MARQUEUR_LANGUE = re.compile(r'\([a-z-]+\)')
ESPEAK_VOIX = {'fr': 'fr', 'de': 'de', 'it': 'it', 'es': 'es', 'en': 'en-us', 'en-gb': 'en', 'la': 'la',
               'pt': 'pt', 'ja': 'ja'}


def texte_espeak(mot):
    """Texte donné à espeak-ng : une espace le termine. Sans elle, une lettre seule après une dernière virgule
    (« amen, o ») est lue d'avance, perdue, et ressort en tête du texte suivant, quel qu'il soit : la transcription
    dépendait alors de l'appel précédent. (L'espeak-ng du navigateur n'a pas ce défaut : même résultat sans.)"""
    return mot + ' '


@functools.lru_cache(maxsize=20000)
def espeak_api(mot, langue):
    with _esp_lock:
        lib = _espeak()
        lib.espeak_SetVoiceByName(ESPEAK_VOIX.get(langue, langue).encode())
        b = ctypes.c_char_p(texte_espeak(mot).encode('utf-8'))
        p = ctypes.pointer(b)
        out = []
        while p.contents.value:
            r = lib.espeak_TextToPhonemes(p, 1, 0x02 | (ord('_') << 8))
            if r:
                out.append(r.decode('utf-8'))
    phones = []
    for chunk in ' '.join(out).split():
        for ph in chunk.split('_'):
            # « (en) … (fr) » : espeak-ng signale qu'il lit un mot avec les règles d'une autre langue ; le marqueur
            # n'est pas un son (lu lettre à lettre, il faisait chanter « e n »)
            ph = nettoie_api(MARQUEUR_LANGUE.sub('', ph))
            if ph:
                phones.append(ph)
    return tuple(phones)


# Une lettre accentuée seule (« é-gal » coupé, « d'é- ») est épelée par espeak-ng : « é » se chantait « accent aigu ».
# Elle est réécrite pour lui par un son : un mot français qui s'y réduit, la voyelle sans accent ailleurs.
LETTRES_SEULES = {'fr': {'é': 'hé', 'è': 'haie', 'ê': 'haie', 'ë': 'haie', 'à': 'a', 'â': 'a', 'î': 'i', 'ï': 'i',
                         'ô': 'o', 'ö': 'o', 'ù': 'ou', 'û': 'u', 'ü': 'u'}}
LETTRE_SEULE = re.compile(r"(?<![^\W\d_])[àâäáéèêëîïíìôöóòùûüú](?![^\W\d_])")


def transcrit(texte, langue):
    """espeak_api, sans que les lettres seules soient épelées (« accent aigu », « i grec »)."""
    if langue == 'fr' and texte == 'y':
        texte = 'i'

    def son(m):
        c = m.group()
        if langue in LETTRES_SEULES:
            return LETTRES_SEULES[langue].get(c) or _sans_accents(c)
        return c if langue == 'de' and c in 'äöü' else _sans_accents(c)
    return espeak_api(LETTRE_SEULE.sub(son, unicodedata.normalize('NFC', texte)), langue)


# --- anglais : dictionnaire CMU ------------------------------------------------------

ARPA_API = {'AA': 'ɑ', 'AE': 'æ', 'AH': 'ʌ', 'AO': 'ɔ', 'AW': 'aʊ', 'AY': 'aɪ', 'EH': 'ɛ', 'ER': 'ɝ', 'EY': 'eɪ',
            'IH': 'ɪ', 'IY': 'i', 'OW': 'oʊ', 'OY': 'ɔɪ', 'UH': 'ʊ', 'UW': 'u', 'B': 'b', 'CH': 'tʃ', 'D': 'd',
            'DH': 'ð', 'F': 'f', 'G': 'ɡ', 'HH': 'h', 'JH': 'dʒ', 'K': 'k', 'L': 'l', 'M': 'm', 'N': 'n',
            'NG': 'ŋ', 'P': 'p', 'R': 'ɹ', 'S': 's', 'SH': 'ʃ', 'T': 't', 'TH': 'θ', 'V': 'v', 'W': 'w',
            'Y': 'j', 'Z': 'z', 'ZH': 'ʒ'}
_cmu = None


def _lit_cmu():
    """{mot: sa première prononciation, en texte}. Comme cmudict.dict() (« # » : commentaire ; « mot(2) » : autre
    prononciation du mot), sans découper les 135 000 lignes : deux fois plus long, à chaque démarrage."""
    import cmudict
    d = {}
    with cmudict.dict_stream() as f:
        lignes_ = f.read().decode('utf-8').splitlines()
    for x in lignes_:
        m, _, sons = x.partition('#')[0].strip().partition(' ')
        if m.endswith(')'):
            m = re.sub(r'\(\d+\)$', '', m)
        d.setdefault(m, sons)
    return d


def cmu(mot):
    global _cmu
    if _cmu is None:
        _cmu = _lit_cmu()
    pron = _cmu.get(mot)
    if pron is None:
        return None
    out = []
    for a in pron.split():
        base = a.rstrip('012')
        ph = ARPA_API[base]
        if base == 'AH' and a.endswith('0'):
            ph = 'ə'
        elif base == 'ER' and a.endswith('0'):
            ph = 'ɚ'
        out.append(ph)
    return tuple(out)


def anglais(mot, variante):
    m = mot.replace('’', "'")
    ph = cmu(m)
    if ph is None and "'" in m:
        # formes poétiques : heav'n, e'en, o'er, giv'n...
        ph = cmu(m.replace("'", 'e')) or cmu(m.replace("'", ''))
        if ph is None and m.endswith("'n"):
            ph = cmu(m[:-2] + 'en')
    if ph is None:
        ph = tuple(_api_anglais_espeak(espeak_api(m.replace("'", ''), 'en')))
    ph = list(ph)
    if variante == 'gb':
        out = []
        for i, p in enumerate(ph):
            nxt = ph[i + 1] if i + 1 < len(ph) else None
            if p == 'ɹ' and (nxt is None or not est_voyelle(nxt)) and out and est_voyelle(out[-1]):
                continue  # pas de r après une voyelle, sauf devant une voyelle
            if p in ('ɝ', 'ɚ'):
                p = 'ɜ' if p == 'ɝ' else 'ə'
            if p == 'oʊ':
                p = 'əʊ'
            out.append(p)
        ph = out
    return ph


def _api_anglais_espeak(ph):
    out = []
    for p in ph:
        p = {'ɐ': 'ʌ', 'ᵻ': 'ɪ', 'ɾ': 't', 'əl': 'ə', 'ɑː': 'ɑ', 'iː': 'i', 'uː': 'u', 'ɔː': 'ɔ', 'ɜː': 'ɝ',
             'ɚ': 'ɚ'}.get(p, p)
        out.append(p)
    return out


# --- latin : règles ------------------------------------------------------------------

def _sans_accents(s):
    s = s.replace('ë', '\x01').replace('ï', '\x02')
    s = ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn')
    s = s.replace('æ', 'ae').replace('œ', 'oe')
    return s.replace('\x01', '|e').replace('\x02', '|i')


def latin(mot, style='romain'):
    """Latin en API. style : romain (italien), allemand, francais, restitue."""
    w = _sans_accents(mot.lower())
    w = re.sub(r"[^a-z|]", '', w)
    if w in ('mihi', 'nihil', 'michi') and style == 'romain':
        w = w.replace('h', 'k').replace('ch', 'k')
    out = []
    i = 0
    V = 'aeiouy'

    def at(k):
        return w[k] if 0 <= k < len(w) else ''

    def palatale(k):
        return at(k) in ('e', 'i', 'y') or w[k:k + 2] in ('ae', 'oe')

    while i < len(w):
        c, n = w[i], at(i + 1)
        if c == '|':
            i += 1
            continue
        # voyelles
        if c in V:
            if w[i:i + 2] in ('ae', 'oe'):
                if style == 'restitue':
                    out += ['a', 'ɪ̯'] if c == 'a' else ['ɔ', 'ɪ̯']
                elif style == 'allemand':
                    out.append('ɛ' if c == 'a' else 'ø')
                else:
                    out.append('e' if style != 'francais' else 'e')
                i += 2
                continue
            if w[i:i + 2] == 'au':
                out += ['a', 'u̯']
                i += 2
                continue
            if c == 'i' and (i == 0 or at(i - 1) in V) and at(i + 1) in V and at(i + 1):
                out.append('j')  # Iesu, eius, maior
                i += 1
                continue
            if style == 'francais':
                if c == 'u' and n == 'm' and (i + 2 >= len(w)):
                    out += ['ɔ', 'm']
                    i += 2
                    continue
                out.append({'a': 'a', 'e': 'e', 'i': 'i', 'o': 'ɔ', 'u': 'y', 'y': 'i'}[c])
            elif style == 'allemand':
                out.append({'a': 'a', 'e': 'ɛ', 'i': 'i', 'o': 'ɔ', 'u': 'u', 'y': 'y'}[c])
            else:
                out.append({'a': 'a', 'e': 'e', 'i': 'i', 'o': 'ɔ', 'u': 'u', 'y': 'i'}[c])
            i += 1
            continue
        # consonnes
        if c == 'h':
            i += 1
            continue
        if c == 'c' and n == 'h':
            out.append('k')
            i += 2
            continue
        if c == 'p' and n == 'h':
            out.append('f')
            i += 2
            continue
        if c == 't' and n == 'h':
            out.append('t')
            i += 2
            continue
        if c == 'q' and n == 'u':
            out += ['k', 'v' if style == 'allemand' else 'w']
            i += 2
            continue
        if c == 'g' and n == 'u' and at(i + 2) in V and at(i + 2) and at(i - 1) == 'n':
            out += ['ɡ', 'w']  # sanguis, lingua
            i += 2
            continue
        if c == 'g' and n == 'n' and style in ('romain', 'francais'):
            out.append('ɲ')
            i += 2
            continue
        if c == 's' and n == 'c' and palatale(i + 2) and style == 'romain':
            out.append('ʃ')
            i += 2
            continue
        if c == 'x' and n == 'c' and palatale(i + 2) and style == 'romain':
            out += ['k', 'ʃ']
            i += 2
            continue
        if c == 'c':
            if palatale(i + 1) and style != 'restitue':
                if n == 'c':
                    pass
                out.append({'romain': 'tʃ', 'allemand': 'ts', 'francais': 's'}[style])
            elif n == 'c' and palatale(i + 2) and style != 'restitue':
                out.append('t' if style == 'romain' else 'k')  # ecce -> et-tche
            else:
                out.append('k')
            i += 1
            continue
        if c == 'g':
            if palatale(i + 1) and style in ('romain', 'francais'):
                out.append('dʒ' if style == 'romain' else 'ʒ')
            else:
                out.append('ɡ')
            i += 1
            continue
        if c == 't' and n == 'i' and at(i + 2) in V and at(i + 2) and at(i - 1) not in ('s', 't', 'x') \
                and style != 'restitue':
            out.append('ts' if style != 'francais' else 's')
            i += 1
            continue
        if c == 'j':
            out.append('j')
            i += 1
            continue
        if c == 'v':
            out.append('w' if style == 'restitue' else 'v')
            i += 1
            continue
        if c == 'x':
            out += ['k', 's']
            i += 1
            continue
        if c == 'z':
            out.append({'romain': 'dz', 'allemand': 'ts', 'francais': 'z', 'restitue': 'z'}[style])
            i += 1
            continue
        if c == 'n' and n in ('c', 'g', 'q', 'x') and style != 'francais':
            out.append('ŋ' if style != 'romain' else 'n')
            i += 1
            continue
        out.append({'r': 'r', 's': 's', 'b': 'b', 'd': 'd', 'f': 'f', 'k': 'k', 'l': 'l', 'm': 'm', 'n': 'n',
                    'p': 'p', 't': 't', 'w': 'w'}.get(c, c))
        i += 1
    return out


# --- français : quelques règles de chant -----------------------------------------------

LIAISONS_FR = {'les': 'z', 'des': 'z', 'mes': 'z', 'tes': 'z', 'ses': 'z', 'ces': 'z', 'nous': 'z', 'vous': 'z',
               'ils': 'z', 'elles': 'z', 'aux': 'z', 'deux': 'z', 'trois': 'z', 'dans': 'z', 'sans': 'z',
               'chez': 'z', 'très': 'z', 'un': 'n', 'on': 'n', 'en': 'n', 'mon': 'n', 'ton': 'n', 'son': 'n',
               'est': 't', 'sont': 't', 'ont': 't', 'tout': 't', 'grand': 't', 'quand': 't', 'petit': 't'}


# mots que espeak-ng prononce mal, réécrits pour lui (le sens le plus courant dans les paroles chantées)
REECRITS = {'fr': {'fils': 'fisse'}}


def reecrit(mot, langue):
    return REECRITS.get(langue, {}).get(mot, mot)


def francais(mot):
    return list(transcrit(reecrit(mot, 'fr'), 'fr'))


# --- langues et accents : vers les phonèmes de la voix --------------------------------

TABLES = {
    'en': {'i': 'iy', 'iː': 'iy', 'ɪ': 'ih', 'eɪ': 'ey', 'e': 'ey', 'ɛ': 'eh', 'æ': 'ae', 'a': 'ae', 'ɑ': 'aa',
           'ɒ': 'aa', 'ɔ': 'ao', 'oʊ': 'ow', 'əʊ': 'ow', 'o': 'ow', 'ʊ': 'uh', 'u': 'uw', 'ʌ': 'ah', 'ə': 'ax',
           'ɝ': 'er', 'ɚ': 'er', 'ɜ': 'er', 'aɪ': 'ay', 'aʊ': 'aw', 'ɔɪ': 'oy', 'eə': 'eh', 'ɪə': 'ih',
           'ʊə': 'uh', 'p': 'p', 'b': 'b', 't': 't', 'd': 'd', 'k': 'k', 'ɡ': 'g', 'f': 'f', 'v': 'v',
           'θ': 'th', 'ð': 'dh', 's': 's', 'z': 'z', 'ʃ': 'sh', 'ʒ': 'zh', 'tʃ': 'ch', 'dʒ': 'jh', 'h': 'hh',
           'm': 'm', 'n': 'n', 'ŋ': 'ng', 'l': 'l', 'ɹ': 'r', 'r': 'r', 'ɾ': 'dx', 'j': 'y', 'w': 'w'},
    'fr': {'a': 'ah', 'ɑ': 'ah', 'e': 'ae', 'ɛ': 'eh', 'ə': 'ee', 'i': 'ih', 'o': 'oo', 'ɔ': 'oh', 'u': 'ou',
           'y': 'uh', 'ø': 'oe', 'œ': 'oe', 'ɑ̃': 'en', 'ɛ̃': 'in', 'œ̃': 'in', 'ɔ̃': 'on', 'j': 'y', 'w': 'w',
           'ɥ': 'uy', 'p': 'p', 'b': 'b', 't': 't', 'd': 'd', 'k': 'k', 'ɡ': 'g', 'f': 'f', 'v': 'v', 's': 's',
           'z': 'z', 'ʃ': 'sh', 'ʒ': 'j', 'm': 'm', 'n': 'n', 'l': 'l', 'ʁ': 'rx', 'r': 'r', 'h': 'h'},
    'it': {'a': 'a', 'e': 'ee', 'ɛ': 'eh', 'ə': 'e', 'i': 'i', 'o': 'o', 'ɔ': 'oo', 'u': 'u', 'j': 'y', 'w': 'w',
           'p': 'p', 'b': 'b', 't': 't', 'd': 'd', 'k': 'k', 'ɡ': 'g', 'f': 'f', 'v': 'v', 's': 's', 'z': 'z',
           'ʃ': 'sh', 'tʃ': 'ch', 'dʒ': 'j', 'ts': 'ts', 'dz': 'dz', 'ɲ': 'gn', 'ʎ': 'gl', 'm': 'm', 'n': 'n',
           'l': 'l', 'r': 'r', 'h': 'h'},
    'de': {'a': 'a', 'ɐ': 'er', 'e': 'e', 'ɛ': 'eh', 'ə': 'ex', 'i': 'i', 'ɪ': 'ih', 'o': 'o', 'ɔ': 'oh',
           'ø': 'oe', 'œ': 'oeh', 'u': 'u', 'ʊ': 'uh', 'y': 'ue', 'ʏ': 'ueh', 'aɪ': 'ei', 'aʊ': 'au', 'ɔʏ': 'eu',
           'ɔø': 'eu', 'p': 'p', 'b': 'b', 't': 't', 'd': 'd', 'k': 'k', 'ɡ': 'g', 'f': 'f', 'v': 'v', 's': 's',
           'z': 'z', 'ʃ': 'sh', 'ʒ': 'zh', 'ç': 'ch', 'x': 'xh', 'h': 'h', 'j': 'j', 'm': 'm', 'n': 'n',
           'ŋ': 'ng', 'l': 'l', 'r': 'r', 'ʁ': 'r', 'ts': 'ts', 'pf': 'pf', 'tʃ': 'tsh', 'dʒ': 'dsh', 'ʔ': 'q',
           'θ': 'th', 'ð': 'dh', 'w': 'w'},
    'es': {'a': 'a', 'e': 'e', 'i': 'i', 'o': 'o', 'u': 'u', 'b': 'b', 'β': 'B', 'd': 'd', 'ð': 'D', 'ɡ': 'g',
           'ɣ': 'G', 'p': 'p', 't': 't', 'k': 'k', 'f': 'f', 's': 's', 'z': 'z', 'θ': 'T', 'x': 'x', 'tʃ': 'ch',
           'ʝ': 'y', 'j': 'y', 'w': 'w', 'ɲ': 'nJ', 'ʎ': 'L', 'ɾ': 'r', 'r': 'rr', 'm': 'm', 'n': 'n', 'ŋ': 'N',
           'l': 'l', 'h': 'h'},
    'ja': {'a': 'a', 'i': 'i', 'u': 'u', 'ɯ': 'u', 'e': 'e', 'o': 'o', 'k': 'k', 'ɡ': 'g', 's': 's', 'z': 'z',
           't': 't', 'd': 'd', 'n': 'n', 'h': 'h', 'b': 'b', 'p': 'p', 'm': 'm', 'j': 'y', 'r': 'r', 'ɾ': 'r',
           'w': 'w', 'ʃ': 'sh', 'tʃ': 'ch', 'ts': 'ts', 'dʒ': 'j', 'f': 'f', 'v': 'v', 'ŋ': 'N'},
    'zh': {'a': 'a', 'e': 'e', 'ə': 'e', 'i': 'i', 'u': 'u', 'o': 'o', 'y': 'v', 'aɪ': 'ai', 'eɪ': 'ei',
           'aʊ': 'ao', 'oʊ': 'ou', 'ɔ': 'o', 'p': 'p', 'b': 'b', 't': 't', 'd': 'd', 'k': 'k', 'ɡ': 'g', 'f': 'f',
           's': 's', 'z': 'z', 'ʃ': 'sh', 'tʃ': 'ch', 'dʒ': 'zh', 'ts': 'c', 'h': 'h', 'x': 'h', 'm': 'm',
           'n': 'n', 'ŋ': 'ng', 'l': 'l', 'r': 'l', 'ɹ': 'l', 'j': 'y', 'w': 'w'},
}
# phonème absent d'une langue : on se rabat sur le plus proche
REPLI = {'ɑ̃': ['ɑ', 'n'], 'ɛ̃': ['ɛ', 'n'], 'ɔ̃': ['ɔ', 'n'], 'œ̃': ['œ', 'n'], 'y': ['i'], 'ø': ['e'],
         'œ': ['ɛ'], 'ʁ': ['r'], 'r': ['ɹ'], 'ɹ': ['r'], 'ɲ': ['n', 'j'], 'ʎ': ['l', 'j'], 'ɥ': ['w'],
         'ç': ['h'], 'x': ['h'], 'ts': ['t', 's'], 'dz': ['d', 'z'], 'pf': ['p', 'f'], 'ʔ': [], 'ɐ': ['a'],
         'e': ['ɛ'], 'ɛ': ['e'], 'o': ['ɔ'], 'ɔ': ['o'], 'ɪ': ['i'], 'ʊ': ['u'], 'ʏ': ['y'], 'ə': ['ɛ'],
         'ʌ': ['a'], 'æ': ['ɛ'], 'ɑ': ['a'], 'a': ['ɑ'], 'θ': ['t'], 'ð': ['d'], 'tʃ': ['t', 'ʃ'],
         'dʒ': ['d', 'ʒ'], 'ʒ': ['ʃ'], 'ʃ': ['s'], 'ŋ': ['n'], 'aɪ': ['a', 'i'], 'aʊ': ['a', 'u'],
         'eɪ': ['e', 'i'], 'oʊ': ['o', 'u'], 'əʊ': ['ə', 'u'], 'ɔɪ': ['ɔ', 'i'], 'ɔʏ': ['ɔ', 'i'],
         'ɔø': ['ɔ', 'i'], 'eə': ['ɛ', 'ə'], 'ɪə': ['i', 'ə'], 'ʊə': ['u', 'ə'], 'ɝ': ['ɜ'], 'ɚ': ['ə'],
         'ɜ': ['œ'], 'ɒ': ['ɔ'], 'ɯ': ['u'], 'ɾ': ['r'], 'β': ['b'], 'ɣ': ['ɡ'], 'ʝ': ['j'], 'v': ['b'],
         'w': ['u'], 'j': ['i'], 'h': [], 'ᵻ': ['ɪ'], 'ɫ': ['l'], 'l': ['r'], 'z': ['s'], 'ɡ': ['k'],
         'g': ['ɡ'], 'q': ['k'], 'ɕ': ['ʃ'], 'ʑ': ['ʒ'], 'c': ['k'], 'ɟ': ['ɡ'], 'ɭ': ['l'], 'ɳ': ['n'],
         'ʈ': ['t'], 'ɖ': ['d'], 'ɬ': ['l'], 'ɦ': ['h'], 'ʋ': ['v'], 'ɱ': ['m'], 'ɵ': ['ø'], 'ɘ': ['ə'],
         'ɤ': ['o'], 'ɨ': ['i'], 'ä': ['a'], 'ɑː': ['ɑ']}


def vers_voix(ph, table, profondeur=0):
    """Un phonème API -> liste de phonèmes de la voix (préfixés par la langue)."""
    t = TABLES[table]
    base = ph.replace('ː', '').replace('̯', '').replace('͡', '')
    if ph in t:
        return [f'{table}/{t[ph]}']
    if base in t:
        return [f'{table}/{t[base]}']
    if profondeur < 4 and (base in REPLI or ph in REPLI):
        out = []
        for p in REPLI.get(ph, REPLI.get(base)):
            out += vers_voix(p, table, profondeur + 1)
        return out
    if len(base) > 1 and profondeur < 4:  # diphtongue ou affriquée inconnue : lettre par lettre
        out = []
        for c in base:
            out += vers_voix(c, table, profondeur + 1)
        return out
    return []


# --- reconnaissance de la langue ------------------------------------------------------

LATIN_MOTS = set("""a ab ad agnus alleluia amen anima animam ave beata beatus benedictus caeli caelum caelestis
christe christus cum de dei deo deum deus dextera domine domini dominus dona ecce eius eleison eloquium est et
excelsis filius filii gloria gratia gratias hodie in iesu jesu kyrie laudamus laudate lux magnificat maria mater
me mea meam mei meus mihi miserere misericordia mortis mundi nobis non nos nostra nostri noster nunc o omnes
omnia omnis pacem pater patris pax peccata per plena pro qui quia quod quoniam regina requiem sancta sancte
sancti sanctus sed semper sicut spiritus spiritui sum super te tibi tollis tu tua tuam tui tuum ubi unigenite
ut veni vitae vos excelsior astra itur sic vires caelitus perpetuum dirige
misericordias aeternum cantabo saecula saeculorum dominum benedictum peccatorum eis luceat requiescant unum
patrem omnipotentem factorem hosanna pleni sunt hominibus voluntatis benedicimus adoramus glorificamus
exsultavit salutari ancillae fecit potens orate tecum mulieribus fructus ventris caritas ibi jubilate adoremus
fideles natus oremus dulcedo spes clementia verum corpus passum immolatum crucis""".split())
# (pas de mot qui existe aussi en italien ou en français : pace, vita, credo, venite, salve, ora, terra...)
STOP = {
    'fr': set('le la les de des du un une et est que qui ne pas je tu il elle nous vous ils mon ton son ma ta sa '
              'mes tes ses ce cette dans pour sur avec au aux en à ô mais ou où son leur notre votre vers toi moi '
              'soi lui sont été être avoir ai as a avons ont plus tout tous toute toutes comme si'.split()),
    'en': set('the and of to a in is it you that he was for on are with as i his they be at one have this from '
              'or had by but some what there we can out other were all your when up use word how said an each '
              'she which do their time if will way about many then them would like so these her long make thing '
              'see him two has look more day could go come did my sound no most people over know water than call '
              'first who may down side been now find thee thou thy lord god heaven love'.split()),
    'de': set('der die das und ist nicht ich du er sie es wir ihr ein eine mit von zu auf für dem den des sich '
              'im ins auch als wie so mein dein sein unser herr gott'.split()),
    'it': set('il lo la gli le di che e è un una per con non mi ti si del della dei delle nel nella al alla ma '
              'come io tu lui noi voi loro mio tuo suo'.split()),
    'es': set('el la los las de que y en un una por con no se mi tu su del al lo como más pero sus le ya o este '
              'sí porque esta entre cuando muy sin sobre también me hasta hay donde quien desde todo nos'.split()),
}


def score_langue(mot, langue):
    w = mot.lower()
    if langue == 'la':
        s = 2.0 if w in LATIN_MOTS else 0.0
        if re.search(r'(us|um|is|ae|orum|arum|ibus|tur|mus|tis|bit)$', w):
            s += 0.6
        if re.search(r'[éèêàùçœëïâîôûäöüßñ]', mot.lower()):
            s -= 1.5
        return s
    s = 1.5 if w in STOP.get(langue, ()) else 0.0
    if langue == 'en':
        if cmu(w.replace('’', "'")) is not None:
            s += 0.5
        if w in LATIN_MOTS:
            s -= 0.4
    if langue == 'fr' and re.search(r'[éèêàùçœâîôû]', w):
        s += 1.5
    if langue == 'de' and re.search(r'[äöüß]', w):
        s += 1.5
    if langue == 'es' and re.search(r'[ñ¿¡áíóú]', w):
        s += 1.0
    if langue == 'it' and re.search(r'[àèìòù]$', w):
        s += 0.8
    return s


# pronoms français qui sont aussi des mots latins : ils ne départagent que le français et le latin (ce sont aussi
# des pronoms espagnols et italiens : jamais un indice de français contre ces langues)
PRONOMS_FR_LA = {'me', 'te', 'se', 'nos', 'vos'}


def departage_fr_la(best, sc, mots):
    """Langue gagnante corrigée : si le latin gagne, que le français bat toutes les autres langues et que les
    pronoms me, te, se, nos, vos le font passer devant le latin, c'est le français (« qui me fait danser de
    joie »)."""
    if best != 'la' or 'fr' not in sc:
        return best
    autres = [v for L, v in sc.items() if L not in ('la', 'fr')]
    if autres and sc['fr'] < max(autres):
        return best
    bonus = 1.5 * sum(m in PRONOMS_FR_LA for m in mots)
    return 'fr' if sc['fr'] + bonus > sc['la'] else best


def devine_langues(mots_par_phrase, candidates=('la', 'en', 'fr', 'de', 'it', 'es')):
    """Langues de la pièce : celles qui gagnent au moins 15 % des phrases."""
    gagne = {}
    for mots in mots_par_phrase:
        if not mots:
            continue
        sc = {L: sum(score_langue(m, L) for m in mots) for L in candidates}
        brut = max(candidates, key=sc.get)
        best = departage_fr_la(brut, sc, mots)
        if sc[best] > 0 or best != brut:
            gagne[best] = gagne.get(best, 0) + 1
    tot = sum(gagne.values()) or 1
    out = [L for L, c in sorted(gagne.items(), key=lambda x: -x[1]) if c / tot >= 0.15]
    return out or ['la']


# --- syllabes -> mots -> phonèmes ---------------------------------------------------------

# ligatures typographiques (Finale, InDesign) : en lettres simples, quelle que soit la source
LIGATURES = str.maketrans({'ﬀ': 'ff', 'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬃ': 'ffi', 'ﬄ': 'ffl', 'ﬅ': 'st', 'ﬆ': 'st'})
PONCT = re.compile(r"[^\w'’‿~\-]", re.UNICODE)
VOYELLES_ECRITES = 'aeiouyàâäéèêëîïôöùûüœæáíóúãõåøÿ'
GLISSEES = {'j', 'w', 'ɥ'}
PONCT_FIN = re.compile(r'[,.;:!?…]')
NUMERO_COUPLET = re.compile(r'^\d+\s*[.)]\s*')  # « 1.Comme », « 2) Pour » : numéro de couplet, pas chanté


def nettoie_syllabe(t):
    t = NUMERO_COUPLET.sub('', unicodedata.normalize('NFC', t.translate(LIGATURES)).strip())
    t = PONCT.sub('', t).replace('’', "'").strip('-')
    return t.lower()


def attaques_ecrites(txt):
    """Nombre de consonnes écrites en tête de syllabe (digrammes comptés une fois)."""
    t = txt.lower()
    n, i = 0, 0
    while i < len(t) and t[i] not in VOYELLES_ECRITES:
        if t[i] in "'’":
            i += 1
            continue
        if t[i:i + 2] == 'gn':
            i += 2
            n += 1  # gn = n + yod (ou ɲ, borné ensuite par le nombre de consonnes)
        elif t[i:i + 2] in ('ch', 'ph', 'th', 'sh', 'qu', 'gh', 'ck', 'sc') and t[i:i + 3] not in ('sch',):
            i += 2
        elif t[i] == 'h':
            i += 1
            continue
        else:
            i += 1
        n += 1
    # i, u, ou devant une autre voyelle : semi-voyelle en attaque (« miè », « ia », « oui »)
    reste = t[i:]
    if len(reste) > 1 and reste[0] in 'iuyï' and reste[1] in VOYELLES_ECRITES:
        n += 1
    elif reste[:2] == 'ou' and len(reste) > 2 and reste[2] in VOYELLES_ECRITES:
        n += 1
    return n


def attaque(syl, phones, i_voyelle):
    """Consonnes d'attaque d'une syllabe écrite dont la voyelle est phones[i_voyelle] : celles écrites, plus un w
    prononcé sans lettre à lui (« qu » = k + w en latin, « re-qui-em » ; « oi » = w + a, « es-poir »)."""
    w = (i_voyelle > 0 and phones[i_voyelle - 1] == 'w'
         and bool(re.match(r"qu|[^aeiouyàâäéèêëîïôöùûüœæ]*o[iyî]", syl)))
    return attaques_ecrites(syl) + w


def e_muets_internes(phones, syls, manque):
    """e muet chanté au milieu du mot (« ai-me-ra », « mi-se-ri-cor-de ») : ə inséré après l'attaque écrite de la
    syllabe, quand les consonnes entre la voyelle précédente et la suivante suffisent aux deux attaques écrites."""
    ph = list(phones)
    v = -1  # indice de la voyelle de la syllabe précédente
    for j, s in enumerate(syls):
        suivantes = [i for i in range(v + 1, len(ph)) if est_voyelle(ph[i])]
        if not suivantes:
            break
        cons = suivantes[0] - v - 1
        att = attaques_ecrites(s)
        att_suiv = attaque(syls[j + 1], ph, suivantes[0]) if j + 1 < len(syls) else 0
        if (manque > 0 and 0 < j < len(syls) - 1 and re.search(r'(e|es|ent)$', s)
                and not s.endswith(('é', 'è', 'ê')) and cons >= att + att_suiv):
            # coda de la syllabe précédente, attaque de celle-ci, ə, attaque de la suivante (« mar-che-ront »)
            v = suivantes[0] - att_suiv
            ph.insert(v, 'ə')
            manque -= 1
        else:
            v = suivantes[0]
    return ph


def diereses(phones, manque, syls):
    """Syllabes écrites plus nombreuses que les voyelles : les semi-voyelles devant voyelle redeviennent voyelles,
    comme le chant les découpe (« glo-ri-eu-se », « lou-ez », « re-qui-em », « qui-a »). Au plus autant que de
    syllabes écrites commençant par une voyelle (c'est là que la partition sépare la semi-voyelle de la voyelle)."""
    manque = min(manque, sum(1 for s in syls[1:] if s[:1] in VOYELLES_ECRITES))
    ph = list(phones)
    for i in range(len(ph) - 1):
        if manque <= 0:
            break
        if ph[i] in GLISSEES and est_voyelle(ph[i + 1]):
            ph[i] = {'j': 'i', 'w': 'u', 'ɥ': 'y'}[ph[i]]
            manque -= 1
    return ph


def repartit(phones, syls, langue):
    """Répartit les phonèmes d'un mot sur ses syllabes. Renvoie [(phones, noyau)] ou None."""
    noyaux = [i for i, p in enumerate(phones) if est_voyelle(p)]
    n = len(syls)
    if len(noyaux) < n and langue == 'fr':
        # e muet chanté : « gloi-re », « chan-tent »
        ph = list(phones)
        manque = n - len(noyaux)
        # (seulement les dernières syllabes : le ə ajouté en fin de mot ne peut pas tenir une syllabe du milieu)
        for s in reversed(syls[1:]):
            if not manque or not re.search(r'(e|es|ent)$', s) or s.endswith(('é', 'è', 'ê')):
                break
            ph.append('ə')
            manque -= 1
        ph = e_muets_internes(ph, syls, manque)
        ph = diereses(ph, n - sum(map(est_voyelle, ph)), syls)
        if sum(map(est_voyelle, ph)) == n:
            return repartit(ph, syls, 'fr-ok')
        return None
    if len(noyaux) < n:
        ph = diereses(phones, n - len(noyaux), syls)
        return repartit(ph, syls, langue) if sum(map(est_voyelle, ph)) == n else None
    if len(noyaux) > n:
        # voyelles en trop : i/u/y devant voyelle deviennent semi-voyelles (« nuit »), puis e muet avalé (« heav'n »)
        ph = list(phones)
        for i in range(len(ph) - 1):
            if sum(map(est_voyelle, ph)) <= n:
                break
            b = ph[i].replace('ː', '')
            if b in ('i', 'y', 'u') and est_voyelle(ph[i + 1]) and i > 0:
                ph[i] = {'i': 'j', 'y': 'ɥ', 'u': 'w'}[b]
        while sum(map(est_voyelle, ph)) > n:
            k = [i for i, p in enumerate(ph) if p == 'ə']
            if not k or sum(map(est_voyelle, ph)) == 1:
                break
            del ph[k[-1]]
        if ph != list(phones):
            return repartit(ph, syls, langue)
        # voyelles en trop (« fire » sur une syllabe...) : regroupées selon l'orthographe
        groupes = [max(1, len(re.findall(f'[{VOYELLES_ECRITES}]+', s))) for s in syls]
        while sum(groupes) > len(noyaux):
            groupes[groupes.index(max(groupes))] -= 1
        # le surplus va d'abord aux syllabes écrites avec une diphtongue (« e-lei-son »)
        diph = [j for j, s in enumerate(syls) if re.search(f'[{VOYELLES_ECRITES}]{{2,}}', s)]
        while sum(groupes) < len(noyaux):
            j = diph.pop(0) if diph else n - 1
            groupes[j] += 1
    else:
        groupes = [1] * n
    # noyau principal de chaque syllabe = première voyelle de son groupe
    princ, k = [], 0
    for g in groupes:
        princ.append(noyaux[k])
        k += g
    starts = [0]
    for j in range(1, n):
        prev_end = noyaux[sum(groupes[:j]) - 1]
        cons = princ[j] - prev_end - 1
        att = min(cons, attaque(syls[j], phones, princ[j]))
        if cons > 0 and att == 0 and (syls[j][:1] not in VOYELLES_ECRITES
                                      or (phones[princ[j] - 1] in GLISSEES and syls[j][:1] in 'iuyw')):
            att = 1  # « lu-ia » : le yod commence la syllabe
        starts.append(princ[j] - att)
    starts.append(len(phones))
    return [(list(phones[starts[j]:starts[j + 1]]), princ[j] - starts[j]) for j in range(n)]


# --- deux pistes : la prononciation de la phrase, calée sur les syllabes ---------------------------------
# Un mot transcrit seul ignore ce qui l'entoure : liaisons (« les‿amis »), homographes (« ils couvent »),
# enchaînements (« un grand‿homme »). La phrase entière est donc transcrite d'un bloc (piste « prononciation »),
# puis ses phonèmes sont rendus à ses mots en l'alignant (programmation dynamique) sur la suite des transcriptions
# mot à mot, dont on sait à quel mot appartient chaque phonème (piste « calage ») ; chaque mot les répartit ensuite
# sur ses syllabes (repartit). Seulement pour les langues dont la transcription dépend du contexte (français).

PHRASE_LANGUES = {'fr'}
INDEL = 0.8           # coût d'un phonème ajouté ou perdu entre les deux pistes
ECART_MAX = 0.35      # au-delà (coût moyen par phonème), les deux pistes ne se ressemblent pas : mot à mot
GAIN_CALAGE = 1.0     # le calage remplace repartit s'il ressemble aux syllabes seules d'au moins ce coût en moins
ECART_MAX_MOT = 0.5   # idem pour caler un mot sur ses syllabes transcrites seules (plus éloignées : « gneur »)


def _sans_marques(p):
    return p.replace('ː', '').replace('̯', '').replace('͡', '')


@functools.lru_cache(maxsize=20000)
def cout_phonemes(a, b):
    """Coût de mettre le phonème a en face de b : nul si égaux, faible pour une variante (longueur, r roulé),
    moyen entre deux voyelles ou deux consonnes, fort entre une voyelle et une consonne."""
    if a == b:
        return 0.0
    a2, b2 = _sans_marques(a), _sans_marques(b)
    if a2 == b2 or {a2, b2} <= {'r', 'ʁ', 'ɹ', 'ɾ'}:
        return 0.2
    va, vb = est_voyelle(a), est_voyelle(b)
    if va and vb:
        return 0.6
    if not va and not vb:
        return 0.7
    return 1.2


def aligne_phonemes(a, b, indel=INDEL):
    """Alignement de deux suites de phonèmes : ([(i, j)] avec i ou j None pour un ajout ou une perte, coût)."""
    n, m = len(a), len(b)
    D = [[j * indel for j in range(m + 1)]]
    couts = {x: [cout_phonemes(x, y) for y in b] for x in set(a)}
    for i in range(1, n + 1):
        prec = D[-1]
        v = i * indel
        ligne_ = [v]
        diag = prec[0]
        for c, haut in zip(couts[a[i - 1]], prec[1:]):
            # le plus petit de : phonèmes en face (diag + c), perte (haut + indel), ajout (v + indel)
            v += indel
            if haut + indel < v:
                v = haut + indel
            if diag + c < v:
                v = diag + c
            ligne_.append(v)
            diag = haut
        D.append(ligne_)
    i, j, out = n, m, []
    while i > 0 or j > 0:
        if i > 0 and j > 0 and D[i][j] == D[i - 1][j - 1] + cout_phonemes(a[i - 1], b[j - 1]):
            out.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif i > 0 and (j == 0 or D[i][j] == D[i - 1][j] + indel):  # j == 0 : i * indel arrondi autrement
            out.append((i - 1, None))
            i -= 1
        else:
            out.append((None, j - 1))
            j -= 1
    return out[::-1], D[n][m]


# (les voix d'un chœur chantent les mêmes phrases, transcrites à chaque demande : résumé, tâches, prononciation)
_aligne_vu = functools.lru_cache(maxsize=1000)(aligne_phonemes)


def projette(phrase, groupes):
    """Phonèmes de la phrase rendus à chaque groupe (mot) : alignés sur la concaténation des groupes, chaque phonème
    va au groupe du phonème d'en face ; un phonème ajouté (consonne de liaison, d'enchaînement) va au groupe du
    phonème suivant, dont il devient l'attaque. Renvoie (une liste par groupe, coût moyen par phonème)."""
    ref, proprio = [], []
    for k, g in enumerate(groupes):
        ref += g
        proprio += [k] * len(g)
    if not ref or not phrase:
        return None, 1.0
    paires, cout = _aligne_vu(tuple(phrase), tuple(ref))
    out = [[] for _ in groupes]
    attente = []
    for i, j in paires:
        if i is None:
            continue
        if j is None:
            attente.append(phrase[i])
            continue
        out[proprio[j]] += attente + [phrase[i]]
        attente = []
    if attente:
        out[-1] += attente
    return out, cout / max(len(phrase), len(ref))


ENCHAINE_LANGUES = {'fr'}


def enchaine(mots, sons):
    """Enchaînement du chant français : dans une phrase, la consonne finale d'un mot passe en attaque du mot suivant
    qui commence par une voyelle (« il est » chanté i-lɛ, « Christ est » kris-tɛ). Pas devant un h écrit (h aspiré :
    « quel héros ») ; la consonne de liaison, elle, est déjà placée par la transcription de la phrase. Renvoie le nombre de consonnes enchaînées."""
    n = 0
    for k in range(len(mots) - 1):
        a, b = mots[k], mots[k + 1]
        if a['phrase'] != b['phrase'] or a['langue'] not in ENCHAINE_LANGUES or b['langue'] != a['langue']                 or a.get('ponct'):
            continue
        if b.get('partage'):
            continue  # la même note : « glo-ri-a‿e- » se réunit plus loin
        if not sons[k] or not sons[k + 1] or b['syls'][0].startswith('h') or re.search(r'[‿~_]', b['txt'][0]):
            continue
        fin, debut = sons[k][-1], sons[k + 1][0]
        ph, nuc = fin
        if len(ph) <= nuc + 1 or est_voyelle(ph[-1]) or ph[-1] in GLISSEES or not debut[0]                 or not est_voyelle(debut[0][0]):
            continue
        debut[0].insert(0, ph.pop())
        debut[1] += 1
        n += 1
    return n


MAX_RECOLLE = 5
SYLLABATIONS = Path(__file__).with_name('paroles_syllabations.json')


@functools.lru_cache(maxsize=1)
def syllabations():
    """Coupes de mots connues (« glo-ri-a ») : apprises sur les PDF numériques du réglage
    (essais/corpus_prononciation.py --syllabations)."""
    try:
        return frozenset(json.loads(SYLLABATIONS.read_text(encoding='utf-8'))['coupes'])
    except (OSError, ValueError, KeyError):
        return frozenset()


def reunit(morceaux, principal, ecrits, langue):
    """Mots chantés sur une même note (« te‿es ») : phonèmes bout à bout, noyau du morceau principal. En français, le
    « e » muet s'élide devant une voyelle (« gloi-re‿im-mor-telle » : « ri »), pas devant un h écrit."""
    phones, noyau = [], 0
    for q, (ph, nuc) in enumerate(morceaux):
        ph = list(ph)
        suivant = morceaux[q + 1][0] if q + 1 < len(morceaux) else None
        if (langue == 'fr' and suivant and len(ph) > 1 and ph[-1] == 'ə' and est_voyelle(suivant[0])
                and not ecrits[q + 1].startswith('h')):
            ph.pop()
            if q == principal:
                principal = q + 1
        elif q == principal:
            noyau = len(phones) + nuc
        phones += ph
    return phones, noyau


def glisse(p):
    """i, u, y suivis d'une voyelle dans la même syllabe : semi-voyelles j, w, ɥ (comme repartit)."""
    p = list(p)
    for i in range(len(p) - 1):
        b = p[i].replace('ː', '')
        if b in ('i', 'y', 'u') and est_voyelle(p[i + 1]):
            p[i] = {'i': 'j', 'y': 'ɥ', 'u': 'w'}[b]
    return p


# fin de mot en « e » muet, jamais le début d'un autre mot malgré sa majuscule (« pré-sen-Ce ») ; « Le », « De »… sont des mots
FIN_MUETTE = re.compile(r'(?!([lmtsdnj]|qu)es?$)[^\W\d_aeiouyàâéèêëîïôûùœ]+es?')


def compose(syls, suite, langue):
    """La syllabe « suite » commence un nouveau mot d'un composé écrit avec son trait d'union, en français : « Très-Haut »
    (« trèshaut » se lisait « trécho »), « Jé-sus-Christ ». Pas un mot tout en capitales."""
    if langue != 'fr':
        return False
    fin = syls[-1]
    if FIN_MUETTE.fullmatch(nettoie_syllabe(suite)):
        return False
    return (len(syls) == 1 and nettoie_syllabe(fin) == 'très'
            or suite[:1].isupper() and suite[1:2].islower() and fin[-1:].islower() and len(fin) > 1)


def separe(mots, par_evt, defaut):
    """Mots distincts que les traits d'union enchaînent sans coupure, chacun avec sa langue : deux mots sur une même
    note (« Ver-be‿é-gal » : « Ver-be » et « é-gal », qui partage=True la dernière note du premier) et composés
    (compose). D'un seul tenant, « u-ni-que‿es-pé-ran-ce » donnait « uniquepérance » et un « es » lu « è »."""
    out = []
    for m in mots:
        def nouveau(partage=False):
            out.append({'idx': [], 'txt': [], 'brut': [], 'phrase': m['phrase'], 'partage': partage})

        def ajoute(i, t):
            out[-1]['idx'].append(i)
            out[-1]['txt'].append(t)
            out[-1]['brut'].append(t)
        nouveau()
        n = len(m['idx'])
        for j, (i, t) in enumerate(zip(m['idx'], m['txt'])):
            bouts = re.split(r'[‿~_]', t, maxsplit=1)
            if 0 < j < n - 1 and len(bouts) == 2 and all(map(nettoie_syllabe, bouts)):
                ajoute(i, bouts[0])
                nouveau(partage=True)
                t = bouts[1]
            elif j and compose(out[-1]['txt'], t, par_evt.get(i, defaut)):
                nouveau()
            ajoute(i, t)
    for m in out:
        m['langue'] = par_evt.get(m['idx'][-1 if m['partage'] else 0], defaut)
    return out


class Prononciation:
    def __init__(self, reglages=None):
        r = reglages or {}
        self.reglages = r
        self.langues = r.get('langues') or ['la']
        self.latin = r.get('latin', 'romain')
        self.anglais = r.get('anglais', 'us')
        self.r_roule = r.get('r_roule', True)
        self.accent = r.get('accent', 'natif')
        self.lexique = {k.lower(): v for k, v in (r.get('lexique') or {}).items()}
        self.phrase = r.get('phrase', True)
        self.recollage = r.get('recollage', True)
        self.calage = r.get('calage', True)
        self.enchainement = r.get('enchainement', True)  # français : consonne finale liée à la voyelle suivante  # répartition par alignement quand repartit échoue  # mots coupés à tort (trait d'union perdu) recollés  # piste « prononciation » de la phrase entière (français)
        self.journal = None  # liste : les bancs y lisent ce qui s'est passé (répartitions, phrases)

    def latin_isole(self, mots):
        """Phrase latine dans une pièce dont le latin n'est pas une langue (trop rare pour être reconnu sur la
        pièce : « Misericordias in aeternum cantabo » au milieu d'un chant français) : nettement latine, et sans
        rien des langues de la pièce."""
        if 'la' in self.langues or self.accent != 'natif':
            return False
        la = [score_langue(w, 'la') for w in mots]
        autres = max(sum(score_langue(w, L) for w in mots) + 1.5 * (L == 'fr') * sum(w in PRONOMS_FR_LA for w in mots)
                     for L in self.langues)
        return sum(la) >= 4.0 and autres <= 0 and sum(x > 0 for x in la) >= 0.4 * len(mots)

    def table(self, langue):
        if self.accent != 'natif':
            return self.accent
        if langue == 'la':
            return {'romain': 'it', 'allemand': 'de', 'francais': 'fr', 'restitue': 'it'}[self.latin]
        return langue if langue in TABLES else 'it'

    def api_mot(self, mot, langue):
        lu = self.lexique.get(mot, mot)
        if langue == 'la':
            return latin(lu, self.latin)
        if langue == 'en':
            return anglais(lu, self.anglais)
        if langue == 'fr':
            ph = francais(lu)
            if self.r_roule:
                ph = ['r' if p == 'ʁ' else p for p in ph]
            return ph
        return list(transcrit(lu, langue))

    def mot(self, syls, langue, ph=None):
        """[(phones API, noyau)] par syllabe du mot. ph : phonèmes du mot déjà connus (pris dans sa phrase)."""
        mot = ''.join(syls)
        if ph is None:
            ph = self.api_mot(mot, langue)
        r = repartit(ph, syls, langue)
        if self.journal is not None and len(syls) > 1:
            self.journal.append(('repartit', mot, r is not None))
        if r is not None and self.calage and len(syls) > 1 and sum(map(est_voyelle, ph)) > len(syls):
            # voyelles en trop : repartit les regroupe d'après l'orthographe, à l'aveugle ; le calage sur les
            # syllabes transcrites seules l'emporte s'il leur ressemble nettement plus (« Ky-ri-e-lei-son »)
            c = self.cale(ph, syls, langue)
            if c is not None and self.ecart_guides(c, syls, langue) < self.ecart_guides(r, syls, langue) - GAIN_CALAGE:
                if self.journal is not None:
                    self.journal.append(('arbitre', mot, ' | '.join(''.join(x[0]) for x in r),
                                         ' | '.join(''.join(x[0]) for x in c)))
                r = c
        if r is None:
            # répartition impossible : chaque syllabe est transcrite seule
            r = []
            for s in syls:
                p = self.api_mot(s, langue) or ['ə']
                if not any(est_voyelle(x) for x in p):
                    p = p + ['ə']
                nuc = next(i for i, x in enumerate(p) if est_voyelle(x))
                r.append((p, nuc))
        return r

    def ecart_guides(self, seg, syls, langue):
        """Coût d'alignement de chaque syllabe d'une répartition sur sa transcription seule, sommé."""
        return sum(aligne_phonemes(list(p), self.api_mot(s, langue) or ['ə'])[1] for (p, _), s in zip(seg, syls))

    def cale(self, ph, syls, langue):
        """Répartition par alignement : les phonèmes du mot sont alignés sur la suite des transcriptions de ses
        syllabes seules (guidées par leur orthographe), et chaque syllabe prend ceux d'en face ; dans une syllabe,
        i, u, y devant une autre voyelle redeviennent semi-voyelles (« lɥi », « swa »). Une syllabe restée sans
        voyelle reçoit celle de sa transcription seule (e muet en français : ə). None si les deux pistes ne se
        ressemblent pas."""
        guides = [self.api_mot(s, langue) or ['ə'] for s in syls]
        proj, cout = projette(list(ph), guides)
        if proj is None or cout > ECART_MAX_MOT:
            return None
        r = []
        for p, g in zip(proj, guides):
            p = glisse(p)
            if not any(map(est_voyelle, p)):
                v = next((x for x in g if est_voyelle(x)), 'ə')
                # la voyelle se place après l'attaque (consonnes d'avant la voyelle dans la transcription seule)
                att = next((i for i, x in enumerate(g) if est_voyelle(x)), len(g))
                k = min(att, len(p))
                p = p[:k] + [v] + p[k:]
            nuc = next(i for i, x in enumerate(p) if est_voyelle(x))
            r.append((p, nuc))
        return r

    def recolle(self, mots):
        """Recollage des mots coupés à tort : des syllabes isolées de la même phrase dont la suite est la coupe d'un
        mot connu (paroles_syllabations.json : écrit avec ses traits d'union et cette coupe plus souvent qu'en
        syllabes séparées) forment un seul mot (« glo ri a » -> « glo-ri-a »)."""
        if not self.recollage:
            return mots
        connus = syllabations()
        out, k = [], 0
        while k < len(mots):
            fait = False
            for n in range(MAX_RECOLLE, 1, -1):
                bloc = mots[k:k + n]
                if len(bloc) < n or any(len(m['txt']) != 1 or m['phrase'] != bloc[0]['phrase']
                                        or re.search(r'[‿~_]', m['txt'][0]) for m in bloc):
                    continue
                cle = '-'.join(nettoie_syllabe(m['txt'][0]) for m in bloc)
                if cle in connus:
                    out.append({'idx': sum((m['idx'] for m in bloc), []), 'txt': [m['txt'][0] for m in bloc],
                                'brut': [m['brut'][0] for m in bloc], 'phrase': bloc[0]['phrase']})
                    if self.journal is not None:
                        self.journal.append(('recolle', cle))
                    k += n
                    fait = True
                    break
            if not fait:
                out.append(mots[k])
                k += 1
        return out

    def phrases(self, mots):
        """Piste « prononciation » : {indice du mot: {None: phonèmes du mot, (j, q): ceux du q-ième morceau élidé
        de sa syllabe j}} pour les mots des phrases transcrites d'un bloc (langues de PHRASE_LANGUES). Une phrase
        dont la transcription d'un bloc s'écarte trop de celle mot à mot garde la transcription mot à mot."""
        if not self.phrase:
            return {}
        groupes = {}
        for k, m in enumerate(mots):
            if m['langue'] in PHRASE_LANGUES:
                groupes.setdefault((m['phrase'], m['langue']), []).append(k)
        out = {}
        for (_, langue), ks in groupes.items():
            jetons = []  # (indice du mot, clé, texte) dans l'ordre de lecture
            for k in ks:
                m = mots[k]
                avant, apres = [], []
                for j, p in enumerate(m['parts']):
                    morceaux = p[:-1] if j == 0 else p[1:]
                    for q, x in enumerate(morceaux):
                        (avant if j == 0 else apres).append(((j, q), nettoie_syllabe(x)))
                jetons += [(k, c, t, False) for c, t in avant if t]
                jetons.append((k, None, ''.join(m['syls']), m['ponct'] and not apres))
                jetons += [(k, c, t, m['ponct'] and q == len(apres) - 1) for q, (c, t) in enumerate(apres) if t]
            if len(jetons) < 2:
                continue
            r = self.phrase_api([t for _, _, t, _ in jetons], langue, [p for *_, p in jetons])
            if self.journal is not None:
                self.journal.append(('phrase', [t for _, _, t, _ in jetons], r))
            if r is None:
                continue
            for (k, c, _, _), ph in zip(jetons, r):
                out.setdefault(k, {})[c] = ph
        return out

    def phrase_api(self, textes, langue, ponct=None):
        """Phonèmes de chaque mot de la phrase, pris dans la transcription d'un bloc ; None si les deux pistes
        divergent (coût moyen d'alignement au-delà d'ECART_MAX) ou si un mot y perd toutes ses voyelles."""
        if len(textes) < 2:
            return None
        lus = [reecrit(self.lexique.get(t, t), langue) for t in textes]
        seuls = [self.api_mot(t, langue) for t in textes]
        ponct = ponct or [False] * len(lus)
        bloc = self._ajuste(list(transcrit(' '.join(t + (',' if p else '') for t, p in zip(lus, ponct)), langue)),
                            langue)
        proj, cout = projette(bloc, seuls)
        if proj is None or cout > ECART_MAX:
            return None
        if any(any(map(est_voyelle, s)) and not any(map(est_voyelle, p)) for s, p in zip(seuls, proj)):
            return None
        return proj

    def _ajuste(self, ph, langue):
        if langue == 'fr' and self.r_roule:
            return ['r' if p == 'ʁ' else p for p in ph]
        return ph

    def voix(self, phones, noyau, table):
        """Phonèmes API d'une syllabe -> (jetons de la voix, indice du noyau, voyelles)."""
        toks, nuc, voy = [], None, set()
        for i, p in enumerate(phones):
            tt = [SUBSTITUTIONS.get(t, t) for t in vers_voix(p, table)]
            for t in tt:
                api = _api_de(t, t.split('/', 1)[0] if '/' in t else table)
                if (api is not None and est_voyelle(api)) or (api is None and est_voyelle(p)):
                    voy.add(t)
            if i == noyau and nuc is None:
                k = next((k for k, t in enumerate(tt) if t in voy), None)
                if k is not None:
                    nuc = len(toks) + k
            toks += tt
        if not toks:
            toks = vers_voix('a', table)
        if nuc is None:
            nuc = next((k for k, t in enumerate(toks) if t in voy), len(toks) - 1)
            voy.add(toks[nuc])
        return toks, nuc, voy

    def ligne(self, evts):
        """Phonèmes de chaque syllabe de la ligne : ({indice évènement: (jetons, noyau, voyelles)}, rapport)."""
        mots, cur = [], None
        phrase = 0
        for i, e in enumerate(evts):
            if e['pitch'] is None:
                phrase += 1
                continue
            if not e.get('texte'):
                continue
            syl = e.get('syl', 'single')
            txt = e['texte']
            if cur is None or syl in ('begin', 'single'):
                cur = {'idx': [], 'txt': [], 'brut': [], 'phrase': phrase}
                mots.append(cur)
            cur['idx'].append(i)
            cur['brut'].append(txt)
            cur['txt'].append(txt)
            if syl in ('end', 'single'):
                cur = None
        mots = self.recolle(mots)
        # langue de chaque mot : décidée sur toute la pièce et notée dans les évènements (langue.annote, appelé
        # par projet.lignes) ; une ligne seule est décidée sur son propre texte. m['phrase'] (passage entre deux
        # silences) reste celui de la voix : il sert aux liaisons et à la transcription par phrase.
        if any(e.get('texte') and e['pitch'] is not None and 'langue' not in e for e in evts):
            from . import langue as mlangue
            par_evt = mlangue.langues_lignes({'_': evts}, self.reglages)['_']
        else:
            par_evt = {i: e['langue'] for i, e in enumerate(evts) if 'langue' in e}
        out, rapport = {}, []
        mots = separe(mots, par_evt, self.langues[0])
        for m in mots:
            m['parts'] = [re.split(r'[‿~_]', t) for t in m['txt']]
            # mot principal = syllabes sans élision ; les morceaux élidés sont des mots à part
            m['syls'] = [nettoie_syllabe(p[-1] if j == 0 else p[0]) or 'a' for j, p in enumerate(m['parts'])]
            m['ponct'] = bool(PONCT_FIN.search(m['txt'][-1]))  # virgule, point... : ni liaison ni enchaînement
        dans_phrase = self.phrases(mots)
        sons = []  # par mot : [[phones, noyau]] par syllabe, morceaux élidés compris
        for k, m in enumerate(mots):
            langue, parts, syls = m['langue'], m['parts'], m['syls']
            pris = dans_phrase.get(k, {})
            try:
                res = self.mot(syls, langue, pris.get(None))
            except Exception:  # noqa: BLE001 - un mot illisible ne doit pas bloquer la ligne
                res = [(['a'], 0) for _ in syls]
                if self.journal is not None:
                    self.journal.append(('repli', ''.join(syls), len(syls)))
            sons.append([])
            for j, p in enumerate(parts):
                phones, nuc = res[j]
                extra, ecrits = [], []
                if len(p) > 1:
                    morceaux = p[:-1] if j == 0 else p[1:]
                    for q, x in enumerate(morceaux):
                        xs = nettoie_syllabe(x)
                        if xs:
                            extra.append(self.mot([xs], langue, pris.get((j, q)))[0])
                            ecrits.append(xs)
                if extra and j == 0:
                    # « Ky-ri-e‿e-lei-son » : le morceau élidé passe en attaque
                    phones, nuc = reunit(extra + [(phones, nuc)], len(extra), ecrits + [syls[j]], langue)
                elif extra:
                    phones, nuc = reunit([(phones, nuc)] + extra, 0, [syls[j]] + ecrits, langue)
                sons[-1].append([list(phones), nuc])
        if self.enchainement:
            n = enchaine(mots, sons)
            if self.journal is not None:
                self.journal.append(('enchaine', n))
        for k, (m, ss) in enumerate(zip(mots, sons)):
            table = self.table(m['langue'])
            for j, (i, (phones, nuc)) in enumerate(zip(m['idx'], ss)):
                if m['partage'] and j == 0:
                    continue  # chantée avec la fin du mot précédent
                if j == len(ss) - 1 and k + 1 < len(mots) and mots[k + 1]['partage']:
                    phones, nuc = reunit([(phones, nuc), sons[k + 1][0]], 0, [m['syls'][j], mots[k + 1]['syls'][0]],
                                         m['langue'])
                out[i] = self.voix(phones, nuc, table)
            rapport.append({'mot': '-'.join(m['brut']), 'langue': m['langue'],
                            'api': ' | '.join(''.join(x[0]) for x in ss),
                            'cle': ''.join(m['syls']), 'idx': m['idx']})
        # notes sans paroles d'un passage « bouche fermée » ou d'une vocalise écrite (fredonne.py)
        for i, e in enumerate(evts):
            if e.get('fredonne') and e['pitch'] is not None and i not in out:
                toks, nuc = fredonne.SONS[e['fredonne']]
                out[i] = (list(toks), nuc, {toks[nuc]})
        return out, rapport


# Chantier I : jetons que la voix rend mal, remplacés par le même son pris dans une autre langue de la voix. Le « uw »
# anglais (« you », « to », « who ») est chanté comme une voyelle centrale (proche de ə), pas comme un [u] : le juge
# n'y entendait un u que dans 17 % des cas (banc_juge.py). Le ou français est le plus net (ecoute_regles.py :
# +0,38 sur les syllabes changées, contre +0,21 pour le u italien et rien pour en/uh). Le u du latin et de l'italien
# (it/u) tire vers o : avec le ou français, +0,077 ± 0,028 sur les syllabes changées (latin, 20 phrases).
SUBSTITUTIONS = {'en/uw': 'fr/ou', 'it/u': 'fr/ou'}


def _api_de(token, table):
    """Jeton de la voix -> son API. Plusieurs sons API donnent le même jeton (« ɪ » et « ɪə » -> en/ih) : le son
    canonique est le premier de la table. Avant, le dernier l'emportait : en/ih, en/eh, en/uh devenaient les
    diphtongues ɪə, eə, ʊə et en/aa la voyelle ɒ, et le juge de prononciation attendait ces sons-là."""
    t = token.split('/', 1)[-1]
    inv = _INV.get(table)
    if inv is None:
        inv = {}
        for k, v in TABLES[table].items():
            inv.setdefault(v, k)
        _INV[table] = inv
    return inv.get(t)


_INV = {}
