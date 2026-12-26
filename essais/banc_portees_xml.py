"""Une portée par pupitre dans le MusicXML que l'éditeur corrige (`moteur/separation.py`) : scans, MuseScore, MusicXML.

    python -X utf8 essais/banc_portees_xml.py [scans|xml|tout] [n par jeu]     (~1 min)

Pour chaque fichier : pistes de la partition telle que lue, pistes de la partition séparée, et pistes relues dans le
MusicXML séparé (ce que l'appli chante après une correction). Les attaques (instant, hauteur, syllabe) doivent être les
mêmes. Scans : pages du banc de faux scans greffées par l'arbitre (livraisons/T). MusicXML : partitions externes
(livraisons/b1, ext_logiciels ; contrôle : ext_logiciels_ctrl). Le contrôle ne donne que des totaux."""
import hashlib
import json
import os
import pickle
import sys
import tempfile
import time
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for v in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(v, '1')
sys.path[:0] = ['appli', 'essais']
from banc_portees_pupitres import attaques, durees  # noqa: E402

from moteur import doute, edition, lecture, lignes, separation  # noqa: E402

L = Path('livraisons')
PAGES = L / 'T' / ('pages-617' if getattr(lecture, 'HOMR_617', False) else 'pages')
JEUX = {
    'scans réglage': lambda: sorted((PAGES / 'reglage').glob('*/p*/omr/fusion.musicxml')),
    'scans contrôle': lambda: sorted((PAGES / 'controle').glob('*/p*/omr/fusion.musicxml')),
    'xml réglage': lambda: sorted([*(L / 'b1/jeu').rglob('*.mxl'), *(L / 'b1/jeu').rglob('*.musicxml'),
                                   *(L / 'ext_logiciels/jeu').rglob('*.mxl'), *(L / 'ext_logiciels/jeu').rglob('*.*ml')]),
    'xml contrôle': lambda: sorted([*(L / 'ext_logiciels_ctrl/jeu').rglob('*.mxl'),
                                    *(L / 'ext_logiciels_ctrl/jeu').rglob('*.*ml')])}


def lit(f, source):
    """Partition lue, gardée dans livraisons/portees_pupitres tant que lecture.py et le fichier ne changent pas."""
    h = hashlib.sha256(Path('appli/moteur/lecture.py').read_bytes() + Path(f).read_bytes() + source.encode())
    c = L / 'portees_pupitres' / f'x{h.hexdigest()[:24]}.pkl'
    if not c.exists():
        c.parent.mkdir(parents=True, exist_ok=True)
        try:
            c.write_bytes(pickle.dumps(lecture.lire_musicxml(f, source)))
        except Exception:  # noqa: BLE001 - illisible avant comme après
            c.write_bytes(pickle.dumps(None))
    return pickle.loads(c.read_bytes())


def ecart(a, b):
    return sum((a - b).values()), sum((b - a).values())


