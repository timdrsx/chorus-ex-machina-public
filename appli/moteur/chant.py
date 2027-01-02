"""Voix chantée DiffSinger (modèles ONNX, sur processeur ou carte graphique : accelerateur.py).

Une ligne est découpée en phrases aux silences ; chaque phrase est synthétisée d'un
bloc : phonèmes placés sur la grille temporelle de la partition, hauteur dessinée
note à note (transitions douces, vibrato sur les notes longues).
"""
import bisect
import hashlib
import json
import math
import os
from fractions import Fraction as F
from pathlib import Path

import numpy as np
import onnxruntime as ort
import yaml

from . import accelerateur

SR = 44100
HOP = 512
FPS = SR / HOP
VOIX_DIR = Path(__file__).resolve().parent.parent / 'voix'
if not VOIX_DIR.exists():  # voix déjà téléchargées pour l'outil en ligne de commande
    VOIX_DIR = Path(__file__).resolve().parent.parent.parent / 'outil' / 'voix'
# copie des voix sur le disque de Linux (WSL, essais/installe_wsl.py) : chaque processus de synthèse y lit ~1 Go de
# modèles, bien plus vite que sur /mnt/c ; ignorée si le dossier manque (par exemple côté Windows)
if os.environ.get('CHORUS_VOIX') and Path(os.environ['CHORUS_VOIX']).is_dir():
    VOIX_DIR = Path(os.environ['CHORUS_VOIX'])


def banques():
    """Voix installées : {id: {nom, styles, langues}}."""
    out = {}
    for d in sorted(VOIX_DIR.iterdir()) if VOIX_DIR.exists() else []:
        cfg = d / 'configs' / 'dsconfig.yaml'
        if not cfg.exists():
            continue
        c = yaml.safe_load(open(cfg, encoding='utf-8'))
        nom = d.name
        ch = d / 'configs' / 'character.yaml'
        if ch.exists():
            nom = yaml.safe_load(open(ch, encoding='utf-8')).get('name', nom)
        langs = json.load(open(d / 'configs' / c['languages'], encoding='utf-8'))
        out[d.name] = {'nom': nom, 'styles': [s.split('/')[-1] for s in c['speakers']], 'langues': sorted(langs)}
    return out


_SESSIONS = {}
# mémoire de travail rendue après chaque appel (une longue phrase demande plus d'1 Go au vocodeur)
RUN = ort.RunOptions()
RUN.add_run_config_entry('memory.enable_memory_arena_shrinkage', 'cpu:0')


def _empreinte(chemin):
    f = Path(chemin)
    taille = f.stat().st_size
    with open(f, 'rb') as x:
        debut = x.read(1 << 20)
        x.seek(max(0, taille - (1 << 20)))
        fin = x.read()
    return taille, hashlib.sha1(debut + fin).hexdigest()


# options de session onnxruntime (add_session_config_entry), réglées par le banc du chantier 02
OPTIONS = {}


def session(chemin, threads=0, role=None):
    """Session onnxruntime partagée dans le processus : Albus et Llane ont le même modèle acoustique et le même
    vocodeur (fichiers identiques), et chaque style n'a pas à recharger les modèles. role : 'acoustique' ou
    'vocodeur' (accelerateur.MODELES dit lesquels vont sur la carte graphique)."""
    cle = (_empreinte(chemin), threads, tuple(sorted(OPTIONS.items())), role)
    if cle not in _SESSIONS:
        def options():
            so = ort.SessionOptions()
            so.intra_op_num_threads = threads
            for k, v in OPTIONS.items():
                so.add_session_config_entry(k, v)
            return so
        # processeur, ou carte graphique si accelerateur.py la retient pour ce rôle (aucun par défaut, chantier H)
        _SESSIONS[cle] = accelerateur.session(chemin, options, role)
    return _SESSIONS[cle]


# Modèles allégés (chantier 02, fabriqués par essais/allege_modeles.py, jamais publiés : licence LUNAI). Chacun est
# utilisé à la place du modèle de la voix seulement si celui-ci est le fichier d'où il a été tiré (origines.json).
ALLEGES = Path(__file__).resolve().parent.parent.parent / 'livraisons' / '02' / 'modeles'
# Retenus (mesurés sur 32 chants du réglage et 12 du contrôle : justesse, distance aux références, texture et
# prononciation égales à un autre tirage de référence) : vocodeur aux convolutions écrites en 2D, poids en float16
# (calcul en float32, fichiers moitié moins lourds : 205 → 103 Mo et 57 → 28,5 Mo) et vocodeur par morceaux à phase
# reprise (VocodeurParMorceaux : plus fidèle sur les longues phrases, mémoire bornée, ~3 % plus lent).
VOCODEUR_ALLEGE = 'vocodeur_2d_fp16_morceaux.onnx'
ACOUSTIQUE_ALLEGE = 'acoustique_fp16.onnx'
# Réglage « brouillon » (écoutes de contrôle) : 4 passes et vocodeur en int8 sur ses 3 premiers étages, par morceaux
# (~2,3 à 2,5 fois moins de calcul que la référence). Mesuré sur le réglage et le contrôle : justesse, distance aux
# références et prononciation égales ; spectre un peu plus lisse (-3,5 % de variation d'une trame à l'autre) et
# niveau un peu plus fort (+0,4 à +0,9 dB selon les bandes, effacé par le mixage qui ramène chaque piste au même
# niveau).
PASSES_BROUILLON = 4
# Réglage « rapide » du site (rapport 31) : 8 passes d'une méthode plus précise, greffée dans le modèle du site seulement. Hors du
# site (RAPIDE faux), un projet réglé ainsi se chante en qualité standard : 8 passes ordinaires seraient deux fois moins justes.
PASSES_RAPIDES = 8
RAPIDE = False


def passes(qualite):
    return 20 if qualite == PASSES_RAPIDES and not RAPIDE else qualite


VOCODEUR_BROUILLON = 'vocodeur_2d_int8_e012_fp16_morceaux.onnx'


