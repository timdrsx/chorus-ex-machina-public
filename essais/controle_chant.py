"""Contrôle automatique des pistes chantées : la voix chante-t-elle les notes prévues, au bon moment ?

Pour chaque ligne, l'audio brut de la synthèse (stems/<clé>.npy, sans mixage) est comparé à ce qui devait
être chanté : hauteur détectée toutes les 10 ms (YIN de verif_audio), puis, note par note, sur le cœur de la
note (attaque et relâche écartées) :
  - fausse : hauteur médiane à plus de 50 cents de la note prévue (octave : à une octave près) ;
  - muette : presque rien sur une note d'au moins 0,25 s ; voilée : du son, mais sans hauteur nette ;
et, entre les notes, du chant voisé pendant un silence d'au moins 0,4 s. Le décalage global (meilleur
alignement de la courbe chantée sur la courbe prévue) est mesuré par tranches de 20 s.

Ce contrôle vérifie la synthèse, pas la lecture de la partition : une note mal lue est chantée « juste ».
Les mots et la prononciation ne sont pas contrôlés.

Usage (depuis le dossier Chant) :
  python -X utf8 essais/controle_chant.py projet <ident>      un projet de appli/projets (synthèse si besoin)
  python -X utf8 essais/controle_chant.py base N [graine] [--travaux=K] [--fils=T] [--sortie=f.json] [--racine=d]
        N PDF numériques bien lus de la base, K chants à la fois avec T fils chacun, projets dans --racine
        (défaut essais/controle_travail, hors appli ; l'audio brut y est gardé à 16 kHz pour controle_paroles.py),
        résultats dans --sortie (défaut essais/controle_chant.json). Reprenable : les chants déjà faits sont gardés.
        --dabord=r.json : les chants de ce fichier de résultats passent en premier (refaire un résultat connu).
        --autres=r2.json,r3.json : sorties des instances d'appoint ; chants réservés, jamais faits deux fois.
        --vocodeur=morceaux : vocodeur par morceaux à phase reprise (vocodeur_morceaux.py) au lieu de celui de la voix
        (noté « vocodeur » dans chaque résultat ; aussi pour complement, la carte le prend toujours).
  python -X utf8 essais/controle_chant.py complement N [graine] --principale=r.json --sortie=r2.json --racine=d2
        [--fils=T] [--dabord=...] [--autres=r3.json,...] [--moteur=carte --phrase_max=40] [--vocodeur=morceaux]
        instance d'appoint
        à côté d'une base() lancée (mêmes N, graine, dabord) : un chant à la fois depuis la fin de la liste, chants
        réservés (livraisons/03/reservations), s'arrête quand elle rejoint la principale ; --moteur=carte : synthèse
        sur la carte graphique (lancer avec .venv-03), chants sans phrase de plus de phrase_max s
  python -X utf8 essais/controle_chant.py fusion r.json r2.json --sortie=tout.json --racine=d   réunit les sorties
  python -X utf8 essais/controle_chant.py bilan [r.json] [--controle] [--par_chant=f.json]   justesse par jeu, par
        moteur et vocodeur ; justesse de chaque chant du réglage dans f.json
  python -X utf8 essais/controle_chant.py familles [r.json] [--controle]   défauts rangés par pupitre, voix et
        octave, langue, tempo, durée de note (réglage ; --controle ajoute le contrôle, pour la mesure finale)
"""
import json
import random
import re
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant, projet  # noqa: E402
import verif_audio as VA  # noqa: E402

TRAME = VA.HOP / VA.SR  # 10 ms
CENTRE = int(VA.SR / 60) / VA.SR  # YIN analyse une fenêtre de 2 périodes de 60 Hz : son milieu est décalé d'autant


