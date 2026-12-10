"""Lectures des faux scans par le homr de l'appli quand c'est le code principal de homr (modèle 617, chantier 07r).

Les bancs des faux scans (eval_arbitre, eval_paroles, banc_doute, banc_etiquettes, rejoue_fusion…) relisent des
lectures en cache : celles de homr 0.7.0 sont dans <travail>/<rang>/p<page>/homr/scan.musicxml. Celles du 617 vont
à côté, dans .../homr617/scan.musicxml, lues comme l'appli les lit (homr_lecteur.py par l'interpréteur du homr de
WSL, liaisons de prolongation retirées : lecture._sans_liaisons). banc_scans.xml_homr choisit entre les deux selon
le homr de l'appli (lecture.HOMR_617).

Usage (depuis la racine) : python -X utf8 essais/lit_homr617.py [reglage|controle] [-j=6]
  Une page déjà lue est gardée. ~35 s par page et par processus sur le portable (WSL, ARM64).
"""
import json
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(ICI))
BANCS = {'reglage': ICI / 'banc_scans.json', 'controle': ICI / 'banc_scans_controle.json'}


def pages(jeu):
    """(image du scan, dossier homr617) de chaque page du banc qui a une lecture de homr."""
    import banc_scans as B
    out = []
    for r in json.load(open(BANCS[jeu], encoding='utf-8')):
        for p in r['pages']:
            x = p['lecteurs'].get('homr', {}).get('xml')
            if x:
                d = B.chemin_local(x).parent.parent
                out.append((d / 'scan.png', d / 'homr617'))
    return out


def lot(args):
    """Un processus homr de WSL pour plusieurs pages (les modèles ne se chargent qu'une fois)."""
    from moteur import lecture, synthese_externe as se
    images = []
    for png, d in args:
        d.mkdir(exist_ok=True)
        shutil.copy(png, d / 'scan.png')
        images.append(se.chemin_wsl((d / 'scan.png').resolve()))
    prog = lecture.HOMR_WSL[-1]
    cmd = lecture.HOMR_WSL[:-1] + [prog.rsplit('/', 1)[0] + '/python',
                                   se.chemin_wsl(Path(lecture.__file__).with_name('homr_lecteur.py'))] + images
    subprocess.run(cmd, capture_output=True, timeout=7200)
    for _, d in args:
        lecture._sans_liaisons(d / 'scan.musicxml')
        (d / 'scan.png').unlink(missing_ok=True)
        (d / 'scan_teaser.png').unlink(missing_ok=True)
    return sum((d / 'scan.musicxml').exists() for _, d in args)


if __name__ == '__main__':
    from moteur import lecture
    assert lecture.HOMR_617, "le homr de l'appli n'est pas le 617 (.venv-wsl/homr617.txt, essais/installe_wsl.py)"
    jeu = next((a for a in sys.argv[1:] if a in BANCS), 'reglage')
    j = int(next((a[3:] for a in sys.argv[1:] if a.startswith('-j=')), '6'))
    a_lire = [(png, d) for png, d in pages(jeu) if not (d / 'scan.musicxml').exists() and png.exists()]
    t0 = time.time()
    lots = [a_lire[i::j] for i in range(j) if a_lire[i::j]]
    with ThreadPoolExecutor(max(1, len(lots))) as ex:
        lues = sum(ex.map(lot, lots))
    print(f'{jeu} : {lues} / {len(a_lire)} pages lues en {time.time() - t0:.0f} s')
