"""Vocodeur par morceaux à phase reprise (comme le chantier 04), pour les longues phrases : mémoire bornée et phase
plus fidèle que le vocodeur d'un bloc (qui cumule la phase de la fondamentale en float32 et dérive).
Validé par essais/gpu_chant.py morceaux (rapport du chantier 03). Utilisé par gpu_chant.py (carte) et
controle_chant.py --vocodeur=morceaux (processeur).

  partout()   chaque chant.Banque créée ensuite prend ce vocodeur
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, 'appli')
from moteur import chant  # noqa: E402

_BANQUE = chant.Banque


def partout(oui=True):
    """Chaque chant.Banque créée ensuite prend le vocodeur par morceaux (oui) ou le vocodeur d'origine."""
    if not oui:
        chant.Banque = _BANQUE
        return

    class Banque(_BANQUE):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            vocodeur_phase_reprise(self)
    chant.Banque = Banque


PHASES = '/generator/m_source/l_sin_gen/RandomUniform_output_0'
BRUIT = '/generator/m_source/l_sin_gen/RandomNormalLike_output_0'
VOCODEUR_LIBRE = Path('livraisons/03/modeles/vocoder_phase_libre.onnx')


def vocodeur_phase64(source):
    """Variante de vocodeur_libre où la phase cumulée de la fondamentale (CumSum puis Mod) est calculée en float64 :
    sert d'étalon exact pour juger l'écart entier / morceaux (le vocodeur d'origine cumule la phase en float32, ce qui
    dérive sur les longues phrases)."""
    import onnx
    from onnx import TensorProto, helper
    sortie = VOCODEUR_LIBRE.with_name('vocoder_phase_libre_f64.onnx')
    if sortie.exists():
        return sortie
    m = onnx.load(str(vocodeur_libre(source)))
    cs = next(n for n in m.graph.node if n.op_type == 'CumSum' and 'l_sin_gen' in n.name)
    md = next(n for n in m.graph.node if n.op_type == 'Mod' and n.input[0] == cs.output[0])
    un64 = 'phase64/un'
    m.graph.initializer.append(helper.make_tensor(un64, TensorProto.DOUBLE, [], [1.0]))
    entree, sortie_mod = cs.input[0], md.output[0]
    cs.input[0] = 'phase64/entree'
    cs.output[0] = md.input[0] = 'phase64/cumul'  # nouveaux noms : les types notés dans value_info restent float
    md.input[1] = un64
    md.output[0] = 'phase64/sortie'
    i = list(m.graph.node).index(cs)
    m.graph.node.insert(i, helper.make_node('Cast', [entree], ['phase64/entree'], to=TensorProto.DOUBLE))
    j = list(m.graph.node).index(md)
    m.graph.node.insert(j + 1, helper.make_node('Cast', ['phase64/sortie'], [sortie_mod], to=TensorProto.FLOAT))
    onnx.save(m, str(sortie))
    return sortie


def vocodeur_libre(source):
    """Copie du vocodeur (poids float32 inchangés) dont le hasard est donné en entrée : phases de départ des
    harmoniques (PHASES, [1, 1, 9]) et bruit (BRUIT, [1, trames × 512, 9]). Le ScatterND qui met à 0 la phase de
    la fondamentale est retiré : c'est l'appelant qui la donne (comme navigateur/essais/prepare_modeles.py du
    chantier 04). Écrite une fois dans livraisons/03/modeles (hors git)."""
    if VOCODEUR_LIBRE.exists():
        return VOCODEUR_LIBRE
    import onnx
    from onnx import TensorProto, helper
    m = onnx.load(str(source))
    for n in [n for n in m.graph.node if n.op_type.startswith('Random')]:
        m.graph.input.append(helper.make_tensor_value_info(n.output[0], TensorProto.FLOAT, None))
        m.graph.node.remove(n)
    sc = next(n for n in m.graph.node if n.op_type == 'ScatterND' and n.input[0] == PHASES)
    for n in m.graph.node:
        n.input[:] = [PHASES if x == sc.output[0] else x for x in n.input]
    m.graph.node.remove(sc)
    lus = {x for n in m.graph.node for x in n.input}
    for t in [t for t in m.graph.initializer if t.name not in lus]:
        m.graph.initializer.remove(t)
    VOCODEUR_LIBRE.parent.mkdir(parents=True, exist_ok=True)
    tmp = VOCODEUR_LIBRE.with_suffix('.tmp')
    onnx.save(m, str(tmp))
    tmp.replace(VOCODEUR_LIBRE)
    return VOCODEUR_LIBRE