def hauteurs(audio):
    """Hauteur MIDI (NaN si non voisé) toutes les 10 ms, temps du milieu de chaque trame."""
    x = resample_poly(audio.astype(np.float64), VA.SR // 100, chant.SR // 100)
    f0 = VA.yin(x)
    return np.arange(len(f0)) * TRAME + CENTRE, f0


def controle_ligne(audio, evts, tmap, transpose):
    t, f0 = hauteurs(audio)
    chante = audio[np.abs(audio) > 1e-4]
    rms = np.sqrt(np.mean(chante ** 2)) if len(chante) else 1.0  # volume moyen quand la voix chante
    notes = []
    attendu = np.full(len(t), np.nan)
    for e in evts:
        if e['pitch'] is None:
            continue
        t0, t1 = tmap(e['t']), tmap(e['t'] + e['dur'])
        notes.append((t0, t1, e['pitch'] + transpose, e.get('mesure'), e.get('texte', '')))
        attendu[(t >= t0) & (t < t1)] = e['pitch'] + transpose
    defauts = []
    stats = []  # [hauteur chantée, durée (s), état] de chaque note : j juste, f fausse, o octave, v voilée,
    #             m muette, b trop brève pour être jugée (sert à ranger les défauts par famille)
    jugees = justes = 0
    for t0, t1, h, mes, txt in notes:
        d = t1 - t0
        a, b = t0 + min(0.08, 0.3 * d), t1 - min(0.05, 0.15 * d)
        fr = f0[(t >= a) & (t < b)]
        if b - a < 0.04 or not len(fr):
            stats.append([h, round(d, 2), 'b'])  # note trop brève pour une hauteur sûre
            continue
        voise = np.mean(~np.isnan(fr))
        if voise < 0.25:
            if d >= 0.25:
                # du son sans hauteur nette (voix soufflée, éraillée) ou vraiment rien
                x = audio[int(a * chant.SR):int(b * chant.SR)]
                fort = np.sqrt(np.mean(x ** 2)) / rms if len(x) else 0
                typ = 'voilée' if fort > 0.2 else 'muette'
                defauts.append({'type': typ, 'mesure': mes, 'texte': txt, 't': round(t0, 2), 'hauteur': h,
                                'duree': round(d, 2), 'voise': round(float(voise), 2), 'volume': round(float(fort), 2)})
                stats.append([h, round(d, 2), typ[0]])
            else:
                stats.append([h, round(d, 2), 'b'])
            continue
        jugees += 1
        ecart = 100 * (np.nanmedian(fr) - h)
        if abs(ecart) <= 50:
            justes += 1
            stats.append([h, round(d, 2), 'j'])
            continue
        octave = abs(abs(ecart) - 1200) <= 100
        defauts.append({'type': 'octave' if octave else 'fausse', 'mesure': mes, 'texte': txt, 't': round(t0, 2),
                        'hauteur': h, 'duree': round(d, 2), 'cents': int(round(ecart))})
        stats.append([h, round(d, 2), 'o' if octave else 'f'])
    # chant pendant les silences
    for (_, f1, *_), (s1, *_) in zip(notes, notes[1:]):
        if s1 - f1 >= 0.4:
            fr = f0[(t >= f1 + 0.15) & (t < s1 - 0.1)]
            if len(fr) and np.mean(~np.isnan(fr)) > 0.3:
                defauts.append({'type': 'son dans un silence', 't': round(f1, 2), 'duree': round(s1 - f1, 2)})
    # décalage : par tranches de 20 s, retard (en s) qui aligne le mieux la hauteur chantée sur la prévue
    decalages = []
    for debut in np.arange(0, t[-1] if len(t) else 0, 20.0):
        m = (t >= debut) & (t < debut + 20) & ~np.isnan(attendu)
        if m.sum() < 200:
            continue
        idx = np.where(m)[0]
        scores = {}
        for lag in range(-30, 31):
            j = idx + lag
            j = j[(j >= 0) & (j < len(f0))]
            scores[lag] = np.mean(np.abs(f0[j] - attendu[j - lag]) < 0.5)
        best = max(scores, key=scores.get)
        if scores[best] > max(0.5, scores[0] + 0.05):  # sinon rien ne s'aligne : pas un décalage
            decalages.append(round(best * TRAME, 2))
        else:
            decalages.append(0.0)
    return {'notes': len(notes), 'jugees': jugees, 'justes': justes, 'defauts': defauts,
            'decalage_max': max(map(abs, decalages), default=0.0), 'stats': stats}


def controle_projet(P):
    """Synthèse manquante faite par le chemin normal de l'appli, puis contrôle de chaque ligne."""
    tmap, taches = P.taches(1.0)
    if any(not (P.dir / 'stems' / f"{x['cle']}.npy").exists() for x in taches):
        reg = P.etat['reglages']
        vit = reg.get('vitesses')
        reg['vitesses'] = [1.0]
        P.generer()
        reg['vitesses'] = vit
        job = projet.TRAVAUX.get(P.id, {})
        if job.get('etat') != 'fini':
            raise RuntimeError(job.get('message', 'génération échouée'))
    out = {}
    for x in taches:
        audio = np.load(P.dir / 'stems' / f"{x['cle']}.npy")
        out[x['nom']] = controle_ligne(audio, x['evts'], tmap, x['p']['transpose'])
    return out


def resume(res):
    j = sum(r['jugees'] for r in res.values())
    ok = sum(r['justes'] for r in res.values())
    types = {}
    for r in res.values():
        for d in r['defauts']:
            types[d['type']] = types.get(d['type'], 0) + 1
    return {'notes_jugees': j, 'justes': ok, 'part_juste': round(ok / max(1, j), 4), 'defauts': types,
            'decalage_max': max((r['decalage_max'] for r in res.values()), default=0)}


def affiche(nom, res):
    s = resume(res)
    print(f"{nom}: {s['justes']}/{s['notes_jugees']} notes justes ({s['part_juste']:.1%}), défauts {s['defauts']}, "
          f"décalage max {s['decalage_max']} s", flush=True)
    for ligne, r in res.items():
        for d in r['defauts'][:8]:
            print('   ', ligne, d, flush=True)


def chante_projet(P, fils, dossier_stems=None):
    """Synthèse de chaque ligne (même rendu que l'appli, sans mixage), puis contrôle. fils = fils de calcul
    d'onnxruntime. Les lignes d'une même voix partagent le cache de phrases, comme dans l'appli. Si
    dossier_stems est donné, l'audio brut y est gardé à 16 kHz (int16, <clé>.npy) pour controle_paroles.py."""
    tmap, taches = P.taches(1.0)
    groupes = {}
    for x in taches:
        groupes.setdefault((x['banque'], x['style']), []).append(x)
    if dossier_stems:
        Path(dossier_stems).mkdir(parents=True, exist_ok=True)
    out = {}
    for (banque, style), ts in groupes.items():
        bank = chant.Banque(banque, style, fils)
        cache = {}
        for x in ts:
            audio = chant.rend_ligne(bank, x['evts'], x['syl'], tmap, x['p'], cache)
            r = controle_ligne(audio, x['evts'], tmap, x['p']['transpose'])
            r.update(banque=banque, style=style, transpose=x['p']['transpose'], cle=x['cle'])
            out[x['nom']] = r
            if dossier_stems:
                a16 = resample_poly(audio.astype(np.float64), 160, 441)
                np.save(Path(dossier_stems) / f"{x['cle']}.npy", (np.clip(a16, -1, 1) * 32767).astype(np.int16))
    return {nom: out[nom] for nom in (x['nom'] for x in taches)}


def affiche_chant(f, r):
    """Résultat d'un chant ; ceux du contrôle ne sont pas détaillés (on ne les regarde jamais un par un)."""
    if _jeux().controle(f):
        print('(chant du contrôle :', 'fait)' if 'resume' in r else 'erreur)', flush=True)
    elif 'resume' in r:
        affiche(f'{Path(f).name} ({r["secondes"]} s)', r['lignes'])
    else:
        print(Path(f).name, 'ERREUR', r['erreur'], flush=True)


def _jeux():
    sys.path.insert(0, 'essais')
    import jeux
    return jeux


def _sans_reserve_memoire():
    """onnxruntime garde par défaut une réserve de mémoire à la taille de la plus longue phrase rendue (plusieurs
    Go par processus) : sans elle, plusieurs chants tiennent en parallèle. Même calcul, même son."""
    ort = chant.ort
    if getattr(ort.SessionOptions, '_sans_reserve', False):
        return

    class Options(ort.SessionOptions):
        _sans_reserve = True

        def __init__(self):
            super().__init__()
            self.enable_cpu_mem_arena = False

    ort.SessionOptions = Options
    # sans arène, l'option d'appel qui en rend la mémoire (chant.RUN) est refusée par onnxruntime (« Did not find an
    # arena based allocator ... cpu:0 ») : chaque chant échouait (trouvé par le chantier H)
    chant.RUN = ort.RunOptions()


def _un_chant(job):
    """Processus de travail : un PDF de la base, lu dans un projet neuf, chanté et contrôlé. job : (i, f, racine,
    fils[, moteur, phrase_max[, autres[, vocodeur]]]) ; moteur 'carte' : synthèse sur la carte graphique
    (gpu_chant.py, .venv-03, toujours avec le vocodeur par morceaux) ; phrase_max : un chant qui a une phrase plus
    longue (s) n'est pas chanté ({'ignore': ...}) ; autres (base()) : sorties des autres instances ; vocodeur
    'morceaux' : vocodeur par morceaux à phase reprise (vocodeur_morceaux.py), 'entier' : celui de la voix."""
    i, f, racine, fils = job[:4]
    moteur, phrase_max = (job[4], job[5]) if len(job) > 4 else ('processeur', None)
    autres = job[6] if len(job) > 6 else None
    vocodeur = job[7] if len(job) > 7 else ('morceaux' if moteur == 'carte' else 'entier')
    projet.RACINE = Path(racine)
    _sans_reserve_memoire()
    sys.path.insert(0, 'essais')
    if moteur == 'carte':
        import gpu_chant
        gpu_chant.carte(True, morceaux=True)  # vocodeur par morceaux : mémoire bornée (gpu_chant.py morceaux)
    else:
        import vocodeur_morceaux
        vocodeur_morceaux.partout(vocodeur == 'morceaux')
    if autres is not None:  # base() : saute un chant fait par une autre instance ou réservé par elle
        if any(f in _faits(a) for a in autres):
            return f, {'saute': 'fait par une autre instance'}
        if not reserve(f):
            return f, {'saute': 'réservé par une autre instance'}
    t0 = time.time()
    for essai in range(3):
        f, r = _un_chant_essai(i, f, t0, fils, phrase_max)
        if 'erreur' not in r or not re.search(r'alloc|MemoryError', r['erreur']):
            break
        time.sleep(120)  # machine partagée : la mémoire manque un moment, on réessaie plus tard
    return f, r


def phrase_la_plus_longue(P):
    tmap, taches = P.taches(1.0)
    return max((n[-1]['t1'] - n[0]['t0'] for x in taches
                for _, n in chant.phrases(x['evts'], tmap, x['p']['transpose'], x['syl'])), default=0.0)


def _un_chant_essai(i, f, t0, fils, phrase_max=None):
    try:
        P = projet.Projet.creer(f'{i:03d}-{Path(f).name}', Path(f).read_bytes())
        P.lire()
        if P.etat.get('statut') != 'pret':
            raise RuntimeError(P.etat.get('erreur', 'lecture échouée'))
        if phrase_max and phrase_la_plus_longue(P) > phrase_max:
            return f, {'ignore': f'phrase de plus de {phrase_max:g} s', 'projet': P.id}
        res = chante_projet(P, fils, P.dir / 'stems16')
        r = P.etat['reglages']
        return f, {'resume': resume(res), 'lignes': res, 'projet': P.id, 'langues': r['langues'],
                   'tempos': [t['qpm'] for t in r['tempos']], 'secondes': round(time.time() - t0)}
    except Exception as e:  # noqa: BLE001
        return f, {'erreur': f'{type(e).__name__}: {e}', 'secondes': round(time.time() - t0)}


def base(n, graine, travaux=1, fils=0, sortie='essais/controle_chant.json', racine='essais/controle_travail',
         dabord=None, autres=None, vocodeur='entier'):
    """N PDF numériques bien lus de la base (tirés avec la graine), « travaux » chants à la fois, chacun avec
    « fils » fils de calcul. Reprenable : les chants déjà dans le fichier de sortie sont gardés. dabord : un JSON
    de résultats dont les chants passent en premier (refaire un résultat connu avant le reste). autres : sorties
    des instances d'appoint (complement) ; chaque chant est alors réservé avant d'être fait, et sauté s'il est fait
    ou réservé ailleurs : les instances ne font jamais deux fois le même chant. vocodeur : 'entier' (celui de la
    voix) ou 'morceaux' (vocodeur_morceaux.py), noté dans chaque résultat."""
    from concurrent.futures import ProcessPoolExecutor, as_completed
    bons = _ordre(n, graine, dabord)
    Path(racine).mkdir(parents=True, exist_ok=True)
    sortie = Path(sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    tout = json.loads(sortie.read_text(encoding='utf-8')) if sortie.exists() else {}
    tout = {f: r for f, r in tout.items() if 'erreur' not in r}  # les échecs (mémoire saturée...) sont refaits
    suite = ('processeur', None, tuple(autres) if autres is not None else None, vocodeur)
    jobs = [(i, f, str(Path(racine).resolve()), fils) + suite for i, f in enumerate(bons[:n]) if f not in tout]
    print(f'{len(jobs)} chants à faire ({len(tout)} déjà faits), {travaux} à la fois', flush=True)
    with ProcessPoolExecutor(travaux) as ex:
        futs = [ex.submit(_un_chant, j) for j in jobs]
        for fu in as_completed(futs):
            f, r = fu.result()
            if 'saute' in r:
                continue
            r.setdefault('moteur', 'processeur')
            r.setdefault('vocodeur', vocodeur)
            tout[f] = r
            affiche_chant(f, r)
            tmp = sortie.with_suffix('.tmp')
            tmp.write_text(json.dumps(tout, ensure_ascii=False, indent=1), encoding='utf-8')
            tmp.replace(sortie)
    rs = [x['resume'] for x in tout.values() if 'resume' in x]
    j = sum(r['notes_jugees'] for r in rs)
    ok = sum(r['justes'] for r in rs)
    print(f'TOTAL {len(rs)} chants : {ok}/{j} notes justes ({ok / max(1, j):.2%})')


def _ordre(n, graine, dabord):
    """Les N PDF numériques bien lus de la base, dans l'ordre où base() les fait."""
    ev = json.load(open('essais/eval_vect.json', encoding='utf-8'))
    bons = sorted(x['f'] for x in ev if (x.get('fiab') or 0) >= 0.98 and x.get('paroles'))
    random.Random(graine).shuffle(bons)
    if dabord:
        prem = [f for f in json.loads(Path(dabord).read_text(encoding='utf-8')) if f in bons]
        bons = prem + [f for f in bons if f not in prem]
    return bons[:n]


def _faits(chemin):
    try:
        return {f for f, r in json.loads(Path(chemin).read_text(encoding='utf-8')).items() if 'erreur' not in r}
    except (OSError, ValueError):  # fichier absent, ou en cours de remplacement : relu au tour suivant
        return set()


def memoire_libre_mo():
    """Mémoire physique libre (Mo), Windows ; None ailleurs."""
    import ctypes

    class Etat(ctypes.Structure):
        _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                    ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                    ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                    ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                    ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
    try:
        e = Etat()
        e.dwLength = ctypes.sizeof(Etat)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e))
        return e.ullAvailPhys // 2 ** 20
    except (AttributeError, OSError):
        return None