def compare(x):
    j, f = x
    r = {'jeu': j, 'f': str(f)}
    source = 'omr' if j.startswith('scans') else 'MusicXML'
    part = lit(f, source)
    if part is None:
        return dict(r, illisible=True)
    try:
        plan, auto = lignes.plan_separation(part)
        if plan is None:
            return r
        r['a_separer'] = True
        with tempfile.TemporaryDirectory() as d:
            s = Path(d) / 'separe.musicxml'
            if not separation.separe_musicxml(f, s, part, plan):
                return dict(r, refus=f"{len(part['portees'])} portées lues")
            E = edition.Edition(d)
            E.cree(s, origine=f)
            if j.startswith('scans'):
                E.omr = Path(f).parent
            I = E.charge().index()
            montre = {(d['rang']) for d in I['doutes'] if d['indice'] >= I['seuil']}
            avant = doute.doutes(lecture._xml_brut(Path(f)), doute.Contexte.depuis_omr(E.omr) if E.omr else None)
            m0 = {d['rang'] for d in avant}
            r['douteuses'] = [len(m0), len(montre), len(m0 & montre), len(doute.lit(E.root)['mesures'])]
            relue = lecture.lire_musicxml(E.fichier, source)
            r['portees_xml'] = len(doute.lit(E.root)['portees'])
        neuve, st = lignes.separe(part, plan)
        r['nombre'] = len(st) == len(relue['portees']) == r['portees_xml']
        A, B = lignes.toutes(part, auto), lignes.toutes(neuve, st)
        r['une_par_pupitre'] = sum(1 for e in st if e['chante']) == len(A)
        a, b = attaques(A), attaques(B)
        r['notes'], r['memoire'] = sum(a.values()), ecart(a, b)
        r['durees_memoire'] = ecart(durees(A), durees(B))[0]
        if r['nombre']:
            C = lignes.toutes(relue, st)
            c = attaques(C)
            r['relu'], r['durees_relu'] = ecart(a, c), ecart(durees(A), durees(C))[0]
            r['ex'] = sorted(map(str, a - c))[:5] + ['->'] + sorted(map(str, c - a))[:5]
    except Exception:  # noqa: BLE001
        r['erreur'] = traceback.format_exc()[-300:]
    return r


if __name__ == '__main__':
    t0 = time.time()
    quoi = sys.argv[1] if len(sys.argv) > 1 else 'tout'
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 120
    travaux = []
    for j, liste in JEUX.items():
        if quoi != 'tout' and not j.startswith(quoi):
            continue
        fs = [f for f in liste() if f.stat().st_size < (1e5 if f.suffix == '.mxl' else 2e6)]  # pas les orchestres
        pas = max(1, len(fs) // n)
        travaux += [(j, f) for f in fs[::pas][:n]]
    with ProcessPoolExecutor(int(os.environ.get('EVAL_COEURS', os.cpu_count()))) as ex:
        R = list(ex.map(compare, travaux))
    for j in dict.fromkeys(r['jeu'] for r in R):
        rs = [r for r in R if r['jeu'] == j]
        s = [r for r in rs if 'relu' in r]
        N = sum(r['notes'] for r in s) or 1
        print(f"{j} : {len(rs)} fichiers ({sum('illisible' in r for r in rs)} illisibles), "
              f"{sum('a_separer' in r for r in rs)} à séparer, {sum('refus' in r for r in rs)} refusés, "
              f"{sum('erreur' in r for r in rs)} erreurs, {sum(r.get('nombre') is False for r in rs)} au mauvais nombre de "
              f"portées ; {N} attaques, en mémoire {sum(r['memoire'][0] for r in s)} perdues "
              f"{sum(r['memoire'][1] for r in s)} ajoutées {sum(r['durees_memoire'] for r in s)} durées, relues "
              f"{sum(r['relu'][0] for r in s)} perdues {sum(r['relu'][1] for r in s)} ajoutées "
              f"{sum(r['durees_relu'] for r in s)} durées ; identiques {sum(not any(r['relu']) for r in s)}/{len(s)}")
        d = [sum(r['douteuses'][k] for r in s) for k in range(4)]
        print(f"   mesures douteuses montrées : {d[0]} avant, {d[1]} après, {d[2]} communes, sur {d[3]} mesures")
    Path('essais/banc_portees_xml.json').write_text(json.dumps(
        [r if 'contrôle' not in r['jeu'] else {k: v for k, v in r.items() if k not in ('f', 'ex', 'erreur')} for r in R],
        ensure_ascii=False, indent=1), encoding='utf-8')
    vus = [r for r in R if 'contrôle' not in r['jeu']]
    for r in [r for r in vus if 'erreur' in r or 'refus' in r or r.get('nombre') is False][:6]:
        print(r['f'][-70:], r.get('refus'), r.get('erreur'))
    for r in sorted((r for r in vus if 'relu' in r), key=lambda r: -sum(r['relu']))[:8]:
        if any(r['relu']):
            print(r['f'][-60:], r['notes'], r['memoire'], r['relu'], r['ex'])
    print(f'{time.time() - t0:.0f} s')
