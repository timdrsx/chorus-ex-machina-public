"""Synthèse DiffSinger sur la carte graphique (onnxruntime-directml, .venv-03) pour le contrôle de justesse :
validation contre le rendu processeur, avant de s'en servir.

  python -X utf8 essais/gpu_chant.py valide N        N chants du réglage déjà contrôlés (rendu processeur) :
        chaque ligne est rechantée sur la carte et contrôlée ; comparée au résultat processeur (notes justes,
        défauts) et à l'audio processeur (distance log-mel), avec la variation naturelle entre deux rendus
        processeur ; temps par chant, mémoire de la carte.
  python -X utf8 essais/gpu_chant.py longues K       les K plus longues phrases des chants contrôlés : vocodeur
        carte contre processeur sur le même mel (au-delà de 4 096 trames), modèle acoustique carte contre
        processeur.
  python -X utf8 essais/gpu_chant.py memoire [5 20] [--morceaux]   essai mémoire sur la carte : une phrase du
        réglage par durée (s) ; pics de mémoire vive et de la carte, charge de la carte (Sonde).
  python -X utf8 essais/gpu_chant.py morceaux [500 1000 ...] [--carte]   vocodeur par morceaux à phase reprise
        contre vocodeur entier (même mel, même hasard), phrases de longueur croissante (trames), mémoire surveillée ;
        livraisons/03/vocodeur_morceaux.json.
  python -X utf8 essais/gpu_chant.py longues_carte [60 120 240]   longues phrases sur la carte (vocodeur par
        morceaux) contre deux rendus processeur : justesse des notes, distance log-mel, mémoire ; garde-fous.
  python -X utf8 essais/gpu_chant.py bruit   deux sessions neuves d'un même processus : premier tirage identique ?
  python -X utf8 essais/gpu_chant.py sains_bruit [f.json]   pistes saines de la validation contre la référence :
        bruit différent (distance mel ~1) ou même bruit (~0,02) ?
  python -X utf8 essais/gpu_chant.py voilees_vocodeur [N] [--processeur]   notes graves voilées : vocodeur
        d'origine contre vocodeur par morceaux sur le même mel (N phrases du réglage).
  python -X utf8 essais/gpu_chant.py voilee [N] [--carte]   la note voilée de « Vous qui avez soif » (basse midi 42)
        rechantée N fois avec sa phrase : est-elle voilée à chaque tirage ? livraisons/03/voilee.json.
Rien ne change dans appli/ : la carte est choisie ici, au moment de créer les sessions onnxruntime.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np  # noqa: E402
from scipy.signal import resample_poly  # noqa: E402

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant  # noqa: E402
import controle_chant as cc  # noqa: E402
import controle_paroles as cp  # noqa: E402
import oreille_chant as oc  # noqa: E402
import jeux  # noqa: E402
from vocodeur_morceaux import (BRUIT, PHASES, VOCODEUR_LIBRE, VocodeurPhaseReprise, phases_depart,  # noqa: E402,F401
                                vocodeur_libre, vocodeur_phase64, vocodeur_phase_reprise)
import vocodeur_morceaux  # noqa: E402

_SESSION = chant.ort.InferenceSession


def carte(oui=True, morceaux=False):
    """Les sessions créées ensuite tournent sur la carte (DirectML) si oui, sinon sur le processeur, sans la
    réserve de mémoire d'onnxruntime (comme controle_chant). morceaux : chaque chant.Banque créée ensuite prend le
    vocodeur par morceaux à phase reprise (vocodeur_phase_reprise)."""
    cc._sans_reserve_memoire()
    ort = chant.ort
    vocodeur_morceaux.partout(morceaux)

    def session(chemin, so=None, providers=None, **kw):
        so = so or ort.SessionOptions()
        if oui:
            so.enable_mem_pattern = False  # exigé par DirectML
            so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
            return _SESSION(chemin, so, providers=['DmlExecutionProvider', 'CPUExecutionProvider'], **kw)
        return _SESSION(chemin, so, providers=['CPUExecutionProvider'], **kw)
    ort.InferenceSession = session


def memoire_carte_mo():
    out = subprocess.run(['powershell', '-NoProfile', '-Command',
                          "(Get-Counter '\\GPU Adapter Memory(*)\\Dedicated Usage').CounterSamples | "
                          "ForEach-Object { $_.CookedValue }"], capture_output=True, text=True).stdout
    vals = [float(x) for x in out.split() if x.replace('.', '').isdigit()]
    return int(max(vals) / 2 ** 20) if vals else None


def memoire_processus_mo():
    """(mémoire privée engagée, mémoire vive occupée) de ce processus, en Mo (Windows)."""
    import ctypes
    from ctypes import wintypes

    class Compteurs(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
            (n, ctypes.c_size_t) for n in ('PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage',
                                           'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
                                           'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage',
                                           'PrivateUsage')]
    c = Compteurs()
    c.cb = ctypes.sizeof(c)
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]
    k32.K32GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.PrivateUsage // 2 ** 20, c.WorkingSetSize // 2 ** 20


class Sonde:
    """Relevés pendant un calcul, toutes les secondes : mémoire de ce processus (privée, vive), mémoire de la carte
    prise par ce processus (dédiée, partagée) et charge des moteurs de la carte pour ce processus (somme, %).
    À lancer après la création des sessions sur la carte (les compteurs du processus n'existent qu'ensuite).
    limite_mo : s'il prend plus que cette mémoire privée depuis le départ de la sonde, le processus s'arrête
    lui-même (essais sur les longues phrases) ; de même au-delà de limite_carte_mo de mémoire de la carte (dédiée +
    partagée) prise par le processus."""

    def __init__(self, sur_carte=True, limite_mo=None, limite_carte_mo=None):
        import threading
        self.carte, self.proc, self.fin, self.p, self.limite_mo = [], [], False, None, limite_mo
        self.limite_carte_mo = limite_carte_mo
        self.base_mo = memoire_processus_mo()[0]
        threading.Thread(target=self._proc, daemon=True).start()
        if not sur_carte:
            return
        pid = os.getpid()
        ps = ("$p = '\\GPU Process Memory(pid_{0}_*)\\Dedicated Usage', '\\GPU Process Memory(pid_{0}_*)\\Shared Usage', "
              "'\\GPU Engine(pid_{0}_*)\\Utilization Percentage'; "
              "Get-Counter -Counter $p -SampleInterval 1 -Continuous -ErrorAction SilentlyContinue | ForEach-Object {{ "
              "$d = 0; $s = 0; $u = 0; foreach ($x in $_.CounterSamples) {{ "
              "if ($x.Path -like '*dedicated usage') {{ $d += $x.CookedValue }} "
              "elseif ($x.Path -like '*shared usage') {{ $s += $x.CookedValue }} else {{ $u += $x.CookedValue }} }}; "
              "[Console]::WriteLine(\"$d $s $u\"); [Console]::Out.Flush() }}").format(pid)
        self.p = subprocess.Popen(['powershell', '-NoProfile', '-Command', ps], stdout=subprocess.PIPE, text=True)
        threading.Thread(target=self._lit, daemon=True).start()

    def _lit(self):
        for ligne in self.p.stdout:
            try:
                d, s, u = (float(x.replace(',', '.')) for x in ligne.split())
                self.carte.append((time.time(), d / 2 ** 20, s / 2 ** 20, u))
            except ValueError:
                continue
            if self.limite_carte_mo and (d + s) / 2 ** 20 > self.limite_carte_mo:  # garde-fou de la carte
                print(f'mémoire de la carte {(d + s) / 2 ** 20:.0f} Mo > {self.limite_carte_mo} Mo : arrêt', flush=True)
                os._exit(3)

    def _proc(self):
        while not self.fin:
            self.proc.append((time.time(), *memoire_processus_mo()))
            if self.limite_mo and self.proc[-1][1] - self.base_mo > self.limite_mo:  # garde-fou : on s'arrête
                print(f'mémoire privée {self.proc[-1][1]} Mo (départ {self.base_mo} Mo) : plus de {self.limite_mo} Mo '
                      f'pris, arrêt', flush=True)
                os._exit(3)
            time.sleep(0.2)

    def resume(self, t0, t1):
        """Pics (et charge moyenne de la carte) entre t0 et t1."""
        pr = [x for x in self.proc if t0 <= x[0] <= t1]
        ca = [x for x in self.carte if t0 <= x[0] <= t1 + 1]
        return {'privee_max_mo': max((x[1] for x in pr), default=None),
                'vive_max_mo': max((x[2] for x in pr), default=None),
                'carte_dediee_max_mo': round(max((x[1] for x in ca), default=0)),
                'carte_partagee_max_mo': round(max((x[2] for x in ca), default=0)),
                'charge_carte_moy': round(float(np.mean([x[3] for x in ca])), 1) if ca else None,
                'charge_carte_max': round(max((x[3] for x in ca), default=0), 1)}

    def arrete(self):
        self.fin = True
        if self.p:
            self.p.kill()


def _phrases_du_reglage():
    """(durée, chant, tâche, gap, notes) de toutes les phrases des chants contrôlés du réglage."""
    chants = json.loads(Path('livraisons/03/controle_chant.json').read_text(encoding='utf-8'))
    for f, r in chants.items():
        if not r.get('lignes') or jeux.jeu(f) != 'reglage':
            continue
        P = cp._projet(r['projet'], cp.RACINE_BASE)
        tmap, taches = P.taches(1.0)
        for x in taches:
            for gap, notes in chant.phrases(x['evts'], tmap, x['p']['transpose'], x['syl']):
                yield notes[-1]['t1'] - notes[0]['t0'], f, x, gap, notes


def memoire(durees=(5, 20), fils=2, morceaux=False):
    """Essai mémoire sur la carte : une phrase du réglage par durée visée (la plus proche), rendue sur la carte ;
    pics de mémoire vive et de la carte, charge de la carte. morceaux : vocodeur par morceaux (phase reprise)."""
    cand = list(_phrases_du_reglage())
    pris = [min(cand, key=lambda c: abs(c[0] - d)) for d in durees]
    print('avant chargement :', memoire_processus_mo(), 'Mo (privée, vive)', flush=True)
    carte(True)
    banques = {}
    sonde = None
    for duree, f, x, gap, notes in pris:
        cle = (x['banque'], x['style'])
        if cle not in banques:
            banques.clear()
            banques[cle] = chant.Banque(*cle, fils)
            if morceaux:
                vocodeur_phase_reprise(banques[cle])
        b = banques[cle]
        if sonde is None:
            b.vocoder.run(['waveform'], {'mel': np.zeros((1, 10, 128), np.float32),
                                         'f0': np.full((1, 10), 200, np.float32)})  # crée le contexte de la carte
            sonde = Sonde()
            time.sleep(4)
            print('banque chargée :', sonde.resume(time.time() - 3, time.time()), flush=True)
        t0 = time.time()
        _, wav = chant.rend_phrase(b, notes, gap, x['p'])
        t1 = time.time()
        time.sleep(2)
        print(f'phrase de {duree:.1f} s ({Path(f).name}, {x["nom"]}) : {t1 - t0:.1f} s de calcul ; '
              f'{sonde.resume(t0, t1)}', flush=True)
    sonde.arrete()


def distance_mel(a16, b16):
    """Écart moyen des log-mel (même découpe que l'oreille) sur les trames où l'un des deux chante."""
    n = min(len(a16), len(b16))
    a, b = a16[:n].astype(np.float32) / 32767, b16[:n].astype(np.float32) / 32767
    ma, mb = oc.traits_mel(a)[:, :80], oc.traits_mel(b)[:, :80]  # (moyenne retirée : pas d'effet de volume)
    ea = np.sqrt(np.convolve(a ** 2, np.ones(320) / 320, 'same'))[::320][:len(ma)]
    eb = np.sqrt(np.convolve(b ** 2, np.ones(320) / 320, 'same'))[::320][:len(mb)]
    k = (ea > 1e-3) | (eb > 1e-3)
    return float(np.mean(np.abs(ma[k] - mb[k]))) if k.any() else 0.0


def a16_de(audio):
    return (np.clip(resample_poly(audio.astype(np.float64), 160, 441), -1, 1) * 32767).astype(np.int16)


def valide(n, fils=2, sortie='livraisons/03/gpu_validation.json', max_phrase=40.0):
    chants = json.loads(Path('livraisons/03/controle_chant.json').read_text(encoding='utf-8'))
    pris = []
    for f, r in chants.items():
        if len(pris) >= n or not r.get('lignes') or jeux.jeu(f) != 'reglage':
            continue
        P = cp._projet(r['projet'], cp.RACINE_BASE)
        tmap, taches = P.taches(1.0)
        plus_longue = max((nts[-1]['t1'] - nts[0]['t0'] for x in taches
                           for _, nts in chant.phrases(x['evts'], tmap, x['p']['transpose'], x['syl'])), default=0)
        if plus_longue <= max_phrase:  # les longues phrases sont jugées à part (gpu_chant.py longues)
            pris.append((f, r))
    res = {}
    mem0 = memoire_carte_mo()
    for f, r in pris:
        P = cp._projet(r['projet'], cp.RACINE_BASE)
        tmap, taches = P.taches(1.0)
        out = {'lignes': {}, 'secondes_processeur': r.get('secondes')}
        t0 = time.time()
        mem_max = 0
        groupes = {}
        for x in taches:
            groupes.setdefault((x['banque'], x['style']), []).append(x)
        for (banque, style), ts in groupes.items():
            carte(True)
            bank = chant.Banque(banque, style, fils)
            cache = {}
            for x in ts:
                if x['nom'] not in r['lignes']:
                    continue
                audio = chant.rend_ligne(bank, x['evts'], x['syl'], tmap, x['p'], cache)
                mem_max = max(mem_max, memoire_carte_mo() or 0)
                c = cc.controle_ligne(audio, x['evts'], tmap, x['p']['transpose'])
                ref = r['lignes'][x['nom']]
                stem = P.dir / 'stems16' / f"{x['cle']}.npy"
                d = distance_mel(a16_de(audio), np.load(stem)) if stem.exists() else None
                out['lignes'][x['nom']] = {
                    'justes': [ref['justes'], c['justes']], 'jugees': [ref['jugees'], c['jugees']],
                    'defauts': [sorted(d_['type'] for d_ in ref['defauts']), sorted(d_['type'] for d_ in c['defauts'])],
                    'distance_mel_carte_processeur': d}
        out['secondes_carte'] = round(time.time() - t0)
        out['memoire_carte_mo'] = [mem0, mem_max]
        # variation naturelle : la première ligne rechantée sur le processeur
        x = next((t for t in taches if t['nom'] in r['lignes'] and (P.dir / 'stems16' / f"{t['cle']}.npy").exists()),
                 None)
        if x is None:  # aucune ligne n'a gardé son audio de référence (clés changées par paroles.py)
            continue
        carte(False)
        t1 = time.time()
        audio = chant.rend_ligne(chant.Banque(x['banque'], x['style'], fils), x['evts'], x['syl'], tmap, x['p'])
        stem = P.dir / 'stems16' / f"{x['cle']}.npy"
        out['variation_naturelle'] = {'ligne': x['nom'], 'secondes_processeur': round(time.time() - t1),
                                      'distance_mel_processeur_processeur':
                                          distance_mel(a16_de(audio), np.load(stem)) if stem.exists() else None}
        res[f] = out
        same = all(v['justes'][0] == v['justes'][1] and v['defauts'][0] == v['defauts'][1]
                   for v in out['lignes'].values())
        dists = [v['distance_mel_carte_processeur'] for v in out['lignes'].values()
                 if v['distance_mel_carte_processeur'] is not None]
        print(f"{Path(f).name}: justesse identique {same} ; mel carte/proc {np.mean(dists) if dists else -1:.3f} "
              f"(proc/proc {out['variation_naturelle']['distance_mel_processeur_processeur']:.3f}) ; "
              f"carte {out['secondes_carte']} s (processeur {out['secondes_processeur']} s, une ligne "
              f"{out['variation_naturelle']['secondes_processeur']} s) ; mémoire carte {mem0} -> {mem_max} Mo",
              flush=True)
        Path(sortie).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')


def longues(k, fils=2):
    """Les k plus longues phrases des chants contrôlés du réglage : vocodeur et acoustique, carte contre
    processeur."""
    chants = json.loads(Path('livraisons/03/controle_chant.json').read_text(encoding='utf-8'))
    cand = []
    for f, r in chants.items():
        if not r.get('lignes') or jeux.jeu(f) != 'reglage':
            continue
        P = cp._projet(r['projet'], cp.RACINE_BASE)
        tmap, taches = P.taches(1.0)
        for x in taches:
            for gap, notes in chant.phrases(x['evts'], tmap, x['p']['transpose'], x['syl']):
                cand.append((notes[-1]['t1'] - notes[0]['t0'], f, x, gap, notes))
    cand.sort(key=lambda c: -c[0])
    # les k plus longues (carte seule pour l'acoustique : trop longues pour le processeur bridé) et k phrases de
    # 20 à 40 s (acoustique carte contre deux rendus processeur)
    moyennes = [c for c in cand if 20 <= c[0] <= 40][:k]
    banques = {}
    for duree, f, x, gap, notes in cand[:k] + moyennes:
        cle = (x['banque'], x['style'])
        if cle not in banques:  # une banque processeur et une carte à la fois (≈ 1 Go chacune)
            banques.clear()
            carte(False)
            bp = chant.Banque(*cle, fils)
            carte(True)
            banques[cle] = (bp, chant.Banque(*cle, fils))
        bp, bg = banques[cle]
        print(f'{Path(f).name} {x["nom"]} : phrase de {duree:.1f} s', flush=True)
        # même entrée pour les deux : on capte le mel du rendu processeur
        mels = {}
        rendus = (('carte', bg),) if duree > 60 else (('proc', bp), ('proc2', bp), ('carte', bg))
        temps = {}
        for nom, b in rendus:
            run = b.acoustic.run

            def capte(names, feed, run=run, nom=nom):
                o = run(names, feed)
                mels[nom] = o[0]
                mels['f0'] = feed['f0']
                return o
            b.acoustic.run = capte
            t0 = time.time()
            chant.rend_phrase(b, notes, gap, x['p'])
            temps[nom] = round(time.time() - t0, 1)
            b.acoustic.run = run
        mem = memoire_carte_mo()
        f0, mel = mels['f0'], mels.get('proc', mels['carte'])
        w_p = bp.vocoder.run(['waveform'], {'mel': mel, 'f0': f0})[0][0]
        w_g = bg.vocoder.run(['waveform'], {'mel': mel, 'f0': f0})[0][0]
        n = mel.shape[1]
        err = np.abs(w_p - w_g)
        ac = ''
        if 'proc' in mels:
            ac = (f" ; acoustique carte/proc {np.mean(np.abs(mels['carte'] - mels['proc'])):.4f} "
                  f"(proc/proc {np.mean(np.abs(mels['proc2'] - mels['proc'])):.4f})")
        print(f"   {n} trames ; temps {temps} ; mémoire carte {mem} Mo ; vocodeur carte/proc sur le même mel : écart "
              f"max {err.max():.4f}, moyen {err.mean():.6f} (signal moyen {np.abs(w_p).mean():.4f}), après 4096 trames "
              f"{err[4096 * chant.HOP:].mean() if n > 4096 else 0:.6f}{ac}", flush=True)


def morceaux(trames=(500, 1000, 2000, 3000, 4000), fils=2, taille=1024, marge=32, sur_carte=False,
             sortie='livraisons/03/vocodeur_morceaux.json', entier_max=4100, limite_mo=4000, limite_carte_mo=2300):
    """Vocodeur par morceaux à phase reprise contre vocodeur entier, même mel et même hasard, sur une phrase du
    réglage par longueur visée (en trames, la plus proche). Étalon : deux vocodeurs entiers de hasards différents.
    Écart relatif (somme |a - b| / somme |b|, comme le chantier 04), écart max, distance log-mel ; mémoire de ce
    processus (pic) pour chaque calcul. Au-delà de entier_max trames,
    seul le vocodeur par morceaux est calculé (le vocodeur entier y prend plusieurs Go). Étalon exact : le vocodeur
    entier dont la phase est cumulée en float64 (vocodeur_phase64), même hasard ; relatif_entier_f64 et
    relatif_morceaux_f64 disent lequel des deux s'en écarte le plus. Au-delà de limite_mo de
    mémoire privée, le processus s'arrête lui-même. Les résultats s'ajoutent à ceux du fichier de sortie."""
    cand = list(_phrases_du_reglage())
    carte(sur_carte)
    sonde = None  # créée après la première banque : les compteurs de la carte du processus n'existent qu'ensuite
    res = json.loads(Path(sortie).read_text(encoding='utf-8')) if Path(sortie).exists() else []
    banques, v64 = {}, None
    for cible in trames:
        duree, f, x, gap, notes = min(cand, key=lambda c: abs(c[0] * chant.FPS - cible))
        cle = (x['banque'], x['style'])
        if cle not in banques:
            banques.clear()
            banques[cle] = vocodeur_phase_reprise(chant.Banque(*cle, fils), taille, marge)
        b = banques[cle]
        if sonde is None:
            b.vocoder.run(None, {'mel': np.zeros((1, 10, 128), np.float32), 'f0': np.full((1, 10), 200, np.float32)})
            sonde = Sonde(sur_carte, limite_mo, limite_carte_mo)
            time.sleep(4)
        cap = {}
        run = b.acoustic.run

        def capte(names, feed, run=run):
            o = run(names, feed)
            cap['mel'], cap['f0'] = o[0], feed['f0']
            return o
        b.acoustic.run = capte
        t0 = time.time()
        chant.rend_phrase(b, notes, gap, x['p'])
        b.acoustic.run = run
        r = {'chant': Path(f).name, 'ligne': x['nom'], 'trames': int(cap['mel'].shape[1]), 'taille': taille,
             'marge': marge, 'carte': sur_carte, 'memoire_rendu': sonde.resume(t0, time.time())}
        feed = {'mel': cap['mel'], 'f0': cap['f0']}
        v = b.vocoder
        t0 = time.time()
        wm = v.run(None, feed, graine=1)[0][0]
        r['memoire_morceaux'] = sonde.resume(t0, time.time())
        r['secondes_morceaux'] = round(time.time() - t0, 1)
        if r['trames'] <= entier_max:
            t0 = time.time()
            w1 = v.run(None, feed, graine=1, entier=True)[0][0]
            r['memoire_entier'] = sonde.resume(t0, time.time())
            r['secondes_entier'] = round(time.time() - t0, 1)
            w2 = v.run(None, feed, graine=2, entier=True)[0][0]
            rel = lambda a_, b_: round(float(np.abs(a_ - b_).sum() / np.abs(b_).sum()), 6)  # noqa: E731
            if v64 is None:
                so = chant.ort.SessionOptions()
                so.intra_op_num_threads = fils
                v64 = VocodeurPhaseReprise(chant.ort.InferenceSession(
                    str(vocodeur_phase64(next(chant.VOIX_DIR.glob('*/tgm_hifigan/*.onnx')))), so,
                    providers=['CPUExecutionProvider']), taille, marge)
            w64 = v64.run(None, feed, graine=1, entier=True)[0][0]
            r.update(relatif_entier_f64=rel(w1, w64), relatif_morceaux_f64=rel(wm, w64))
            del w64
            r.update(relatif_morceaux=rel(wm, w1), max_morceaux=round(float(np.abs(wm - w1).max()), 5),
                     relatif_etalon=rel(w2, w1), max_etalon=round(float(np.abs(w2 - w1).max()), 5),
                     mel_morceaux=round(distance_mel(a16_de(w1), a16_de(wm)), 4),
                     mel_etalon=round(distance_mel(a16_de(w1), a16_de(w2)), 4))
            del w1, w2
        res.append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
        Path(sortie).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    sonde.arrete()


def _controle_phrase(x, tmap, notes, d0, wav):
    """Une phrase rendue seule, placée dans sa ligne comme dans rend_ligne, contrôlée : (contrôle de la ligne,
    [(début, hauteur, état)] des notes de la phrase, audio de la ligne)."""
    audio = np.zeros(int((tmap.total + 2) * chant.SR), np.float32)
    s0 = int(round(d0 * chant.SR))
    wav = wav.astype(np.float32)
    fade = min(len(wav), 512)
    wav[:fade] *= np.linspace(0, 1, fade)
    wav[-fade:] *= np.linspace(1, 0, fade)
    audio[s0:s0 + len(wav)] += wav[:len(audio) - s0]
    c = cc.controle_ligne(audio, x['evts'], tmap, x['p']['transpose'])
    debuts = [tmap(e['t']) for e in x['evts'] if e['pitch'] is not None]
    etats = [(round(t, 2), st[0], st[2]) for t, st in zip(debuts, c['stats'])
             if notes[0]['t0'] - 0.01 <= t <= notes[-1]['t1']]
    return c, etats, audio


def longues_carte(durees=(60, 120, 240), fils=2, sortie='livraisons/03/carte_longues.json', limite_carte_mo=2300,
                  limite_mo=4000):
    """Longues phrases sur la carte, vocodeur par morceaux : une phrase du réglage par durée visée (s, la plus
    proche), rendue sur la carte puis deux fois au processeur (même vocodeur par morceaux) ; contrôle de justesse
    des notes de la phrase pour chaque rendu, distance log-mel carte / processeur et processeur / processeur,
    mémoire (vive, privée, carte) et temps. Garde-fous : le processus s'arrête lui-même au-delà de limite_carte_mo
    de carte ou de limite_mo de mémoire privée prise. Les résultats s'ajoutent à ceux du fichier de sortie."""
    cand = list(_phrases_du_reglage())
    carte(False, morceaux=True)
    banques_p, banques_c = {}, {}
    res = json.loads(Path(sortie).read_text(encoding='utf-8')) if Path(sortie).exists() else []
    sonde = None
    for cible in durees:
        duree, f, x, gap, notes = min(cand, key=lambda c: abs(c[0] - cible))
        P = cp._projet(json.loads(Path('livraisons/03/controle_chant.json').read_text(encoding='utf-8'))[f]['projet'],
                       cp.RACINE_BASE)
        tmap, _ = P.taches(1.0)
        cle = (x['banque'], x['style'])
        if cle not in banques_c:
            banques_c.clear()
            banques_p.clear()
            carte(True, morceaux=True)
            banques_c[cle] = chant.Banque(*cle, fils)
            carte(False, morceaux=True)
            banques_p[cle] = chant.Banque(*cle, fils)
        if sonde is None:
            banques_c[cle].vocoder.run(None, {'mel': np.zeros((1, 10, 128), np.float32),
                                              'f0': np.full((1, 10), 200, np.float32)})
            sonde = Sonde(True, limite_mo, limite_carte_mo)
            time.sleep(4)
        o = {'chant': Path(f).name, 'ligne': x['nom'], 'duree': round(duree, 1)}
        rendus = {}
        for nom, b in (('carte', banques_c[cle]), ('proc', banques_p[cle]), ('proc2', banques_p[cle])):
            t0 = time.time()
            c, etats, audio = _controle_phrase(x, tmap, notes, *chant.rend_phrase(b, notes, gap, x['p']))
            o[nom] = {'secondes': round(time.time() - t0, 1), 'memoire': sonde.resume(t0, time.time()),
                      'etats': ''.join(e[2] for e in etats), 'justes': sum(e[2] == 'j' for e in etats),
                      'notes': len(etats)}
            rendus[nom] = a16_de(audio)
            print(nom, json.dumps(o[nom], ensure_ascii=False), flush=True)
        # dans un même processus, le premier tirage d'une session neuve a le même bruit acoustique sur la carte et au
        # processeur (graine d'onnxruntime fixée par processus) : carte / proc compare donc le calcul à bruit égal ;
        # proc2 (second tirage) donne la variation naturelle d'un tirage à l'autre
        o['mel_carte_proc_meme_bruit'] = round(distance_mel(rendus['carte'], rendus['proc']), 4)
        o['mel_proc_proc2'] = round(distance_mel(rendus['proc2'], rendus['proc']), 4)
        res.append(o)
        print(json.dumps({k: v for k, v in o.items() if k not in ('carte', 'proc', 'proc2')}, ensure_ascii=False),
              flush=True)
        Path(sortie).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    sonde.arrete()


def bruit(duree=5.0, fils=2):
    """Le hasard d'onnxruntime d'une session neuve : deux banques neuves du même processus (processeur, vocodeur
    d'origine) rendent la même phrase ; on compare les sorties du modèle acoustique (mel) et l'onde du premier tirage
    de chacune, et du second tirage de la première. La graine est fixée par processus : deux sessions neuves d'un
    même processus donnent le même premier tirage, deux processus séparés tirent différemment."""
    duree_, f, x, gap, notes = min(_phrases_du_reglage(), key=lambda c: abs(c[0] - duree))
    carte(False)
    sorties = {}
    banques = {'A': chant.Banque(x['banque'], x['style'], fils), 'B': chant.Banque(x['banque'], x['style'], fils)}
    for nom, b in (('A1', banques['A']), ('B1', banques['B']), ('A2', banques['A'])):
        run = b.acoustic.run

        def capte(names, feed, run=run, nom=nom):
            o = run(names, feed)
            sorties[nom + '_mel'] = o[0]
            return o
        b.acoustic.run = capte
        sorties[nom] = chant.rend_phrase(b, notes, gap, x['p'])[1]
        b.acoustic.run = run
    ecart = lambda a, b: float(np.abs(sorties[a] - sorties[b]).max())  # noqa: E731
    print(f"{Path(f).name} {x['nom']} ({duree_:.1f} s) : mel A1/B1 écart max {ecart('A1_mel', 'B1_mel'):.6f}, "
          f"A1/A2 {ecart('A1_mel', 'A2_mel'):.4f} ; onde A1/B1 {ecart('A1', 'B1'):.6f}, A1/A2 {ecart('A1', 'A2'):.4f}",
          flush=True)


def sains_bruit(entree='livraisons/03/abime_v3_mel.json'):
    """Les pistes saines de la validation (« sain_rendu », « sain_8passes ») ont-elles un bruit différent de la
    référence (stems16 de controle_chant) ? Distance log-mel phrase par phrase entre la piste saine et la référence,
    sur la fenêtre où la piste saine chante : ~0,8–1 si le bruit diffère (variation naturelle), ~0,02 s'il est le
    même (calcul identique à bruit égal, voir longues_carte)."""
    import collections
    tout = json.loads(Path(entree).read_text(encoding='utf-8'))
    par = collections.defaultdict(list)
    projets = {}
    for x in tout:
        if x['type'] not in ('sain_rendu', 'sain_8passes'):
            continue
        f = Path('livraisons/03/abime_audio') / x['audio']
        if not f.exists():
            continue
        if x['projet'] not in projets:
            P = cp._projet(x['projet'], cp.RACINE_BASE)
            projets[x['projet']] = (P, {t['nom']: t['cle'] for t in P.taches(1.0)[1]})
        P, cles = projets[x['projet']]
        ref = P.dir / 'stems16' / f"{cles[x['ligne']]}.npy"
        if not ref.exists():
            continue
        a, r = np.load(f), np.load(ref)
        k = np.flatnonzero(np.abs(a) > 30)
        if not len(k):
            continue
        d0, d1 = max(0, k[0] - 1600), min(len(a), len(r), k[-1] + 1600)
        par[x['type']].append(distance_mel(a[d0:d1], r[d0:d1]))
    for t, v in par.items():
        v = np.array(v)
        print(f"{t} : {len(v)} phrases ; distance mel à la référence médiane {np.median(v):.3f}, min {v.min():.3f}, "
              f"5 % {np.percentile(v, 5):.3f}, max {v.max():.3f} ; sous 0,2 : {int((v < 0.2).sum())}", flush=True)


def voilees_vocodeur(n=40, sur_carte=True, fils=2, sortie='livraisons/03/voilees_vocodeur.json', graine=1, grave=47):
    """Le vocodeur par morceaux voile-t-il plus les notes graves que le vocodeur d'origine ? n phrases du réglage
    (voix Albus, au moins une note de midi ≤ grave et d'au moins 0,25 s, au plus 4 000 trames), tirées au hasard ; pour
    chacune, un seul mel (modèle acoustique) est vocodé par les deux vocodeurs (même entrée : seul le vocodeur
    change), et les notes graves de la phrase sont contrôlées dans les deux rendus. Les résultats s'ajoutent à ceux
    du fichier de sortie."""
    import random
    cand = [c for c in _phrases_du_reglage() if c[2]['banque'] == 'albus' and c[0] * chant.FPS <= 4000
            and any(nt['midi'] + c[2]['p']['transpose'] <= grave and nt['t1'] - nt['t0'] >= 0.25 for nt in c[4])]
    random.Random(graine).shuffle(cand)
    carte(sur_carte)
    res = json.loads(Path(sortie).read_text(encoding='utf-8')) if Path(sortie).exists() else []
    faites = {(r['chant'], r['ligne'], r['t0']) for r in res}
    banques = {}
    tmaps = {}
    chants = json.loads(Path('livraisons/03/controle_chant.json').read_text(encoding='utf-8'))
    for duree, f, x, gap, notes in cand[:n]:
        cle_r = (Path(f).name, x['nom'], round(notes[0]['t0'], 2))
        if cle_r in faites:
            continue
        if f not in tmaps:
            tmaps[f] = cp._projet(chants[f]['projet'], cp.RACINE_BASE).taches(1.0)[0]
        tmap = tmaps[f]
        cle = (x['banque'], x['style'])
        if cle not in banques:
            banques.clear()
            b = chant.Banque(*cle, fils)
            so = chant.ort.SessionOptions()
            so.intra_op_num_threads = fils
            vm = VocodeurPhaseReprise(chant.ort.InferenceSession(str(vocodeur_libre(
                next(chant.VOIX_DIR.glob(f'{cle[0]}/tgm_hifigan/*.onnx')))), so, providers=b.vocoder.get_providers()))
            banques[cle] = (b, b.vocoder, vm)
        b, ventier, vm = banques[cle]
        cap = {}
        run = b.acoustic.run

        def capte(names, feed, run=run):
            cap['mel'] = run(names, feed)
            return cap['mel']
        b.acoustic.run, b.vocoder = capte, ventier
        rendu_e = chant.rend_phrase(b, notes, gap, x['p'])
        b.acoustic.run, b.vocoder = (lambda names, feed: cap['mel']), vm
        rendu_m = chant.rend_phrase(b, notes, gap, x['p'])
        b.acoustic.run, b.vocoder = run, ventier
        o = {'chant': cle_r[0], 'ligne': cle_r[1], 't0': cle_r[2], 'trames': int(cap['mel'][0].shape[1])}
        for nom, rendu in (('entier', rendu_e), ('morceaux', rendu_m)):
            _, etats, _ = _controle_phrase(x, tmap, notes, *rendu)
            o[nom] = [e for e in etats if e[1] <= grave]
        res.append(o)
        print(json.dumps({k: (''.join(e[2] for e in v) if isinstance(v, list) else v) for k, v in o.items()},
                         ensure_ascii=False), flush=True)
        Path(sortie).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    tot = {v: sum(sum(e[2] == 'v' for e in r[v]) for r in res) for v in ('entier', 'morceaux')}
    nb = sum(len(r['entier']) for r in res)
    diff = [(sum(e[2] == 'v' for e in r['morceaux']) - sum(e[2] == 'v' for e in r['entier'])) for r in res]
    print(f"{len(res)} phrases, {nb} notes graves : voilées entier {tot['entier']}, morceaux {tot['morceaux']} ; "
          f"phrases où morceaux voile plus {sum(d > 0 for d in diff)}, moins {sum(d < 0 for d in diff)}", flush=True)


def voilee(n=6, sur_carte=False, chant_='Vous qui avez soif', ligne='Portée 2 3 (grave)', t_note=150.27,
           fils=4, sortie='livraisons/03/voilee.json'):
    """La note « voilée » d'un chant contrôlé (par défaut la basse midi 42 de « Vous qui avez soif », voilée dans
    le rendu processeur de la base, juste dans un passage sur la carte) : sa phrase est rendue n fois (processeur,
    ou carte avec sur_carte) et contrôlée seule, placée comme dans rend_ligne ; état de chaque note grave
    (midi ≤ 45) de la phrase à chaque tirage (j juste, v voilée, m muette, f fausse, b trop brève) et voisement
    de la note visée. Les résultats s'ajoutent à ceux du fichier de sortie."""
    chants = json.loads(Path('livraisons/03/controle_chant.json').read_text(encoding='utf-8'))
    f, r = next((f, r) for f, r in chants.items() if chant_ in f)
    P = cp._projet(r['projet'], cp.RACINE_BASE)
    tmap, taches = P.taches(1.0)
    x = next(t for t in taches if t['nom'] == ligne)
    gap, notes = next((g, nts) for g, nts in chant.phrases(x['evts'], tmap, x['p']['transpose'], x['syl'])
                      if nts[0]['t0'] - 0.01 <= t_note <= nts[-1]['t1'])
    carte(sur_carte)
    bank = chant.Banque(x['banque'], x['style'], fils)
    res = json.loads(Path(sortie).read_text(encoding='utf-8')) if Path(sortie).exists() else []
    for k in range(n):
        t0 = time.time()
        c, etats, _ = _controle_phrase(x, tmap, notes, *chant.rend_phrase(bank, notes, gap, x['p']))
        graves = [e for e in etats if e[1] <= 45]
        vis = next((d for d in c['defauts'] if abs(d.get('t', -1) - t_note) < 0.05), None)
        o = {'chant': Path(f).name, 'ligne': ligne, 'moteur': 'carte' if sur_carte else 'processeur',
             'note': next(g for g in graves if abs(g[0] - t_note) < 0.05), 'defaut_note': vis, 'graves': graves,
             'secondes': round(time.time() - t0, 1)}
        res.append(o)
        print(json.dumps(o, ensure_ascii=False), flush=True)
        Path(sortie).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')


if __name__ == '__main__':
    if sys.argv[1] == 'valide':
        valide(int(sys.argv[2]) if len(sys.argv) > 2 else 3)
    elif sys.argv[1] == 'morceaux':  # morceaux [trames...] [--carte] [--sortie=f.json] [--entier_max=T] [--limite_mo=M]
        opts = dict(a[2:].split('=', 1) for a in sys.argv[2:] if a.startswith('--') and '=' in a)
        morceaux(tuple(int(t) for t in sys.argv[2:] if t.isdigit()) or (500, 1000, 2000, 3000, 4000),
                 sur_carte='--carte' in sys.argv, sortie=opts.get('sortie', 'livraisons/03/vocodeur_morceaux.json'),
                 entier_max=int(opts.get('entier_max', 4100)), limite_mo=int(opts.get('limite_mo', 4000)),
                 limite_carte_mo=int(opts.get('limite_carte_mo', 2300)))
    elif sys.argv[1] == 'memoire':
        memoire(tuple(float(d) for d in sys.argv[2:] if not d.startswith('--')) or (5, 20),
                morceaux='--morceaux' in sys.argv)
    elif sys.argv[1] == 'voilee':  # voilee [N] [--carte]
        voilee(int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 6, '--carte' in sys.argv)
    elif sys.argv[1] == 'longues_carte':  # longues_carte [60 120 240] [--limite_carte_mo=2300]
        opts = dict(a[2:].split('=', 1) for a in sys.argv[2:] if a.startswith('--') and '=' in a)
        longues_carte(tuple(float(d) for d in sys.argv[2:] if not d.startswith('--')) or (60, 120, 240),
                      limite_carte_mo=int(opts.get('limite_carte_mo', 2300)))
    elif sys.argv[1] == 'sains_bruit':  # sains_bruit [abime_v3_mel.json]
        sains_bruit(*sys.argv[2:3])
    elif sys.argv[1] == 'voilees_vocodeur':  # voilees_vocodeur [N] [--processeur] [--grave=47] [--sortie=f.json]
        opts = dict(a[2:].split('=', 1) for a in sys.argv[2:] if a.startswith('--') and '=' in a)
        voilees_vocodeur(int(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2].isdigit() else 40,
                         '--processeur' not in sys.argv, grave=int(opts.get('grave', 47)),
                         sortie=opts.get('sortie', 'livraisons/03/voilees_vocodeur.json'))
    elif sys.argv[1] == 'bruit':
        bruit()
    elif sys.argv[1] == 'longues':
        longues(int(sys.argv[2]) if len(sys.argv) > 2 else 3)
