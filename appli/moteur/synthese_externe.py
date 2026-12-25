"""Synthèse des voix dans un autre interpréteur Python (chantier H) : sur un portable ARM64 (Snapdragon X), l'appli
tourne en x64 émulé (opencv, nécessaire aux scans, manque au Python ARM64 de Windows), mais la synthèse va bien plus
vite en ARM64 natif. Mêmes phrases, même code (projet._rend_phrase), même hasard : seul l'interpréteur change.

Deux interpréteurs possibles, le premier trouvé gagne (chacun cherché en remontant depuis appli/, comme le .venv de
Lancer.vbs : un worktree prend celui du projet) :
  .venv-wsl/     Python ARM64 de Linux, dans WSL 2 (essais/installe_wsl.py) : interpreteur.txt = chemin Linux du
                 python, distribution.txt = nom de la distribution WSL, voix.txt = copie des voix sur le disque
                 de Linux (CHORUS_VOIX, chant.VOIX_DIR). Smart App Control de Windows ne s'applique
                 pas aux programmes Linux : c'est la voie sûre depuis qu'il refuse des fichiers du Python ARM64 de
                 Windows (rapport interne). CHORUS_WSL=0 l'écarte.
  .venv-arm64/   Python ARM64 de Windows (essais/installe_arm64.py) : interpreteur.txt = chemin du python.exe ;
                 winml/, site-packages/ = paquets (PYTHONPATH, dans cet ordre).
Rien n'est fait si aucun n'est là, si l'appli tourne déjà en ARM64, ou si CHORUS_SYNTHESE_EXTERNE=0 : la synthèse se
fait alors dans l'appli, comme avant. Si l'interpréteur externe échoue, aussi.

Protocole : python -X utf8 -m moteur.synthese_externe ENTREE SORTIE (dossier courant : appli/) ; ENTREE = pickle
{'a_rendre', 'ordre', 'coeurs', 'organisation'} ; une ligne « fait I » par phrase rendue (I = rang dans ordre) ;
SORTIE = pickle {rang: (t0, son)}. Un fichier « arret » posé à côté de SORTIE arrête le calcul (génération annulée) :
tuer wsl.exe n'arrêterait pas à coup sûr le Python de Linux. 'organisation' (processus, fils) est calculée par l'appli, sur la machine
elle-même : la machine virtuelle de WSL ne voit que la moitié de la mémoire et compterait mal les cœurs.
"""
import os
import pickle
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import cession

APPLI = Path(__file__).resolve().parent.parent


def _cherche(nom):
    return next((d / nom for d in APPLI.parents if (d / nom / 'interpreteur.txt').exists()), APPLI.parent / nom)


DOSSIER = _cherche('.venv-arm64')
DOSSIER_WSL = _cherche('.venv-wsl')


def interpreteur():
    """(python.exe, environnement) du Python ARM64 de Windows, ou None s'il n'y a pas lieu d'en prendre un."""
    if os.environ.get('CHORUS_SYNTHESE_EXTERNE', '1') == '0' or 'ARM64' in sys.version:
        return None
    try:
        exe = Path((DOSSIER / 'interpreteur.txt').read_text(encoding='utf-8').strip())
    except OSError:
        return None
    if not exe.exists():
        return None
    chemins = [DOSSIER / 'winml', DOSSIER / 'site-packages', APPLI]
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONHOME', '__PYVENV_LAUNCHER__')}
    env['PYTHONPATH'] = os.pathsep.join(str(c) for c in chemins if c.exists())
    env['PYTHONUTF8'] = '1'
    return str(exe), env


def chemin_wsl(p):
    """Chemin Windows -> chemin vu de WSL (C:\\a\\b -> /mnt/c/a/b)."""
    s = str(p)
    if len(s) > 2 and s[1] == ':':
        return '/mnt/' + s[0].lower() + s[2:].replace('\\', '/')
    return s.replace('\\', '/')


def interpreteur_wsl():
    """(préfixe de commande, dossier d'échange) du Python de WSL, ou None. Le préfixe lance le python Linux dans
    appli/, avec PYTHONPATH et les variables CHORUS_* de l'appli (WSL ne transmet pas l'environnement de Windows).
    Les fichiers d'échange vont dans le projet, pas dans %TEMP% : Windows virtualise AppData pour les applis
    empaquetées, et Linux ne verrait pas ces fichiers."""
    if os.name != 'nt' or os.environ.get('CHORUS_SYNTHESE_EXTERNE', '1') == '0' \
            or os.environ.get('CHORUS_WSL', '1') == '0':
        return None
    try:
        py = (DOSSIER_WSL / 'interpreteur.txt').read_text(encoding='utf-8').strip()
    except OSError:
        return None
    try:
        distrib = (DOSSIER_WSL / 'distribution.txt').read_text(encoding='utf-8').strip()
    except OSError:
        distrib = 'Ubuntu'
    wsl = shutil.which('wsl.exe')
    if not py or not wsl:
        return None
    var = {k: v for k, v in os.environ.items() if k.startswith('CHORUS_') and k != 'CHORUS_SYNTHESE_EXTERNE'}
    var.update(PYTHONPATH=chemin_wsl(APPLI), PYTHONUTF8='1')
    try:  # copie des voix sur le disque de Linux : ~1 Go lu par processus, lent sur /mnt/c (×1,1 au lieu de ×1,3)
        var.setdefault('CHORUS_VOIX', (DOSSIER_WSL / 'voix.txt').read_text(encoding='utf-8').strip())
    except OSError:
        pass
    prefixe = [wsl, '-d', distrib, '--cd', chemin_wsl(APPLI), '--exec', 'env'] + [f'{k}={v}' for k, v in var.items()]
    return prefixe + [py], DOSSIER_WSL / 'echanges'


