"""Vérifie que le Python ARM64 natif (chantier H, essais/installe_arm64.py) se charge et calcule en entier.

  python -X utf8 essais/verifie_arm64.py [--dossier=.venv-arm64] [--json=f.json] [--sans-dll]
  python -X utf8 essais/verifie_arm64.py --wsl        (le Python Linux de WSL, .venv-wsl : essais/installe_wsl.py)

N'importe quel Python lance la vérification : le script se relance lui-même dans l'interpréteur ARM64 décrit par
DOSSIER/interpreteur.txt, avec le même PYTHONPATH que l'appli (appli/moteur/synthese_externe.py) et les bancs
(essais/apres_fusion.py) : DOSSIER/winml, DOSSIER/site-packages, appli/.

Pourquoi : Smart App Control (Windows 11) bloque par intermittence des DLL et des extensions (.pyd) non signées dont
la réputation est inconnue (« Une stratégie de contrôle d'application a bloqué ce fichier », erreur 4551) : numpy,
scipy, select, libffi… Voir rapport interne.

Deux contrôles :
  1. chaque .dll / .pyd de l'interpréteur et des paquets est chargé un par un (LoadLibraryEx) : la liste exacte des
     fichiers refusés par Windows, à distinguer d'une simple dépendance manquante (--sans-dll pour sauter) ;
  2. les modules dont l'appli et les bancs ont besoin sont importés et exercés : numpy (hasard, FFT, algèbre), scipy,
     select, ctypes, ssl, multiprocessing (processus « spawn », qui rechargent tout), onnxruntime (un petit modèle),
     pymupdf, Pillow, lameenc, espeak-ng, music21, fontTools, yaml, pytest, et les modules du moteur (chant,
     projet, vectoriel, synthese_externe).
Code de retour 0 si tout passe, 1 sinon (2 si l'interpréteur est introuvable).
"""
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
APPLI = RACINE / 'appli'
BLOQUE = (4551, 1260)  # ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION, ERROR_ACCESS_DISABLED_BY_POLICY


def dossier_projet(nom):
    """Le dossier d'environnement, cherché en remontant (un worktree prend celui du projet, comme l'appli)."""
    p = Path(nom)
    if p.is_absolute():
        return p
    return next((d / nom for d in [RACINE, *RACINE.parents] if (d / nom / 'interpreteur.txt').exists()), RACINE / nom)


def environnement(dossier):
    exe = Path((dossier / 'interpreteur.txt').read_text(encoding='utf-8').strip())
    env = {k: v for k, v in os.environ.items() if k not in ('PYTHONHOME', '__PYVENV_LAUNCHER__', 'PYTHONPATH')}
    env['PYTHONPATH'] = os.pathsep.join(str(c) for c in (dossier / 'winml', dossier / 'site-packages', APPLI)
                                        if c.exists())
    env['PYTHONUTF8'] = '1'
    return exe, env


# --- dans l'interpréteur ARM64 ---------------------------------------------------------------------------------

def _dossiers_binaires():
    import sysconfig
    vus, out = set(), []
    base = Path(sys.base_prefix)
    cands = [base, base / 'DLLs', Path(sys.prefix) / 'Scripts', Path(sysconfig.get_paths()['purelib'])]
    cands += [Path(p) for p in os.environ.get('PYTHONPATH', '').split(os.pathsep) if p]
    for c in cands:
        c = c.resolve()
        if c.is_dir() and c not in vus and c != APPLI.resolve():
            vus.add(c)
            out.append(c)
    return out


