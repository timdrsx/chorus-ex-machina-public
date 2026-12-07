"""Vrais scans (campagne audio, campagne_arbitre.py) rejoués avant / après le rangement des portées par pupitre
(chantier J), sans relancer Audiveris ni homr : leurs lectures sont gardées dans campagne_travail/arb*/omr.

Pour chaque scan, la lecture brute d'Audiveris (essai*/partition.mxl) est regroupée sans le livre (avant : rangement
par position) et avec (après : étiquettes des portées), puis passe par la seconde lecture (homr gardé en cache, arbitre)
et campagne.un_chant compare chaque ligne aux enregistrements de la chorale. Les copies de travail vont dans un dossier
temporaire : rien n'est écrit dans campagne_travail.

Deux notes par voix :
- score : celui de la campagne (la ligne qui porte le nom du pupitre si l'une le porte, sinon la meilleure ligne) ;
- meilleure : la meilleure ligne de toutes, nom ou pas (ce que la lecture des notes permet au mieux).
Ampleur : scans dont le nombre de portées change d'un système à l'autre (livre d'Audiveris).

Usage : python -X utf8 essais/rejoue_etiquettes.py [controle] [-j=N]
"""
import json
import os
import shutil
import sys
import tempfile
import traceback
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
os.environ.setdefault('CHORUS_ORT_FILS', '1')

import campagne as C  # noqa: E402
import campagne_arbitre as CA  # noqa: E402
import verif_audio as V  # noqa: E402
from moteur import etiquettes, lecture  # noqa: E402


def un_scan(args):
    f, d, cas = args
    src = Path(d) / 'omr'
    mxl = sorted(src.glob('essai*/*.mxl'))
    livres = sorted(src.glob('essai*/*.omr'))
    if len(mxl) != 1 or len(livres) != 1:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        out = tmp / 'omr'
        out.mkdir()
        shutil.copytree(src / 'homr', out / 'homr')
        lu = lecture.regroupe_parties(mxl[0], out / 'lu.musicxml', livres[0] if cas == 'apres' else None)
        pages = sorted(int(p.stem[4:]) for p in (src / 'homr').glob('page*.png') if p.stem[4:].isdigit())

        def _homr(png, programme=None):
            x = png.with_suffix('.musicxml')
            return x if x.exists() else None
        lecture._homr = _homr
        lecture.HOMR2 = []
        try:
            xml = lecture._seconde_lecture(lu, pages, out, None)
        except Exception:  # noqa: BLE001 - comme lecture.omr
            traceback.print_exc()
            xml = lu
        lecture.omr = lambda *a, **k: (xml, [])
        r = C.un_chant(f, tmp)
        # meilleure ligne de toutes, nom ou pas
        try:
            part = lecture.lire_musicxml(xml, 'omr')
            from moteur import lignes
            L = lignes.toutes(part, lignes.structure_auto(part))
            for v in r.get('voix', []):
                if 'score' in v:
                    notes = V.notes_audio(V.yin(V.charge(Path(f).parent / v['audio'])))
                    v['meilleure'] = round(max(V.score(L[k]['evts'], notes)[0] for k in L), 3)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    try:
        geo = etiquettes.geometrie(livres[0])
        r['varie'] = len({sum(len(pa['portees']) for pa in sy['parties']) for pg in geo for sy in pg['systemes']}) > 1
    except Exception:  # noqa: BLE001
        r['varie'] = None
    return f, cas, r


if __name__ == '__main__':
    controle = 'controle' in sys.argv[1:]
    j = next((int(a[3:]) for a in sys.argv[1:] if a.startswith('-j=')), 4)
    taches = []
    for i, f in enumerate(CA.scans(controle)):
        d = ICI / 'campagne_travail' / f"arb{'c' if controle else 'r'}{i:02d}"
        if (d / 'omr').exists():
            taches += [(f, str(d), cas) for cas in ('avant', 'apres')]
    res = {}
    with ProcessPoolExecutor(j) as ex:
        for x in ex.map(un_scan, taches):
            if x is not None:
                f, cas, r = x
                res.setdefault(f, {})[cas] = r
                print(f"{Path(f).stem[:35]:35s} {cas}: {CA.resume(r)}", flush=True)
    sortie = ICI / f"rejoue_etiquettes{'_controle' if controle else ''}.json"
    json.dump(res, open(sortie, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
    print(f"{'contrôle' if controle else 'réglage'} : {len(res)} scans ; nombre de portées variable : "
          f"{sum(1 for r in res.values() if r.get('apres', {}).get('varie'))}")
    for cas in ('avant', 'apres'):
        vs = [v for r in res.values() if 'avant' in r and 'apres' in r for v in r[cas].get('voix', []) if 'score' in v]
        if vs:
            print(f"  {cas:5s} : {len(vs)} voix, score moyen {sum(v['score'] for v in vs) / len(vs):.1%}, "
                  f"meilleure ligne {sum(v.get('meilleure', v['score']) for v in vs) / len(vs):.1%}, "
                  f"ligne nommée d'après le pupitre {sum(1 for v in vs if v.get('nommee'))}/{len(vs)}")