def attend_memoire(minimum_mo=4096, duree=60):
    """Entre deux chants : si la mémoire libre reste sous minimum_mo plus de « duree » s, attendre qu'elle remonte."""
    bas = 0
    while True:
        m = memoire_libre_mo()
        if m is None or m >= minimum_mo:
            return
        bas += 10
        if bas == duree:
            print(f'mémoire libre {m} Mo : attente avant le chant suivant', flush=True)
        time.sleep(10)


def _verrou(chemin):
    """Une seule seconde instance à la fois : fichier verrou avec le PID ; un verrou d'un processus mort est repris."""
    import os
    f = Path(chemin)
    if f.exists() and _pid_vivant(f.read_text().strip()):
        return False
    f.write_text(str(os.getpid()))
    return True


RESERVATIONS = Path('livraisons/03/reservations')


def _pid_vivant(pid):
    """Processus python vivant (un PID réutilisé par un autre programme ne compte pas)."""
    import subprocess
    if not pid.isdigit():
        return False
    # tasklist écrit dans la page de code de la console (espace insécable des milliers, accents) : avec -X utf8,
    # un décodage strict échoue et stdout vaut None
    out = subprocess.run(['tasklist', '/FI', f'PID eq {pid}', '/FO', 'CSV', '/NH'], capture_output=True,
                         encoding='oem', errors='replace').stdout.lower()
    return f'"{pid}"' in out and 'python' in out