def charge_dll():
    """Charge chaque .dll / .pyd un par un. Renvoie {'total', 'bloques': [...], 'autres': [...]}."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    k32.LoadLibraryExW.restype = wintypes.HMODULE
    k32.LoadLibraryExW.argtypes = (wintypes.LPCWSTR, wintypes.HANDLE, wintypes.DWORD)
    k32.FreeLibrary.argtypes = (wintypes.HMODULE,)
    # DONT_RESOLVE_DLL_REFERENCES : l'image est projetée (le contrôle d'intégrité de Windows a lieu à ce moment), mais
    # ni ses dépendances ni son DllMain ne sont chargés : certaines DLL d'onnxruntime plantent le processus sinon
    drapeaux = 0x1
    total, bloques, autres = 0, [], []
    for d in _dossiers_binaires():
        rec = d.rglob('*') if d.name in ('site-packages', 'winml', 'Lib') else d.glob('*')
        for f in sorted(rec):
            if f.suffix.lower() not in ('.dll', '.pyd') or not f.is_file():
                continue
            if 'qnn' in f.parts or f.name.lower().startswith(('qnn', 'libqnn')):
                continue  # essais du NPU, jamais chargés par l'appli
            total += 1
            h = k32.LoadLibraryExW(str(f), None, drapeaux)
            if h:
                k32.FreeLibrary(h)
                continue
            err = ctypes.get_last_error()
            (bloques if err in BLOQUE else autres).append({'fichier': str(f), 'erreur': err})
    return {'total': total, 'bloques': bloques, 'autres': autres}


def _carre(x):
    import numpy as np
    return float(np.fft.rfft(np.random.default_rng(x).standard_normal(256)).real.sum())


def essais():
    """[(nom, fonction)] : chaque fonction lève une exception en cas d'échec et peut renvoyer un détail."""
    def numpy_():
        import numpy as np
        g = np.random.default_rng(0)
        a = g.standard_normal((64, 64))
        np.random.seed(1)
        np.random.rand(3)
        assert np.allclose(np.fft.irfft(np.fft.rfft(a[0]), 64), a[0])
        np.linalg.solve(a + 64 * np.eye(64), a[0])
        return np.__version__

    def scipy_():
        import numpy as np
        import scipy
        import scipy.ndimage
        import scipy.signal
        import scipy.interpolate
        import scipy.optimize
        import scipy.sparse
        import scipy.spatial
        import scipy.stats
        x = np.sin(np.linspace(0, 20, 2000))
        scipy.signal.sosfiltfilt(scipy.signal.butter(4, 0.1, output='sos'), x)
        scipy.signal.resample_poly(x, 3, 2)
        scipy.ndimage.gaussian_filter(np.ones((32, 32)), 2)
        scipy.interpolate.CubicSpline(np.arange(10), np.arange(10) ** 2)(2.5)
        scipy.optimize.linear_sum_assignment(np.eye(5))
        scipy.spatial.cKDTree(np.random.default_rng(0).random((50, 2))).query([0.5, 0.5])
        return scipy.__version__

    def select_():
        import select
        import socket
        a, b = socket.socketpair()
        b.send(b'x')
        r, _, _ = select.select([a], [], [], 2)
        a.close(), b.close()
        assert r, 'select ne voit pas la donnée'

    def ctypes_():
        import ctypes
        ctypes.CDLL(None) if os.name != 'nt' else ctypes.windll.kernel32.GetTickCount()
        import _ctypes  # noqa: F401  (libffi)

    def ssl_():
        import hashlib
        import ssl
        hashlib.sha256(b'x').hexdigest()
        return ssl.OPENSSL_VERSION

    def autres_stdlib():
        import _decimal, _elementtree, _lzma, _bz2, _sqlite3, _socket, _queue, _uuid, pyexpat, unicodedata, zlib, _zoneinfo  # noqa: F401,E401
        if os.name == 'nt':
            import _overlapped  # noqa: F401
        import asyncio
        asyncio.run(asyncio.sleep(0))

    def multiprocessing_():
        import multiprocessing as mp
        with mp.get_context('spawn').Pool(2) as pool:
            r = pool.map(_carre, range(4))
        assert len(r) == 4
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(2, mp_context=mp.get_context('spawn')) as ex:
            assert len(list(ex.map(_carre, range(2)))) == 2

    def subprocess_():
        r = subprocess.run([sys.executable, '-c', 'import numpy, scipy.signal; print(1)'], capture_output=True,
                           text=True, encoding='utf-8', errors='replace', timeout=120)
        assert r.returncode == 0 and r.stdout.strip() == '1', r.stderr[-300:]

    def onnxruntime_():
        import numpy as np
        import onnxruntime as ort
        from onnxruntime.datasets import get_example
        s = ort.InferenceSession(get_example('sigmoid.onnx'), providers=['CPUExecutionProvider'])
        i = s.get_inputs()[0]
        x = np.zeros([d if isinstance(d, int) else 1 for d in i.shape], dtype=np.float32)
        y = s.run(None, {i.name: x})[0]
        assert np.allclose(y, 0.5)
        return f'{ort.__version__} {ort.get_available_providers()}'

    def pymupdf_():
        import pymupdf
        d = pymupdf.open()
        p = d.new_page()
        p.insert_text((50, 50), 'Kyrie')
        assert 'Kyrie' in p.get_text()
        p.get_pixmap(dpi=36)
        return pymupdf.__version__

    def pillow_():
        from PIL import Image, ImageFilter
        Image.new('L', (64, 64), 128).filter(ImageFilter.GaussianBlur(2)).resize((32, 32))

    def lameenc_():
        import lameenc
        import numpy as np
        e = lameenc.Encoder()
        e.set_bit_rate(128), e.set_in_sample_rate(44100), e.set_channels(1), e.set_quality(2)
        mp3 = e.encode((np.sin(np.arange(44100) / 10) * 8000).astype(np.int16).tobytes()) + e.flush()
        assert len(mp3) > 1000

    def espeak_():
        import ctypes
        import espeakng_loader
        ctypes.CDLL(espeakng_loader.get_library_path())

    def purs():
        import music21, fontTools.ttLib, yaml, cmudict, fastapi, uvicorn, matplotlib  # noqa: F401,E401
        import matplotlib.pyplot  # noqa: F401
        import pydantic_core  # noqa: F401

    def pytest_():
        import pytest
        return pytest.__version__

    def moteur():
        sys.path.insert(0, str(APPLI))
        from moteur import chant, projet, vectoriel, synthese_externe, paroles, mixage, accelerateur  # noqa: F401,E401
        return accelerateur.__name__

    return [('numpy', numpy_), ('scipy', scipy_), ('select', select_), ('ctypes/libffi', ctypes_), ('ssl', ssl_),
            ('stdlib (extensions)', autres_stdlib), ('multiprocessing (spawn)', multiprocessing_),
            ('sous-processus', subprocess_), ('onnxruntime', onnxruntime_), ('pymupdf', pymupdf_),
            ('Pillow', pillow_), ('lameenc', lameenc_), ('espeak-ng', espeak_),
            ('music21, fontTools, yaml, fastapi, matplotlib', purs), ('pytest', pytest_), ('moteur', moteur)]