def phases_depart(f0):
    """Phase (en tours) de la fondamentale au début de chaque trame, calculée comme l_sin_gen : avance par trame
    f0 × 512 / 44 100 ramenée dans [-0,5 ; 0,5[ (float32, comme le modèle), cumulée, modulo 1 (chantier 04). Le
    cumul est fait en float64 : le modèle le fait en float32 et dérive sur les longues phrases (à 3 000 trames,
    écart relatif de 0,002 à l'onde exacte) ; chaque morceau ne cumule ensuite que ses propres trames."""
    avance = (f0.astype(np.float32) / np.float32(chant.SR)) * np.float32(chant.HOP)
    w = np.fmod(avance + np.float32(0.5), np.float32(1)) - np.float32(0.5)
    cum = np.fmod(np.cumsum(w, dtype=np.float64), 1.0)
    return np.concatenate([[0.0], cum[:-1]])


class VocodeurPhaseReprise:
    """Vocodeur par morceaux de « taille » trames, chacun calculé avec « marge » trames de plus de part et d'autre
    (champ de vision des convolutions, sortie jetée) et partant de la phase où la source sinusoïdale du vocodeur
    entier en serait (phase reprise, comme le chantier 04). Le bruit est tiré par blocs de « taille » trames, chacun
    avec sa graine (graine de la phrase, numéro du bloc + 1 ; 0 pour les phases) : à graine égale, le vocodeur entier (entier=True) et le
    vocodeur par morceaux reçoivent exactement le même hasard. Borne la mémoire des très longues phrases (une phrase
    de 224 s fait 19 000 trames) et évite le calcul faux de DirectML au-delà de 4 096 trames.
    Remplace bank.vocoder (même méthode run) ; nouvelle graine tirée à chaque phrase, comme le hasard du modèle."""

    def __init__(self, session, taille=1024, marge=32):
        self.s, self.taille, self.marge = session, taille, marge
        self.graine = None

    def __getattr__(self, nom):
        return getattr(self.s, nom)

    def bruit(self, a, b):
        """Bruit des trames [a, b) : [1, (b - a) × 512, 9]."""
        T, hop = self.taille, chant.HOP
        blocs = [np.random.default_rng((self.graine, k + 1)).standard_normal((T * hop, 9), dtype=np.float32)
                 for k in range(a // T, (b - 1) // T + 1)]
        x = np.concatenate(blocs) if len(blocs) > 1 else blocs[0]
        d = (a // T) * T
        return x[(a - d) * hop:(b - d) * hop][None]

    def run(self, noms, feed, graine=None, entier=False):
        mel, f0 = feed['mel'], feed['f0']
        n, T, M, hop = mel.shape[1], self.taille, self.marge, chant.HOP
        self.graine = int(np.random.randint(2 ** 31)) if graine is None else graine
        phases = np.random.default_rng((self.graine, 0)).random((1, 1, 9), dtype=np.float32)
        phases[0, 0, 0] = 0  # fondamentale à phase nulle, comme le ScatterND du modèle d'origine
        if entier or n <= T:
            return self.s.run(['waveform'], {'mel': mel, 'f0': f0, PHASES: phases, BRUIT: self.bruit(0, n)})
        depart = phases_depart(f0[0])
        h = np.arange(1, 10, dtype=np.float64)
        out = np.zeros((1, n * hop), np.float32)
        for a in range(0, n, T):
            b = min(n, a + T)
            s, e = max(0, a - M), min(n, b + M)
            ph = np.mod(phases.astype(np.float64) + h * float(depart[s]), 1.0).astype(np.float32)
            y = self.s.run(['waveform'], {'mel': mel[:, s:e], 'f0': f0[:, s:e], PHASES: ph,
                                          BRUIT: self.bruit(s, e)})[0]
            out[:, a * hop:b * hop] = y[:, (a - s) * hop:(b - s) * hop]
        return [out]


def vocodeur_phase_reprise(bank, taille=1024, marge=32):
    """bank.vocoder remplacé par le vocodeur par morceaux à phase reprise, sur le même fournisseur (carte ou
    processeur) que la session d'origine."""
    so = chant.ort.SessionOptions()
    so.intra_op_num_threads = bank.vocoder.get_session_options().intra_op_num_threads
    source = bank.vocoder._model_path if hasattr(bank.vocoder, '_model_path') else         next(chant.VOIX_DIR.glob(f'{bank.ident}/tgm_hifigan/*.onnx'))
    s = chant.ort.InferenceSession(str(vocodeur_libre(source)), so, providers=bank.vocoder.get_providers())
    bank.vocoder = VocodeurPhaseReprise(s, taille, marge)
    return bank