def _fichier_reservation(f):
    import hashlib
    return RESERVATIONS / hashlib.sha1(f.encode('utf-8')).hexdigest()[:16]


def reserve(f):
    """Réserve un chant pour ce processus (fichier créé de façon atomique : PID et heure). Une réservation dont le
    processus est mort se reprend. Renvoie True si le chant est à nous."""
    import os
    RESERVATIONS.mkdir(parents=True, exist_ok=True)
    chemin = _fichier_reservation(f)
    for _ in range(2):
        try:
            fd = os.open(chemin, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, f'{os.getpid()} {time.strftime("%Y-%m-%d %H:%M:%S")} {f}'.encode('utf-8'))
            os.close(fd)
            return True
        except FileExistsError:
            try:
                contenu = chemin.read_text(encoding='utf-8')
            except OSError:  # supprimée entre-temps (reprise par une autre instance) : on réessaie
                continue
            pid = contenu.split(' ', 1)[0]
            if pid == str(os.getpid()):
                return True
            if _pid_vivant(pid):
                return False
            # processus mort : la réservation se reprend, sauf si une autre instance vient de la reprendre
            try:
                if chemin.read_text(encoding='utf-8') == contenu:
                    chemin.unlink()
            except OSError:
                pass
    return False


def complement(n, graine, principale, sortie, racine, fils=0, dabord=None, marge=3, autres=(),
               moteur='processeur', phrase_max=None, vocodeur=None):
    """Instance d'appoint, à côté d'une base() déjà lancée (sortie « principale ») : un chant à la fois, en partant
    de la FIN de la même liste. Avant chaque chant, relit ce que la principale et les « autres » sorties ont fini,
    et réserve le chant (livraisons/03/reservations : deux instances d'appoint ne prennent jamais le même chant) ;
    s'arrête quand il ne reste plus que « marge » chants (ceux que la principale a en cours). moteur 'carte' :
    synthèse sur la carte graphique, seulement pour les chants dont aucune phrase ne dépasse phrase_max s (les
    autres sont notés dans <sortie>.ignores.json et laissés aux instances du processeur). Sortie et dossier de
    projets séparés : jamais le même fichier qu'une autre instance. Un fichier <sortie>.arret l'arrête proprement
    entre deux chants. Fusion : controle_chant.py fusion. Limite : la
    principale, lancée avant, refera ces chants si on la laisse finir (même résultat, calcul perdu)."""
    vocodeur = 'morceaux' if moteur == 'carte' else (vocodeur or 'entier')  # la carte prend toujours les morceaux
    if not _verrou(Path(sortie).with_suffix('.verrou')):
        print('cette instance tourne déjà (verrou) : rien à faire', flush=True)
        return
    ordre = _ordre(n, graine, dabord)
    Path(racine).mkdir(parents=True, exist_ok=True)
    sortie = Path(sortie)
    ignores_f = sortie.with_suffix('.ignores.json')
    tout = json.loads(sortie.read_text(encoding='utf-8')) if sortie.exists() else {}
    tout = {f: r for f, r in tout.items() if 'erreur' not in r}
    ignores = set(json.loads(ignores_f.read_text(encoding='utf-8'))) if ignores_f.exists() else set()
    # un chant à la fois, calculé dans ce processus : avec un ProcessPoolExecutor(1), le processus de travail est
    # resté bloqué sur la file d'appels (2026-11-05, appoint processeur figé deux heures, rien reçu)
    while True:
        if sortie.with_suffix('.arret').exists():  # arrêt propre entre deux chants (fichier supprimé ensuite)
            sortie.with_suffix('.arret').unlink()
            print('arrêt demandé (fichier .arret)', flush=True)
            break
        faits = _faits(principale).union(*(_faits(a) for a in autres))
        reste = [f for f in ordre if f not in tout and f not in faits]
        if len(reste) <= marge:
            print(f'arrêt : {len(reste)} chants restants laissés à la principale', flush=True)
            break
        candidats = [f for f in reversed(reste[marge:]) if f not in ignores]
        f = next((c for c in candidats if reserve(c)), None)
        if f is None:
            print('arrêt : plus de chant libre pour cette instance', flush=True)
            break
        attend_memoire()
        job = (ordre.index(f), f, str(Path(racine).resolve()), fils, moteur, phrase_max, None, vocodeur)
        f, r = _un_chant(job)
        if 'ignore' in r:
            ignores.add(f)
            ignores_f.write_text(json.dumps(sorted(ignores), ensure_ascii=False), encoding='utf-8')
            _fichier_reservation(f).unlink(missing_ok=True)
            print('(chant du contrôle)' if _jeux().controle(f) else Path(f).name, ':', r['ignore'], flush=True)
            continue
        r['racine'] = str(Path(racine))
        r['moteur'] = moteur
        r['vocodeur'] = vocodeur
        tout[f] = r
        affiche_chant(f, r)
        tmp = sortie.with_suffix('.tmp')
        tmp.write_text(json.dumps(tout, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(sortie)


def fusion(entrees, sortie, racine):
    """Réunit des sorties de base() / complement() dans « sortie » ; les projets d'une autre racine sont déplacés
    dans « racine » (noms uniques : date et heure de création). Un chant fait deux fois garde le premier résultat
    sans erreur."""
    import shutil
    tout = {}
    for e in entrees:
        for f, r in json.loads(Path(e).read_text(encoding='utf-8')).items():
            if f in tout and 'erreur' not in tout[f]:
                continue
            src = r.pop('racine', None)
            r.setdefault('moteur', 'processeur')
            r.setdefault('vocodeur', 'morceaux' if r['moteur'] == 'carte' else 'entier')
            if src and 'projet' in r and Path(src).resolve() != Path(racine).resolve():
                d = Path(src) / r['projet']
                if d.exists() and not (Path(racine) / r['projet']).exists():
                    shutil.move(str(d), str(Path(racine) / r['projet']))
            tout[f] = r
    Path(sortie).write_text(json.dumps(tout, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'{len(tout)} chants -> {sortie}')


def bilan(sortie='livraisons/03/controle_chant_tout.json', controle=False, par_chant=None):
    """Bilan de la justesse : par jeu, chants, notes jugées, justes, défauts par type ; même chose par moteur et
    vocodeur (le vocodeur a changé en cours de base). par_chant : fichier où écrire la justesse de chaque chant du
    réglage (le contrôle n'est jamais détaillé chant par chant). controle : ajoute le contrôle (mesure finale)."""
    import collections
    tout = json.loads(Path(sortie).read_text(encoding='utf-8'))
    jeux_ = ('reglage', 'controle') if controle else ('reglage',)

    def ligne(nom, rs):
        j = sum(r['resume']['notes_jugees'] for r in rs)
        ok = sum(r['resume']['justes'] for r in rs)
        d = collections.Counter()
        for r in rs:
            d.update(r['resume']['defauts'])
        print(f"  {nom:28s} {len(rs):4d} chants  {ok:7d}/{j:7d} notes justes ({ok / max(1, j):.3%})  {dict(d)}")
    for jeu in jeux_:
        rs = [(f, r) for f, r in tout.items() if 'resume' in r and _jeux().jeu(f) == jeu]
        print(f'== {jeu}')
        ligne('tout', [r for _, r in rs])
        groupes = collections.defaultdict(list)
        for _, r in rs:
            groupes[(r.get('moteur', 'processeur'), r.get('vocodeur', 'entier'))].append(r)
        for (m, v), g in sorted(groupes.items()):
            ligne(f'{m}, vocodeur {v}', g)
        fausses = [r for _, r in rs if r['resume']['justes'] < r['resume']['notes_jugees']]
        print(f'  chants avec au moins une note fausse : {len(fausses)} ; avec un défaut : '
              f"{sum(bool(r['resume']['defauts']) for _, r in rs)}")
    if par_chant:
        lignes = sorted(((Path(f).name, r['resume']['justes'], r['resume']['notes_jugees'], r['resume']['defauts'],
                          r.get('moteur', 'processeur'), r.get('vocodeur', 'entier'))
                         for f, r in tout.items() if 'resume' in r and _jeux().jeu(f) == 'reglage'),
                        key=lambda x: (x[1] / max(1, x[2]), x[0]))
        Path(par_chant).write_text(json.dumps(lignes, ensure_ascii=False, indent=0), encoding='utf-8')
        print(f'{len(lignes)} chants du réglage -> {par_chant}')


PUPITRES = (('soprano', ('sop', 'dessus')), ('alto', ('alto', 'contralto', 'mezzo')), ('ténor', ('tén', 'ten')),
            ('baryton', ('bary', 'bari')), ('basse', ('bass',)))


def pupitre(nom):
    low = nom.lower()
    return next((p for p, ks in PUPITRES if any(k in low for k in ks)), 'autre')


def _tranche(x, bornes, noms):
    return next((n for b, n in zip(bornes, noms) if x < b), noms[-1])


def familles(sortie='essais/controle_chant.json', controle=False):
    """Défauts rangés par famille (pupitre, voix et tessiture, langue, tempo, durée de note), réglage et
    contrôle séparés : notes jugées, part de justes, et nombre de chaque défaut."""
    sys.path.insert(0, 'essais')
    import jeux
    tout = json.loads(Path(sortie).read_text(encoding='utf-8'))
    acc = {}

    def compte(cle, etat):
        a = acc.setdefault(cle, {'notes': 0, 'jugees': 0, 'justes': 0})
        a['notes'] += 1
        if etat in 'jfo':
            a['jugees'] += 1
            a['justes'] += etat == 'j'
        if etat in 'fovm':
            nom = {'f': 'fausse', 'o': 'octave', 'v': 'voilée', 'm': 'muette'}[etat]
            a[nom] = a.get(nom, 0) + 1

    for f, r in tout.items():
        if 'lignes' not in r:
            continue
        jeu = jeux.jeu(f)
        langue = (r.get('langues') or ['?'])[0]
        tempo = _tranche((r.get('tempos') or [90])[0], (60, 90, 120), ('< 60', '60-90', '90-120', '>= 120'))
        for nom, L in r['lignes'].items():
            pu = pupitre(nom)
            for h, d, etat in L.get('stats', []):
                octv = f"{L.get('banque', '?')} {12 * (h // 12)}-{12 * (h // 12) + 11}"
                duree = _tranche(d, (0.25, 0.5, 1, 2), ('< 0,25 s', '0,25-0,5 s', '0,5-1 s', '1-2 s', '>= 2 s'))
                for fam, val in (('pupitre', pu), ('voix/octave (midi)', octv), ('langue', langue),
                                 ('tempo', tempo), ('durée', duree), ('tout', 'tout')):
                    compte((jeu, fam, val), etat)
    for jeu in ('reglage', 'controle') if controle else ('reglage',):  # contrôle : mesure finale seulement
        print(f'== {jeu}')
        for (j, fam, val), a in sorted(acc.items(), key=lambda x: (x[0][1], str(x[0][2]))):
            if j != jeu:
                continue
            dfs = {k: v for k, v in a.items() if k not in ('notes', 'jugees', 'justes')}
            print(f"  {fam:18s} {str(val):14s} {a['notes']:7d} notes, {a['jugees']:7d} jugées, "
                  f"{a['justes'] / max(1, a['jugees']):7.2%} justes  {dfs}")
    return acc


if __name__ == '__main__':
    if sys.argv[1] == 'complement':
        opts = dict(a[2:].split('=', 1) for a in sys.argv[2:] if a.startswith('--'))
        pos = [a for a in sys.argv[2:] if not a.startswith('--')]
        complement(int(pos[0]), int(pos[1]) if len(pos) > 1 else 1, opts['principale'], opts['sortie'],
                   opts['racine'], int(opts.get('fils', 0)), opts.get('dabord'),
                   autres=[a for a in opts.get('autres', '').split(',') if a],
                   moteur=opts.get('moteur', 'processeur'),
                   phrase_max=float(opts['phrase_max']) if 'phrase_max' in opts else None,
                   vocodeur=opts.get('vocodeur', 'morceaux' if opts.get('moteur') == 'carte' else 'entier'))
    elif sys.argv[1] == 'fusion':
        opts = dict(a[2:].split('=', 1) for a in sys.argv[2:] if a.startswith('--'))
        fusion([a for a in sys.argv[2:] if not a.startswith('--')], opts['sortie'], opts['racine'])
    elif sys.argv[1] == 'bilan':
        opts = dict(a[2:].split('=', 1) for a in sys.argv[2:] if a.startswith('--') and '=' in a)
        pos = [a for a in sys.argv[2:] if not a.startswith('--')]
        bilan(pos[0] if pos else 'livraisons/03/controle_chant_tout.json', '--controle' in sys.argv,
              opts.get('par_chant'))
    elif sys.argv[1] == 'familles':
        pos = [a for a in sys.argv[2:] if not a.startswith('--')]
        familles(pos[0] if pos else 'essais/controle_chant.json', '--controle' in sys.argv)
    elif sys.argv[1] == 'projet':
        P = projet.Projet(sys.argv[2])
        affiche(P.id, controle_projet(P))
    else:
        opts = dict(a[2:].split('=', 1) for a in sys.argv[2:] if a.startswith('--'))
        pos = [a for a in sys.argv[2:] if not a.startswith('--')]
        base(int(pos[0]), int(pos[1]) if len(pos) > 1 else 1, int(opts.get('travaux', 1)), int(opts.get('fils', 0)),
             opts.get('sortie', 'essais/controle_chant.json'), opts.get('racine', 'essais/controle_travail'),
             opts.get('dabord'), [a for a in opts['autres'].split(',') if a] if 'autres' in opts else None,
             opts.get('vocodeur', 'entier'))
