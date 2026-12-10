"""Synthèse de Chorus ex machina hors du Python natif : le moteur (appli/moteur) tourne tel quel, seuls ses trois
appuis natifs sont remplacés.

  - onnxruntime : un faux module dont les sessions envoient les calculs ailleurs. Dans le navigateur, à
    onnxruntime-web (synthese.mjs : modèle acoustique coupé, entrée en WASM, diffusion et vocodeur en WebGPU ou
    WASM ; modèle de hauteur de la voix, hauteur.py : partie linguistique en WASM, flot en WebGPU ou WASM) ; en Python natif, à onnxruntime processeur sur les mêmes modèles (rendu « même bruit »). Les modèles
    du prototype n'ont plus de hasard interne : le bruit est tiré ici (numpy, graine fixée), le même au même appel
    en natif et dans le navigateur, ce qui permet de comparer les deux au bit près ;
  - espeak-ng : paroles.espeak_api appelle espeak-ng compilé en WASM (même post-traitement que le natif) ;
  - lameenc : l'encodeur MP3 est LAME compilé en WASM.

synthese() refait la génération de projet.Projet.generer (une banque de voix par groupe de lignes, phrases
communes partagées), sans processus parallèles, et note les entrées du modèle acoustique de chaque phrase
(phonèmes, durées, courbe de hauteur) pour la comparaison au Python.
"""
import hashlib
import os
import sys
import time
import types
from pathlib import Path

import numpy as np

ENTREES = {
    'acoustique': ['tokens', 'languages', 'durations', 'f0', 'tension', 'gender', 'velocity', 'spk_embed', 'depth',
                   'steps'],
    'vocodeur': ['mel', 'f0'],
    'linguistique': ['tokens', 'languages', 'ph_dur'],
    'hauteur': ['encoder_out', 'ph_dur', 'note_midi', 'note_dur', 'pitch', 'expr', 'retake', 'spk_embed', 'steps'],
}
# fichiers des voix -> genre de modèle (le dossier tgm_hifigan : vocodeur)
GENRES = {'acoustic.onnx': 'acoustique', 'linguistic-pitch.onnx': 'linguistique', 'pitch.onnx': 'hauteur'}
BRUIT_A = ('/fs2/RandomUniformLike_output_0', '/diffusion/RandomNormalLike_output_0')
BRUIT_H = ('/RandomUniformLike_output_0', '/pitch_predictor/RandomNormalLike_output_0')
TIRAGE_PRE = 5  # longueur du tirage de « /pre » du modèle de hauteur (Bruit.hauteur)
BRUIT_V = ('/generator/m_source/l_sin_gen/RandomUniform_output_0',
           '/generator/m_source/l_sin_gen/RandomNormalLike_output_0')
HOP = 512


class Bruit:
    """Bruit des modèles, tiré dans l'ordre des appels : formes et lois des nœuds Random* d'origine."""

    def __init__(self, graine):
        self.rng = np.random.default_rng(graine)

    def acoustique(self, trames):
        return {BRUIT_A[0]: self.rng.random((1, 1), dtype=np.float32),
                BRUIT_A[1]: self.rng.standard_normal((1, 1, 128, trames), dtype=np.float32)}

    def hauteur(self, tokens, trames):
        # tirage de « /pre » et bruit de départ du flot rectifié (64 canaux). Le tirage d'origine a toujours la
        # forme (1, TIRAGE_PRE) (constante arange(5) du graphe), quel que soit le nombre de phonèmes : le modèle
        # du prototype n'en garde que ce début (prepare_modeles.tirage_coupe). On en tire un par phonème, et au
        # moins TIRAGE_PRE : une phrase fredonnée sur « a » (SP AP a SP, 4 phonèmes) faisait échouer le modèle
        # (« Shape mismatch … {1,4} != {1,5} » en WebGPU, erreur de diffusion en WASM et en natif). Au-delà de 4
        # phonèmes, le tirage est le même qu'avant.
        return {BRUIT_H[0]: self.rng.random((1, max(tokens, TIRAGE_PRE)), dtype=np.float32),
                BRUIT_H[1]: self.rng.standard_normal((1, 1, 64, trames), dtype=np.float32)}

    def vocodeur(self, trames):
        phases = self.rng.random((1, 1, 9), dtype=np.float32)
        phases[0, 0, 0] = 0  # fondamentale à phase nulle, comme le ScatterND du modèle d'origine
        return {BRUIT_V[0]: phases,
                BRUIT_V[1]: self.rng.standard_normal((1, trames * HOP, 9), dtype=np.float32)}


class _Entree:
    def __init__(self, nom):
        self.name = nom


