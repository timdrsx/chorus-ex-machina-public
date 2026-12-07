"""Chantier H : vitesse des modèles ONNX selon l'environnement (x64 émulé, ARM64 natif) et le fournisseur
d'onnxruntime (processeur, DirectML, QNN : NPU Hexagon ou GPU Adreno), à entrées identiques.

  python -X utf8 essais/acceleration.py capture [projet] [n]
        (.venv, lit un projet de appli/projets) : n phrases de longueurs variées, rendues par le chemin normal
        (chant.rend_phrase) ; les entrées du modèle acoustique et du vocodeur sont gardées dans
        livraisons/H/entrees.pkl.
  python -X utf8 essais/acceleration.py chrono NOM [--ep=cpu|dml|qnn|qnn-gpu] [--fils=0] [--tours=3]
                                                   [--modeles=acoustique,vocodeur,libre]
        (n'importe quel environnement : seuls numpy et onnxruntime sont importés) : temps de création des
        sessions et de chaque appel, sorties gardées dans livraisons/H/sorties_NOM.npz, temps dans
        livraisons/H/chrono.json (clé NOM). Le hasard des modèles (RandomNormalLike, RandomUniform) est fixé
        par ort.set_seed avant chaque session : deux environnements tirent la même suite (même bibliothèque
        standard), les sorties se comparent donc à l'arrondi près. « libre » : le vocodeur dont le hasard est
        en entrée (livraisons/03/modeles/vocoder_phase_libre.onnx, celui du vocodeur par morceaux).
  python -X utf8 essais/acceleration.py compare NOM1 NOM2
        écart des sorties : mel (log, écart absolu max et moyen), onde (erreur relative, écart log-mel en dB),
        comparé à l'écart entre deux tirages (hasard différent) du même environnement (« tirage »).
"""
import json
import os
import pickle
import platform
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

LIV = Path('livraisons/H')
ENTREES = LIV / 'entrees.pkl'
CHRONO = LIV / 'chrono.json'
VOIX = Path('outil/voix/albus')
ACOUSTIQUE = VOIX / 'files' / 'acoustic.onnx'
VOCODEUR = VOIX / 'tgm_hifigan' / 'tgm_hifigan_v110.onnx'
LIBRE = Path('livraisons/03/modeles/vocoder_phase_libre.onnx')
PHASES = '/generator/m_source/l_sin_gen/RandomUniform_output_0'
BRUIT = '/generator/m_source/l_sin_gen/RandomNormalLike_output_0'
HOP, SR = 512, 44100


def capture(ident='nom-du-projet', n=6):
    sys.path.insert(0, 'appli')
    from moteur import chant, projet
    P = projet.Projet(ident)
    tmap, taches = P.taches(1.0)
    cands = []
    for x in taches:
        for key, gap, ph in chant.phrases_ligne(x['evts'], x['syl'], tmap, x['p']):
            cands.append((ph[-1]['t1'] - ph[0]['t0'], x, gap, ph))
    cands.sort(key=lambda c: c[0])
    # longueurs variées : quantiles de la distribution des phrases de ce chant
    pris = [cands[min(len(cands) - 1, int(q * (len(cands) - 1)))] for q in np.linspace(0.1, 1.0, n)]
    out = []
    for duree, x, gap, ph in pris:
        bank = chant.Banque(x['banque'], x['style'])
        acs, vocs = [], []
        a0, v0 = bank.acoustic.run, bank.vocoder.run

        class Espion:
            def __init__(self, s, liste):
                self.s, self.liste = s, liste

            def run(self, noms, feed, options=None):
                self.liste.append({k: np.array(v) for k, v in feed.items()})
                return self.s.run(noms, feed, options)

            def __getattr__(self, k):
                return getattr(self.s, k)
        bank.acoustic, bank.vocoder = Espion(bank.acoustic, acs), Espion(bank.vocoder, vocs)
        chant.rend_phrase(bank, ph, gap, x['p'])
        trames = vocs[0]['mel'].shape[1]
        print(f"{x['nom']}: {duree:.1f} s, {trames} trames ({trames * HOP / SR:.1f} s rendues)", flush=True)
        out.append({'ligne': x['nom'], 'duree': duree, 'acoustique': acs[0], 'vocodeur': vocs[0]})
    LIV.mkdir(parents=True, exist_ok=True)
    ENTREES.write_bytes(pickle.dumps(out))
    print(f'{len(out)} phrases, {sum(o["vocodeur"]["mel"].shape[1] for o in out) * HOP / SR:.1f} s -> {ENTREES}')


