"""Banc du chantier 02 : temps de calcul et qualité de la synthèse des voix (DiffSinger ONNX, sur processeur).

Les chants viennent des PDF numériques bien lus de la base (comme controle_chant.py). Pour chaque chant on garde
trois lignes (la plus grave, la plus aiguë, une du milieu) et leurs EXTRAIT premières secondes : la synthèse se
mesure phrase par phrase, avec le cache de phrases de l'appli (une voix = un processus, phrases communes rendues une
fois).

Qualité, comparée au rendu de référence (20 passes, float32, modèles d'origine), rendu NREF fois parce que les deux
modèles tirent du bruit (diffusion et source du vocodeur) : deux rendus de référence ne sont jamais identiques.
  - justesse : controle_chant.controle_ligne (notes justes, fausses, muettes, voilées, décalage) ;
  - distance mel : écart moyen (dB) des spectres mel du son rendu à ceux des rendus de référence, sur les trames
    chantées, rapporté à l'écart entre deux rendus de référence (« variation naturelle ») ;
  - prononciation : mesure du chantier 03 (essais/controle_paroles.py juge) : phrases de la base rechantées avec
    la configuration, écart apparié au rendu de référence entendu par l'oreille de 03 (commande « prononce »).

Usage (depuis la racine) :
  python -X utf8 essais/banc_synthese.py prepare N M [graine]   N chants du réglage, M du contrôle (lecture, tâches)
  python -X utf8 essais/banc_synthese.py rend CONFIG [jeu] [n] [processus] [--garde] [--fils=N]
        CONFIG = configuration (voir « config ») ; jeu = reglage|controle ; n = 0 pour tous
  python -X utf8 essais/banc_synthese.py chrono CONFIG1 CONFIG2 ... [tours] [phrases]
        temps de calcul (1 fil) des mêmes phrases, configurations alternées A/B/A/B
  python -X utf8 essais/banc_synthese.py parallele ancien 4x1 2x2 1x4 ... [tours] [phrases] [coeurs]
        temps (mur) des mêmes phrases selon l'organisation des processus et des fils
  python -X utf8 essais/banc_synthese.py juge CONFIG [jeu]       tableau qualité d'une configuration
  python -X utf8 essais/banc_synthese.py prononce CONFIG [n] [jeu]  prononciation (chantier 03) : n lignes, 2 phrases
  python -X utf8 essais/banc_synthese.py remesure CONFIG... [jeu] distances mel refaites depuis les sons gardés,
                                                                 contre toutes les références (à faire avant juge)
  python -X utf8 essais/banc_synthese.py hasard [CONFIG]       le hasard des modèles : sessions neuves dans un même
                                                                 processus, tirages successifs, autre processus
  python -X utf8 essais/banc_synthese.py repartition [jeu] [processus]   équilibre du travail entre processus
  python -X utf8 essais/banc_synthese.py temps [jeu]            étape 1 : où part le temps (préparation, modèles,
                                                                 mixage), en secondes de calcul par seconde de chant
Tout ce qui est produit va dans livraisons/02/ (hors git).
"""
import hashlib
import json
import pickle
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant  # noqa: E402

# le banc nomme lui-même ses modèles : « ref » = modèles d'origine de la voix
chant.VOCODEUR_ALLEGE = chant.ACOUSTIQUE_ALLEGE = None

LIV = Path('livraisons/02')
CHANTS = LIV / 'chants'
RENDUS = LIV / 'rendus'
RESULTATS = LIV / 'resultats'
EXTRAIT = 40.0  # secondes gardées de chaque ligne, depuis la première note chantée
NREF = 3
VOIX = chant.VOIX_DIR

# Configurations : noms faits de morceaux joints par « + » : sN = N passes (steps), dX = depth X, fN = N fils
# par processus, et les modèles allégés d'essais/allege_modeles.py ; « ref », « ref2 »… = tirages de la référence
# (20 passes, depth de la voix, modèles d'origine). Exemple : s6+voc2d_int8.
MODELES = LIV / 'modeles'
VARIANTES = {
    'voc2d': {'voc': MODELES / 'vocodeur_2d.onnx'},
    'voc2d_int8': {'voc': MODELES / 'vocodeur_2d_int8.onnx'},
    'voc2d_int8_e01': {'voc': MODELES / 'vocodeur_2d_int8_e01.onnx'},
    'voc2d_int8_e012': {'voc': MODELES / 'vocodeur_2d_int8_e012.onnx'},
    'voc2d_int8_e012_fp16': {'voc': MODELES / 'vocodeur_2d_int8_e012_fp16.onnx'},
    'voc_int8': {'voc': MODELES / 'vocodeur_int8.onnx'},
    'voc_fp16': {'voc': MODELES / 'vocodeur_fp16.onnx'},
    'voc2d_fp16': {'voc': MODELES / 'vocodeur_2d_fp16.onnx'},
    # vocodeur par morceaux à phase reprise (chant.VocodeurParMorceaux, idée du chantier 03)
    'voc2d_m': {'voc': MODELES / 'vocodeur_2d_morceaux.onnx'},
    'voc2d_fp16_m': {'voc': MODELES / 'vocodeur_2d_fp16_morceaux.onnx'},
    'voc2d_int8_e012_fp16_m': {'voc': MODELES / 'vocodeur_2d_int8_e012_fp16_morceaux.onnx'},
    'ac_fp16': {'ac': MODELES / 'acoustique_fp16.onnx'},
    'ac_int8': {'ac': MODELES / 'acoustique_int8.onnx'},
}
# options d'onnxruntime (chant.OPTIONS) : dz = nombres dénormaux mis à zéro, nospin = fils qui ne tournent pas à vide
OPTIONS_ORT = {
    'dz': {'session.set_denormal_as_zero': '1'},
    'nospin': {'session.intra_op.allow_spinning': '0'},
}


def config(nom):
    out = {}
    for m in nom.split('+'):
        if m.startswith('ref'):
            continue
        if m in VARIANTES:
            out.update({k: str(v) for k, v in VARIANTES[m].items()})
        elif m in OPTIONS_ORT:
            out.setdefault('ort', {}).update(OPTIONS_ORT[m])
        elif m[0] in 'sdf' and m[1:].replace('.', '').isdigit():
            out[{'s': 'steps', 'd': 'depth', 'f': 'fils'}[m[0]]] = float(m[1:]) if m[0] == 'd' else int(m[1:])
        else:
            raise ValueError(f'morceau de configuration inconnu : {m}')
    return out