class _Options:
    intra_op_num_threads = 0
    enable_mem_pattern = True
    execution_mode = 0

    def add_session_config_entry(self, k, v):
        pass


class _RunOptions:
    def add_run_config_entry(self, k, v):
        pass


def faux_onnxruntime(moteur, bruit):
    """Module « onnxruntime » de remplacement : InferenceSession(chemin) reconnaît le modèle d'après son chemin
    (voix/<banque>/files/acoustic.onnx, …/linguistic-pitch.onnx, …/pitch.onnx, voix/<banque>/tgm_hifigan/*.onnx)
    et le calcule avec moteur. Une session rend une seule sortie : celle que le moteur demande en premier."""

    class InferenceSession:
        def __init__(self, chemin, so=None, providers=None):
            p = Path(os.path.normpath(chemin))  # configs/../files/acoustic.onnx
            self.genre = 'vocodeur' if p.parent.name == 'tgm_hifigan' else GENRES.get(p.name)
            if self.genre is None:  # dur.onnx (p['durees'], non activé) : pas encore dans le prototype
                raise NotImplementedError(f'modèle non pris en charge par le prototype : {p.name}')
            self.banque = p.parent.parent.name

        def get_inputs(self):
            return [_Entree(n) for n in ENTREES[self.genre]]

        def get_providers(self):
            return ['CPUExecutionProvider']

        def run(self, noms, feed, options=None):
            if self.genre == 'acoustique':
                b = bruit.acoustique(feed['f0'].shape[1])
            elif self.genre == 'vocodeur':
                b = bruit.vocodeur(feed['f0'].shape[1])
            elif self.genre == 'hauteur':
                b = bruit.hauteur(feed['ph_dur'].shape[1], feed['pitch'].shape[1])
            else:
                b = {}
            return [moteur(self.genre, self.banque, {**feed, **b})]

    m = types.ModuleType('onnxruntime')
    m.InferenceSession = InferenceSession
    m.SessionOptions = _Options
    m.RunOptions = _RunOptions
    m.ExecutionMode = types.SimpleNamespace(ORT_SEQUENTIAL=0, ORT_PARALLEL=1)
    m.get_available_providers = lambda: ['CPUExecutionProvider']
    return m


class MoteurNatif:
    """Mêmes modèles que le navigateur (livraisons/04/modeles/web), sur onnxruntime processeur."""

    def __init__(self, dossier='livraisons/04/modeles/web', fils=3):
        import onnxruntime as ort  # le vrai, importé avant d'installer le faux
        self.ort, self.dossier, self.fils, self.s = ort, Path(dossier), fils, {}

    def session(self, nom):
        if nom not in self.s:
            so = self.ort.SessionOptions()
            so.intra_op_num_threads = self.fils
            self.s[nom] = self.ort.InferenceSession(str(self.dossier / nom), so, providers=['CPUExecutionProvider'])
        return self.s[nom]

    def __call__(self, genre, banque, feed):
        if genre == 'acoustique':
            return self.session(f'{banque}_acoustic.onnx').run(['mel'], feed)[0]
        if genre == 'linguistique':
            return self.session('linguistique.onnx').run(['encoder_out'], feed)[0]
        if genre == 'hauteur':
            return self.session('hauteur.onnx').run(['pitch_pred'], feed)[0]
        return self.session('vocoder.onnx').run(['waveform'], feed)[0]


def installe(moteur, graine=0, lameenc=None):
    """À faire avant d'importer moteur.chant / moteur.projet."""
    sys.modules['onnxruntime'] = faux_onnxruntime(moteur, Bruit(graine))
    if lameenc is not None:
        sys.modules['lameenc'] = lameenc
    # chant.session reconnaît un modèle à l'empreinte de son fichier (Albus et Llane partagent les leurs) : ici les
    # fichiers des modèles ne sont pas là (navigateur) et chaque session doit savoir de quelle voix elle est
    from moteur import chant
    chant._empreinte = lambda chemin: (os.path.normpath(str(chemin)),)


# --- navigateur (Pyodide) -------------------------------------------------------------------------------------------

def _vers_numpy(res):
    return np.frombuffer(res.data.to_bytes(), dtype=np.float32).reshape([int(d) for d in res.dims])


def moteur_navigateur():
    """Calcul par onnxruntime-web (globalThis.chorus.onnx de synthese.mjs) ; Python attend la promesse (JSPI)."""
    import js
    from pyodide.ffi import run_sync, to_js

    def moteur(genre, banque, feed):
        noms = list(feed)
        tableaux = [np.ascontiguousarray(feed[k]) for k in noms]
        return _vers_numpy(run_sync(js.chorus.onnx(genre, banque, to_js(noms), tableaux)))
    return moteur


