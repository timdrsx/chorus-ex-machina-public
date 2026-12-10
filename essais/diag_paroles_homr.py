"""Diagnostic des paroles d'un vrai scan lu par homr seul (paroles_homr), réglage seulement : chaque bande de texte
repérée sous une portée, son texte brut, ses syllabes, gardée ou non.

Usage : python -X utf8 essais/diag_paroles_homr.py nom [page]   (après un passage de banc_vrais_scans.py avec
        CHORUS_SCANS=homr ; dossier des projets : CHORUS_BANC_PROJETS)
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_vrais_scans as B  # noqa: E402


def journal(nom, page=None):
    from moteur import paroles_homr
    scan = [s for s in B.tous_scans() if s[0] == nom][0]
    assert scan[3] == 'reglage', 'diagnostic au réglage seulement'
    out = [d for d in (B.PROJETS_LUS / nom).iterdir() if (d / 'omr').exists()][0] / 'omr'
    j = []
    lecteurs, lexique = paroles_homr.lecteurs_et_lexique()
    for x in sorted((out / 'homr').glob('page*.musicxml')):
        pg = int(x.stem[4:])
        if page and pg != page:
            continue
        tmp = Path(tempfile.mkdtemp()) / x.name
        shutil.copy(x, tmp)
        paroles_homr.pose(tmp, out, [pg], lecteurs=lecteurs, lexique=lexique, journal=j)
    return j


if __name__ == '__main__':
    nom = sys.argv[1]
    page = int(sys.argv[2]) if len(sys.argv) > 2 else None
    for e in journal(nom, page):
        print(e['page'], e['systeme'], e['voix'], 'GARDEE' if e['gardee'] else 'ecartee', e['boite'][1], '|',
              e['brut'][:90], '|', ' '.join(e['syllabes'])[:80])
