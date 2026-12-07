"""Décodage d'une ligne lue par un réseau CTC (PP-OCR, ocr_paroles.ppocr_lignes) contraint par le lexique.

Le décodage glouton prend la lettre la plus probable à chaque colonne ; une lettre douteuse (« c » ou « e » sur un
scan à 150 dpi) donne une syllabe qui n'existe pas (« Dicu », « tc »). Ici, chaque syllabe lue (suite de lettres entre
espaces, traits d'union et ponctuation) est comparée à ses voisines du lexique (à une lettre près, deux pour une
syllabe de 5 lettres ou plus), si elle n'est pas elle-même dans le lexique : pour chacune, la vraisemblance que le réseau la lise sur les mêmes colonnes
(algorithme « forward » du CTC) plus POIDS × log(1 + fréquence) ; la meilleure l'emporte. La syllabe lue garde sa
vraisemblance et sa fréquence (0 si elle est inconnue) : une lecture nette d'un mot rare reste telle quelle.
"""
import math
import unicodedata

import numpy as np

POIDS = 1.0
ESPACE = 2.0  # comme place_paroles.ESPACE
MARGE = 1  # colonnes ajoutées de chaque côté d'une syllabe pour le calcul de sa vraisemblance


def voisins_index(mots, distance=2):
    """Index des suppressions (« symspell ») : {forme amputée: {mots}} pour retrouver vite les mots à une ou deux
    lettres près."""
    idx = {}
    for m in mots:
        for v in _suppressions(m, distance if len(m) >= 5 else 1):
            idx.setdefault(v, set()).add(m)
    return idx


def _suppressions(m, d):
    out = {m}
    front = {m}
    for _ in range(d):
        front = {x[:i] + x[i + 1:] for x in front for i in range(len(x))}
        out |= front
    return out


def _distance(a, b):
    d = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        p, d[0] = d[0], i
        for j, cb in enumerate(b, 1):
            p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (ca != cb))
    return d[-1]


def voisins(f, index):
    """Mots du lexique à au plus 1 lettre (2 pour 5 lettres ou plus) de la forme f."""
    lim = 2 if len(f) >= 5 else 1
    cands = set()
    for v in _suppressions(f, lim):
        cands |= index.get(v, set())
    return [c for c in cands if _distance(c, f) <= (2 if len(c) >= 5 and len(f) >= 5 else 1)]


def ctc_log(logp, etiquettes):
    """log P(étiquettes | colonnes) par l'algorithme forward du CTC ; logp [T, C] (log-probabilités), blanc = 0."""
    T = logp.shape[0]
    L = 2 * len(etiquettes) + 1
    if T == 0 or len(etiquettes) == 0:
        return -1e9
    ext = np.zeros(L, np.int64)
    ext[1::2] = etiquettes
    saut = np.zeros(L, bool)  # passage direct de s-2 à s (lettre différente de celle d'avant)
    for s in range(3, L, 2):
        saut[s] = ext[s] != ext[s - 2]
    a = np.full(L, -np.inf)
    a[0] = logp[0, 0]
    a[1] = logp[0, ext[1]]
    for t in range(1, T):
        prec1 = np.concatenate(([-np.inf], a[:-1]))
        prec2 = np.concatenate(([-np.inf, -np.inf], a[:-2]))
        prec2 = np.where(saut, prec2, -np.inf)
        a = np.logaddexp(np.logaddexp(a, prec1), prec2) + logp[t, ext]
    return float(np.logaddexp(a[-1], a[-2])) if L > 1 else float(a[-1])


def _forme(t):
    return ''.join(c for c in unicodedata.normalize('NFC', t).lower() if c.isalpha())


class Decodeur:
    """Décodeur contraint par un lexique de syllabes (ocr_paroles.Lexique : .syl = {forme: fréquence})."""
    def __init__(self, lexique, alphabet, poids=POIDS):
        self.freq = lexique.syl
        self.index = voisins_index(self.freq)
        self.classe = {c: i for i, c in enumerate(alphabet) if c}
        self.alphabet = alphabet
        self.poids = poids

    def score(self, logp, t0, t1, texte):
        ids = [self.classe.get(c) for c in texte]
        if any(i is None for i in ids):
            return -1e9
        return ctc_log(logp[max(0, int(t0) - MARGE):int(round(t1)) + MARGE], ids) + self.poids * math.log(1 + self.freq.get(_forme(texte), 0))

    def decode(self, logp):
        """[(lettre, colonne de début, colonne de fin)] : décodage glouton, puis chaque syllabe remplacée par sa
        meilleure voisine du lexique."""
        best = logp.argmax(1)
        em, prec, debut = [], 0, 0
        for t, k in enumerate(list(best) + [0]):
            if k != prec:
                if prec:
                    em.append([self.alphabet[prec], debut, t])
                debut = t
            prec = k
        # un grand écart entre deux lettres d'une même suite est une espace que le réseau n'a pas écrite
        # (même règle que place_paroles.segmente) : on l'ajoute
        centres = [(e[1] + e[2]) / 2 for e in em]
        pas = sorted(centres[i + 1] - centres[i] for i in range(len(em) - 1)
                     if em[i][0].isalpha() and em[i + 1][0].isalpha())
        if len(pas) >= 4:
            seuil = ESPACE * pas[len(pas) // 2]
            k = len(em) - 1
            while k > 0:
                if em[k][0].isalpha() and em[k - 1][0].isalpha() and centres[k] - centres[k - 1] > seuil:
                    m = (em[k - 1][2] + em[k][1]) / 2
                    em.insert(k, [' ', m, m])
                k -= 1
        # syllabes : suites de lettres
        k = 0
        while k < len(em):
            if not em[k][0].isalpha():
                k += 1
                continue
            j = k
            while j < len(em) and em[j][0].isalpha():
                j += 1
            lu = ''.join(e[0] for e in em[k:j])
            # colonnes de la syllabe : de la fin du séparateur d'avant au début du suivant
            t0 = em[k - 1][2] if k else 0
            t1 = em[j][1] if j < len(em) else len(best)
            f = _forme(lu)
            # une syllabe que le lexique connaît reste telle quelle : seules les inconnues sont corrigées
            cands = voisins(f, self.index) if f and f not in self.freq else []
            if cands:
                majuscule = lu[:1].isupper()
                options = {lu} | {(c[:1].upper() + c[1:]) if majuscule else c for c in cands}
                choix = max(options, key=lambda o: (self.score(logp, t0, t1, o), o == lu))
                if choix != lu:
                    a, b = em[k][1], em[j - 1][2]
                    pas = (b - a) / len(choix)
                    em[k:j] = [[c, a + i * pas, a + (i + 1) * pas] for i, c in enumerate(choix)]
                    j = k + len(choix)
            k = j
        return [(c, a, b) for c, a, b in em]