def lameenc_navigateur():
    """Module « lameenc » de remplacement : LAME en WASM (globalThis.chorus.mp3, appel synchrone)."""
    import js

    class Encoder:
        def __init__(self):
            self.debit, self.sr, self.canaux, self.morceaux = 160, 44100, 2, []

        def set_bit_rate(self, x):
            self.debit = int(x)

        def set_in_sample_rate(self, x):
            self.sr = int(x)

        def set_channels(self, x):
            self.canaux = int(x)

        def set_quality(self, x):
            pass  # wasm-media-encoders ne règle que le débit

        def encode(self, data):
            self.morceaux.append(bytes(data))
            return b''

        def flush(self):
            pcm = np.frombuffer(b''.join(self.morceaux), dtype=np.int16)
            self.morceaux = []
            return js.chorus.mp3(pcm, self.sr, self.canaux, self.debit).to_bytes()

    m = types.ModuleType('lameenc')
    m.Encoder = Encoder
    return m


def espeak_navigateur():
    """paroles.espeak_api sur espeak-ng WASM : la chaîne brute d'espeak_TextToPhonemes (IPA, séparateur « _ »),
    puis exactement le post-traitement du natif."""
    import functools

    import js
    from moteur import paroles

    @functools.lru_cache(maxsize=20000)
    def espeak_api(mot, langue):
        brut = str(js.chorus.espeak(mot, paroles.ESPEAK_VOIX.get(langue, langue)))
        phones = []
        for chunk in brut.split():
            for ph in chunk.split('_'):
                ph = paroles.nettoie_api(paroles.MARQUEUR_LANGUE.sub('', ph))
                if ph:
                    phones.append(ph)
        return tuple(phones)
    paroles.espeak_api = espeak_api


# --- génération -------------------------------------------------------------------------------------------------------

def _sha(x):
    return hashlib.sha1(x).hexdigest()[:16]


class Journal:
    """Remplace la session acoustique d'une banque : note les entrées de chaque phrase rendue."""

    def __init__(self, session, ligne, notes):
        self.s, self.ligne, self.notes = session, ligne, notes

    def get_inputs(self):
        return self.s.get_inputs()

    def run(self, noms, feed, options=None):
        self.notes.append({'ligne': self.ligne[0], 'tokens': feed['tokens'].ravel().tolist(),
                           'languages': feed['languages'].ravel().tolist(),
                           'durations': feed['durations'].ravel().tolist(),
                           'f0_sha': _sha(np.ascontiguousarray(feed['f0']).tobytes()),
                           'f0': feed['f0'].ravel().astype(float).tolist()})
        return self.s.run(noms, feed, options)


def synthese(P, fils=3, progres=None):
    """Audio brut de chaque ligne du projet P (vitesse 1), comme Projet.generer, plus le journal des entrées."""
    from moteur import chant
    t0 = time.time()
    tmap, taches = P.taches(1.0)
    groupes = {}
    for t in taches:
        groupes.setdefault((t['banque'], t['style']), []).append(t)
    stems, notes, syl, ligne = {}, [], {}, ['']
    for (banque, style), ts in groupes.items():
        bank = chant.Banque(banque, style, fils)
        bank.acoustic = Journal(bank.acoustic, ligne, notes)
        cache = {}
        for t in ts:
            ligne[0] = t['nom']
            syl[t['nom']] = [[i, list(s[0]), s[1], list(s[2])] for i, s in sorted(t['syl'].items())]

            def prog(i, n, nom=t['nom']):
                if progres:
                    progres(nom, i, n)
            stems[t['nom']] = chant.rend_ligne(bank, t['evts'], t['syl'], tmap, t['p'], cache, prog)
    return {'tmap': tmap, 'taches': taches, 'stems': stems,
            'journal': {'phrases': notes, 'syl': syl, 'cles': {t['nom']: t['cle'] for t in taches},
                        'secondes': round(time.time() - t0, 1),
                        'secondes_pistes': round(sum(len(a) for a in stems.values()) / chant.SR, 1)}}


def mixe(P, res, dossier):
    """Les MP3 du projet (mixage.mixe, comme Projet.generer)."""
    import re

    from moteur import mixage
    r = P.etat['reglages']
    titre = re.sub(r'[<>:"/\\|?*]', '', P.etat['titre']).strip() or 'Partition'
    tr = {t['nom']: t['p']['transpose'] for t in res['taches']}
    return mixage.mixe(res['stems'], P.lignes(), P.partition, res['tmap'], tr, r, dossier, titre)
