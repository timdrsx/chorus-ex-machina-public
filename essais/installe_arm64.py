"""Installe l'environnement Python ARM64 natif du chantier H (portable Snapdragon X, Windows ARM64), à côté du .venv
x64 qui reste celui de l'appli (opencv, nécessaire aux scans, n'existe pas en ARM64).

  python -X utf8 essais/installe_arm64.py [--dossier=.venv-arm64] [--python=CHEMIN] [--sans-venv]

Interpréteur : par défaut le Python 3.12 ARM64 **officiel de python.org**, distribué par la Python Software
Foundation sur nuget.org (paquet « pythonarm64 », ~14 Mo, sans installateur ni registre). Ses .exe, .dll et .pyd sont
signés (Authenticode, Python Software Foundation), ce que Smart App Control accepte toujours. L'ancien interpréteur
d'uv (python-build-standalone) n'est pas signé : Smart App Control refusait par intermittence libffi, libcrypto,
select, _ssl… selon la réputation que lui donnait le nuage de Microsoft (rapport interne).
Le paquet est vérifié avant usage : empreinte SHA-512 publiée par nuget.org, signature de python.exe.
--python=CHEMIN : prendre un autre python.exe 3.12 ARM64 (déconseillé s'il n'est pas signé).

Disposition de DOSSIER (lue par appli/moteur/synthese_externe.py, essais/apres_fusion.py et essais\\arm64.cmd) :
  python/            l'interpréteur de python.org ;
  venv/              un vrai venv (son lanceur venvlauncher.exe est signé ; celui d'uv était bloqué) : paquets de
                     requirements.txt sans opencv (roues win_arm64 de PyPI, ~150 Mo) + pytest ;
                     --sans-venv : à la place, DOSSIER/site-packages lu par PYTHONPATH (ancienne disposition) ;
  winml/             onnxruntime-windowsml (27 Mo, signé Microsoft) : onnxruntime 1.30 avec DirectML, passe devant
                     l'onnxruntime 1.29 du venv (même calcul sur le processeur) ;
  interpreteur.txt   chemin du python.exe à lancer.
Les extensions de numpy, scipy, lameenc… ne sont pas signées (PyPI) : leur sort dépend toujours de leur réputation.
essais/verifie_arm64.py dit ce qui se charge ; il est lancé à la fin.

Le dossier ne doit pas exister (une autre session peut se servir de .venv-arm64) : installer à côté
(--dossier=.venv-arm64-neuf), vérifier, puis échanger les dossiers à la main.
Lancer un script dans cet environnement : essais\\arm64.cmd -X utf8 essais/<script>.py ...
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
VERSION = '3.12.10'  # dernier 3.12 binaire de python.org (les suivants ne sont publiés qu'en sources)
NUGET = f'https://api.nuget.org/v3-flatcontainer/pythonarm64/{VERSION}/pythonarm64.{VERSION}.nupkg'
NUGET_INFO = f'https://api.nuget.org/v3/registration5-semver1/pythonarm64/{VERSION}.json'
WINML = 'onnxruntime-windowsml==1.30.0.202609102321'


def signature(fichier):
    """(état, signataire) Authenticode, lus par PowerShell (lecture seule)."""
    cmd = (f"$s = Get-AuthenticodeSignature -LiteralPath '{fichier}'; "
           "\"$($s.Status)|$($s.SignerCertificate.Subject)\"")
    r = subprocess.run(['powershell', '-NoProfile', '-Command', cmd], capture_output=True, text=True)
    etat, _, sujet = r.stdout.strip().partition('|')
    return etat, sujet


def telecharge_python(dossier):
    """Télécharge et vérifie le Python ARM64 de python.org (nuget.org) dans dossier/python ; renvoie python.exe."""
    paquet = dossier / 'telechargement' / f'pythonarm64.{VERSION}.nupkg'
    paquet.parent.mkdir(parents=True, exist_ok=True)
    if not paquet.exists():
        print(f'Téléchargement de {NUGET} (~14 Mo)', flush=True)
        urllib.request.urlretrieve(NUGET, paquet)
    info = json.load(urllib.request.urlopen(NUGET_INFO))
    cat = json.load(urllib.request.urlopen(info['catalogEntry']))
    h = base64.b64encode(hashlib.sha512(paquet.read_bytes()).digest()).decode()
    if cat.get('packageHashAlgorithm', '').upper() != 'SHA512' or h != cat.get('packageHash') \
            or 'Python Software Foundation' not in cat.get('authors', ''):
        sys.exit(f'{paquet} : empreinte ou auteur différents de ceux publiés par nuget.org, abandon.')
    cible = dossier / 'python'
    with zipfile.ZipFile(paquet) as z:
        for n in z.namelist():
            if n.startswith('tools/') and not n.endswith('/'):
                f = cible / n[len('tools/'):]
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(z.read(n))
    py = cible / 'python.exe'
    etat, sujet = signature(py)
    if etat != 'Valid' or 'Python Software Foundation' not in sujet:
        sys.exit(f'{py} : signature {etat} {sujet}, abandon.')
    return py


def main(args):
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], '1') for a in args if a.startswith('--'))
    # relatif : à la racine du dépôt principal (.git y est un dossier ; un worktree n'a qu'un fichier .git), là où
    # l'appli et les bancs le cherchent en remontant
    base = next((d for d in [RACINE, *RACINE.parents] if (d / '.git').is_dir()), RACINE)
    dossier = base / opts.get('dossier', '.venv-arm64')
    if (dossier / 'interpreteur.txt').exists():
        sys.exit(f'{dossier} existe déjà : choisir un autre --dossier (une autre session peut s\'en servir).')
    dossier.mkdir(exist_ok=True)
    py = Path(opts['python']) if 'python' in opts else telecharge_python(dossier)
    v = subprocess.run([str(py), '-c', 'import sys; print(sys.version)'], capture_output=True, text=True).stdout
    if 'ARM64' not in v or not v.startswith('3.12'):
        sys.exit(f'{py} n\'est pas un Python 3.12 ARM64 : {v}')
    req = dossier / 'requirements-arm64.txt'
    req.write_text(''.join(l for l in (RACINE / 'requirements.txt').read_text(encoding='utf-8').splitlines(True)
                           if not l.lower().startswith('opencv')), encoding='utf-8')
    if 'sans-venv' in opts:
        exe, cible = py, ['--target', str(dossier / 'site-packages')]
    else:
        subprocess.run([str(py), '-m', 'venv', str(dossier / 'venv')], check=True)
        exe, cible = dossier / 'venv' / 'Scripts' / 'python.exe', []
    # « python -m pip » : les pip.exe que fabrique pip (lanceurs de distlib) ne sont pas signés
    pip = [str(exe), '-m', 'pip', 'install', '--only-binary=:all:', '--upgrade', '--disable-pip-version-check']
    subprocess.run(pip + cible + ['-r', str(req), 'pytest'], check=True)
    subprocess.run(pip + ['--no-deps', '--target', str(dossier / 'winml'), WINML], check=True)
    (dossier / 'interpreteur.txt').write_text(str(exe), encoding='utf-8')
    print(f'Installé : {dossier}\nVérification :', flush=True)
    r = subprocess.run([sys.executable, '-X', 'utf8', str(RACINE / 'essais' / 'verifie_arm64.py'),
                        f'--dossier={dossier}'])
    return r.returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