# Vocodeur par morceaux à phase reprise (idée et première version : chantier 03, essais/gpu_chant.py, d'après le
# chantier 04). Le vocodeur d'origine cumule la phase de sa source en float32 et dérive sur les longues phrases
# (écart relatif de l'onde à un calcul exact : 0,002 à 3 000 trames, 0,013 à 5 000) et sa mémoire croît avec la
# longueur. Un vocodeur « _morceaux » (allege_modeles.py morceaux) reçoit son hasard en entrée : il est appelé par
# morceaux de MORCEAU trames (plus MARGE de part et d'autre, sortie jetée), chacun partant de la phase cumulée en
# float64 où la source du vocodeur entier en serait.
PHASES = '/generator/m_source/l_sin_gen/RandomUniform_output_0'
BRUIT = '/generator/m_source/l_sin_gen/RandomNormalLike_output_0'
MORCEAU, MARGE = 1024, 32


def phases_depart(f0):
    """Phase (en tours) de la fondamentale au début de chaque trame, comme la source du vocodeur : avance par trame
    f0 × HOP / SR ramenée dans [-0,5 ; 0,5[ (float32), cumulée en float64, modulo 1."""
    avance = (f0.astype(np.float32) / np.float32(SR)) * np.float32(HOP)
    w = np.fmod(avance + np.float32(0.5), np.float32(1)) - np.float32(0.5)
    cum = np.fmod(np.cumsum(w, dtype=np.float64), 1.0)
    return np.concatenate([[0.0], cum[:-1]])


