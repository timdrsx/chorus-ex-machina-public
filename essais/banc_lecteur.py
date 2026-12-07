"""Ajoute un lecteur d'images à un banc de faux scans déjà fait (banc_scans.py), sans relancer les autres : chaque
page (scan.png gardé dans le dossier de travail du banc) est lue par le programme donné (même interface que homr :
une image en entrée, un .musicxml à côté), puis comparée à la vérité comme les autres lecteurs.

Usage : python -X utf8 essais/banc_lecteur.py nom programme banc.json [k/m]
  ex. : essais/banc_lecteur.py choeur livraisons/01/venv_homr_choeur/Scripts/homr.exe essais/banc_scans.json
  « k/m » : seulement les chants de rang k modulo m (plusieurs processus, chacun écrit banc.json.k).
  « <N » : seulement les N premiers chants (banc_scans.json : les 30 premiers sont tenus à l'écart de l'entraînement
  du chantier 01, les suivants peuvent y être).
"""
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
import banc_scans as B  # noqa: E402
from moteur import lecture, vectoriel  # noqa: E402


def lit(programme, png, dossier):
    dossier.mkdir(parents=True, exist_ok=True)
    f = dossier / png.name
    shutil.copy(png, f)
    cmd = [str(programme), str(f)]
    if programme.suffix.lower() in ('.cmd', '.bat'):
        # cmd /c retire les guillemets extrêmes d'une ligne qui commence par un chemin à espaces : « call » devant
        cmd = ['cmd', '/c', 'call'] + cmd
    p = subprocess.run(cmd, capture_output=True, timeout=1800, env={**os.environ, 'PYTHONUTF8': '1'})
    out = f.with_suffix('.musicxml')
    if not out.exists():
        raise RuntimeError('rien produit : ' + p.stderr.decode('utf-8', 'replace')[-200:])
    return out


if __name__ == '__main__':
    nom, programme, banc = sys.argv[1], Path(sys.argv[2]).resolve(), Path(sys.argv[3])
    k, m = next((tuple(map(int, a.split('/'))) for a in sys.argv[4:] if '/' in a), (0, 1))
    premiers = next((int(a[1:]) for a in sys.argv[4:] if a.startswith('<')), None)
    R = json.load(open(banc, encoding='utf-8'))
    sortie = banc if m == 1 else Path(f'{banc}.{k}')
    for i, r in enumerate(R):
        if i % m != k or not r['pages'] or (premiers is not None and i >= premiers):
            continue
        if all(nom in p['lecteurs'] for p in r['pages']):
            continue
        ref = vectoriel.lire_modele(r['f'])
        t = time.time()
        for p in r['pages']:
            # dossier de travail du banc : celui des lectures déjà faites
            # scan.png est dans le dossier de la page, au-dessus des lectures (homr/scan.musicxml,
            # audiveris/omr/lu.musicxml) ; chemins relatifs à la racine du projet
            png = next((d / 'scan.png' for x in p['lecteurs'].values() if 'xml' in x
                        for d in (ICI.parent / x['xml']).parents if (d / 'scan.png').exists()), None)
            if png is None:
                p['lecteurs'][nom] = {'s': 0, 'erreur': 'image du banc introuvable'}
                continue
            t1 = time.time()
            try:
                xml = lit(programme, png, png.parent / nom)
                lu = lecture.lire_musicxml(Path(xml), 'omr', reprises=False)
                p['lecteurs'][nom] = {'s': round(time.time() - t1), 'xml': str(xml),
                                      'portees': B.compare_page(ref, set(p['mesures']), lu)}
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                p['lecteurs'][nom] = {'s': round(time.time() - t1), 'erreur': f'{type(e).__name__}: {e}'}
        json.dump(R, open(sortie, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
        n = max(1, sum(p['notes'] for p in r['pages']))
        h = sum(x['hauteur'] for p in r['pages'] for x in p['lecteurs'][nom].get('portees', []))
        print(f'[{i}] {Path(r["f"]).stem[:40]:40s} {round(time.time() - t):4d}s  {nom} {h / n:4.0%} haut.', flush=True)