PAGE_SCAN = Path('page.png')  # à remplir avec ses propres fichiers
PPOCR = Path('appli/outils/ppocr/latin_PP-OCRv5_rec_mobile.onnx')


def capture_ocr(page=PAGE_SCAN, bandes=40):
    """Entrées de PP-OCR comme ocr_paroles.ppocr_lignes : bandes horizontales d'une page de scan (hauteur 48,
    largeur multiple de 8)."""
    from PIL import Image
    im = Image.open(page).convert('RGB')
    w, h = im.size
    hb = max(40, h // bandes)
    out = []
    for k in range(bandes):
        b = im.crop((0, k * hb, w, min(h, (k + 1) * hb)))
        larg = max(16, int(round(b.size[0] * 48 / b.size[1])))
        larg += (-larg) % 8
        a = np.asarray(b.resize((larg, 48)), np.float32) / 255.0
        out.append({'x': ((a - 0.5) / 0.5).transpose(2, 0, 1)[None]})
    LIV.mkdir(parents=True, exist_ok=True)
    (LIV / 'entrees_ocr.pkl').write_bytes(pickle.dumps(out))
    print(f'{len(out)} bandes {out[0]["x"].shape} -> {LIV / "entrees_ocr.pkl"}')


def outils_omr(page=PAGE_SCAN, homr='appli/outils/homr/Scripts/homr.exe', audiveris=None):
    """Temps de homr sur une page et d'Audiveris sur la même page (pdf d'une page), dans un dossier temporaire."""
    import shutil
    import subprocess
    import tempfile
    t = Path(tempfile.mkdtemp(prefix='chorus_h_'))
    shutil.copy(page, t / 'page.png')
    t0 = time.perf_counter()
    subprocess.run([str(Path(homr).resolve()), str(t / 'page.png')], capture_output=True, env={**os.environ, 'PYTHONUTF8': '1'})
    th = time.perf_counter() - t0
    print(f'homr : {th:.1f} s, sortie {(t / "page.musicxml").exists()}', flush=True)
    audiveris = audiveris or next(Path('appli/outils/audiveris').glob('*/Audiveris.exe'))
    from PIL import Image
    Image.open(page).convert('L').save(t / 'page.pdf', resolution=300)
    t0 = time.perf_counter()
    subprocess.run([str(Path(audiveris).resolve()), '-batch', '-export', '-output', str(t / 'aud'), '--', str(t / 'page.pdf')],
                   capture_output=True)
    ta = time.perf_counter() - t0
    print(f'Audiveris : {ta:.1f} s, sortie {sorted(p.name for p in (t / "aud").rglob("*.mxl"))}', flush=True)
    tout = json.loads(CHRONO.read_text(encoding='utf-8')) if CHRONO.exists() else {}
    tout.setdefault('omr', []).append({'quand': time.strftime('%Y-%m-%d %H:%M:%S'), 'homr_s': round(th, 1),
                                       'audiveris_s': round(ta, 1), 'page': str(page)})
    CHRONO.write_text(json.dumps(tout, ensure_ascii=False, indent=1), encoding='utf-8')
    shutil.rmtree(t, ignore_errors=True)


_QNN = []


def appareil_qnn(type_):
    """Appareil QNN (NPU ou GPU) du paquet onnxruntime-qnn (fournisseur « plugin » enregistré une fois)."""
    if not _QNN:
        import onnxruntime_qnn
        ort.register_execution_provider_library('QNNExecutionProvider', onnxruntime_qnn.get_library_path())
        _QNN.append(1)
    return next(d for d in ort.get_ep_devices() if d.ep_name == 'QNNExecutionProvider' and d.device.type == type_)


def nouvelle_session(chemin, ep, fils):
    """ep : cpu, dml (DirectML), qnn (NPU Hexagon, calcul en float16), qnn-gpu (GPU Adreno)."""
    so = ort.SessionOptions()
    so.intra_op_num_threads = fils
    if ep == 'cpu':
        return ort.InferenceSession(str(chemin), so, providers=['CPUExecutionProvider'])
    if ep == 'dml':
        so.enable_mem_pattern = False
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        return ort.InferenceSession(str(chemin), so, providers=['DmlExecutionProvider', 'CPUExecutionProvider'])
    if ep in ('qnn', 'qnn-gpu'):
        dev = appareil_qnn(ort.OrtHardwareDeviceType.NPU if ep == 'qnn' else ort.OrtHardwareDeviceType.GPU)
        opts = {'htp_performance_mode': 'burst', 'enable_htp_fp16_precision': '1'} if ep == 'qnn' else {}
        so.add_provider_for_devices([dev], opts)
        return ort.InferenceSession(str(chemin), so)
    raise ValueError(ep)


def bruit_libre(trames, k):
    r = np.random.default_rng((12345, k))
    ph = r.random((1, 1, 9), dtype=np.float32)
    ph[0, 0, 0] = 0
    return ph, r.standard_normal((1, trames * HOP, 9), dtype=np.float32)


def chrono(nom, ep='cpu', fils=0, tours=3, modeles=('acoustique', 'vocodeur'), graine=1, phrases=None):
    entrees = pickle.loads(ENTREES.read_bytes())
    if phrases:  # « a:b » : seulement ces phrases (les plus courtes d'abord)
        a, b = (int(x) if x else None for x in phrases.split(':'))
        entrees = entrees[a:b]
    ocr = pickle.loads((LIV / 'entrees_ocr.pkl').read_bytes()) if 'ppocr' in modeles else None
    res = {'env': f'{platform.python_version()} {"ARM64" if "ARM64" in sys.version else "x64"}',
           'python': sys.version, 'ort': ort.__version__, 'ep': ep, 'fils': fils, 'phrases': phrases,
           'modeles': {}}
    sorties = {}
    secondes = sum(o['vocodeur']['mel'].shape[1] for o in entrees) * HOP / SR
    for m in modeles:
        chemin = {'acoustique': ACOUSTIQUE, 'vocodeur': VOCODEUR, 'libre': LIBRE, 'ppocr': PPOCR}[m]
        ort.set_seed(graine)
        t = time.perf_counter()
        s = nouvelle_session(chemin, ep, fils)
        creation = time.perf_counter() - t
        noms = {i.name for i in s.get_inputs()}
        appels, cpu = [], []
        for tour in range(tours):
            t_tour = []
            c0 = time.process_time()
            for k, o in enumerate(ocr if m == 'ppocr' else entrees):
                if m == 'ppocr':
                    feed, sortie = o, s.get_outputs()[0].name
                elif m == 'acoustique':
                    feed = {a: b for a, b in o['acoustique'].items() if a in noms}
                    sortie = 'mel'
                else:
                    feed = {'mel': o['vocodeur']['mel'], 'f0': o['vocodeur']['f0']}
                    sortie = 'waveform'
                    if m == 'libre':
                        feed[PHASES], feed[BRUIT] = bruit_libre(feed['mel'].shape[1], k)
                t = time.perf_counter()
                y = s.run([sortie], feed)[0]
                t_tour.append(time.perf_counter() - t)
                if tour == 0:
                    sorties[f'{m}_{k}'] = y
            appels.append(t_tour)
            cpu.append(time.process_time() - c0)
        # le premier tour paie les compilations à la volée ; on garde le meilleur des tours suivants
        suite = [sum(a) for a in appels[1:]] or [sum(appels[0])]
        res['modeles'][m] = {'creation_s': round(creation, 2), 'premier_tour_s': round(sum(appels[0]), 2),
                             'tour_s': round(min(suite), 2), 'cpu_tours_s': [round(c, 2) for c in cpu], 'tours_s': [round(sum(a), 2) for a in appels],
                             'par_seconde_de_chant': None if m == 'ppocr' else round(min(suite) / secondes, 3),
                             'fournisseurs': s.get_providers()}
        print(f"{nom} {m}: création {creation:.1f} s, 1er tour {sum(appels[0]):.1f} s, meilleur tour "
              f"{min(suite):.1f} s, temps processeur {' '.join(f'{c:.1f}' for c in cpu)} s, {s.get_providers()}",
              flush=True)
        del s
    LIV.mkdir(parents=True, exist_ok=True)
    np.savez(LIV / f'sorties_{nom}.npz', **sorties)
    tout = json.loads(CHRONO.read_text(encoding='utf-8')) if CHRONO.exists() else {}
    res['quand'] = time.strftime('%Y-%m-%d %H:%M:%S')
    tout[nom] = res
    CHRONO.write_text(json.dumps(tout, ensure_ascii=False, indent=1), encoding='utf-8')


def _rend_mesure(job):
    """projet._rend_phrase, et le temps processeur cumulé du processus de calcul noté dans livraisons/H/cpu/."""
    sys.path.insert(0, 'appli')
    from moteur import projet
    # sous Linux (WSL), les processus de calcul naissent par fork et héritent du remplacement de projet._rend_phrase
    # par _rend_graine / _rend_mesure : l'original est gardé à part (sous Windows, spawn repart d'un module neuf)
    r = getattr(projet, '_rend_phrase_original', projet._rend_phrase)(job)
    d = LIV / 'cpu'
    d.mkdir(parents=True, exist_ok=True)
    (d / f'{os.getpid()}.txt').write_text(f'{time.process_time():.3f}')
    return r


def _rend_graine(job):
    """Comme _rend_mesure, mais le hasard des modèles est fixé par phrase (graine tirée du contenu de la phrase,
    sessions neuves à chaque phrase) : le rendu ne dépend plus du processus ni de l'ordre, et deux environnements
    se comparent phrase à phrase (preuve du chantier H)."""
    import zlib
    sys.path.insert(0, 'appli')
    from moteur import chant, projet
    graine = zlib.crc32(repr(job).encode()) + int(os.environ.get('CHORUS_H_TIRAGE', 0))
    ort.set_seed(graine)
    np.random.seed(graine % 2 ** 32)  # bruit du vocodeur par morceaux (chant.VocodeurParMorceaux)
    chant._SESSIONS.clear()
    projet._BANQUES.clear()
    return _rend_mesure(job)


def synthese(nom, ident='nom-du-projet', processus=6, fils=1, lignes=None,
             graine=False, garde=False, externe=False):
    """Synthèse de bout en bout d'un projet par projet.synthese (le chemin de l'appli), organisation imposée
    (processus × fils), puis contrôle de justesse de chaque ligne (controle_chant.controle_ligne). Le fournisseur
    suit CHORUS_ACCELERATEUR (accelerateur.py). lignes : seulement les n premières lignes. graine : hasard fixé
    par phrase (_rend_graine) ; garde : audio de chaque ligne dans livraisons/H/audio_NOM.npz."""
    sys.path.insert(0, 'appli')
    sys.path.insert(0, 'essais')
    from moteur import accelerateur, chant, projet
    import controle_chant as cc
    if os.environ.get('CHORUS_H_RACINE'):  # projets d'un autre dossier (controle_chant base --racine=)
        projet.RACINE = Path(os.environ['CHORUS_H_RACINE']).resolve()
    P = projet.Projet(ident)
    tmap, taches = P.taches(1.0)
    if lignes:
        taches = taches[:lignes]
    import shutil
    shutil.rmtree(LIV / 'cpu', ignore_errors=True)
    if externe:  # chemin de l'appli tel quel : relais vers le Python ARM64 (synthese_externe), organisation par défaut
        processus, fils = projet.organisation()
    else:
        projet.organisation = lambda coeurs=None: (processus, fils)
        projet._rend_phrase_original = projet._rend_phrase
        projet._rend_phrase = _rend_graine if graine else _rend_mesure
        os.environ['CHORUS_SYNTHESE_EXTERNE'] = '0'  # dans cet interpréteur-ci
    t0 = time.perf_counter()
    out = projet.synthese(taches, tmap)
    mur = time.perf_counter() - t0
    cpu = sum(float(f.read_text()) for f in (LIV / 'cpu').glob('*.txt')) if not externe else None
    jugees = justes = 0
    par_ligne = {}
    for x in taches:
        r = cc.controle_ligne(out[x['nom']][1], x['evts'], tmap, x['p']['transpose'])
        jugees, justes = jugees + r['jugees'], justes + r['justes']
        par_ligne[x['nom']] = [r['justes'], r['jugees']]
    if garde:
        np.savez_compressed(LIV / f'audio_{nom}.npz', **{f'l{i}': out[x['nom']][1] for i, x in enumerate(taches)})
    duree = sum(len(a) for _, a in out.values()) / chant.SR
    res = {'nom': nom, 'quand': time.strftime('%Y-%m-%d %H:%M:%S'), 'env': 'ARM64' if 'ARM64' in sys.version else 'x64',
           'ort': ort.__version__, 'carte': accelerateur.carte() and ','.join(accelerateur.modeles()), 'processus': processus, 'fils': fils,
           'lignes': len(taches), 'secondes_audio': round(duree, 1), 'mur_s': round(mur, 1),
           'cpu_calcul_s': cpu and round(cpu, 1),
           'justes': justes, 'jugees': jugees, 'graine': graine, 'externe': externe,
           'par_ligne': par_ligne}
    print(json.dumps(res, ensure_ascii=False), flush=True)
    tout = json.loads(CHRONO.read_text(encoding='utf-8')) if CHRONO.exists() else {}
    tout.setdefault('synthese', []).append(res)
    CHRONO.write_text(json.dumps(tout, ensure_ascii=False, indent=1), encoding='utf-8')


def compare_audio(a, b):
    """Écart entre les audios de deux synthèses gardées (--garde) : onde (écart max, erreur relative), log-mel."""
    A, B = np.load(LIV / f'audio_{a}.npz'), np.load(LIV / f'audio_{b}.npz')
    for k in sorted(A.files, key=lambda k: int(k[1:])):
        x, y = A[k].astype(np.float64), B[k].astype(np.float64)
        rel = np.linalg.norm(x - y) / max(1e-12, np.linalg.norm(x))
        lx, ly = logmel(x[::1]), logmel(y)
        chante = lx.max(axis=1) > lx.max() - 60
        print(f'ligne {k}: onde écart max {np.abs(x - y).max():.2e}, erreur relative {rel:.2e}, '
              f'log-mel {np.abs(lx - ly)[chante].mean():.4f} dB')


def logmel(w, n_fft=2048, hop=512, n_mels=80):
    """Spectre log-mel simple (numpy seul) pour comparer deux ondes."""
    w = np.asarray(w, np.float64).ravel()
    if len(w) < n_fft:
        w = np.pad(w, (0, n_fft - len(w)))
    trames = np.lib.stride_tricks.sliding_window_view(w, n_fft)[::hop] * np.hanning(n_fft)
    spec = np.abs(np.fft.rfft(trames, axis=1)) ** 2
    f = np.fft.rfftfreq(n_fft, 1 / SR)
    mel = lambda x: 2595 * np.log10(1 + x / 700)  # noqa: E731
    bords = np.interp(np.linspace(mel(40), mel(16000), n_mels + 2), mel(f), f)
    fb = np.zeros((n_mels, len(f)))
    for i in range(n_mels):
        a, b, c = bords[i:i + 3]
        fb[i] = np.clip(np.minimum((f - a) / (b - a), (c - f) / (c - b)), 0, None)
    return 10 * np.log10(spec @ fb.T + 1e-10)


def compare(a, b):
    A, B = np.load(LIV / f'sorties_{a}.npz'), np.load(LIV / f'sorties_{b}.npz')
    for m in ('acoustique', 'vocodeur', 'libre', 'ppocr'):
        cles = sorted(k for k in A.files if k.startswith(m + '_') and k in B.files)
        if not cles:
            continue
        lignes = []
        for k in cles:
            x, y = A[k].astype(np.float64), B[k].astype(np.float64)
            n = min(x.shape[-1], y.shape[-1]) if m != 'acoustique' else None
            if m in ('acoustique', 'ppocr'):
                lignes.append((np.abs(x - y).max(), np.abs(x - y).mean(), None))
            else:
                x, y = x[..., :n], y[..., :n]
                rel = np.linalg.norm(x - y) / max(1e-12, np.linalg.norm(x))
                lx, ly = logmel(x), logmel(y)
                chante = lx.max(axis=1) > lx.max() - 60
                lignes.append((np.abs(x - y).max(), rel, float(np.abs(lx - ly)[chante].mean())))
        if m == 'ppocr':
            arg = np.mean([np.array_equal(A[k].argmax(-1), B[k].argmax(-1)) for k in cles])
            print(f'{m}: probabilités, écart max {max(l[0] for l in lignes):.2e}, bandes au même décodage glouton '
                  f'{arg:.1%}')
        elif m == 'acoustique':
            print(f'{m}: mel log, écart max {max(l[0] for l in lignes):.2e}, moyen '
                  f'{np.mean([l[1] for l in lignes]):.2e}')
        else:
            print(f'{m}: onde écart max {max(l[0] for l in lignes):.2e}, erreur relative max '
                  f'{max(l[1] for l in lignes):.2e}, log-mel moyen {np.mean([l[2] for l in lignes]):.3f} dB '
                  f'(max {max(l[2] for l in lignes):.3f})')


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    if args[0] == 'capture':
        capture(*args[1:2], *([int(args[2])] if len(args) > 2 else []))
    elif args[0] == 'capture_ocr':
        capture_ocr()
    elif args[0] == 'omr':
        outils_omr()
    elif args[0] == 'synthese':
        synthese(args[1], opts.get('projet', 'nom-du-projet'),
                 int(opts.get('processus', 6)), int(opts.get('fils', 1)), int(opts.get('lignes', 0)) or None,
                 '--graine' in sys.argv, '--garde' in sys.argv, '--externe' in sys.argv)
    elif args[0] == 'audio':
        compare_audio(args[1], args[2])
    elif args[0] == 'chrono':
        chrono(args[1], opts.get('ep', 'cpu'), int(opts.get('fils', 0)), int(opts.get('tours', 3)),
               tuple(opts.get('modeles', 'acoustique,vocodeur').split(',')), int(opts.get('graine', 1)), opts.get('phrases'))
    elif args[0] == 'compare':
        compare(args[1], args[2])