class VocodeurParMorceaux:
    """Remplace la session d'un vocodeur « _morceaux » (même méthode run). Le bruit est tiré par blocs de MORCEAU
    trames, chacun avec sa graine : deux morceaux voisins voient le même bruit dans leurs marges. La mémoire ne
    croît plus avec la longueur de la phrase."""

    def __init__(self, s, taille=MORCEAU, marge=MARGE):
        self.s, self.taille, self.marge = s, taille, marge

    def __getattr__(self, nom):
        return getattr(self.s, nom)

    def _bruit(self, graine, a, b):
        T = self.taille
        blocs = [np.random.default_rng((graine, k + 1)).standard_normal((T * HOP, 9), dtype=np.float32)
                 for k in range(a // T, (b - 1) // T + 1)]
        x = np.concatenate(blocs) if len(blocs) > 1 else blocs[0]
        d = (a // T) * T
        return x[(a - d) * HOP:(b - d) * HOP][None]

    def run(self, noms, feed, options=None):
        mel, f0 = feed['mel'], feed['f0']
        n, T, M = mel.shape[1], self.taille, self.marge
        graine = int(np.random.randint(2 ** 31))
        phases = np.random.default_rng((graine, 0)).random((1, 1, 9), dtype=np.float32)
        phases[0, 0, 0] = 0  # fondamentale à phase nulle, comme le ScatterND du modèle d'origine
        if n <= T:
            return self.s.run(noms, {'mel': mel, 'f0': f0, PHASES: phases, BRUIT: self._bruit(graine, 0, n)}, options)
        depart = phases_depart(f0[0])
        h = np.arange(1, 10, dtype=np.float64)
        out = np.zeros((1, n * HOP), np.float32)
        for a in range(0, n, T):
            b = min(n, a + T)
            s, e = max(0, a - M), min(n, b + M)
            ph = np.mod(phases.astype(np.float64) + h * float(depart[s]), 1.0).astype(np.float32)
            y = self.s.run(noms, {'mel': mel[:, s:e], 'f0': f0[:, s:e], PHASES: ph,
                                  BRUIT: self._bruit(graine, s, e)}, options)[0]
            out[:, a * HOP:b * HOP] = y[:, (a - s) * HOP:(b - s) * HOP]
        return [out]


def vocodeur_session(s):
    """La session telle quelle, ou le vocodeur par morceaux si elle attend son hasard en entrée."""
    return VocodeurParMorceaux(s) if PHASES in {i.name for i in s.get_inputs()} else s


def allege(nom, original):
    """Chemin du modèle allégé « nom » s'il a été tiré de « original », sinon « original »."""
    if not nom:
        return original
    try:
        origines = json.loads((ALLEGES / 'origines.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return original
    f = ALLEGES / nom
    if f.exists() and origines.get(nom) == list(_empreinte(original)):
        return f
    return original


class Banque:
    def __init__(self, ident, style='standard', threads=0, acoustique=None, vocodeur=None, brouillon=False):
        """acoustique, vocodeur : autres fichiers ONNX compatibles ; par défaut les modèles allégés retenus s'ils
        correspondent à ceux de la voix (allege), sinon ceux de la voix. brouillon : vocodeur du réglage
        « brouillon »."""
        root = VOIX_DIR / ident / 'configs'
        cfg = yaml.safe_load(open(root / 'dsconfig.yaml', encoding='utf-8'))
        self.ident, self.style, self.threads = ident, style, threads
        self.phonemes = json.load(open(root / cfg['phonemes'], encoding='utf-8'))
        self.langs = json.load(open(root / cfg['languages'], encoding='utf-8'))
        self.acoustic = session(acoustique or allege(ACOUSTIQUE_ALLEGE, root / cfg['acoustic']), threads, 'acoustique')
        voc = yaml.safe_load(open(root / cfg['vocoder'] / 'vocoder.yaml', encoding='utf-8'))
        nom_voc = VOCODEUR_BROUILLON if brouillon else VOCODEUR_ALLEGE
        self.vocoder = vocodeur_session(session(vocodeur or allege(nom_voc, root / cfg['vocoder'] / voc['model']),
                                                threads, 'vocodeur'))
        self.max_depth = float(cfg.get('max_depth', 1.0))
        emb = next((s for s in cfg['speakers'] if s.split('/')[-1] == style), cfg['speakers'][0])
        self.spk = np.fromfile(root / (emb + '.emb'), dtype=np.float32)

    def token(self, ph):
        if ph not in self.phonemes and '/' in ph:
            ph = ph.split('/')[1]  # phonème commun à toutes les langues (hh, cl, AP...)
        return self.phonemes[ph], (self.langs.get(ph.split('/')[0], 0) if '/' in ph else 0)


# --- temps ------------------------------------------------------------------------

class CarteTemps:
    """Noires -> secondes : tempos, vitesse, points d'orgue (allongés, suivis d'une respiration).

    Un tempo {t, qpm} tient jusqu'au suivant (palier). Avec « progressif », la pulsation va linéairement (en noires)
    de qpm à qpm_fin (à défaut : le qpm du tempo suivant) jusqu'au tempo suivant (ou la fin) : ritardando,
    accelerando. Le temps écoulé est alors l'intégrale de 60 / qpm(x) dx = 60 / pente * ln(qpm(b) / qpm(a)).
    """

    def __init__(self, fin, tempos, vitesse=1.0, avance=0.0, tempo_defaut=90.0,
                 points_orgue=(), allonge=1.0, pause_po=0.0, depart=0):
        tempos = sorted(tempos, key=lambda x: F(x['t']))
        bps = {F(0), F(fin)} | {F(t['t']) for t in tempos}
        po = []
        if allonge != 1 or pause_po:
            for a, b in points_orgue:
                bps |= {F(a), F(b)}
                po.append((F(a), F(b)))
        bps = sorted(x for x in bps if 0 <= x <= fin)
        # rampes : (début, fin, qpm de départ, qpm d'arrivée)
        rampes = []
        for i, t in enumerate(tempos):
            if not t.get('progressif'):
                continue
            t0 = F(t['t'])
            t1 = F(tempos[i + 1]['t']) if i + 1 < len(tempos) else F(fin)
            q1 = t.get('qpm_fin') or (tempos[i + 1]['qpm'] if i + 1 < len(tempos) else None)
            if q1 and t1 > t0 and float(q1) > 0:
                rampes.append((t0, t1, float(t['qpm']), float(q1)))
        self.q, self.s, self.spq, self.pente = [], [], [], []
        sec = avance
        ti = 0
        qpm = tempos[0]['qpm'] if tempos and tempos[0]['t'] == 0 else tempo_defaut
        fins_po = {b for _, b in po}
        for a, b in zip(bps, bps[1:]):
            while ti < len(tempos) and F(tempos[ti]['t']) <= a:
                qpm = tempos[ti]['qpm']
                ti += 1
            if a in fins_po:
                sec += pause_po
            k = allonge if any(x <= a < y for x, y in po) else 1.0
            r = next((r for r in rampes if r[0] <= a < r[1]), None)
            qa, pente = float(qpm), 0.0
            if r is not None:
                pente = (r[3] - r[2]) / float(r[1] - r[0])
                qa = r[2] + pente * float(a - r[0])
            # par noire : secondes au début du segment ; pente en (noires/min) par noire, ramenée à la vitesse
            self.q.append(a)
            self.s.append(sec)
            self.spq.append(60.0 / qa / vitesse * k)
            self.pente.append(pente / qa)
            sec += self._duree(len(self.q) - 1, float(b - a))
        self.total = sec
        self.fin = F(fin)
        # « depart » (en noires) tombe à « avance » secondes : ce qui précède n'est pas rendu
        self.depart = F(depart)
        dec = self(depart) - avance
        self.s = [x - dec for x in self.s]
        self.total -= dec

    def _duree(self, i, d):
        """Secondes des d noires à partir du début du segment i. Pente relative r : qpm(x) = qpm(a) * (1 + r x)."""
        r = self.pente[i]
        if abs(r * d) < 1e-9:
            return d * self.spq[i]
        return self.spq[i] * math.log1p(r * d) / r

    def __call__(self, x):
        x = F(x)
        i = max(0, bisect.bisect_right(self.q, x) - 1)
        return self.s[i] + self._duree(i, float(x - self.q[i]))

    def qpm_a(self, x):
        i = max(0, bisect.bisect_right(self.q, F(x)) - 1)
        return 60.0 / self.spq[i] * (1 + self.pente[i] * float(F(x) - self.q[i]))

    def cle(self):
        """Ce qui fixe la carte (clé de cache des pistes) ; sans rampe, la même qu'avant les rampes."""
        base = (self.q, self.s, self.spq)
        return base + (self.pente,) if any(self.pente) else base


# --- phrases ----------------------------------------------------------------------

def phrases(evts, tmap, transpose, syllabes):
    """Découpe aux silences. syllabes[i] = (phonèmes, noyau, voyelles) de l'évènement i.

    Renvoie [(silence qui précède en s, notes)], note = {t0, t1, midi, ph}.
    """
    out, cur = [], []
    last_end = None
    for i, e in enumerate(evts):
        if e['pitch'] is None:
            if cur:
                out.append(cur)
                cur = []
            continue
        n = {'t0': tmap(e['t']), 't1': tmap(F(e['t']) + F(e['dur'])), 'midi': e['pitch'] + transpose,
             'ph': syllabes.get(i)}
        if not cur:
            cur = [10.0 if last_end is None else n['t0'] - last_end]
        cur.append(n)
        last_end = n['t1']
    if cur:
        out.append(cur)
    return [(c[0], c[1:]) for c in out]


# version du placement des phonèmes : entre dans la clé du cache des lignes (projet.taches), pour que les lignes
# chantées avec un ancien placement soient rechantées
VERSION_PLAN = 11
REPRISE = 0.08  # durée (s) de la fermeture qui sépare une note répétée sans syllabe de la précédente (chantier L)
VOYELLE_GARDEE = 0.45  # part de sa durée qu'une voyelle garde quand les consonnes voisines la grignotent


def _avance_finales(seq, iv, t):
    """L'attaque de la syllabe suivante commence en t : la voyelle seq[iv] et ses consonnes finales doivent finir en t.

    Les finales gardent leur durée et la voyelle raccourcit (jusqu'à VOYELLE_GARDEE de sa durée) ; au-delà, les finales
    sont serrées à proportion. Avant, seule la dernière était coupée en t, et comme l'attaque suivante démarre plus tôt
    que la fin de note, elle recevait une durée négative : « Have you heard that » était chanté « Ha you hear tha »."""
    fin = seq[-1][2]
    if fin <= t:
        return
    p, a, b = seq[iv]
    if iv == len(seq) - 1:  # syllabe ouverte : la voyelle s'arrête où commence l'attaque
        seq[iv] = (p, a, min(b, t))
        return
    finales = sum(y - x for _, x, y in seq[iv + 1:])
    b2 = min(t, max(t - finales, a + VOYELLE_GARDEE * (b - a)))
    seq[iv] = (p, a, b2)
    k = max(0.0, t - b2) / finales if finales > 0 else 0.0
    x = b2
    for j in range(iv + 1, len(seq)):
        q, u, v = seq[j]
        seq[j] = (q, x, x + (v - u) * min(k, 1.0))
        x = seq[j][2]


# Respiration à chaque début de phrase (chantier voix 3, p['souffle'] = 'phrase') : un chanteur respire à chaque
# silence qui le permet, plus longtemps après une longue phrase. Avant (p['souffle'] absent) : seulement après un
# silence de plus de 0,6 s, durée min(0,45 ; silence / 2).
SOUFFLE_MIN = 0.12      # s : plus court, pas de respiration
SOUFFLE_BASE = 0.25     # s : après une phrase très courte
SOUFFLE_PENTE = 0.03    # s de souffle en plus par seconde de la phrase précédente
SOUFFLE_MAX = 0.6       # s
SOUFFLE_PREMIERE = 0.45  # s : avant la première phrase de la ligne
SOUFFLE_MARGE = 0.05    # s laissées libres après la fin de la phrase précédente (relâche de la dernière note)
SOUFFLE_AVANT_ATTAQUE = 0.03  # s entre la fin du souffle et la première consonne


def respiration(p):
    """Mode de respiration de plan_phonemes selon les réglages : False, True (ancienne règle) ou 'phrase'."""
    r = p.get('respirations', True)
    return 'phrase' if r and p.get('souffle') == 'phrase' else bool(r)


def duree_souffle(gap, avant, attaque, ecart=SOUFFLE_AVANT_ATTAQUE):
    """Durée (s) de la respiration avant une phrase (0 : pas de respiration). gap : silence avant la première note ;
    avant : durée de la phrase précédente (None : première phrase de la ligne) ; attaque : durée des consonnes
    d'attaque, chantées avant le temps. Le souffle tient entre la fin de la phrase d'avant (plus SOUFFLE_MARGE) et
    l'attaque (moins SOUFFLE_AVANT_ATTAQUE) : il ne décale ni l'attaque ni la note d'avant."""
    voulu = SOUFFLE_PREMIERE if avant is None else min(SOUFFLE_MAX, SOUFFLE_BASE + SOUFFLE_PENTE * avant)
    place = gap - attaque - ecart - (0.0 if avant is None else SOUFFLE_MARGE)
    b = min(voulu, place)
    return b if b >= SOUFFLE_MIN else 0.0


# Consonnes selon la note (chantier voix 4). Les durées fixes (attaque 0,07 s, finale 0,06 s) donnent des finales
# faibles (51 % des consonnes finales jugées faibles sur l'échantillon de banc_naturel, contre 29 % des attaques) :
# un chanteur pose ses finales plus nettement sur une note longue, et attaque plus nettement après une voyelle tenue.
# Sur une note brève, rien ne change (la voyelle garde sa place).
FINALE_COURTE = 0.06    # s : consonne finale d'une note de NOTE_COURTE s ou moins (durée fixe d'avant)
FINALE_LONGUE = 0.11    # s : consonne finale d'une note de NOTE_LONGUE s ou plus
FINALE_CAP = 0.2        # s : au plus, toutes les finales d'une note longue (0,16 s sinon), et 30 % de la note
ATTAQUE_COURTE = 0.07   # s : consonne d'attaque après une voyelle de NOTE_COURTE s ou moins (durée fixe d'avant)
ATTAQUE_LONGUE = 0.10   # s : après une voyelle de NOTE_LONGUE s ou plus (toujours dans la place « room »)
GLISSANTES = {'y', 'w', 'uy'}  # semi-voyelles (« na-tion », « roi », « nuit »), quelle que soit la table de phonèmes
GLISSANTE = 0.06        # s : semi-voyelle après une autre consonne d'attaque, chantée sur le temps (25 % de la note au plus)
AVANT_GLISSANTE = 0.09  # s : consonne qui la précède, avant le temps (toujours dans la place « room »)
SIFFLANTES = {'s', 'sh', 'f'}  # sourdes tenues : trop brèves, la voix les chante presque muettes (« na-tion », « pas-sions »)
AVANT_GLISSANTE_SIFFLANTE = 0.14  # s : l'une d'elles devant une semi-voyelle, aussi forte alors que les autres « s »
PLACE_SIFFLANTE = 0.7   # part au plus de la voyelle d'avant qu'elle prend alors
OCCLUSIVES_Y = {'fr/d', 'fr/b'}  # devant « y » sur une note grave, la voix les ferme mal : « ra-yant » (« ra-diant », rapport 40)
FERMETURE_Y = 0.045     # s : bouche fermée ('cl') avant l'une d'elles ; 60 ms et un « i » à la place du « y » sonnaient forcés
OCCLUSIVE_Y = 0.08      # s : la consonne elle-même ; le « y » garde sa durée ordinaire
GRAVE_Y = 53            # midi (fa3) : essayé et écouté à la basse seulement
FRICATIVES_GRAVES = {'fr/z', 'fr/j'}  # « lé-sion », « joie » : même défaut, gain à la basse seulement (rapport 41)
# « oi » après une consonne (« voix », « foi », « croix ») : un vrai « ou » avant le « w », sur le temps (25 % de la note au plus) ; seul, le
# « w » ne s'entendait que 4 à 40 ms, « vua », « fua » (rapport 42).
OI = (('fr/ou', 0.07), ('fr/w', 0.05))
# Le son d'une autre langue de la même voix, choisi à l'écoute (rapport 42) : le « v » français de « voix » se perd (« wa »), le « s » de
# « suis » devient « z » dans le grave. (attaque) : (consonne, durée avant le temps, grave seulement, sons chantés sur le temps avant la voyelle)
EMPRUNTS = {('fr/v', 'fr/w'): ('pt/v', 0.09, False, OI),
            ('fr/s', 'fr/uy'): ('en/s', 0.11, True, (('fr/uy', GLISSANTE),))}
AVANT_GLISSANTE_SONORE = 0.11  # s : l'une d'elles devant une semi-voyelle, sur une note grave
# Devant une voyelle ordinaire (« fête », « va », « paix »), 70 ms sont trop peu : « v » s'efface, « s » devient « z », « p » devient « b »
# (rapport 43). Ces consonnes seules en attaque prennent jusqu'à TENUE s, dans la place « room ».
TENUES = {'fr/f', 'fr/s', 'fr/sh', 'fr/v', 'fr/z', 'fr/j', 'fr/p', 'fr/t', 'fr/k'}
TENUE = 0.11
# Le « f » est chanté 10 à 14 dB sous « s » et « ch » et s'éteint avant la voyelle (« foi ») : l'allonger n'y fait rien, on le remonte.
F_NIVEAU = -15.0        # dB : niveau visé, contre la voyelle qui suit
F_GAIN = 9.0            # dB : au plus
# « r » en fin de syllabe (« force », « porte », « mer ») : 60 ms de « fr/r » ne raclaient pas assez. L'autre « r » français de la voix, plus
# long, choisi à l'écoute (rapport 43) ; devant une voyelle (« mer et »), rien ne change.
VOYELLES_FR = {'fr/' + v for v in ('ah', 'ae', 'eh', 'ee', 'ih', 'oh', 'oo', 'ou', 'uh', 'oe', 'en', 'in', 'on')}
R_FINAL = 'fr/rx'
R_FINAL_DUREE = 0.1     # s : pris sur la voyelle d'avant, qui garde 55 % du temps des deux
NOTE_COURTE = 0.4
NOTE_LONGUE = 1.0


def _selon_note(d, courte, longue):
    """Durée d'une consonne qui va de « courte » (note ou voyelle de NOTE_COURTE s ou moins) à « longue » (NOTE_LONGUE
    s ou plus), linéaire entre les deux."""
    k = min(1.0, max(0.0, (d - NOTE_COURTE) / (NOTE_LONGUE - NOTE_COURTE)))
    return courte + k * (longue - courte)


def groupes(notes):
    """Syllabes chantées de la phrase : [{t0, t1, ph: (phonèmes, noyau, voyelles)[, reprise]}] (mélismes fondus,
    note répétée sans syllabe rechantée sur la voyelle en cours)."""
    groups = []
    prec = None
    for n in notes:
        if n['ph'] or not groups:
            ph = n['ph'] or (['it/a'], 0, {'it/a'})
            groups.append({'t0': n['t0'], 't1': n['t1'], 'ph': ph, 'midi': n.get('midi')})
        elif prec is not None and n['midi'] == prec['midi']:
            # note répétée sans syllabe (lignes.py ne colle que les notes liées) : nouvelle attaque sur la voyelle de
            # la syllabe en cours, dont les consonnes finales passent à la dernière note
            ph, nuc, voy = groups[-1]['ph']
            groups[-1]['ph'] = (ph[:nuc + 1], nuc, voy)
            groups.append({'t0': n['t0'], 't1': n['t1'], 'ph': (ph[nuc:], 0, voy), 'reprise': True})
        else:
            groups[-1]['t1'] = n['t1']
        prec = n
    return groups


def _r_final(seq):
    """Plan où chaque « r » français de fin de syllabe (après une voyelle, devant une consonne ou un silence) est R_FINAL, plus long."""
    out = list(seq)
    for i in range(1, len(out)):
        (v, x, _), (c, _, b) = out[i - 1], out[i]
        suivant = out[i + 1][0] if i + 1 < len(out) else 'SP'
        if c == 'fr/r' and v in VOYELLES_FR and suivant not in VOYELLES_FR and suivant.split('/')[-1] not in GLISSANTES:
            a = b - min(R_FINAL_DUREE, 0.45 * (b - x))
            out[i - 1], out[i] = (v, x, a), (R_FINAL, a, b)
    return out


def plan_phonemes(notes, gap, respirer, avant=None, durees=None, p=None):
    """[(phonème, début, fin)] en secondes absolues.

    Les consonnes d'attaque sont placées juste avant le temps (prises sur la voyelle
    précédente ou sur le silence), la voyelle tient la note, les consonnes finales
    sont chantées en fin de note, avancées s'il le faut pour finir avant l'attaque suivante
    (aucun phonème n'a une durée nulle ou négative).
    respirer : False, True (respiration après un silence de plus de 0,6 s) ou 'phrase' (duree_souffle, avec
    avant = durée de la phrase précédente).
    durees : [(durées des consonnes d'attaque, durées des consonnes finales)] (s) de chaque groupe (groupes()),
    prédites par le modèle de durée de la voix (durees.py) ; elles remplacent les durées fixes, dans la même place
    (au plus « room » avant le temps, au plus « cap » en fin de note) : les voyelles commencent toujours sur le temps.
    Si durees.repartir (durees.Durees) : seul le partage du temps entre les consonnes suit le modèle, le temps total
    des attaques et des finales reste celui des durées fixes.
    Consonne + semi-voyelle (« na-tion », « pas-sions », rapport 36) après une note trop courte pour les loger toutes
    deux : la semi-voyelle commence sur le temps, comme une voyelle, et laisse la place d'avant à la consonne ;
    p['glissantes'] = 'avant' : l'ancien plan, où les deux se serraient avant le temps (46 ms chacune après une double
    croche : « ten-ta-tchon »).
    « d » ou « b » + « y » (« ra-diant », « Dieu », rapport 40) sur une note grave, dans la phrase, quand la place suffit :
    une brève fermeture avant la consonne, un peu plus longue, tout avant le temps.
    « s », « ch », « f » français + semi-voyelle après une note plus longue (« ciel », « chien », « foi », rapport 41) : la
    consonne dure AVANT_GLISSANTE_SIFFLANTE là aussi ; « z », « j » AVANT_GLISSANTE_SONORE, sur une note grave.
    « voix », et « suis » sur une note grave (rapport 42) : consonne d'une autre langue (EMPRUNTS), semi-voyelle sur le temps.
    « oi » après une consonne (« foi », « croix », rapport 42) : « ou » puis « w » sur le temps (OI), consonnes de même durée avant lui.
    « f », « s », « ch », « v », « z », « j », « p », « t », « k » français seuls devant une voyelle (rapport 43) : TENUE si la place suffit.
    « r » français en fin de syllabe (rapport 43) : l'autre « r » de la voix, R_FINAL_DUREE (_r_final).
    p : réglages de la voix (chantier voix 4) ; p['finales'] = 'note' : consonnes finales plus longues sur les notes
    longues (_selon_note) ; p['attaques'] = 'note' : consonnes d'attaque plus longues après une voyelle tenue ;
    p['souffle_ecart'] : silence (s) entre la fin de la respiration et la première consonne (SOUFFLE_AVANT_ATTAQUE).
    """
    p = p or {}
    finales_note = p.get('finales') == 'note'
    attaques_note = p.get('attaques') == 'note'
    ecart = float(p.get('souffle_ecart', SOUFFLE_AVANT_ATTAQUE))
    groups = groupes(notes)
    repartir = getattr(durees, 'repartir', False)
    seq = []
    vs = ve = iv = None
    for gi, g in enumerate(groups):
        ph, nuc, voy = g['ph']
        onset, vowel, coda = ph[:nuc], ph[nuc], ph[nuc + 1:]
        room = (ve - vs) * 0.45 if seq else min(0.2, 0.35 * gap)
        base = 0.07
        if attaques_note:
            base = _selon_note(ve - vs if seq else gap, ATTAQUE_COURTE, ATTAQUE_LONGUE)
        glen = g['t1'] - g['t0']
        glisse = 0.0
        grave = g.get('midi') is not None and g['midi'] <= GRAVE_Y
        emprunt = EMPRUNTS.get(tuple(onset)) if durees is None and p.get('glissantes') != 'avant' else None
        if emprunt and (grave or not emprunt[2]):
            total = sum(d for _, d in emprunt[3])
            glisse = min(total, 0.25 * glen)
            onset = [emprunt[0], *(c for c, _ in emprunt[3])]
            fixe = [min(emprunt[1], PLACE_SIFFLANTE * (ve - vs) if seq else room), *(d * glisse / total for _, d in emprunt[3])]
        elif (durees is None and p.get('glissantes') != 'avant' and len(onset) > 1
                and onset[-1].split('/')[-1] in GLISSANTES and room < base * len(onset)):
            glisse = min(GLISSANTE, 0.25 * glen)
            fixe = [min(base, room / (len(onset) - 1))] * (len(onset) - 1)
            fixe[-1] = min(AVANT_GLISSANTE, room - sum(fixe[:-1]))
            if seq and len(onset) == 2 and onset[0].split('/')[-1] in SIFFLANTES:
                fixe[0] = min(AVANT_GLISSANTE_SIFFLANTE, PLACE_SIFFLANTE * (ve - vs))
            fixe.append(glisse)
        elif (seq and durees is None and p.get('glissantes') != 'avant' and len(onset) == 2 and onset[0] in OCCLUSIVES_Y
                and onset[1] == 'fr/y' and grave
                and room >= FERMETURE_Y + OCCLUSIVE_Y + base):
            onset = ['cl', *onset]
            fixe = [FERMETURE_Y, OCCLUSIVE_Y, base]
        elif (durees is None and p.get('glissantes') != 'avant' and len(onset) == 2 and onset[0].startswith('fr/')
                and onset[1].split('/')[-1] in GLISSANTES
                and (onset[0].split('/')[-1] in SIFFLANTES or grave and onset[0] in FRICATIVES_GRAVES)):
            # après une note assez longue, rien ne bouge que la consonne, prise sur la voyelle d'avant
            tenue = AVANT_GLISSANTE_SIFFLANTE if onset[0].split('/')[-1] in SIFFLANTES else AVANT_GLISSANTE_SONORE
            place = PLACE_SIFFLANTE * (ve - vs) if seq else room
            fixe = [max(base, min(tenue, place - base)), base]
        elif durees is None and p.get('glissantes') != 'avant' and len(onset) == 1 and onset[0] in TENUES and vowel in voy:
            fixe = [min(max(base, TENUE), room)]
        else:
            fixe = [min(base, room / max(len(onset), 1))] * len(onset)
        if (durees is None and p.get('glissantes') != 'avant' and len(onset) > 1 and onset[-1] == 'fr/w' and vowel == 'fr/ah'
                and 'fr/ou' not in onset):
            total = sum(d for _, d in OI)
            glisse = min(total, 0.25 * glen)
            onset = [*onset[:-1], *(c for c, _ in OI)]
            fixe = [*fixe[:-1], *(d * glisse / total for _, d in OI)]
        if durees is not None and onset and sum(durees[gi][0]) > 0:
            od = [max(0.0, float(x)) for x in durees[gi][0]]
            # 'repartition' : le temps des durées fixes, partagé selon les durées prédites ; sinon les durées
            # prédites, serrées dans la place
            k = (sum(fixe) if repartir else min(sum(od), room)) / sum(od)
            od = [x * k for x in od]
        else:
            od = fixe
        t = g['t0'] - sum(od) + glisse
        if seq and onset:
            _avance_finales(seq, iv, t)
        if gi == 0 and respirer == 'phrase':
            b = duree_souffle(gap, avant, g['t0'] - t, ecart)
            if b > 0:
                seq.append(('AP', t - ecart - b, t - ecart))
        elif gi == 0 and respirer and gap > 0.6:
            b = min(0.45, gap * 0.5)
            seq.append(('AP', t - b - 0.05, t - 0.05))
        for c, cd in zip(onset, od):
            seq.append((c, t, t + cd))
            t += cd
        if g.get('reprise') and seq and seq[iv][0] == vowel:
            # nouvelle attaque de la même voyelle : brève fermeture (coup de glotte léger) prise sur la note d'avant
            c0 = max(seq[iv][1] + 0.5 * (seq[iv][2] - seq[iv][1]), g['t0'] - REPRISE)
            seq[iv] = (seq[iv][0], seq[iv][1], c0)
            seq.append(('cl', c0, g['t0']))
        fin_c = _selon_note(glen, FINALE_COURTE, FINALE_LONGUE) if finales_note else 0.06
        tail = [(c, 0.1 if c in voy else fin_c) for c in coda]
        if durees is not None and coda:
            pred = [(c, max(0.02, float(d))) for c, d in zip(coda, durees[gi][1])]
            k = sum(d for _, d in tail) / sum(d for _, d in pred) if repartir else 1.0
            tail = [(c, d * k) for c, d in pred]
        tot = sum(d for _, d in tail)
        # la voyelle garde l'essentiel de la note
        cap = min(0.3 * glen, _selon_note(glen, 0.16, FINALE_CAP) if finales_note else 0.16)
        if tot > cap:
            tail = [(c, d * cap / tot) for c, d in tail]
            tot = cap
        vend = g['t1'] - tot
        seq.append((vowel, g['t0'] + glisse, vend))
        iv = len(seq) - 1
        vs, ve = g['t0'] + glisse, vend
        t = vend
        for c, d in tail:
            seq.append((c, t, t + d))
            t += d
    return seq if durees is not None or p.get('glissantes') == 'avant' else _r_final(seq)


def f0_courbe(notes, n_frames, t0, vibrato=1.0, glisse=1.0):
    times = t0 + np.arange(n_frames) / FPS
    target = np.empty(n_frames)
    starts = np.array([n['t0'] for n in notes])
    for i, t in enumerate(times):
        j = int(np.searchsorted(starts, t, side='right')) - 1
        target[i] = notes[max(j, 0)]['midi']
    w = max(1.0, 2.5 * glisse)
    r = int(np.ceil(w * 2.5))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / w) ** 2)
    k /= k.sum()
    sm = np.convolve(np.pad(target, r, mode='edge'), k, mode='valid')
    vib = np.zeros(n_frames)
    if vibrato > 0:
        for n in notes:
            if n['t1'] - n['t0'] > 0.7:
                a = int((n['t0'] - t0) * FPS)
                b = int((n['t1'] - t0) * FPS)
                tt = np.arange(b - a) / FPS
                env = np.clip((tt - 0.3) / 0.4, 0, 1) * np.clip((tt[-1] - tt) / 0.15, 0, 1)
                vib[a:b] += 0.22 * vibrato * env * np.sin(2 * np.pi * 5.3 * tt)
    return 440.0 * 2 ** ((sm + vib - 69) / 12)


def durees_phrase(bank, notes, p):
    """Durées des consonnes prédites par le modèle de durée de la voix si p['durees'] vaut 'modele' (durées
    prédites) ou 'repartition' (temps des durées fixes partagé selon le modèle) (durees.py, chantier voix 3), sinon
    None (durées fixes de plan_phonemes)."""
    if p.get('durees') not in ('modele', 'repartition'):
        return None
    from . import durees
    return durees.durees_consonnes(bank, notes, p['durees'] == 'repartition')


def notes_hauteur(notes, seq):
    """Notes vues par la courbe de hauteur quand p['transition'] = 'consonne' (chantier voix 4) : une note qui change
    de hauteur commence (pour la hauteur seulement) au début de ses consonnes d'attaque, et la note d'avant s'arrête
    là. La transition se fait donc sur la fin de la voyelle d'avant, et les consonnes d'attaque, déjà à la hauteur de
    leur note, ne portent plus le saut. Les temps des phonèmes et des voyelles ne bougent pas."""
    out = [dict(n) for n in notes]
    debuts = {}
    for j, (ph, a, _) in enumerate(seq):
        debuts.setdefault(round(a, 6), j)
    for k in range(1, len(out)):
        n = out[k]
        if not n.get('ph') or n['midi'] == out[k - 1]['midi']:
            continue
        nuc = n['ph'][1]
        j = debuts.get(round(n['t0'], 6))
        if not nuc or j is None or j < nuc or seq[j][0] != n['ph'][0][nuc]:
            continue
        d = seq[j - nuc][1]
        if out[k - 1]['t0'] < d < n['t0']:
            n['t0'] = d
            out[k - 1]['t1'] = d
    return out


def remonte_f(wav, t0, seq):
    """Le son de la phrase (qui commence en t0) où chaque « f » français suivi d'un autre son est remonté vers
    F_NIVEAU dB sous la voyelle qui suit, de F_GAIN dB au plus, jamais baissé ; le reste du son ne change pas (rapport 43)."""
    n = int(0.02 * SR)
    k = np.hanning(n)
    gain = None
    for (ph, a, b), suivant in zip(seq, seq[1:]):
        if ph != 'fr/f' or suivant[0] in ('SP', 'AP'):
            continue
        i, j = int((a - t0) * SR), int((b - t0) * SR)
        g = n + 1  # marge : le niveau se mesure sur une fenêtre de 20 ms
        debut = max(0, i - g)
        puissance = np.convolve(wav[debut:j + int(0.3 * SR) + g].astype(np.float64) ** 2, k / k.sum(), 'same') + 1e-10
        voyelle = puissance[j - debut + int(0.136 * SR):j - debut + int(0.295 * SR)]
        if i < 0 or j - i < n or not len(voyelle):
            continue
        ref = 10 * np.log10(np.mean(voyelle))
        h = np.clip(ref + F_NIVEAU - 10 * np.log10(puissance[i - debut:j - debut]), 0.0, F_GAIN)
        r = n // 2
        h[:r] *= np.linspace(0, 1, r)
        h[-r:] *= np.linspace(1, 0, r)
        if gain is None:
            gain = np.zeros(len(wav))
        gain[i:j] = h
    if gain is None:
        return wav
    m = np.hanning(int(0.015 * SR))
    return (wav * 10 ** (np.convolve(gain, m / m.sum(), 'same') / 20)).astype(wav.dtype)


def rend_phrase(bank, notes, gap, p):
    seq = plan_phonemes(notes, gap, respiration(p), notes[0].get('avant'), durees_phrase(bank, notes, p), p)
    sing0 = next(s for ph, s, _ in seq if ph != 'AP')
    sing1 = seq[-1][2]
    pad0, pad1 = 0.25, 0.2
    t0 = seq[0][1] - pad0
    seq = [('SP', t0, seq[0][1])] + seq + [('SP', seq[-1][2], seq[-1][2] + pad1)]
    bounds = [round((s - t0) * FPS) for _, s, _ in seq] + [round((seq[-1][2] - t0) * FPS)]
    durs = [max(1, bounds[i + 1] - bounds[i]) for i in range(len(seq))]
    n = sum(durs)
    tok = [bank.token(ph) for ph, _, _ in seq]
    f0 = f0_courbe(notes, n, t0, p.get('vibrato', 1.0), p.get('glisse', 1.0)).astype(np.float32)
    if p.get('hauteur') == 'modele':  # modèle de hauteur de la voix, tenu juste (hauteur.py, chantier voix 1)
        from . import hauteur
        nh = notes_hauteur(notes, seq) if p.get('transition') == 'consonne' else notes
        f0 = hauteur.courbe_modele(bank, [a for a, _ in tok], [b for _, b in tok], durs, nh, t0, f0, p)
        f0 = f0.astype(np.float32)
    feed = {
        'tokens': np.array([[a for a, _ in tok]], dtype=np.int64),
        'languages': np.array([[b for _, b in tok]], dtype=np.int64),
        'durations': np.array([durs], dtype=np.int64),
        'f0': f0[None],
        'tension': np.full((1, n), p.get('tension', 0.0), np.float32),
        'gender': np.full((1, n), p.get('gender', 0.0), np.float32),
        'velocity': np.full((1, n), p.get('velocity', 1.0), np.float32),
        'spk_embed': np.tile(bank.spk, (1, n, 1)).astype(np.float32),
        'depth': np.array(bank.max_depth, dtype=np.float32),
        'steps': np.array(p.get('steps', 20), dtype=np.int64),
    }
    names = {i.name for i in bank.acoustic.get_inputs()}
    mel = bank.acoustic.run(['mel'], {k: v for k, v in feed.items() if k in names}, RUN)[0]
    wav = bank.vocoder.run(['waveform'], {'mel': mel, 'f0': f0[None]}, RUN)[0][0].copy()
    if p.get('glissantes') != 'avant':
        wav = remonte_f(wav, t0, seq)
    t = t0 + np.arange(len(wav)) / SR
    debut = seq[1][1] if seq[1][0] == 'AP' else sing0
    gate = np.clip((t - (debut - 0.01)) / 0.01, 0, 1) * np.clip((sing1 + 0.03 - t) / 0.03, 0, 1)
    return t0, wav * gate


def phrases_ligne(evts, syllabes, tmap, p):
    """Phrases à rendre d'une ligne : [(clé, silence avant, notes)]. Deux phrases de même clé (même voix et
    style) donnent le même rendu : on ne le calcule qu'une fois."""
    pk = tuple(sorted((k, v) for k, v in p.items() if k not in ('transpose',)))
    out = []
    souffle = respiration(p) == 'phrase'
    prec = None
    for gap, ph in phrases(evts, tmap, p.get('transpose', 0), syllabes):
        if souffle:  # la respiration dépend de la phrase précédente (duree_souffle)
            ph[0]['avant'] = None if prec is None else prec[-1]['t1'] - prec[0]['t0']
            plus = (round(min(gap, 1.5), 3), None if prec is None else round(ph[0]['avant'], 2))
        else:
            plus = (round(min(gap, 1.0), 3),)
        prec = ph
        key = (pk,) + plus + (tuple((round(n['t0'], 4), round(n['t1'], 4), n['midi'], str(n['ph'])) for n in ph),)
        out.append((key, gap, ph))
    return out


def assemble(rendus, cles, tmap):
    """Audio de toute la ligne (float32) à partir des phrases rendues {clé: (t0, son)}."""
    out = np.zeros(int((tmap.total + 2) * SR), np.float32)
    for key in cles:
        t0, wav = rendus[key]
        wav = wav.astype(np.float32)
        s = int(round(t0 * SR))
        if s < 0:
            wav, s = wav[-s:], 0
        fade = min(len(wav), 512)
        wav[:fade] *= np.linspace(0, 1, fade)
        wav[-fade:] *= np.linspace(1, 0, fade)
        out[s:s + len(wav)] += wav[:len(out) - s]
    return out


def rend_ligne(bank, evts, syllabes, tmap, p, cache=None, progres=None):
    """Audio de toute la ligne (float32), aligné sur la carte des temps."""
    phs = phrases_ligne(evts, syllabes, tmap, p)
    cache = {} if cache is None else cache
    for i, (key, gap, ph) in enumerate(phs):
        if key not in cache:
            cache[key] = rend_phrase(bank, ph, gap, p)
        if progres:
            progres(i + 1, len(phs))
    return assemble(cache, [k for k, _, _ in phs], tmap)