def interne(sans_dll):
    res = {'python': sys.version, 'executable': sys.executable, 'prefix': sys.prefix, 'essais': []}
    t = time.perf_counter()
    if not sans_dll and os.name == 'nt':  # sous Linux (WSL), pas de Smart App Control : rien à charger un par un
        try:
            res['dll'] = charge_dll()
        except ImportError as e:  # ctypes lui-même refusé (libffi) : on ne peut pas charger les fichiers un par un
            res['dll'] = {'total': 0, 'bloques': [{'fichier': f'ctypes : {e}', 'erreur': 4551}], 'autres': []}
        res['dll']['secondes'] = round(time.perf_counter() - t, 1)
    for nom, f in essais():
        t = time.perf_counter()
        try:
            detail = f()
            res['essais'].append({'nom': nom, 'ok': True, 'detail': '' if detail is None else str(detail),
                                  'secondes': round(time.perf_counter() - t, 2)})
        except BaseException as e:  # noqa: BLE001 : on veut tout rapporter, même SystemExit d'un module
            bloque = isinstance(e, OSError) and getattr(e, 'winerror', None) in BLOQUE or '4551' in str(e) \
                or 'contrôle d\'application' in str(e) or 'Application Control' in str(e)
            res['essais'].append({'nom': nom, 'ok': False, 'bloque': bool(bloque),
                                  'detail': ''.join(traceback.format_exception_only(type(e), e)).strip()[-600:],
                                  'secondes': round(time.perf_counter() - t, 2)})
    return res


