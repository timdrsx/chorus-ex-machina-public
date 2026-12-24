"""« Texte connu » : une ligne de paroles lue sur un scan qui ressemble nettement à un passage d'un corpus (textes
liturgiques latins du domaine public, textes_connus_latin.txt, et tout autre corpus donné) est corrigée lettre à
lettre d'après lui, sans toucher au découpage en syllabes ni aux notes.

Rapprochement : la ligne (lettres et espaces, sans accents ni casse pour comparer) est alignée sur le passage par
distance d'édition, les deux bouts du passage étant libres (la ligne peut tomber au milieu). On ne corrige que si la
ligne compte au moins LETTRES_MIN lettres et si les erreurs sont au plus ERREURS_MAX de sa longueur. Chaque lettre
lue alignée sur une lettre du passage prend celle-ci (sauf si elles sont égales sans accents : la graphie du scan
est gardée) ; une lettre lue en trop disparaît ; une lettre du passage qui manque rejoint la syllabe de la lettre
lue voisine dans le même mot. Les candidats sont présélectionnés par trigrammes de lettres.
"""
import unicodedata
from collections import Counter
from pathlib import Path

ICI = Path(__file__).resolve().parent
LATIN = ICI / 'textes_connus_latin.txt'
LETTRES_MIN = 12
ERREURS_MAX = 0.12
CANDIDATS = 4
PENALITE = 3  # une erreur coûte trois lettres justes : la fenêtre ne s'étend pas sur un texte différent


def cle(c):
    """Lettre comparée : minuscule sans accent (j = i) ; espace pour tout séparateur ; '' pour la ponctuation."""
    if c.isspace():
        return ' '
    if not c.isalpha():
        return ''
    d = unicodedata.normalize('NFD', c.lower())
    d = ''.join(x for x in d if not unicodedata.combining(x))
    return {'j': 'i', 'æ': 'e', 'œ': 'e'}.get(d, d[:1])


def forme(texte):
    """Texte comparé : lettres sans accent, une espace entre les mots."""
    out = ''.join(cle(c) for c in texte)
    return ' '.join(out.split())


