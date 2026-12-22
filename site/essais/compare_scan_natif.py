"""Lecture d'un scan par le site (Chrome) contre la même lecture en Python natif (chantier 07v).

  .venv/Scripts/python.exe -X utf8 site/essais/compare_scan_natif.py livraisons/07v/passe1_lu.json [--sortie f.json] [--relire]
  .venv/Scripts/python.exe -X utf8 site/essais/compare_scan_natif.py --natif <scan.pdf>   (lecture native seule)
  --sans-crnn : le natif lit les paroles avec PP-OCR seul, comme le site (sans le vote du réseau ocr_paroles.onnx)

Le fichier `<sortie>_lu.json` est écrit par site/essais/scans_site.mjs : le PDF lu, le résumé du projet
(GET /api/projets/<id>) et l'index des notes de l'édition (GET /api/projets/<id>/edition/index), avant toute
correction. Ce script relit le même PDF par le même chemin que l'appli (api.depose, lecture dans le fil courant), avec
homr seul comme le site (CHORUS_SCANS=homr) et le code principal de homr (modèle 617) sous WSL
(CHORUS_HOMR_WSL=/opt/chorus/homrmain/bin/homr, homr_lecteur.py dans son interpréteur), puis compare :
noms des portées, notes (hauteur, figure, points, n-olet, voix, silence, accord, mesure) portée par portée, paroles.
Code de sortie : 0 notes et portées identiques, 1 écart.
"""
import difflib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

os.environ.setdefault('CHORUS_SCANS', 'homr')
os.environ.setdefault('CHORUS_HOMR_WSL', '/opt/chorus/homrmain/bin/homr')
sys.path.insert(0, 'appli')
import api  # noqa: E402
from moteur import projet  # noqa: E402

CLES = ('mesure', 'voix', 'silence', 'accord', 'type', 'points', 'nolet', 'midi')


def lit_natif(pdf):
    if '--sans-crnn' in sys.argv:  # PP-OCR seul, comme le site (qui n'embarque pas ocr_paroles.onnx)
        from moteur import ocr_paroles
        ocr_paroles.MODELE = None
    projet.RACINE = Path(tempfile.mkdtemp(prefix='natif-', dir='livraisons/07v')).resolve()
    api.TACHE = lambda f: f()
    t = time.time()
    r = api.appelle('POST', '/api/projets', fichier=(Path(pdf).name, Path(pdf).read_bytes()))
    ident = r.json['id']
    # lance_lecture passe par un fil (api._fil) : attendre la fin de la lecture
    while ident in api.LECTURES:
        time.sleep(1)
    duree = time.time() - t
    P = api.appelle('GET', f'/api/projets/{ident}').json
    index = api.appelle('GET', f'/api/projets/{ident}/edition/index').json
    return {'projet': P, 'index': index, 'duree_s': round(duree)}


def noms(P):
    return [p.get('nom') or p.get('pupitre') or str(p) for p in (P.get('portees') or [])]


def cle(n):
    return tuple(n.get(k) for k in CLES)


def compare(site, natif):
    out = {'portees_site': noms(site['projet']), 'portees_natif': noms(natif['projet']),
           'statut_site': site['projet'].get('statut'), 'statut_natif': natif['projet'].get('statut'), 'portees': []}
    out['memes_portees'] = out['portees_site'] == out['portees_natif']
    A, B = site['index']['portees'], natif['index']['portees']
    out['nb_portees'] = [len(A), len(B)]
    total = egales = 0
    paroles_eg = paroles_tot = 0
    for k in range(max(len(A), len(B))):
        a = A[k] if k < len(A) else []
        b = B[k] if k < len(B) else []
        sm = difflib.SequenceMatcher(a=[cle(n) for n in a], b=[cle(n) for n in b], autojunk=False)
        eg = sum(bl.size for bl in sm.get_matching_blocks())
        ecarts = [(op, i1, i2, j1, j2) for op, i1, i2, j1, j2 in sm.get_opcodes() if op != 'equal'][:5]
        sa = [n['paroles'] for n in a if not n['silence']]
        sb = [n['paroles'] for n in b if not n['silence']]
        # paroles comparées note à note, sur les notes appariées : par rang, une note de plus d'un côté décalait toutes
        # les suivantes (2026-12-22 : 186 / 268 affichés pour deux mesures différentes)
        pe = sum(1 for bl in sm.get_matching_blocks() for d in range(bl.size)
                 if not a[bl.a + d]['silence'] and a[bl.a + d]['paroles'] == b[bl.b + d]['paroles'])
        out['portees'].append({'notes_site': len(a), 'notes_natif': len(b), 'egales': eg,
                               'paroles_egales': pe, 'paroles': max(len(sa), len(sb)),
                               'ecarts': [{'op': op, 'site': [a[i]['texte'] + f" m{a[i]['num']}" for i in range(i1, min(i2, i1 + 3))],
                                           'natif': [b[j]['texte'] + f" m{b[j]['num']}" for j in range(j1, min(j2, j1 + 3))]}
                                          for op, i1, i2, j1, j2 in ecarts]})
        total += max(len(a), len(b))
        egales += eg
        paroles_tot += max(len(sa), len(sb))
        paroles_eg += pe
    out['notes'] = {'egales': egales, 'total': total}
    out['paroles'] = {'egales': paroles_eg, 'total': paroles_tot}
    out['identique'] = out['memes_portees'] and egales == total and len(A) == len(B)
    return out


def natif_en_cache(pdf):
    """Lecture native d'un PDF, gardée dans livraisons/07v/natif-<nom>.json (elle ne dépend pas du site)."""
    f = Path('livraisons/07v') / f"natif-{Path(pdf).stem}{'-sans-crnn' if '--sans-crnn' in sys.argv else ''}.json"
    if f.exists() and '--relire' not in sys.argv:
        return json.loads(f.read_text(encoding='utf-8'))
    natif = lit_natif(pdf)
    if 'portees' not in natif.get('index', {}):  # lecture en échec (WSL qui ne démarre pas…) : ne pas la garder
        raise SystemExit(f"lecture native en échec : {natif['projet'].get('erreur')}")
    f.write_text(json.dumps(natif, ensure_ascii=False), encoding='utf-8')
    return natif


def main():
    if sys.argv[1] == '--natif':  # lecture native seule (avant que le site ait fini)
        print(json.dumps({k: v for k, v in natif_en_cache(sys.argv[2]).items() if k != 'index'}, ensure_ascii=False)[:2000])
        return
    lu = Path(sys.argv[1])
    sortie = Path(sys.argv[sys.argv.index('--sortie') + 1]) if '--sortie' in sys.argv \
        else lu.with_name(lu.stem.replace('_lu', '') + ('_natif_sans_crnn.json' if '--sans-crnn' in sys.argv else '_natif.json'))
    site = json.loads(lu.read_text(encoding='utf-8'))
    natif = natif_en_cache(site['pdf'])
    res = compare(site, natif)
    res['duree_natif_s'] = natif['duree_s']
    sortie.write_text(json.dumps({'comparaison': res, 'natif': natif}, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in res.items() if k != 'portees'}, ensure_ascii=False))
    for k, p in enumerate(res['portees']):
        print(k, {x: p[x] for x in ('notes_site', 'notes_natif', 'egales', 'paroles_egales', 'paroles')})
        for e in p['ecarts']:
            print('   ', e)
    sys.exit(0 if res['identique'] else 1)


if __name__ == '__main__':
    main()