# --- côté lanceur -----------------------------------------------------------------------------------------------

def affiche(res):
    print(f"Python : {res['executable']}\n  {res['python'].splitlines()[0]}")
    d = res.get('dll')
    if d:
        print(f"DLL et extensions chargées une à une : {d['total'] - len(d['bloques']) - len(d['autres'])}/{d['total']}"
              f" ({d['secondes']} s)")
        for b in d['bloques']:
            print(f"  BLOQUÉ PAR WINDOWS : {b['fichier']}")
        for b in d['autres']:
            print(f"  (non chargé, erreur {b['erreur']}, dépendance sans doute) : {b['fichier']}")
    for e in res['essais']:
        etat = 'ok' if e['ok'] else ('BLOQUÉ' if e.get('bloque') else 'ÉCHEC')
        print(f"  {etat:6} {e['nom']:48} {e['secondes']:6.2f} s  {e['detail'].splitlines()[-1] if e['detail'] else ''}")


def bon(res):
    return all(e['ok'] for e in res['essais']) and not res.get('dll', {}).get('bloques')


def verifie(dossier='.venv-arm64', sans_dll=False, timeout=600, wsl=False):
    """Lance la vérification dans l'interpréteur de DOSSIER (wsl : celui de WSL, .venv-wsl) ; renvoie le dict des
    résultats (None : introuvable)."""
    import tempfile
    traduit, echange = str, None
    if wsl:
        sys.path.insert(0, str(APPLI))
        from moteur import synthese_externe
        w = synthese_externe.interpreteur_wsl()
        if w is None:
            return None
        prefixe, echange = w
        echange.mkdir(parents=True, exist_ok=True)
        d, env, traduit = synthese_externe.DOSSIER_WSL, None, synthese_externe.chemin_wsl
        exe = prefixe[-1]
    else:
        d = dossier_projet(dossier)
        try:
            exe, env = environnement(d)
        except OSError:
            return None
        if not exe.exists():
            return None
        prefixe = [str(exe)]
    with tempfile.TemporaryDirectory(prefix='verifie_arm64_', dir=echange) as t:
        sortie = Path(t) / 'res.json'
        cmd = prefixe + ['-X', 'utf8', traduit(Path(__file__).resolve()), '--interne', f'--sortie={traduit(sortie)}']
        if sans_dll:
            cmd.append('--sans-dll')
        r = subprocess.run(cmd, env=env, cwd=str(RACINE), capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=timeout)
        if not sortie.exists():
            return {'python': '?', 'executable': str(exe), 'essais': [
                {'nom': 'démarrage', 'ok': False, 'bloque': '4551' in r.stderr or 'contrôle' in r.stderr,
                 'detail': (r.stderr or r.stdout)[-800:], 'secondes': 0}]}
        res = json.loads(sortie.read_text(encoding='utf-8'))
    res['dossier'] = str(d)
    res['date'] = time.strftime('%Y-%m-%d %H:%M:%S')
    return res


def main(args):
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], '1') for a in args if a.startswith('--'))
    if 'interne' in opts:
        res = interne('sans-dll' in opts)
        Path(opts['sortie']).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
        return 0
    res = verifie(opts.get('dossier', '.venv-arm64'), 'sans-dll' in opts, wsl='wsl' in opts)
    if res is None:
        print(f"Interpréteur introuvable : {dossier_projet(opts.get('dossier', '.venv-arm64'))}/interpreteur.txt")
        return 2
    affiche(res)
    if 'json' in opts:
        f = Path(opts['json'])
        anciens = json.loads(f.read_text(encoding='utf-8')) if f.exists() else []
        f.write_text(json.dumps(anciens + [res], ensure_ascii=False, indent=1), encoding='utf-8')
    ok = bon(res)
    print('TOUT PASSE' if ok else 'ÉCHEC : voir ci-dessus')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