class Corpus:
    def __init__(self, passages):
        self.passages = [p for p in (' '.join(t.split()) for t in passages) if p]
        self.formes = [forme(p) for p in self.passages]
        self.index = {}
        for i, f in enumerate(self.formes):
            for k in range(len(f) - 2):
                self.index.setdefault(f[k:k + 3], set()).add(i)

    @classmethod
    def charge(cls, *chemins):
        passages = []
        for ch in chemins:
            for ligne in Path(ch).read_text(encoding='utf-8').splitlines():
                if ligne.strip() and not ligne.startswith('#'):
                    passages.append(ligne)
        return cls(passages)

    def candidats(self, f, n=CANDIDATS):
        tri = Counter()
        for k in range(len(f) - 2):
            for i in self.index.get(f[k:k + 3], ()):
                tri[i] += 1
        return [i for i, c in tri.most_common(n) if c >= max(3, (len(f) - 2) // 3)]

    def rapproche(self, q, ecart_max=None):
        """Meilleure fenêtre de q (forme) qui colle à un morceau d'un passage : (passage, erreurs, opérations
        sur la fenêtre, début, fin dans q), ou None. Alignement local (Smith-Waterman : +1 par lettre égale, -PENALITE
        par lettre différente, en trop ou manquante) ; la fenêtre doit compter au moins LETTRES_MIN lettres et
        au plus ERREURS_MAX erreurs par lettre."""
        if sum(c != ' ' for c in q) < LETTRES_MIN:
            return None
        best = None
        for i in self.candidats(q):
            r = aligne_local(q, self.formes[i])
            if r and (best is None or r[0] > best[0]):
                best = (r[0], i, r[1], r[2], r[3], r[4])
        if best is None:
            return None
        score, i, d, ops, deb, fin = best
        lettres = sum(c != ' ' for c in q[deb:fin])
        if lettres < LETTRES_MIN or d > ERREURS_MAX * lettres:
            return None
        return i, d, ops, deb, fin


def aligne_local(q, p):
    """Alignement local de q et p : (score, erreurs, opérations, début, fin dans q) ; opérations ('=' ou '~', i,
    j), ('-', i, None) lettre q[i] en trop, ('+', i, j) lettre p[j] manquante avant q[i]."""
    n, m = len(q), len(p)
    if not n or not m:
        return None
    H = [[0] * (m + 1) for _ in range(n + 1)]
    best, bi, bj = 0, 0, 0
    for i in range(1, n + 1):
        qi, Hi, Hp = q[i - 1], H[i], H[i - 1]
        for j in range(1, m + 1):
            v = max(0, Hp[j - 1] + (1 if qi == p[j - 1] else -PENALITE), Hp[j] - PENALITE, Hi[j - 1] - PENALITE)
            Hi[j] = v
            if v > best:
                best, bi, bj = v, i, j
    if best == 0:
        return None
    ops, i, j, d = [], bi, bj, 0
    while i > 0 and j > 0 and H[i][j] > 0:
        v = H[i][j]
        if v == H[i - 1][j - 1] + (1 if q[i - 1] == p[j - 1] else -PENALITE):
            ops.append(('=' if q[i - 1] == p[j - 1] else '~', i - 1, j - 1))
            d += q[i - 1] != p[j - 1]
            i, j = i - 1, j - 1
        elif v == H[i - 1][j] - PENALITE:
            ops.append(('-', i - 1, None))
            d += 1
            i -= 1
        else:
            ops.append(('+', i, j - 1))
            d += 1
            j -= 1
    return best, d, ops[::-1], i, bi


def corrige_ligne(syllabes, corpus):
    """_corrige_syllabes, deux mots chantés sur une note (« Ky-ri-e‿e-lei-son ») comparés chacun de leur côté."""
    morceaux, rangs = [], []
    for k, (t, sy) in enumerate(syllabes):
        mots = t.split('‿')
        for q, m in enumerate(mots):
            avant = q == 0 and sy in ('middle', 'end')
            apres = q == len(mots) - 1 and sy in ('begin', 'middle')
            morceaux.append((m, sy if len(mots) == 1 else
                             ('middle' if avant else 'begin') if apres else ('end' if avant else 'single')))
            rangs.append(k)
    nv = _corrige_syllabes(morceaux, corpus)
    if nv is None:
        return None
    out = [[] for _ in syllabes]
    for k, t in zip(rangs, nv):
        out[k].append(t)
    return ['‿'.join(x) for x in out]


def _corrige_syllabes(syllabes, corpus):
    """syllabes : [(texte, syllabique)] d'une ligne (couplet d'une portée dans un système, dans l'ordre). Renvoie
    les nouveaux textes (même nombre), ou None si aucun passage ne ressemble assez. Les syllabes hors de la fenêtre
    rapprochée, et celles qui contiennent æ ou œ, ne changent pas."""
    morceaux, origine = [], []  # caractères de forme, (indice de syllabe, caractère d'origine)
    for k, (t, sy) in enumerate(syllabes):
        if k and sy in ('begin', 'single') and morceaux and morceaux[-1] != ' ':
            morceaux.append(' ')
            origine.append(None)
        for c in t:
            f = cle(c)
            if f and f != ' ':
                morceaux.append(f)
                origine.append((k, c))
    q = ''.join(morceaux)
    if not q or forme(q) != q:
        return None
    corpus = corpus if isinstance(corpus, (list, tuple)) else [corpus]
    nouveaux, touchees, dedans = {}, set(), set()
    for cp, (i, d, ops, deb, fin) in _fenetres(q, corpus):
        dedans.update(range(deb, fin))
        if d == 0:
            continue
        p_map = cp.formes[i]
        p_orig = _lettres_origine(cp.passages[i])
        for op, qi, pj in ops:
            if op in ('=', '~'):
                o = origine[qi]
                if o is None or p_map[pj] == ' ':
                    continue
                k, c = o
                touchees.add(k)
                nouveaux[k] = nouveaux.get(k, '') + (c if cle(c) == p_map[pj] else _casse(p_orig[pj], c))
            elif op == '-':
                o = origine[qi]
                if o is not None:
                    touchees.add(o[0])
                    nouveaux.setdefault(o[0], '')
            elif p_map[pj] != ' ':
                k = next((origine[x][0] for x in range(qi - 1, deb - 1, -1) if origine[x] is not None), None)
                if k is None:
                    k = next((origine[x][0] for x in range(qi, fin) if origine[x] is not None), None)
                if k is not None:
                    touchees.add(k)
                    nouveaux[k] = nouveaux.get(k, '') + p_orig[pj]
    if not touchees:
        return None
    out = []
    for k, (t, _) in enumerate(syllabes):
        if k not in touchees or any(c in t for c in 'æœÆŒ'):
            out.append(t)
            continue
        # une syllabe à moitié dans la fenêtre garde ses lettres hors fenêtre : on ne la touche pas
        if any(o is not None and o[0] == k for x, o in enumerate(origine) if x not in dedans):
            out.append(t)
            continue
        nv = nouveaux.get(k, '')
        if not nv:
            return None  # une syllabe vidée : rapprochement douteux
        fin_ponct = ''.join(c for c in t if not cle(c) and not c.isspace())
        out.append(nv + fin_ponct)
    return out


def _fenetres(q, corpus, base=0):
    """Fenêtres de q rapprochées d'un passage, de la meilleure aux suivantes dans ce qui reste à gauche et à
    droite : [(corpus, (passage, erreurs, opérations, début, fin))], indices dans le q d'origine."""
    best = None
    for cp in corpus:
        x = cp.rapproche(q)
        if x is not None and (best is None or x[1] / max(1, x[4] - x[3]) < best[1][1] / max(1, best[1][4] - best[1][3])
                              or (x[1] == best[1][1] and x[4] - x[3] > best[1][4] - best[1][3])):
            best = (cp, x)
    if best is None:
        return []
    cp, (i, d, ops, deb, fin) = best
    ops = [(op, qi + base if qi is not None else None, pj) for op, qi, pj in ops]
    return (_fenetres(q[:deb].rstrip(), corpus, base) + [(cp, (i, d, ops, deb + base, fin + base))]
            + _fenetres(q[fin:], corpus, base + fin))


def _lettres_origine(passage):
    """Lettres du passage (avec accents et casse) en face de chaque caractère de forme(passage)."""
    out, prec = [], None
    for c in passage:
        f = cle(c)
        if not f:
            continue
        if f == ' ':
            if prec == ' ' or not out:
                continue
            out.append(' ')
        else:
            out.append(c)
        prec = f
    while out and out[-1] == ' ':
        out.pop()
    return out


def _casse(nouvelle, ancienne):
    return nouvelle.upper() if ancienne.isupper() else nouvelle.lower()


def lignes_xml(root):
    """Lignes de paroles du MusicXML : {(système, partie, portée, couplet): [élément <lyric>]} dans l'ordre."""
    out = {}
    for pi, part in enumerate(root.findall('part')):
        si = -1
        for m in part.findall('measure'):
            if si < 0 or m.find('print[@new-system="yes"]') is not None or m.find('print[@new-page="yes"]') is not None:
                si += 1
            for n in m.findall('note'):
                for ly in n.findall('lyric'):
                    if ly.find('text') is not None:
                        out.setdefault((si, pi, n.findtext('staff') or '1', ly.get('number') or '1'), []).append(ly)
    return out


def corrige(root, corpus):
    """Corrige toutes les lignes de paroles du MusicXML qui ressemblent à un passage du corpus ; renvoie le nombre
    de syllabes changées."""
    changees = 0
    for lys in lignes_xml(root).values():
        syl = [(ly.findtext('text') or '', ly.findtext('syllabic') or 'single') for ly in lys]
        nv = corrige_ligne(syl, corpus)
        if nv is None:
            continue
        for ly, (t, _), x in zip(lys, syl, nv):
            if x != t:
                ly.find('text').text = x
                changees += 1
    return changees


_LATIN = []


def latin():
    if not _LATIN:
        _LATIN.append(Corpus.charge(LATIN))
    return _LATIN[0]


def de_json(chemin, exclus=()):
    """Corpus d'un fichier {chant: [passages]} (essais/corpus_paroles.py), sans les chants « exclus »."""
    import json
    d = json.loads(Path(chemin).read_text(encoding='utf-8'))
    return Corpus([p for chant, ps in d.items() if chant not in exclus for p in ps])