def programme_wsl(nom):
    """Préfixe de commande d'un programme Linux de WSL décrit par .venv-wsl/<nom>.txt (par exemple homr, que Smart
    App Control empêche de tourner en x64 : shapely._geos refusé), ou None (pas Windows, pas installé,
    CHORUS_WSL=0). Les chemins de fichiers passés au programme se traduisent par chemin_wsl."""
    if os.name != 'nt' or os.environ.get('CHORUS_WSL', '1') == '0':
        return None
    try:
        prog = (DOSSIER_WSL / f'{nom}.txt').read_text(encoding='utf-8').strip()
    except OSError:
        return None
    try:
        distrib = (DOSSIER_WSL / 'distribution.txt').read_text(encoding='utf-8').strip()
    except OSError:
        distrib = 'Ubuntu'
    wsl = shutil.which('wsl.exe')
    return [wsl, '-d', distrib, '--exec', 'env', 'PYTHONUTF8=1', prog] if prog and wsl else None


def _commande():
    """(préfixe, traduction des chemins, dossier d'échange ou None, environnement ou None) : WSL d'abord."""
    w = interpreteur_wsl()
    if w is not None:
        return w[0], chemin_wsl, w[1], None
    py = interpreteur()
    if py is not None:
        return [py[0]], str, None, py[1]
    return None


def rend(a_rendre, ordre, coeurs, fait, journal=None, arret=None):
    """Rend toutes les phrases (a_rendre, ordre : comme projet.synthese) dans l'interpréteur externe. fait(clé) à
    chaque phrase rendue. Renvoie {clé: (t0, son)}, ou None si l'interpréteur manque ou a échoué (la synthèse se
    fait alors dans l'appli). arret() lève GenerationArretee si la génération est annulée."""
    c = _commande()
    if c is None:
        return None
    prefixe, traduit, echange, env = c
    from . import projet
    if echange is not None:
        echange.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='chorus_synthese_', dir=echange) as d:
        entree, sortie = Path(d) / 'entree.pkl', Path(d) / 'sortie.pkl'
        entree.write_bytes(pickle.dumps({'a_rendre': a_rendre, 'ordre': ordre, 'coeurs': coeurs,
                                         'organisation': projet.organisation(coeurs)}))
        try:
            proc = subprocess.Popen(prefixe + ['-X', 'utf8', '-m', 'moteur.synthese_externe', traduit(entree),
                                               traduit(sortie)],
                                    cwd=str(APPLI), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding='utf-8', errors='replace',
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError as e:
            print(f'synthèse externe impossible ({e}) : synthèse dans l\'appli', file=sys.stderr, flush=True)
            return None
        derniers = []
        if arret:
            threading.Thread(target=_veille, args=(proc, arret, Path(d) / 'arret'), daemon=True).start()
        for ligne in proc.stdout:
            if ligne.startswith('fait '):
                try:
                    fait(ordre[int(ligne.split()[1])])
                except (ValueError, IndexError):
                    pass
                except cession.GenerationArretee:
                    pass  # _veille arrête le programme ; sa sortie se lit jusqu'au bout
            else:
                derniers = (derniers + [ligne.rstrip()])[-20:]
                if journal:
                    journal(ligne.rstrip())
        proc.wait()
        if arret:
            arret()
        if proc.returncode != 0 or not sortie.exists():
            print('synthèse externe échouée (code %s) : synthèse dans l\'appli\n%s'
                  % (proc.returncode, '\n'.join(derniers)), file=sys.stderr, flush=True)
            return None
        rendus = pickle.loads(sortie.read_bytes())
    return {ordre[i]: r for i, r in rendus.items()}


def _veille(proc, arret, drapeau):
    """Génération annulée : le programme est prié de s'arrêter (drapeau), puis tué s'il n'a pas répondu."""
    while proc.poll() is None:
        try:
            arret()
        except cession.GenerationArretee:
            try:
                drapeau.touch()
                proc.wait(15)
            except (OSError, subprocess.TimeoutExpired):
                proc.kill()
            return
        time.sleep(0.3)


def _main(entree, sortie):
    from . import projet
    drapeau = Path(sortie).with_name('arret')

    def arret():
        if drapeau.exists():
            raise cession.GenerationArretee
    job = pickle.loads(Path(entree).read_bytes())
    if job.get('organisation'):  # calculée par l'appli, sur la machine elle-même (WSL voit mal cœurs et mémoire)
        org = tuple(job['organisation'])
        projet.organisation = lambda coeurs=None: org
    ordre = job['ordre']
    rang = {k: i for i, k in enumerate(ordre)}
    out = {}

    def fait(k, r):
        out[rang[k]] = r
        print(f'fait {rang[k]}', flush=True)
    rend_phrases = projet.rend_phrases
    if os.environ.get('CHORUS_RELAIS_ESSAI'):  # tests/test_accelerateur.py : le protocole seul, sans voix
        import numpy as np

        def rend_phrases(a_rendre, ordre, coeurs, fait, arret):
            while os.environ['CHORUS_RELAIS_ESSAI'] == 'attend':
                arret()
                time.sleep(0.05)
            for k in ordre:
                fait(k, (1.5, np.array([len(k[2])], np.float32)))
    try:
        rend_phrases(job['a_rendre'], ordre, job['coeurs'], fait, arret)
    except cession.GenerationArretee:
        sys.exit(4)
    tmp = Path(sortie).with_suffix('.tmp')
    tmp.write_bytes(pickle.dumps(out, protocol=pickle.HIGHEST_PROTOCOL))
    tmp.replace(sortie)


if __name__ == '__main__':
    _main(sys.argv[1], sys.argv[2])
