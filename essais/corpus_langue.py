"""Mots chantés du corpus de music21 (installé avec music21 : chorals de Bach, Palestrina, Monteverdi, Trecento...)
pour compléter le modèle de n-grammes de langue.py (chantier B). Lecture légère des fichiers (MusicXML : balises
<lyric> ; Humdrum .krn : colonnes **text), sans music21. Chaque pièce garde la langue que lui donne la règle des
mots courants (banc_langue.note_langue, nettement) ; les autres sont écartées.

Usage (depuis la racine) : python -X utf8 essais/corpus_langue.py  -> livraisons/B/corpus_m21.json
({langue: {mot: nombre (au plus 3 par pièce)}}, et le nombre de pièces par dossier et langue)
"""
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
import banc_langue as bl  # noqa: E402

SORTIE = Path('livraisons/B/corpus_m21.json')
DOSSIERS = ('bach', 'palestrina', 'monteverdi', 'trecento', 'josquin', 'beach', 'handel', 'schubert',
            'schumann_robert', 'schumann_clara', 'johnson_j_r', 'verdi', 'ciconia', 'liliuokalani', 'luca', 'lusitano')
LYRIC = re.compile(r'<lyric\b([^>]*)>(.*?)</lyric>', re.S)


def _xml(texte):
    """Mots du premier couplet d'un MusicXML (syllabes recollées par <syllabic>)."""
    import html
    mots, cur = [], ''
    for attrs, corps in LYRIC.findall(texte):
        num = re.search(r'number="(\d+)"', attrs)
        if num and num.group(1) != '1':
            continue
        t = re.search(r'<text[^>]*>(.*?)</text>', corps, re.S)
        s = re.search(r'<syllabic>(\w+)</syllabic>', corps)
        if not t:
            continue
        cur += html.unescape(t.group(1))
        if not s or s.group(1) in ('single', 'end'):
            mots.append(cur)
            cur = ''
    return mots


def _krn(texte):
    """Mots d'une colonne **text d'un fichier Humdrum (« -syl » et « syl- » marquent les coupures)."""
    lignes = [x.split('\t') for x in texte.splitlines() if x and not x.startswith('!')]
    entete = next((x for x in lignes if x and x[0].startswith('**')), None)
    if not entete or '**text' not in entete:
        return []
    col = entete.index('**text')
    mots, cur = [], ''
    for x in lignes:
        if len(x) <= col or x[col].startswith(('*', '=', '.')):
            continue
        tok = x[col]
        cur += tok.strip('-')
        if not tok.endswith('-'):
            mots.append(cur)
            cur = ''
    return mots


def mots_de_fichier(f):
    ext = f.suffix.lower()
    if ext == '.mxl':
        with zipfile.ZipFile(f) as z:
            nom = next((n for n in z.namelist() if n.endswith(('.xml', '.musicxml')) and 'META-INF' not in n), None)
            return _xml(z.read(nom).decode('utf-8', 'replace')) if nom else []
    if ext in ('.xml', '.musicxml'):
        return _xml(f.read_text(encoding='utf-8', errors='replace'))
    if ext == '.krn':
        return _krn(f.read_text(encoding='utf-8', errors='replace'))
    return []


def main():
    import music21
    from moteur import langue as mlangue, paroles
    racine = Path(music21.__file__).parent / 'corpus'
    par = defaultdict(Counter)
    pieces = Counter()
    for d in DOSSIERS:
        for f in sorted((racine / d).rglob('*')):
            if not f.is_file():
                continue
            try:
                brut = mots_de_fichier(f)
            except Exception:  # noqa: BLE001 - un fichier illisible ne compte pas
                continue
            mots = [re.sub(r"[^\w']", '', paroles.nettoie_syllabe(w).lower()) for w in brut]
            mots = [w for w in mots if w and not w.isdigit()]
            L, nettete = bl.note_langue(mots)
            if not L or nettete < 2:
                continue
            pieces[f'{d}:{L}'] += 1
            for w, n in Counter(w for w in mots if w not in bl.NEUTRES and not mlangue.neutre(w)).items():
                par[L][w] += min(n, 3)
    SORTIE.parent.mkdir(parents=True, exist_ok=True)
    SORTIE.write_text(json.dumps({'mots': par, 'pieces': pieces}, ensure_ascii=False), encoding='utf-8')
    print(dict(pieces))
    print({L: (sum(c.values()), len(c)) for L, c in par.items()})


if __name__ == '__main__':
    main()
