"""Installe le Python ARM64 de Linux, dans WSL 2, à qui l'appli Windows confie la synthèse des voix
(appli/moteur/synthese_externe.py), et sur lequel tournent les bancs (essais/wsl.cmd).

  python -X utf8 essais/installe_wsl.py [--distribution=Ubuntu]

Pourquoi : Smart App Control refuse par intermittence des fichiers non signés du Python ARM64 de Windows (numpy,
scipy, lameenc, libffi… ; rapport interne). Il ne s'applique pas aux programmes Linux de WSL.
Toutes les roues Linux aarch64 de PyPI existent, opencv compris : tout requirements.txt s'installe, aux mêmes
versions.

Prérequis (une fois, par l'utilisateur, droits d'administrateur) : « wsl --install -d Ubuntu --web-download »
(--web-download évite le Microsoft Store, qui peut rester figé).

Ce que fait le script, dans la distribution (sur son propre disque, pas sur /mnt/c : plus rapide) :
  apt : python3-venv ;  /opt/chorus/outils : uv (PyPI) ;  /opt/chorus/python : CPython 3.12 (uv) ;
  /opt/chorus/venv : requirements.txt + pytest, aux versions exactes ;
  /opt/chorus/voix : copie des voix DiffSinger (~940 Mo ; relancer le script si elles changent).
Puis, à la racine du dépôt principal : .venv-wsl/interpreteur.txt (python Linux), distribution.txt, voix.txt.
"""
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'appli'))
from moteur.synthese_externe import chemin_wsl  # noqa: E402

BASE = '/opt/chorus'
PY = f'{BASE}/venv/bin/python'
# homr (seconde lecture des scans), dans son propre venv comme sous Windows : mêmes versions que appli/outils/homr
HOMR_PAQUETS = ('homr==0.7.0 numpy==2.5.4 onnxruntime==1.31.1 opencv-python-headless==4.14.0.94 pillow==12.3.0 '
                'shapely==2.2.0 rapidocr==3.10.0 pyclipper==1.4.0 omegaconf==2.4.0 musicxml==1.4 PyYAML==6.0.3')
# code principal de homr (modèle 617, chantier 07r) : paquet copié par le chantier 07q dans appli/outils/homr617
# (commit f4b67a3 de github.com/liebharc/homr, modèles compris, PROVENANCE.txt), ses dépendances aux versions de
# /opt/chorus/homrmain sur le portable. Passe devant homr 0.7.0 dans l'appli (lecture.HOMR_617).
HOMR617_PAQUETS = ('numpy==2.5.5 onnxruntime==1.31.1 opencv-python-headless==5.1.0.95 pillow==13.0.0 shapely==2.2.0 '
                   'rapidocr==3.10.1 pyclipper==1.4.0 omegaconf==2.4.0 pyyaml==6.0.4 pypdfium2==5.15.2 '
                   'colorlog==6.12.0 requests==2.34.2 tqdm==4.70.1')


def base_depot():
    """Racine du dépôt principal (.git y est un dossier ; un worktree n'a qu'un fichier .git)."""
    return next((d for d in [RACINE, *RACINE.parents] if (d / '.git').is_dir()), RACINE)


def dans_wsl(distrib, script):
    print(f'$ {script}', flush=True)
    return subprocess.run(['wsl.exe', '-d', distrib, '-u', 'root', '--', 'bash', '-ec', script],
                          env={'WSL_UTF8': '1', **__import__('os').environ}).returncode


