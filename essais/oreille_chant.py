"""L'oreille de la mesure de prononciation : probabilité de chaque famille de son chantée, toutes les 20 ms.

Les modèles de reconnaissance libres entendent mal le chant (voir rapport interne). On apprend donc
une sonde linéaire (une couche, famille de son par trame) sur des pistes chantées par les voix de l'appli, dont
on sait exactement quel son est chanté à chaque instant (chant.plan_phonemes). Une sonde linéaire ne peut pas
« apprendre par cœur » qu'un son mal rendu est juste : si la voix chante un é comme un i, la sonde hésite entre
les deux et la mesure baisse.

Deux traits possibles sous la sonde :
  - 'mel' : spectre log-mel (80 bandes, 9 trames de contexte), calculé en numpy, presque gratuit ;
  - 'c6'  : 6 premières couches gelées de wav2vec2 XLSR-53 (phonèmes espeak, Apache-2.0), en ONNX, plus robuste
            à un changement de rendu (voir le rapport 03 pour le choix).

Partage (jamais le contrôle) : les chants du réglage sont partagés à leur tour par chant, deux tiers pour
apprendre la sonde (« apprentissage »), un tiers pour valider la mesure (« validation » : pistes abîmées,
calibration du score normal) ; le contrôle ne sert qu'à mesurer.

Usage (.venv-03, qui a torch ; l'oreille obtenue tourne ensuite avec numpy et onnxruntime seuls) :
  python -X utf8 essais/oreille_chant.py exporte                 début de XLSR-53 en ONNX (trait c6)
  python -X utf8 essais/oreille_chant.py genere N [graine]       N phrases inventées chantées (oreille_synth)
  python -X utf8 essais/oreille_chant.py apprend mel|c6 [N]      sonde apprise sur N chants d'apprentissage au plus
                                                                 et sur les phrases inventées
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path, PureWindowsPath

import numpy as np

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
import jeux  # noqa: E402

DOSSIER = Path('livraisons/03/modeles')
MODELE_HF = 'facebook/wav2vec2-xlsr-53-espeak-cv-ft'
COUCHES = 6
ONNX = DOSSIER / f'oreille_xlsr53_c{COUCHES}.onnx'
SR = 16000
TRAME = 0.02
CENTRE = 0.0125  # centre de la trame k : CENTRE + k * TRAME (s)
BORD = 0.03  # trames à moins de 30 ms d'un changement de son : étiquette incertaine, non apprise
SILENCE = 0.15  # trame « silence » : à plus de 150 ms de tout son prévu
CONTEXTE = 4  # trames mel de part et d'autre (une sur deux)
MORCEAU_XLSR = 20.0  # XLSR écoute au plus 20 s d'un coup (mémoire de l'attention), avec 2 s de recouvrement


def jeu_oreille(f):
    """'controle', 'validation' ou 'apprentissage' (partage du réglage par chant, fixe)."""
    if jeux.controle(f):
        return 'controle'
    chant_ = str(PureWindowsPath(f).parent)
    h = int(hashlib.md5(('oreille:' + chant_).encode('utf-8')).hexdigest()[:8], 16)
    return 'validation' if h % 3 == 0 else 'apprentissage'


def sonde_chemin(trait):
    return DOSSIER / f'sonde_{trait}.npz'


# --- traits ----------------------------------------------------------------------------------------

def _banc_mel(n_fft=1024, n_mels=80, fmin=40, fmax=8000):
    def hz2mel(f):
        return 2595 * np.log10(1 + f / 700)
    m = np.linspace(hz2mel(fmin), hz2mel(fmax), n_mels + 2)
    f = 700 * (10 ** (m / 2595) - 1)
    bins = np.fft.rfftfreq(n_fft, 1 / SR)
    W = np.zeros((n_mels, len(bins)))
    for k in range(n_mels):
        a, b, c = f[k], f[k + 1], f[k + 2]
        W[k] = np.clip(np.minimum((bins - a) / (b - a), (c - bins) / (c - b)), 0, None)
    return W.T.astype(np.float32)


_MEL = _banc_mel()


def traits_mel(x):
    """Log-mel (fenêtre 64 ms) centré sur les trames de 20 ms, moyenne du morceau retirée, contexte empilé."""
    n = max(1, len(x) // 320)
    pad = np.pad(x.astype(np.float32), (512, 1024))
    idx = np.arange(n)[:, None] * 320 + 200 + np.arange(1024)[None]
    S = np.abs(np.fft.rfft(pad[idx] * np.hanning(1024).astype(np.float32), axis=1)) ** 2
    lm = np.log(S @ _MEL + 1e-8)
    lm -= lm.mean(0)
    p = np.pad(lm, ((CONTEXTE, CONTEXTE), (0, 0)), mode='edge')
    return np.concatenate([p[i:i + n] for i in range(0, 2 * CONTEXTE + 1, 2)], 1).astype(np.float32)


class _Xlsr:
    def __init__(self, fils):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = fils
        so.enable_cpu_mem_arena = False
        self.s = ort.InferenceSession(str(ONNX), so, providers=['CPUExecutionProvider'])

    def __call__(self, x):
        n = max(1, len(x) // 320)
        L, R = int(MORCEAU_XLSR * SR), 2 * SR
        if len(x) <= L:
            return self._un(x)[:n]
        out, a = [], 0
        while a < len(x):
            d0 = max(0, a - R)
            h = self._un(x[d0:a + L + R])
            k0 = (a - d0) // 320
            out.append(h[k0:k0 + L // 320])
            a += L
        return np.concatenate(out)[:n]

    def _un(self, x):
        x = (x - x.mean()) / np.sqrt(x.var() + 1e-7)
        return self.s.run(None, {'audio': x[None].astype(np.float32)})[0][0]


class Oreille:
    """log-probabilités des familles de sons, toutes les 20 ms (numpy + onnxruntime, processeur)."""

    def __init__(self, trait='mel', fils=2):
        z = np.load(sonde_chemin(trait), allow_pickle=False)
        self.W, self.b, self.mu, self.sd = z['W'], z['b'], z['mu'], z['sd']
        self.familles = [str(x) for x in z['familles']]
        self.chants = {str(x) for x in z['chants']}  # chants appris : jamais jugés par la mesure
        self.indice = {f: k for k, f in enumerate(self.familles)}
        import controle_paroles as cp
        self.voyelles = [k for k, f in enumerate(self.familles) if cp.est_voyelle_famille(f)]
        self.consonnes = [k for k, f in enumerate(self.familles) if not cp.est_voyelle_famille(f)]
        self.trait = trait
        self.nom = f'sonde-{trait}'
        self._traits = traits_mel if trait == 'mel' else _Xlsr(fils)

    def logprobas(self, x):
        """x : audio 16 kHz (float). Renvoie (trames, familles)."""
        z = ((self._traits(x) - self.mu) / self.sd) @ self.W + self.b
        z -= z.max(1, keepdims=True)
        return z - np.log(np.exp(z).sum(1, keepdims=True))


def exporte():
    import torch
    from transformers import Wav2Vec2Model
    m = Wav2Vec2Model.from_pretrained(MODELE_HF, cache_dir='livraisons/03/hf/hub').eval()
    m.encoder.layers = m.encoder.layers[:COUCHES]

    class Debut(torch.nn.Module):
        def __init__(self, m):
            super().__init__()
            self.m = m

        def forward(self, audio):
            return self.m(audio, output_hidden_states=True).hidden_states[COUCHES]

    DOSSIER.mkdir(parents=True, exist_ok=True)
    torch.onnx.export(Debut(m), (torch.randn(1, SR * 4),), str(ONNX), input_names=['audio'],
                      output_names=['traits'], dynamic_axes={'audio': {1: 'n'}, 'traits': {1: 't'}},
                      opset_version=17, dynamo=False)
    print(ONNX, ONNX.stat().st_size // 2 ** 20, 'Mo')


# --- étiquettes et apprentissage --------------------------------------------------------------------

def etiquettes(plan, debut, n):
    """Famille prévue (ou 'sil', ou None si incertaine) de chacune des n trames commençant à debut."""
    import controle_paroles as cp
    segs = []
    for ph in plan:
        for s in ph['syllabes']:
            for tok, d, f, _ in s['phones']:
                a = cp.ipa_de(tok)
                segs += [(a_, b_, fa[0] if isinstance(fa, tuple) else fa)
                         for fa, a_, b_ in (cp.parties(a, d, f) if a else [])] or [(d, f, None)]
    st = np.array([d for d, _, _ in segs])
    en = np.array([f for _, f, _ in segs])
    c = debut + np.arange(n) * TRAME + CENTRE
    out = [None] * n
    for k, t in enumerate(c):
        j = np.where((st <= t) & (en > t))[0]
        if len(j):
            d, f, fa = segs[j[0]]
            b = min(BORD, (f - d) / 4)  # même intérieur que la mesure (controle_paroles.trames_de)
            if fa and t - d >= b and f - t >= b:
                out[k] = fa
        elif not np.any((st - SILENCE <= t) & (en + SILENCE > t)):
            out[k] = 'sil'
    return out


def donnees_projet(traits, P, max_phrases=None):
    """Traits et étiquettes des phrases chantées d'un projet (audio stems16), réparties sur toute la ligne."""
    import controle_paroles as cp
    tmap, taches = P.taches(1.0)
    X, Y = [], []
    for x in taches:
        f = P.dir / 'stems16' / f"{x['cle']}.npy"
        if not f.exists():
            continue
        a = np.load(f).astype(np.float32) / 32767
        plan = cp.plan_ligne(x['evts'], x['syl'], tmap, x['p']['respirations'])
        pas = max(1, len(plan) // max_phrases) if max_phrases else 1
        for ph in plan[::pas][:max_phrases]:
            d0 = max(0.0, ph['debut'] - cp.MARGE)
            seg = a[int(d0 * SR):int((ph['fin'] + cp.MARGE) * SR)]
            if len(seg) < SR // 4:
                continue
            h = traits(seg)
            # étiquettes tirées de toute la ligne : la phrase voisine qui déborde dans la marge n'est pas « sil »
            for k, y in enumerate(etiquettes(plan, d0, len(h))):
                if y is not None:
                    X.append(h[k].astype(np.float16))
                    Y.append(y)
    return X, Y


# --- phrases d'entraînement inventées ----------------------------------------------------------------
# La base chantée est surtout en français : pour que la sonde connaisse les sons de toutes les tables de la voix
# (latin et italien « it », français, anglais, allemand, espagnol), on chante aussi des phrases inventées
# (syllabes tirées au sort, mélodie au hasard dans la tessiture de chaque pupitre). Rien ne vient du contrôle.

SYNTH = Path('livraisons/03/oreille_synth')
TABLES_SYNTH = {'it': 0.3, 'fr': 0.25, 'en': 0.2, 'de': 0.15, 'es': 0.1}
VOIX_SYNTH = {('llane', 'lady'): (60, 77), ('llane', 'graceful'): (55, 72), ('albus', 'standard'): (41, 65)}


def _sons_table(table):
    from moteur import paroles
    voy, cons = [], []
    for api, t in paroles.TABLES[table].items():
        tok = f'{table}/{t}'
        a = paroles._api_de(tok, table)
        if a is None or a in ('h', 'ʔ'):
            continue
        (voy if paroles.est_voyelle(a) else cons).append(tok)
    return sorted(set(voy)), sorted(set(cons))


def phrase_inventee(rng, table, bas, haut):
    """(evts, syllabes) d'une phrase de 5 à 12 notes, une syllabe CV, CCV ou CVC par note, temps en secondes."""
    from fractions import Fraction as Fr
    voy, cons = _sons_table(table)
    evts, syl, t = [{'t': Fr(0), 'dur': Fr(1), 'pitch': None}], {}, Fr(1)
    h = rng.randint(bas + 3, haut - 3)
    for i in range(rng.randint(5, 12)):
        h = min(haut, max(bas, h + rng.choice((-4, -2, -1, 0, 0, 1, 2, 3, 5))))
        d = Fr(rng.choice((1, 1, 2, 2, 3, 4, 6))) / 4
        attaque = rng.choices((0, 1, 2), (0.2, 0.65, 0.15))[0]
        toks = [rng.choice(cons) for _ in range(attaque)] + [rng.choice(voy)]
        if rng.random() < 0.25:
            toks.append(rng.choice(cons))
        evts.append({'t': t, 'dur': d, 'pitch': h, 'texte': 'x', 'syl': 'single'})
        syl[len(evts) - 1] = (tuple(toks), attaque, (toks[attaque],))
        t += d
    evts.append({'t': t, 'dur': Fr(1), 'pitch': None})
    return evts, syl, float(t + 1)


def genere(n, graine=1, fils=2):
    """n phrases inventées, chantées par les voix de l'appli, gardées dans SYNTH (audio 16 kHz + notes)."""
    import pickle
    import random
    from scipy.signal import resample_poly
    from moteur import chant
    SYNTH.mkdir(parents=True, exist_ok=True)
    rng = random.Random(graine)
    t0 = time.time()
    for (banque, style), (bas, haut) in VOIX_SYNTH.items():
        bank = None
        for k in range(n // len(VOIX_SYNTH)):
            table = rng.choices(list(TABLES_SYNTH), list(TABLES_SYNTH.values()))[0]
            evts, syl, fin = phrase_inventee(rng, table, bas, haut)
            f = SYNTH / f'{banque}_{style}_{graine}_{k:04d}.pkl'
            if f.exists():
                continue
            bank = bank or chant.Banque(banque, style, fils)
            tmap = chant.CarteTemps(fin, [{'t': 0, 'qpm': 60}])
            p = {'transpose': 0, 'gender': 0.0, 'tension': 0.0, 'steps': rng.choice((8, 12, 20, 20, 30)),
                 'vibrato': 1.0, 'respirations': True}
            a = chant.rend_ligne(bank, evts, syl, tmap, p)
            a16 = (np.clip(resample_poly(a.astype(np.float64), 160, 441), -1, 1) * 32767).astype(np.int16)
            f.write_bytes(pickle.dumps({'audio': a16, 'evts': evts, 'syl': syl, 'fin': fin, 'p': p,
                                        'table': table, 'banque': banque, 'style': style}))
            print(f'{banque} {style} {k + 1} {table} ({time.time() - t0:.0f} s)', flush=True)


def donnees_synth(traits):
    import pickle
    import controle_paroles as cp
    from moteur import chant
    X, Y = [], []
    for f in sorted(SYNTH.glob('*.pkl')):
        z = pickle.loads(f.read_bytes())
        tmap = chant.CarteTemps(z['fin'], [{'t': 0, 'qpm': 60}])
        a = z['audio'].astype(np.float32) / 32767
        for ph in cp.plan_ligne(z['evts'], z['syl'], tmap, z['p']['respirations']):
            d0 = max(0.0, ph['debut'] - cp.MARGE)
            seg = a[int(d0 * SR):int((ph['fin'] + cp.MARGE) * SR)]
            h = traits(seg)
            for k, y in enumerate(etiquettes([ph], d0, len(h))):
                if y is not None:
                    X.append(h[k].astype(np.float16))
                    Y.append(y)
    return X, Y


def apprend(trait, n_max=60, max_phrases=None, fils=2, synth=True):
    import torch
    import controle_paroles as cp
    torch.manual_seed(0)
    torch.set_num_threads(fils)
    traits = traits_mel if trait == 'mel' else _Xlsr(fils)
    chants = json.loads(Path('livraisons/03/controle_chant.json').read_text(encoding='utf-8'))
    pris = [(f, r['projet']) for f, r in chants.items()
            if r.get('lignes') and jeu_oreille(f) == 'apprentissage'][:n_max]
    X, Y = [], []
    t0 = time.time()
    for k, (f, pid) in enumerate(pris):
        x, y = donnees_projet(traits, cp._projet(pid, cp.RACINE_BASE), max_phrases)
        X += x
        Y += y
        print(f'{k + 1}/{len(pris)} {len(Y)} trames ({time.time() - t0:.0f} s)', flush=True)
    if synth:
        x, y = donnees_synth(traits)
        X += x
        Y += y
        print(f'phrases inventées : {len(y)} trames', flush=True)
    familles = sorted(set(cp.FAMILLES)) + ['sil']
    X = torch.tensor(np.array(X, dtype=np.float32))
    yi = torch.tensor([familles.index(y) for y in Y])
    mu, sd = X.mean(0), X.std(0) + 1e-5
    X = (X - mu) / sd
    # classes rares : poids pour qu'une famille peu fréquente compte quand même
    freq = torch.bincount(yi, minlength=len(familles)).float()
    poids = (freq.sum() / (freq + 50)) ** 0.5
    lin = torch.nn.Linear(X.shape[1], len(familles))
    opt = torch.optim.Adam(lin.parameters(), 1e-3, weight_decay=1e-4)
    for _ in range(25):
        perm = torch.randperm(len(yi))
        for b in range(0, len(yi), 1024):
            i = perm[b:b + 1024]
            loss = torch.nn.functional.cross_entropy(lin(X[i]), yi[i], weight=poids)
            opt.zero_grad()
            loss.backward()
            opt.step()
    with torch.no_grad():
        acc = (lin(X).argmax(1) == yi).float().mean().item()
    DOSSIER.mkdir(parents=True, exist_ok=True)
    np.savez(sonde_chemin(trait), W=lin.weight.detach().numpy().T.astype(np.float32),
             b=lin.bias.detach().numpy().astype(np.float32), mu=mu.numpy().astype(np.float32),
             sd=sd.numpy().astype(np.float32), familles=np.array(familles), chants=np.array([f for f, _ in pris]))
    print(f'sonde {trait} : {len(pris)} chants, {len(yi)} trames, justesse sur l\'apprentissage {acc:.1%} '
          f'-> {sonde_chemin(trait)}')


if __name__ == '__main__':
    if sys.argv[1] == 'exporte':
        exporte()
    elif sys.argv[1] == 'genere':
        genere(int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    elif sys.argv[1] == 'apprend':
        apprend(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 60,
                int(sys.argv[4]) if len(sys.argv) > 4 else None)