# --- préparation des chants ------------------------------------------------------------------

def ident(f):
    return hashlib.sha1(f.encode('utf-8')).hexdigest()[:10]


def lignes_retenues(taches, transposes):
    """La plus grave, la plus aiguë et une du milieu (hauteur médiane chantée)."""
    med = []
    for t in taches:
        ps = sorted(e['pitch'] for e in t['evts'] if e['pitch'] is not None)
        if ps:
            med.append((ps[len(ps) // 2] + transposes[t['nom']], t['nom']))
    med.sort()
    noms = [med[0][1], med[-1][1], med[len(med) // 2][1]] if med else []
    return list(dict.fromkeys(noms))


def extrait(evts, tmap, fin):
    """Évènements de la ligne, notes après « fin » secondes changées en silences."""
    return [e if e['pitch'] is None or tmap(e['t']) < fin else dict(e, pitch=None) for e in evts]


def prepare(n_reg, n_ctl, graine):
    from moteur import projet
    import jeux
    ev = json.load(open('essais/eval_vect.json', encoding='utf-8'))
    bons = sorted(x['f'] for x in ev if (x.get('fiab') or 0) >= 0.98 and x.get('paroles'))
    random.Random(graine).shuffle(bons)
    projet.RACINE = (LIV / 'projets').resolve()
    projet.RACINE.mkdir(parents=True, exist_ok=True)
    CHANTS.mkdir(parents=True, exist_ok=True)
    pris = {'reglage': [], 'controle': []}
    for f in sorted(CHANTS.glob('*.pkl')):
        d = pickle.loads(f.read_bytes())
        pris[d['jeu']].append(d['f'])
    voulu = {'reglage': n_reg, 'controle': n_ctl}
    for f in bons:
        j = jeux.jeu(f)
        if len(pris[j]) >= voulu[j] or f in pris[j]:
            continue
        try:
            t0 = time.time()
            P = projet.Projet.creer(Path(f).name, Path(f).read_bytes())
            P.lire()
            if P.etat.get('statut') != 'pret':
                continue
            t_lecture = time.time() - t0
            t0 = time.time()
            tmap, taches = P.taches(1.0)
            t_taches = time.time() - t0
        except Exception as e:  # noqa: BLE001
            print(Path(f).name, 'ERREUR', e, flush=True)
            continue
        if not taches:
            continue
        tr = {t['nom']: t['p']['transpose'] for t in taches}
        debut = min(tmap(e['t']) for t in taches for e in t['evts'] if e['pitch'] is not None)
        garde = lignes_retenues(taches, tr)
        d = {'f': f, 'jeu': j, 'id': ident(f), 'projet': P.id, 'langues': P.etat['reglages']['langues'],
             'tmap': tmap, 'taches': taches, 'garde': garde, 'fin_extrait': debut + EXTRAIT,
             'duree': tmap.total, 't_lecture': t_lecture, 't_taches': t_taches}
        (CHANTS / f"{d['id']}.pkl").write_bytes(pickle.dumps(d))
        pris[j].append(f)
        print(j, d['id'], Path(f).name, d['langues'], len(taches), 'lignes', f'{tmap.total:.0f} s', garde, flush=True)
        if all(len(pris[k]) >= voulu[k] for k in voulu):
            break
    print({k: len(v) for k, v in pris.items()})


def chants(jeu, n=None):
    out = [pickle.loads(f.read_bytes()) for f in sorted(CHANTS.glob('*.pkl'))]
    out = [d for d in out if d['jeu'] == jeu]
    out.sort(key=lambda d: d['id'])
    return out[:n] if n else out


# --- synthèse chronométrée -------------------------------------------------------------------

class Chrono:
    """Session onnxruntime dont on compte le temps (mur et processeur) de chaque appel."""

    def __init__(self, sess):
        self.sess = sess
        self.mur = self.cpu = 0.0
        self.appels = 0

    def run(self, *a):
        m, c = time.perf_counter(), time.process_time()
        r = self.sess.run(*a)
        self.mur += time.perf_counter() - m
        self.cpu += time.process_time() - c
        self.appels += 1
        return r

    def get_inputs(self):
        return self.sess.get_inputs()


_BANQUES = {}


def banque(ident_voix, style, cfg):
    """chant.Banque avec les modèles et le nombre de fils de la configuration, sessions chronométrées."""
    cle = (ident_voix, style, json.dumps(cfg, sort_keys=True))
    if cle in _BANQUES:
        return _BANQUES[cle]
    t0 = time.perf_counter()
    chant.OPTIONS = dict(cfg.get('ort', {}))
    b = chant.Banque(ident_voix, style, int(cfg.get('fils', 1)), cfg.get('ac'), cfg.get('voc'))
    chant.OPTIONS = {}
    if cfg.get('depth') is not None:
        b.max_depth = float(cfg['depth'])
    b.t_charge = time.perf_counter() - t0
    b.acoustic = Chrono(b.acoustic)
    b.vocoder = Chrono(b.vocoder)
    _BANQUES[cle] = b
    return b


def params(t, cfg):
    p = dict(t['p'])
    if cfg.get('steps'):
        p['steps'] = int(cfg['steps'])
    return p


LIBRE_MIN = 6.0  # Go de mémoire vive à laisser libres sur la machine (partagée) avant de commencer un chant


def memoire_libre():
    """Mémoire vive libre de la machine, en Go (Windows)."""
    import ctypes

    class Etat(ctypes.Structure):
        _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong)] + [
            (n, ctypes.c_ulonglong) for n in ('total', 'libre', 'pf_total', 'pf_libre', 'v_total', 'v_libre', 'ext')]

    e = Etat()
    e.dwLength = ctypes.sizeof(Etat)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e))
    return e.libre / 2 ** 30


PAUSE = LIV / 'pause'  # tant que ce fichier existe, aucun nouveau chant ne commence (place pour un chronométrage)
ECONOMIE = Path('livraisons/economie/etat.json')  # mode de la machine posé par l'utilisateur


def mode_machine():
    """« normal », « economie » (processus bridés : aucun temps valable), « pause » (ne rien lancer) ou « garde »
    (processeur libre ; l'arbre de processus le plus récent est mis en pause s'il manque de mémoire). Pendant une
    pause de la garde, quel que soit l'arbre, « garde, pause » : par prudence aucun temps n'est alors valable."""
    try:
        e = json.loads(ECONOMIE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return 'normal'
    mode = e.get('mode', 'normal')
    return 'garde, pause' if mode == 'garde' and e.get('en_pause') else mode


def attend_memoire(go=LIBRE_MIN, pause=True):
    """pause=False pour les chronométrages : la pause n'arrête que les rendus de qualité. La pause totale de la
    machine arrête tout."""
    dit = False
    while memoire_libre() < go or (pause and PAUSE.exists()) or mode_machine() == 'pause':
        if not dit:
            print(f'mémoire libre {memoire_libre():.1f} Go (minimum {go} Go), pause {PAUSE.exists()}, machine '
                  f'{mode_machine()} : j\'attends', flush=True)
            dit = True
        time.sleep(30)


def rend_chant(job):
    """Rend les lignes retenues d'un chant ; temps par modèle et qualité de chaque ligne."""
    d, nom_cfg, cfg, garde_audio = job
    attend_memoire()
    tmap = d['tmap']
    par_voix = {}
    for t in d['taches']:
        if t['nom'] in d['garde']:
            par_voix.setdefault((t['banque'], t['style']), []).append(t)
    out = {'id': d['id'], 'f': d['f'], 'lignes': {}, 'charge': 0.0}
    dossier = RENDUS / nom_cfg / d['id']
    for (bq, st), taches in par_voix.items():
        b = banque(bq, st, cfg)
        cache = {}
        for t in taches:
            evts = extrait(t['evts'], tmap, d['fin_extrait'])
            a0, v0 = (b.acoustic.mur, b.acoustic.cpu), (b.vocoder.mur, b.vocoder.cpu)
            m, c = time.perf_counter(), time.process_time()
            audio = chant.rend_ligne(b, evts, t['syl'], tmap, params(t, cfg), cache)
            mur, cpu = time.perf_counter() - m, time.process_time() - c
            fin = int(min(len(audio), (d['fin_extrait'] + 1.5) * chant.SR))
            audio = audio[:fin]
            r = {'banque': bq, 'style': st, 'secondes_chant': round(fin / chant.SR, 2),
                 'mur': round(mur, 3), 'cpu': round(cpu, 3),
                 'ac_mur': round(b.acoustic.mur - a0[0], 3), 'ac_cpu': round(b.acoustic.cpu - a0[1], 3),
                 'voc_mur': round(b.vocoder.mur - v0[0], 3), 'voc_cpu': round(b.vocoder.cpu - v0[1], 3)}
            r.update(qualite(audio, evts, tmap, t, d['id'], nom_cfg))
            out['lignes'][t['nom']] = r
            if garde_audio:
                dossier.mkdir(parents=True, exist_ok=True)
                np.save(dossier / f"{t['cle']}.npy", audio.astype(np.float16))
    return out


# --- qualité -------------------------------------------------------------------------------------

def _filtres_mel(sr=chant.SR, n_fft=2048, n_mels=128, fmin=40.0, fmax=16000.0):
    """Banc de filtres mel « slaney » (comme librosa et la configuration des voix)."""
    def hz_mel(f):
        f = np.asarray(f, float)
        m = f / (200.0 / 3)
        lin = f >= 1000.0
        return np.where(lin, 15.0 + np.log(np.maximum(f, 1e-9) / 1000.0) / (np.log(6.4) / 27.0), m)

    def mel_hz(m):
        m = np.asarray(m, float)
        f = m * (200.0 / 3)
        lin = m >= 15.0
        return np.where(lin, 1000.0 * np.exp((np.log(6.4) / 27.0) * (m - 15.0)), f)

    freqs = np.linspace(0, sr / 2, n_fft // 2 + 1)
    pts = mel_hz(np.linspace(hz_mel(fmin), hz_mel(fmax), n_mels + 2))
    fd = np.diff(pts)
    ramps = pts[:, None] - freqs[None, :]
    w = np.maximum(0, np.minimum(-ramps[:-2] / fd[:-1, None], ramps[2:] / fd[1:, None]))
    return (w * (2.0 / (pts[2:] - pts[:-2]))[:, None]).astype(np.float32), pts[1:-1]


FILTRES, CENTRES = _filtres_mel()
# bandes de fréquence (Hz) pour l'énergie moyenne du son chanté
BANDES = [(40, 500), (500, 2000), (2000, 6000), (6000, 16000)]


def log_mel(audio):
    """Spectre mel (log naturel), trames de 512 échantillons, et énergie RMS de chaque trame."""
    x = np.asarray(audio, np.float32)
    n_fft, hop = 2048, 512
    x = np.pad(x, (n_fft // 2, n_fft // 2), mode='reflect')
    n = 1 + (len(x) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n)[:, None]
    fen = np.hanning(n_fft + 1)[:-1].astype(np.float32)
    trames = x[idx]
    spec = np.abs(np.fft.rfft(trames * fen, axis=1)).astype(np.float32)
    mel = np.log(np.maximum(spec @ FILTRES.T, 1e-5))
    rms = np.sqrt(np.mean(trames[:, n_fft // 4: 3 * n_fft // 4] ** 2, axis=1))
    return mel, rms


DB = 20 / np.log(10)


def distance_mel(a, b):
    """Écart moyen (dB) des spectres mel sur les trames où l'un des deux chante, et nombre de trames."""
    ma, ra = log_mel(a)
    mb, rb = log_mel(b)
    n = min(len(ma), len(mb))
    chante = (np.maximum(ra[:n], rb[:n]) > 3e-3)
    if not chante.any():
        return 0.0, 0
    return float(np.mean(np.abs(ma[:n][chante] - mb[:n][chante])) * DB), int(chante.sum())


def texture(audio):
    """Ce qu'une distance aux références ne voit pas (un rendu plus lisse peut en être plus proche) :
    « detail » = variation moyenne (dB) du spectre mel d'une trame à la suivante, « bandes » = niveau moyen (dB)
    dans chaque bande de BANDES, sur les trames chantées."""
    mel, rms = log_mel(audio)
    chante = rms > 3e-3
    if chante.sum() < 2:
        return None
    suivi = chante[1:] & chante[:-1]
    detail = float(np.mean(np.abs(np.diff(mel, axis=0))[suivi]) * DB) if suivi.any() else 0.0
    bandes = [float(np.mean(mel[chante][:, (CENTRES >= a) & (CENTRES < b)]) * DB) for a, b in BANDES]
    return {'detail': round(detail, 3), 'bandes': [round(x, 3) for x in bandes]}


REFS = ['ref'] + [f'ref{k}' for k in range(2, NREF + 1)]


def references(id_chant, cle, sauf=None):
    out = {}
    for nom in REFS:
        f = RENDUS / nom / id_chant / f'{cle}.npy'
        if nom != sauf and f.exists():
            out[nom] = np.load(f).astype(np.float32)
    return out


def qualite(audio, evts, tmap, t, id_chant, nom_cfg):
    import controle_chant as CC
    j = CC.controle_ligne(audio, evts, tmap, t['p']['transpose'])
    types = {}
    for x in j['defauts']:
        types[x['type']] = types.get(x['type'], 0) + 1
    r = {'jugees': j['jugees'], 'justes': j['justes'], 'defauts': types, 'decalage_max': j['decalage_max']}
    dist = {k: distance_mel(audio, ref) for k, ref in references(id_chant, t['cle'], nom_cfg).items()}
    r['mel_db'] = {k: round(x, 3) for k, (x, _) in dist.items()}
    r['trames'] = max((n for _, n in dist.values()), default=0)
    return r


# --- commandes ------------------------------------------------------------------------------------



def rend(nom_cfg, jeu='reglage', n=None, processus=4, garde=False, fils=None):
    """fils : nombre de fils par processus pour ce rendu (sans changer le nom de la configuration)."""
    cfg = config(nom_cfg)
    if fils:
        cfg['fils'] = fils
    RESULTATS.mkdir(parents=True, exist_ok=True)
    sortie = RESULTATS / f'{nom_cfg}_{jeu}.json'
    tout = json.loads(sortie.read_text(encoding='utf-8')) if sortie.exists() else {}
    a_faire = [d for d in chants(jeu, n) if d['id'] not in tout]
    garde = True  # sons gardés (float16) pour toutes les configurations : la prononciation (chantier 03) se mesure après coup
    t0 = time.time()
    with ProcessPoolExecutor(processus) as ex:
        for r in ex.map(rend_chant, [(d, nom_cfg, cfg, garde) for d in a_faire]):
            tout[r['id']] = r
            sortie.write_text(json.dumps(tout, ensure_ascii=False, indent=1), encoding='utf-8')
            L = r['lignes'].values()
            s = sum(x['secondes_chant'] for x in L)
            print(r['id'], Path(r['f']).name[:40], f"{s:.0f} s chantées, {sum(x['cpu'] for x in L) / s:.2f} s cpu/s",
                  f"justes {sum(x['justes'] for x in L)}/{sum(x['jugees'] for x in L)}",
                  'mel', {k: round(float(np.mean([x['mel_db'][k] for x in L if k in x['mel_db']])), 2)
                          for k in REFS if any(k in x['mel_db'] for x in L)}, flush=True)
    print(f'{len(a_faire)} chants en {time.time() - t0:.0f} s ({processus} processus)')


def remesure(noms, jeu='reglage'):
    """Distances mel recalculées à partir des sons gardés, contre toutes les références rendues depuis (un rendu
    fait tôt n'a été comparé qu'aux références qui existaient alors)."""
    clefs = {d['id']: {t['nom']: t['cle'] for t in d['taches']} for d in chants(jeu)}
    for nom in noms:
        sortie = RESULTATS / f'{nom}_{jeu}.json'
        res = charge_res(nom, jeu)
        manque = 0
        for idc, r in res.items():
            for ln, x in r['lignes'].items():
                cle = clefs[idc][ln]
                f = RENDUS / nom / idc / f'{cle}.npy'
                if not f.exists():
                    manque += 1
                    continue
                audio = np.load(f).astype(np.float32)
                dist = {k: distance_mel(audio, ref) for k, ref in references(idc, cle, nom).items()}
                x['mel_db'] = {k: round(v, 3) for k, (v, _) in dist.items()}
                x['trames'] = max((n for _, n in dist.values()), default=0)
                x['texture'] = texture(audio)
        sortie.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
        print(f'{nom} : {len(res)} chants remesurés ({manque} lignes sans son gardé)', flush=True)


def charge_res(nom_cfg, jeu):
    f = RESULTATS / f'{nom_cfg}_{jeu}.json'
    return json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}


def _somme(res, cle):
    return sum(x[cle] for r in res.values() for x in r['lignes'].values())


def naturel(jeu):
    """Écart mel entre rendus de référence, ligne par ligne : {(chant, ligne): moyenne des paires}."""
    paires = {}
    for nom in REFS[1:]:
        for idc, r in charge_res(nom, jeu).items():
            for ln, x in r['lignes'].items():
                for k, v in x['mel_db'].items():
                    paires.setdefault((idc, ln), {})[tuple(sorted((nom, k)))] = (v, x['trames'])
    return {k: (float(np.mean([v for v, _ in p.values()])), max(n for _, n in p.values()), p)
            for k, p in paires.items()}


def ecart_mel(res, nat, sauf=None):
    """Rapport (pondéré par les trames chantées) de l'écart mel aux références sur l'écart naturel, par chant."""
    par_chant = {}
    for idc, r in res.items():
        for ln, x in r['lignes'].items():
            if (idc, ln) not in nat:
                continue
            refs = {k: v for k, v in x['mel_db'].items() if k != sauf}
            if not refs:
                continue
            dn, n, _ = nat[(idc, ln)]
            a = par_chant.setdefault(idc, [0.0, 0.0, 0])
            a[0] += float(np.mean(list(refs.values()))) * n
            a[1] += dn * n
            a[2] += n
    return {k: (a / b, a / max(c, 1), b / max(c, 1)) for k, (a, b, c) in par_chant.items() if b > 0}


def nul(jeu):
    """Chaque référence traitée comme un levier contre les autres (hypothèse nulle) : {réf: ecart_mel}."""
    nat = naturel(jeu)
    out = []
    for k in REFS:
        autres = tuple(sorted(o for o in REFS if o != k))
        res_k, nat_k = {}, {}
        for (idc, ln), (_, n, p) in nat.items():
            ds = {o: p[tuple(sorted((k, o)))][0] for o in autres if tuple(sorted((k, o))) in p}
            if len(ds) == len(autres) and autres in p:
                res_k.setdefault(idc, {'lignes': {}})['lignes'][ln] = {'mel_db': ds}
                nat_k[(idc, ln)] = (p[autres][0], n, None)
        e = ecart_mel(res_k, nat_k)
        if e:
            out.append((k, e))
    return out


def resume_cfg(nom, jeu):
    res = charge_res(nom, jeu)
    if not res:
        return None
    sec = _somme(res, 'secondes_chant')
    lignes = [x for r in res.values() for x in r['lignes'].values()]
    defauts = {}
    for x in lignes:
        for k, v in x['defauts'].items():
            defauts[k] = defauts.get(k, 0) + v
    e = ecart_mel(res, naturel(jeu), sauf=nom)
    return {'chants': len(res), 'secondes': sec, 'cpu_s': _somme(res, 'cpu') / sec, 'ac_s': _somme(res, 'ac_cpu') / sec,
            'voc_s': _somme(res, 'voc_cpu') / sec, 'justes': sum(x['justes'] for x in lignes),
            'jugees': sum(x['jugees'] for x in lignes), 'defauts': defauts,
            'decalage': max(x['decalage_max'] for x in lignes),
            'mel_db': float(np.mean([v[1] for v in e.values()])) if e else None,
            'mel_nat_db': float(np.mean([v[2] for v in e.values()])) if e else None,
            'rapport': float(np.mean([v[0] for v in e.values()])) if e else None, 'par_chant': e}


def juge(noms, jeu='reglage'):
    for k, e in nul(jeu):
        v = np.array([x[0] for x in e.values()])
        print(f'hypothèse nulle {k:5s}: rapport moyen {v.mean():.3f} (chants {len(v)}, écart-type {v.std():.3f})')
    print(f"{'config':28s} chants  cpu/s  ac/s  voc/s   justes            défauts                 mel dB  nat dB  rapport")
    for nom in noms:
        r = resume_cfg(nom, jeu)
        if not r:
            print(nom, 'pas de résultats')
            continue
        mel = f"{r['mel_db']:.2f}   {r['mel_nat_db']:.2f}   {r['rapport']:.3f}" if r['mel_db'] is not None else '-'
        print(f"{nom:28s} {r['chants']:5d}  {r['cpu_s']:.2f}  {r['ac_s']:.2f}  {r['voc_s']:.2f}  "
              f"{r['justes']}/{r['jugees']} ({r['justes'] / max(1, r['jugees']):.2%})  {str(r['defauts']):22s}  {mel}")
        ids = set(charge_res(nom, jeu))
        for k in REFS:
            rk = {i: v for i, v in charge_res(k, jeu).items() if i in ids}
            if k != nom and rk and len(rk) < len(charge_res(k, jeu)):
                L = [x for v in rk.values() for x in v['lignes'].values()]
                dk = {}
                for x in L:
                    for t, c in x['defauts'].items():
                        dk[t] = dk.get(t, 0) + c
                print(f"{'':6s}{k} sur les mêmes {len(rk)} chants : justes {sum(x['justes'] for x in L)}/"
                      f"{sum(x['jugees'] for x in L)}, défauts {dk}")
    print()
    textures(noms, jeu)
    print(f'\nprononciation (chantier 03, appariée au témoin {PRON_TEMOIN} : >= {PRON_MIN} phrases, écart levier - '
          f'témoin - 2 ET > {PRON_MARGE}, queue sous {PRON_PHRASE} pas plus grande : McNemar p > {PRON_RISQUE})')
    for nom in noms:
        p = resume_pron(nom, jeu)
        if not p:
            continue
        txt = (f"{nom:28s} {p['phrases']:4d} phrases  écart à la réf. {p['ecart_moyen']:+.3f} "
               f"± {p['erreur_type']:.3f}  sous {PRON_PHRASE} : {p['sous']:.1%}")
        if 'diff' in p:
            txt += (f"  | apparié ({p['apparies']}) : {p['diff']:+.3f} ± {p['diff_se']:.3f}, sous le seuil seul "
                    f"{p['sous_seul']} contre {p['temoin_seul']} (p {p['p_queue']:.2f})")
        print(f'{txt}  -> {p["verdict"]}')


def _tex_vecteur(t):
    return np.array([t['detail']] + t['bandes'])


def textures(noms, jeu='reglage'):
    """Écart signé (dB) de détail et de niveau par bande à la moyenne des références (autres que soi), ligne par
    ligne sur les lignes communes : moyenne, erreur type et z = moyenne / erreur type. Sous l'hypothèse nulle (une
    référence contre les autres), |z| reste petit ; « nat » = écart absolu moyen entre deux références."""
    refs = {k: charge_res(k, jeu) for k in REFS}
    noms_col = ['détail'] + [f'{a}-{b}' for a, b in BANDES]
    print(f"{'config':28s} lignes  " + '  '.join(f'{n:>22s}' for n in noms_col))
    for nom in noms:
        res = charge_res(nom, jeu)
        d, nat = [], []
        for idc, r in res.items():
            for ln, x in r['lignes'].items():
                if not x.get('texture'):
                    continue
                autres = [refs[k][idc]['lignes'][ln]['texture'] for k in REFS
                          if k != nom and idc in refs[k] and (refs[k][idc]['lignes'][ln].get('texture'))]
                if not autres:
                    continue
                v = [_tex_vecteur(t) for t in autres]
                d.append(_tex_vecteur(x['texture']) - np.mean(v, axis=0))
                if len(v) > 1:
                    nat.append(np.abs(v[0] - v[1]))
        if not d:
            print(nom, 'pas de texture (lancer remesure)')
            continue
        d = np.array(d)
        nat = np.array(nat) if nat else np.full((1, d.shape[1]), np.nan)
        m, se = d.mean(0), d.std(0, ddof=1) / np.sqrt(len(d))
        cols = [f'{a:+.3f}±{b:.3f} z{a / max(b, 1e-9):+5.1f} nat{c:.2f}' for a, b, c in zip(m, se, nat.mean(0))]
        print(f'{nom:28s} {len(d):6d}  ' + '  '.join(f'{c:>22s}' for c in cols))


# Règle du chantier 03 (commit a343d7c, calibrée sur 96 phrases saines à 20 passes) : le même juge (mêmes lignes,
# phrases et graine, donc les mêmes phrases) est lancé avec un témoin de même calcul que la référence (PRON_TEMOIN) et
# avec le levier ; on accepte si (1) l'écart moyen apparié levier - témoin reste au-dessus de -0,02 à deux erreurs
# types près, et (2) la part des phrases sous -0,09 n'est pas significativement plus grande que celle du témoin
# (test exact de McNemar sur les phrases appariées, unilatéral, 5 %). Pas de seuil absolu en pourcentage.
PRON_MIN, PRON_MARGE, PRON_PHRASE, PRON_RISQUE = 60, -0.02, -0.09, 0.05
PRON_TEMOIN = 'voc2d'
# Liste des chants contrôlés par 03, gelée (copie du 2026-11-05, 11 h) : le juge tire ses phrases de cette liste, qui
# grandit pendant que 03 travaille ; sans copie gelée, deux juges lancés à quelques heures d'écart ne tirent pas les
# mêmes phrases et ne peuvent pas être appariés.
PRON_ENTREE = LIV / 'controle_chant_03_gele.json'


def prononce(nom_cfg, n=40, jeu='reglage', phrases=2):
    """Juge de prononciation du chantier 03 pour une configuration : il rechante des phrases de la base avec
    chant.Banque ; on lui donne les modèles, options et passes de la configuration. Un seul juge à la fois."""
    import controle_paroles as CP
    import oreille_chant as OC
    cfg = config(nom_cfg)
    chant.VOCODEUR_ALLEGE = Path(cfg['voc']).name if cfg.get('voc') else None
    chant.ACOUSTIQUE_ALLEGE = Path(cfg['ac']).name if cfg.get('ac') else None
    chant.OPTIONS = dict(cfg.get('ort', {}))
    chant._SESSIONS.clear()
    attend_memoire(pause=False)
    RESULTATS.mkdir(parents=True, exist_ok=True)
    CP.juge(OC.Oreille(CP.OREILLE, 2), n, jeu, reglages_voix={'steps': cfg['steps']} if cfg.get('steps') else {},
            phrases=phrases, sortie=str(RESULTATS / f'pron_{nom_cfg}_{jeu}.json'), entree=str(PRON_ENTREE))


def _pron(nom, jeu):
    f = RESULTATS / f'pron_{nom}_{jeu}.json'
    return json.loads(f.read_text(encoding='utf-8')) if f.exists() else None


def mcnemar_p(b, c):
    """P(au moins b phrases « sous le seuil chez le levier seulement » parmi b + c discordantes, si levier et témoin
    ont la même probabilité d'y tomber) : test exact unilatéral."""
    import math
    n = b + c
    return sum(math.comb(n, k) for k in range(b, n + 1)) / 2 ** n if n else 1.0


def _cle_phrase(x):
    return x['fichier'], x['ligne'], round(x['ref'], 4)


def resume_pron(nom, jeu='reglage'):
    """Prononciation d'une configuration, appariée phrase à phrase au témoin (règle de 03 ci-dessus)."""
    r = _pron(nom, jeu)
    if not r:
        return None
    detail = r.get('detail') or []
    out = dict(r, sous=float(np.mean([x['ecart'] < PRON_PHRASE for x in detail])) if detail else float('nan'))
    t = _pron(PRON_TEMOIN, jeu)
    if nom == PRON_TEMOIN or not t or not detail or not t.get('detail'):
        out['verdict'] = 'témoin' if nom == PRON_TEMOIN else 'pas de témoin apparié'
        return out
    tem = {_cle_phrase(x): x['ecart'] for x in t['detail']}
    paires = [(x['ecart'], tem[_cle_phrase(x)]) for x in detail if _cle_phrase(x) in tem]
    if len(paires) < 2:
        out['verdict'] = 'phrases non appariées au témoin'
        return out
    d = np.array([a - b for a, b in paires])
    m, se = float(d.mean()), float(d.std(ddof=1) / np.sqrt(len(d)))
    seul = sum(a < PRON_PHRASE <= b for a, b in paires)
    temoin_seul = sum(b < PRON_PHRASE <= a for a, b in paires)
    p = mcnemar_p(seul, temoin_seul)
    ok = len(d) >= PRON_MIN and m - 2 * se > PRON_MARGE and p > PRON_RISQUE
    out.update(apparies=len(d), diff=m, diff_se=se, sous_seul=seul, temoin_seul=temoin_seul, p_queue=p,
               verdict='égale' if ok else ('trop peu de phrases appariées' if len(d) < PRON_MIN else 'BAISSE'))
    return out


def phrases_banc(n_phrases, jeu='reglage'):
    """Phrases tirées des lignes retenues : [(banque, style, notes, gap, p)], toujours les mêmes."""
    out = []
    for d in chants(jeu):
        for t in d['taches']:
            if t['nom'] not in d['garde']:
                continue
            evts = extrait(t['evts'], d['tmap'], d['fin_extrait'])
            for gap, notes in chant.phrases(evts, d['tmap'], t['p']['transpose'], t['syl']):
                out.append((t['banque'], t['style'], notes, gap, t['p']))
    random.Random(2).shuffle(out)
    return out[:n_phrases]


def chrono(noms, tours=3, n_phrases=40):
    """Temps processeur et temps réel (1 fil sauf fN) des mêmes phrases pour chaque configuration, en alternance
    A/B/C/A/B/C (machine partagée : seuls les rapports entre configurations d'un même tour comptent). Les sessions
    sont refaites à chaque configuration pour qu'une seule tienne en mémoire (chargement non compté)."""
    ph = phrases_banc(n_phrases)
    sec = sum(n[-1]['t1'] - n[0]['t0'] + 0.45 for _, _, n, _, _ in ph)
    print(f'{len(ph)} phrases, {sec:.0f} s chantées, {tours} tours', flush=True)
    mesures = {n: [] for n in noms}
    for tour in range(tours):
        for nom in noms:
            attend_memoire(pause=False)
            _BANQUES.clear()
            chant._SESSIONS.clear()
            cfg = config(nom)
            ac = voc = tot = mur = 0.0
            modes = {mode_machine()}
            for bq, st, notes, gap, p in ph:
                modes.add(mode_machine())
                b = banque(bq, st, cfg)
                a0, v0 = b.acoustic.cpu, b.vocoder.cpu
                c, m = time.process_time(), time.perf_counter()
                chant.rend_phrase(b, notes, gap, params({'p': p}, cfg))
                tot += time.process_time() - c
                mur += time.perf_counter() - m
                ac += b.acoustic.cpu - a0
                voc += b.vocoder.cpu - v0
            modes.add(mode_machine())
            mesures[nom].append((tot / sec, ac / sec, voc / sec, mur / sec))
            print(f'tour {tour} {nom:28s} cpu/s {tot / sec:.3f}  ac {ac / sec:.3f}  voc {voc / sec:.3f}  '
                  f'mur/s {mur / sec:.3f}' + ('' if modes <= {'normal', 'garde'} else f'  NON VALABLE (machine {modes})'),
                  flush=True)
    # gain : médiane, sur les tours, du rapport à la première configuration du même tour
    m0 = np.array(mesures[noms[0]])
    for nom in noms:
        m = np.array(mesures[nom])
        g = m0[:, 0] / m[:, 0]
        print(f'{nom:28s} médiane cpu/s {np.median(m[:, 0]):.3f} (ac {np.median(m[:, 1]):.3f}, '
              f'voc {np.median(m[:, 2]):.3f}), mur/s {np.median(m[:, 3]):.3f} ; gain cpu x{np.median(g):.2f} '
              f'[{g.min():.2f}-{g.max():.2f}], mur x{np.median(m0[:, 3] / m[:, 3]):.2f}', flush=True)


def _tirages(nom_cfg, fichier=None):
    """Deux séries de deux tirages d'une même phrase, chacune dans des sessions neuves ; fichier : garde la 1re."""
    bq, st, notes, gap, p = sorted(phrases_banc(40), key=lambda x: x[2][-1]['t1'] - x[2][0]['t0'])[13]
    series = []
    for _ in range(2):
        _BANQUES.clear()
        chant._SESSIONS.clear()
        b = banque(bq, st, config(nom_cfg))
        series.append([chant.rend_phrase(b, notes, gap, p)[1] for _ in range(2)])
    if fichier:
        np.save(fichier, np.stack(series[0]))
    return series


def hasard(nom_cfg='ref'):
    """Le hasard d'onnxruntime (bruit du modèle acoustique et de la source du vocodeur) a une graine fixée par
    processus : des sessions neuves dans un même processus refont les mêmes tirages, un autre processus en fait
    d'autres. Les références ref, ref2, ref3 doivent donc venir de processus différents (c'est le cas : un
    « rend » par référence)."""
    import subprocess
    import tempfile
    d = lambda a, b: distance_mel(a, b)[0]  # noqa: E731
    (a1, a2), (b1, b2) = _tirages(nom_cfg)
    print(f'{nom_cfg} : sessions neuves, même processus : 1er tirage {d(a1, b1):.3f} dB, 2e {d(a2, b2):.3f} dB ; '
          f"tirages successifs d'une session : {d(a1, a2):.3f} dB")
    with tempfile.TemporaryDirectory(dir=str(LIV)) as t:
        f = Path(t) / 'autre.npy'
        subprocess.run([sys.executable, '-X', 'utf8', '-c', 'import sys; sys.argv = ["", ""]; '
                        'sys.path.insert(0, "essais"); import banc_synthese as B; '
                        f'B._tirages({nom_cfg!r}, {str(f)!r})'], check=True, capture_output=True)
        c1, c2 = np.load(f).astype(np.float32)
    print(f'{nom_cfg} : autre processus : 1er tirage {d(a1, c1):.3f} dB, 2e {d(a2, c2):.3f} dB')


def temps(jeu='reglage', nom_cfg='ref'):
    """Étape 1 : préparation, modèle acoustique, vocodeur, mixage, en secondes de calcul (1 fil) par seconde de
    chant. Modèles : mesurés sur les extraits rendus par « rend » ; préparation et mixage : chants entiers."""
    import shutil
    import tempfile
    from moteur import mixage, projet
    projet.RACINE = (LIV / 'projets').resolve()
    res = charge_res(nom_cfg, jeu)
    lignes = []
    for d in chants(jeu):
        if d['id'] not in res:
            continue
        L = res[d['id']]['lignes'].values()
        voix_s = sum(x['secondes_chant'] for x in L)
        ac = sum(x['ac_cpu'] for x in L) / voix_s
        voc = sum(x['voc_cpu'] for x in L) / voix_s
        autour = sum(x['cpu'] - x['ac_cpu'] - x['voc_cpu'] for x in L) / voix_s
        P = projet.Projet(d['projet'])
        n_lignes = len(d['taches'])
        stems = {t['nom']: (np.random.default_rng(0).standard_normal(int((d['duree'] + 2) * chant.SR)) * 0.05
                            ).astype(np.float32) for t in d['taches']}
        tr = {t['nom']: t['p']['transpose'] for t in d['taches']}
        dossier = Path(tempfile.mkdtemp(dir=LIV))
        c = time.process_time()
        mixage.mixe(stems, P.lignes(), P.partition, d['tmap'], tr, P.etat['reglages'], dossier, 'essai')
        t_mix = time.process_time() - c
        shutil.rmtree(dossier, ignore_errors=True)
        duree = d['duree']
        # par seconde de chant : toutes les lignes du chant
        x = {'id': d['id'], 'lignes': n_lignes, 'duree': duree,
             'phonemes': d['t_taches'] / duree, 'ac': ac * n_lignes, 'voc': voc * n_lignes,
             'autour': autour * n_lignes, 'mixage': t_mix / duree, 'lecture': d['t_lecture'] / duree}
        lignes.append(x)
        print(f"{d['id']} {n_lignes:2d} lignes {duree:5.0f} s : phonèmes {x['phonemes']:.3f}  acoustique {x['ac']:.2f}  "
              f"vocodeur {x['voc']:.2f}  autour {x['autour']:.3f}  mixage {x['mixage']:.3f}  (lecture "
              f"{x['lecture']:.3f})", flush=True)
    tot = {k: sum(x[k] * x['duree'] for x in lignes) / sum(x['duree'] for x in lignes)
           for k in ('phonemes', 'ac', 'voc', 'autour', 'mixage', 'lecture')}
    somme = sum(v for k, v in tot.items() if k != 'lecture')
    print(f'{len(lignes)} chants, {np.mean([x["lignes"] for x in lignes]):.1f} lignes en moyenne ; '
          'secondes de calcul (1 fil) par seconde de chant :')
    for k, v in tot.items():
        print(f'  {k:9s} {v:7.3f}  {100 * v / somme:5.1f} %' if k != 'lecture' else f'  {k:9s} {v:7.3f}  (hors synthèse)')
    voix_s = _somme(res, 'secondes_chant')
    print(f'par seconde de voix : acoustique {_somme(res, "ac_cpu") / voix_s:.3f}, vocodeur '
          f'{_somme(res, "voc_cpu") / voix_s:.3f}, total synthèse {_somme(res, "cpu") / voix_s:.3f}')


def _groupe_ancien(job):
    """Ancienne organisation : un processus par voix et style, toutes ses phrases à la suite, fils = cœurs / processus."""
    bq, st, fils, phs, cfg = job
    b = chant.Banque(bq, st, fils, cfg.get('ac'), cfg.get('voc'))
    for notes, gap, p in phs:
        chant.rend_phrase(b, notes, gap, params({'p': p}, cfg))
    return len(phs)


def repartition(jeu='reglage', processus=3):
    """Équilibre du travail sur les chants entiers (toutes les lignes), le coût d'une phrase étant proportionnel à sa
    durée (mesuré : pas de coût fixe par appel). Ancien : un processus par voix et style (au plus 3, groupes donnés
    au premier processus libre) ; nouveau : phrases distinctes réparties, les plus longues d'abord. Donne la durée du
    plus long processus rapportée au travail total / processus (1,00 = parfait)."""
    import heapq
    anc, nouv = [], []
    for d in chants(jeu):
        groupes = {}
        for t in d['taches']:
            for k, _, notes in chant.phrases_ligne(t['evts'], t['syl'], d['tmap'], t['p']):
                groupes.setdefault((t['banque'], t['style']), {})[k] = notes[-1]['t1'] - notes[0]['t0'] + 0.45
        travail = {g: sum(v.values()) for g, v in groupes.items()}
        total = sum(travail.values())
        w = min(len(groupes), processus)
        fins = [0.0] * w
        for g in groupes:  # ex.map : chaque groupe au premier processus libre, dans l'ordre
            i = fins.index(min(fins))
            fins[i] += travail[g]
        anc.append(max(fins) / (total / processus))
        tas = [0.0] * processus
        for c in sorted((c for v in groupes.values() for c in v.values()), reverse=True):
            heapq.heappush(tas, heapq.heappop(tas) + c)
        nouv.append(max(tas) / (total / processus))
        print(f"{d['id']} {len(d['taches']):2d} lignes, {len(groupes)} voix : ancien {anc[-1]:.2f}, nouveau "
              f"{nouv[-1]:.2f}", flush=True)
    print(f'{len(anc)} chants, {processus} processus : plus long processus / idéal, ancien {np.mean(anc):.2f} '
          f'(médiane {np.median(anc):.2f}), nouveau {np.mean(nouv):.2f} ; gain moyen x{np.mean(np.array(anc) / nouv):.2f}')


DUREE_MAX = 20.0  # secondes : phrases plus longues écartées du banc « parallele » (mémoire : ~1,3 Go par processus
                  # pour une phrase de 40 s au vocodeur, budget de 3 Go sur la machine partagée)


def parallele(orgas, tours=2, n_phrases=24, coeurs=4, nom_cfg='ref'):
    """Temps (mur) pour rendre les mêmes phrases avec coeurs fils en tout : « PxT » = P processus de T fils, phrases
    réparties (projet.synthese) ; « ancien » = un processus par voix (projet.py avant le chantier 02)."""
    from moteur import projet
    cfg = config(nom_cfg)
    ph = [x for x in phrases_banc(10 ** 6) if x[2][-1]['t1'] - x[2][0]['t0'] <= DUREE_MAX][:n_phrases]
    sec = sum(n[-1]['t1'] - n[0]['t0'] + 0.45 for _, _, n, _, _ in ph)
    print(f'{len(ph)} phrases, {sec:.0f} s chantées, {coeurs} cœurs, configuration {nom_cfg}', flush=True)
    jobs = [(bq, st, notes, gap, params({'p': p}, cfg)) for bq, st, notes, gap, p in ph]
    ordre = sorted(jobs, key=lambda j: -(j[2][-1]['t1'] - j[2][0]['t0']))
    mesures = {o: [] for o in orgas}
    for tour in range(tours):
        for o in orgas:
            attend_memoire(pause=False)
            t0 = time.perf_counter()
            if o == 'ancien':
                groupes = {}
                for bq, st, notes, gap, p in jobs:
                    groupes.setdefault((bq, st), []).append((notes, gap, p))
                workers = max(1, min(len(groupes), 3))
                fils = max(1, coeurs // workers)
                with ProcessPoolExecutor(workers) as ex:
                    list(ex.map(_groupe_ancien, [(bq, st, fils, v, cfg) for (bq, st), v in groupes.items()]))
            else:
                P, T = map(int, o.split('x'))
                with ProcessPoolExecutor(P, initializer=projet._init_synthese, initargs=(T,)) as ex:
                    list(ex.map(projet._rend_phrase, ordre))
            mur = time.perf_counter() - t0
            mesures[o].append(mur)
            print(f'tour {tour} {o:8s} {mur:6.1f} s mur, {mur / sec:.3f} s par seconde chantée', flush=True)
    base = np.median(mesures[orgas[0]])
    for o in orgas:
        print(f'{o:8s} médiane {np.median(mesures[o]):6.1f} s  ({np.median(mesures[o]) / sec:.3f} s/s)  '
              f'gain x{base / np.median(mesures[o]):.2f}')


if __name__ == '__main__':
    cmd = sys.argv[1]
    args = [a for a in sys.argv[2:] if not a.startswith('--')]
    if cmd == 'prepare':
        prepare(int(args[0]), int(args[1]), int(args[2]) if len(args) > 2 else 1)
    elif cmd == 'rend':
        rend(args[0], args[1] if len(args) > 1 else 'reglage', int(args[2]) if len(args) > 2 and args[2] != '0'
             else None, int(args[3]) if len(args) > 3 else 4, '--garde' in sys.argv,
             next((int(a[7:]) for a in sys.argv if a.startswith('--fils=')), None))
    elif cmd == 'remesure':
        jeu = args[-1] if args[-1] in ('reglage', 'controle') else 'reglage'
        remesure([a for a in args if a not in ('reglage', 'controle')], jeu)
    elif cmd == 'prononce':
        prononce(args[0], int(args[1]) if len(args) > 1 else 40, args[2] if len(args) > 2 else 'reglage')
    elif cmd == 'juge':
        jeu = args[-1] if args[-1] in ('reglage', 'controle') else 'reglage'
        juge([a for a in args if a not in ('reglage', 'controle')], jeu)
    elif cmd == 'parallele':
        nums = [int(a) for a in args if a.isdigit()]
        parallele([a for a in args if not a.isdigit()], *nums)
    elif cmd == 'repartition':
        repartition(args[0] if args else 'reglage', int(args[1]) if len(args) > 1 else 3)
    elif cmd == 'temps':
        temps(*args)
    elif cmd == 'hasard':
        hasard(*args)
    elif cmd == 'chrono':
        nums = [int(a) for a in args if a.isdigit()]
        chrono([a for a in args if not a.isdigit()], *nums)