def main(args):
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], '1') for a in args if a.startswith('--'))
    distrib = opts.get('distribution', 'Ubuntu')
    req = chemin_wsl(RACINE / 'requirements.txt')
    etapes = [
        'export DEBIAN_FRONTEND=noninteractive; command -v python3 >/dev/null; '
        'python3 -c "import ensurepip" 2>/dev/null || (apt-get update -qq && apt-get install -y -qq python3-venv)',
        f'test -x {BASE}/outils/bin/uv || (python3 -m venv {BASE}/outils && {BASE}/outils/bin/pip install -q uv)',
        f'UV_PYTHON_INSTALL_DIR={BASE}/python {BASE}/outils/bin/uv python install 3.12',
        f'test -x {PY} || UV_PYTHON_INSTALL_DIR={BASE}/python {BASE}/outils/bin/uv venv -q --python 3.12 {BASE}/venv',
        f'VIRTUAL_ENV={BASE}/venv {BASE}/outils/bin/uv pip install -q -r "{req}" pytest',
        f'{PY} -c "import numpy, scipy, cv2, onnxruntime, pymupdf, lameenc, espeakng_loader, music21; '
        f'print(numpy.__version__, scipy.__version__, cv2.__version__, onnxruntime.__version__)"',
    ]
    # voix copiées sur le disque de Linux (à refaire si elles changent) : la synthèse y gagne ×1,3 au lieu de ×1,1
    sys.path.insert(0, str(RACINE / 'appli'))
    from moteur import chant
    if chant.VOIX_DIR.is_dir():
        etapes.append(f'mkdir -p {BASE}/voix && cp -a "{chemin_wsl(chant.VOIX_DIR.resolve())}/." {BASE}/voix/ '
                      f'&& du -sh {BASE}/voix')
    # homr : ses modèles (~150 Mo) sont copiés de l'installation Windows s'il y en a une, sinon homr les télécharge
    # lui-même (GitHub du projet homr) à la première page
    etapes.append(f'test -x {BASE}/homr/bin/python || UV_PYTHON_INSTALL_DIR={BASE}/python {BASE}/outils/bin/uv venv '
                  f'-q --python 3.12 {BASE}/homr; VIRTUAL_ENV={BASE}/homr {BASE}/outils/bin/uv pip install -q '
                  f'{HOMR_PAQUETS}')
    x = base_depot() / 'appli' / 'outils' / 'homr' / 'Lib' / 'site-packages' / 'homr'
    if x.is_dir():
        s = f'{BASE}/homr/lib/python3.12/site-packages/homr'
        etapes.append(' && '.join(f'cp --update=none "{chemin_wsl(x)}"/{d}/*.onnx {s}/{d}/'
                                  for d in ('segmentation', 'transformer')))
    h617 = base_depot() / 'appli' / 'outils' / 'homr617' / 'Lib' / 'site-packages' / 'homr'
    if h617.is_dir():
        s = f'{BASE}/homrmain/lib/python3.12/site-packages'
        etapes.append(f'test -x {BASE}/homrmain/bin/python || UV_PYTHON_INSTALL_DIR={BASE}/python {BASE}/outils/bin/uv '
                      f'venv -q --python 3.12 {BASE}/homrmain; test -d {s}/homr || (VIRTUAL_ENV={BASE}/homrmain '
                      f'{BASE}/outils/bin/uv pip install -q {HOMR617_PAQUETS} && cp -a "{chemin_wsl(h617)}" {s}/)')
        etapes.append(f'test -x {BASE}/homrmain/bin/homr || printf "#!{BASE}/homrmain/bin/python\\nimport sys\\n'
                      f'from homr.main import main\\nsys.exit(main())\\n" >{BASE}/homrmain/bin/homr && '
                      f'chmod +x {BASE}/homrmain/bin/homr')
    for e in etapes:
        if dans_wsl(distrib, e):
            sys.exit(f'échec : {e}')
    d = base_depot() / '.venv-wsl'
    d.mkdir(exist_ok=True)
    (d / 'interpreteur.txt').write_text(PY, encoding='utf-8')
    (d / 'distribution.txt').write_text(distrib, encoding='utf-8')
    if chant.VOIX_DIR.is_dir():
        (d / 'voix.txt').write_text(f'{BASE}/voix', encoding='utf-8')
    (d / 'homr.txt').write_text(f'{BASE}/homr/bin/homr', encoding='utf-8')
    if h617.is_dir():
        (d / 'homr617.txt').write_text(f'{BASE}/homrmain/bin/homr', encoding='utf-8')
    print(f'Installé : {d}\nVérification :', flush=True)
    return subprocess.run([sys.executable, '-X', 'utf8', str(RACINE / 'essais' / 'verifie_arm64.py'), '--wsl']).returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
