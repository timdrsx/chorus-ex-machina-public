"""Contrôle automatique de la prononciation des pistes chantées : la voix chante-t-elle les bonnes paroles ?

Mesure principale (vraisemblance des sons prévus, sans reconnaissance libre) : chaque ligne chantée (audio brut
de la synthèse) passe dans l'oreille d'oreille_chant.py, qui donne toutes les 20 ms la probabilité de chaque
famille de sons (a / ɑ / ɐ, e / ɛ, r / ɾ / ʁ...). On sait exactement quand chaque son prévu par paroles.py est
chanté (mêmes temps que chant.plan_phonemes). Pour chaque son prévu, sur les trames de son intérieur :
  score du son = exp(moyenne de [log p(famille prévue) - log p(famille la plus probable)]), de 0 à 1
  (1 : la famille prévue est la plus probable partout) ;
  score d'une syllabe : moyenne de ses sons, la voyelle comptant double ; « voyelle » : score de la voyelle seule ;
  score d'une ligne, d'une langue : moyenne des syllabes ; « faibles » : syllabes sous SEUIL.
Une syllabe échangée, des paroles décalées d'une note, une voyelle remplacée, des mots prononcés selon une autre
langue font chanter d'autres sons que ceux prévus : leur score baisse (validation : abime_paroles.py).

Ce que la mesure juge : la voix rend-elle les sons que paroles.py lui demande ? Elle ne dit pas si paroles.py
demande les bons sons (une règle fausse, chantée fidèlement, a un bon score) : c'est le rôle du second avis
(Whisper, mots compris, pour le français et l'anglais) et des comparaisons de règles.

Second avis : Whisper (faster-whisper, MIT) écoute des morceaux de ~12 s ; les mots compris, retranscrits en sons
par les mêmes règles, sont alignés sur les sons prévus. Lent (minutes par ligne) et peu fiable par syllabe sur le
chant (voir rapport interne) : à n'utiliser que par phrase.

Usage (depuis la racine ; .venv suffit pour la mesure principale, .venv-03 pour Whisper) :
  python -X utf8 essais/controle_paroles.py projet <ident> [--racine=d]    un projet déjà chanté (stems16)
  python -X utf8 essais/controle_paroles.py base [--entree=r.json] [--sortie=p.json] [--jeu=reglage|controle]
        tous les chants contrôlés par controle_chant.py base (audio gardé dans <projet>/stems16) ; reprenable ;
        --rechanter : les lignes changées par paroles.py depuis leur rendu sont rechantées, avec le vocodeur par
        morceaux si --vocodeur=morceaux, ou sur la carte graphique (vocodeur par morceaux) si --moteur=carte (.venv-03)
  python -X utf8 essais/controle_paroles.py abime N [graine]                 validation sur pistes abîmées
  python -X utf8 essais/controle_paroles.py remesure abime_mel.json --oreille=c6   mêmes pistes, autre oreille
  python -X utf8 essais/controle_paroles.py resume [p.json]                  résumé par jeu et par langue
  python -X utf8 essais/controle_paroles.py defauts [p.json]                 voyelles faibles par langue, jeton,
        octave, durée (réglage hors chants appris)
  python -X utf8 essais/controle_paroles.py juge N [--jeu=reglage|controle] [--steps=8] [--hauteur=modele] [--durees=modele]
        [--souffle=phrase] [--phrases=2] [--sortie=j.json]
        juge d'une synthèse modifiée (chantier 02) : N lignes de la base, phrases rechantées par le chant.py du
        dépôt courant, écart apparié au rendu de référence
Options : --oreille=mel|c6 (défaut OREILLE), --fils=T (défaut 2), --controle (base, resume : affiche aussi les
chiffres du contrôle ; réservé à la mesure finale, jamais pendant le réglage).
Depuis un autre script : oreille = oreille_chant.Oreille('mel'), puis
  mesure_ligne(oreille, audio, sr, evts, syl, tmap, reglages, respirer) (voir sa doc).
"""
import functools
import json
import math
import os
import re
import sys
import time
from fractions import Fraction as F
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant, paroles, projet  # noqa: E402
import jeux  # noqa: E402
import oreille_chant as oc  # noqa: E402

SR = 16000
OREILLE = 'mel'
MODELE_WHISPER = 'small'
CACHE_MODELES = 'livraisons/03/hf'
MORCEAU = 12.0  # durée visée d'un morceau écouté d'un coup (Whisper écoute 30 s au plus ; plus long, il boucle)
TEMPERATURES = (0.0, 0.2, 0.4, 0.6)  # reprise quand la transcription boucle (« oh, oh, oh... »)
REPETITION = 1.1
MARGE = 0.3  # audio pris avant et après la phrase ou le morceau (s)
TOLERANCE = 0.6  # écart de temps admis entre un son prévu et le même son compris (s)
POIDS_VOYELLE = 2.0
SEUIL = 0.25  # syllabe « faible » sous ce score : 5 % des syllabes saines (3e tirage « validation », rapport 03)
RACINE_BASE = 'livraisons/03/controle_travail'

# --- familles de sons -------------------------------------------------------------------------------
FAMILLES = {
    'a': 'a ɑ ɐ ä æ ʌ', 'e': 'e ɛ', 'i': 'i ɪ ɨ ᵻ', 'o': 'o ɔ ɒ', 'u': 'u ʊ ɯ', 'y': 'y ʏ ʉ',
    'ə': 'ə ɜ ɚ ɝ ɘ ɵ ø œ', 'ɑ̃': 'ɑ̃ ã ɐ̃', 'ɔ̃': 'ɔ̃ õ', 'ɛ̃': 'ɛ̃ ẽ œ̃',
    'p': 'p', 'b': 'b β', 't': 't ʈ', 'd': 'd ɖ', 'k': 'k c q', 'ɡ': 'ɡ g ɣ ɟ', 'f': 'f ɸ', 'v': 'v ʋ',
    's': 's', 'z': 'z', 'ʃ': 'ʃ ɕ ʂ', 'ʒ': 'ʒ ʑ ʐ', 'ts': 'ts', 'dz': 'dz', 'tʃ': 'tʃ tɕ', 'dʒ': 'dʒ dʑ',
    'h': 'h ɦ x χ ç ħ', 'j': 'j ʝ', 'w': 'w ɥ', 'r': 'r ʁ ɹ ʀ ɻ ɾ', 'l': 'l ɫ ɭ ʎ ɬ', 'n': 'n ɲ ŋ ɴ ɳ',
    'm': 'm ɱ', 'θ': 'θ', 'ð': 'ð', 'pf': 'pf', 'ʔ': 'ʔ',
}
FAMILLE_DE = {t: f for f, ts in FAMILLES.items() for t in ts.split()}
MUETS = {'ʔ', 'h'}  # sons qu'on ne compte pas : coup de glotte, h (souvent inaudible chanté)


def famille(ipa):
    """Famille d'un son API (None si inconnu). Diphtongues et affriquées inconnues : famille du premier son."""
    p = ipa.replace('̯', '').replace('͡', '').replace('ː', '').replace('ˑ', '')
    if p in FAMILLE_DE:
        return FAMILLE_DE[p]
    return FAMILLE_DE.get(p[0]) if p else None


def parties(ipa, d, f):
    """[(famille, début, fin)] d'un son : une diphtongue (aɪ, oʊ, ɔʏ...) est coupée en deux, chacune des parties
    jugée sur la famille de sa voyelle (la première tient DIPHTONGUE de la durée) ; les autres sons restent entiers.
    Une voyelle relâchée qui se trouve entre deux familles (ɪ entre i et e...) peut être jugée sur l'une ou l'autre
    (VOISINES) : la famille est alors un tuple."""
    p = ipa.replace('̯', '').replace('͡', '').replace('ː', '').replace('ˑ', '')
    if len(p) == 2 and p not in FAMILLE_DE and all(est_voyelle_famille(FAMILLE_DE.get(c)) for c in p):
        m = d + (f - d) * DIPHTONGUE
        return [(_voisines(p[0]), d, m), (_voisines(p[1]), m, f)]
    fa = famille(ipa)
    if fa and VOISINES and p in VOISINES:
        fa = VOISINES[p]
    return [(fa, d, f)] if fa else []


# Chantier I : voyelles de l'anglais (et de l'allemand) placées entre deux familles. La voix chante le ɪ de « him »
# entre i et e, le æ de « that » entre a et e : les juger sur une seule famille les donnait faibles quand ils sont
# bien chantés (banc_juge.py). Une voyelle lointaine (a pour ɪ) reste vue.
VOISINES_TOUTES = {
    'ɪ': ('i', 'e'), 'ʊ': ('u', 'o'), 'æ': ('a', 'e'), 'ʌ': ('a', 'ə'), 'ɑ': ('a', 'o'), 'ɝ': ('ə', 'e'),
    'ɚ': ('ə', 'e'), 'ɜ': ('ə', 'e'), 'ʏ': ('y', 'i')}
# Option (CP_VOISINES=restreint|toutes), coupée par défaut : sur banc_juge.py (anglais, 25 phrases), elle baisse
# les fausses alarmes (15,9 -> 10,1 %) mais sépare moins bien sain et abîmé (ROC voyelle 0,857 -> 0,840).
VOISINES = {'restreint': {k: VOISINES_TOUTES[k] for k in ('ɪ', 'ʊ', 'æ')},
            'toutes': VOISINES_TOUTES}.get(os.environ.get('CP_VOISINES'), {})
DIPHTONGUE = float(os.environ.get('CP_DIPHTONGUE', '0.5'))


def _voisines(c):
    return VOISINES.get(c, FAMILLE_DE[c]) if VOISINES else FAMILLE_DE[c]


def est_voyelle_famille(f):
    return f in ('a', 'e', 'i', 'o', 'u', 'y', 'ə', 'ɑ̃', 'ɔ̃', 'ɛ̃')


def ipa_de(tok):
    """Jeton de la voix (« it/a ») -> son API, None pour les respirations, silences et jetons inconnus."""
    if '/' not in tok:
        return None
    table, _ = tok.split('/', 1)
    if table not in paroles.TABLES:
        return None
    if API_ANCIEN:  # juge d'avant le chantier I : le dernier son API de la table l'emportait (en/ih -> ɪə)
        return {v: k for k, v in paroles.TABLES[table].items()}.get(tok.split('/', 1)[1])
    return paroles._api_de(tok, table)


API_ANCIEN = os.environ.get('CP_API') == 'ancien'


# --- ce qui devait être chanté, et quand ---------------------------------------------------------

def plan_ligne(evts, syl, tmap, respirer=True, durees_de=None, p=None):
    """Phrases de la ligne : [{debut, fin, syllabes: [{i, t0, t1, phones: [(jeton, début, fin, noyau)]}]}],
    avec exactement les temps de chant.plan_phonemes (même découpe que chant.phrases). durees_de(notes) : durées
    des consonnes prédites (chant.durees_phrase) quand la ligne a été chantée avec p['durees'] = 'modele'. p : réglages
    de la voix qui changent le plan (chant.plan_phonemes, chantier voix 4)."""
    phrases, cur, last_end = [], [], None
    for i, e in enumerate(evts):
        if e['pitch'] is None:
            if cur:
                phrases.append(cur)
                cur = []
            continue
        n = {'t0': tmap(e['t']), 't1': tmap(F(e['t']) + F(e['dur'])), 'midi': e['pitch'], 'ph': syl.get(i), 'i': i}
        if not cur:
            cur = [10.0 if last_end is None else n['t0'] - last_end]
        cur.append(n)
        last_end = n['t1']
    if cur:
        phrases.append(cur)
    out = []
    for c in phrases:
        gap, notes = c[0], c[1:]
        seq = [x for x in chant.plan_phonemes(notes, gap, respirer, durees=durees_de(notes) if durees_de else None,
                                              p=p) if x[0] != 'AP']
        groupes = []
        for n in notes:
            if n['ph'] or not groupes:
                groupes.append({'i': n['i'] if n['ph'] else None, 't0': n['t0'], 't1': n['t1'],
                                'ph': n['ph'] or (['it/a'], 0, {'it/a'})})
            else:
                groupes[-1]['t1'] = n['t1']
        k, syls = 0, []
        for g in groupes:
            toks, nuc = g['ph'][0], g['ph'][1]
            ent = seq[k:k + len(toks)]
            k += len(toks)
            syls.append({'i': g['i'], 't0': g['t0'], 't1': g['t1'],
                         'phones': [(t, s, e, j == nuc) for j, (t, s, e) in enumerate(ent)]})
        out.append({'debut': seq[0][1], 'fin': seq[-1][2], 'syllabes': syls, 'gap': gap})
    return out


def morceaux(plan, evts, duree=MORCEAU):
    """Regroupe les phrases en morceaux d'au plus ~duree s ; une phrase plus longue est coupée en fin de mot."""
    out, cur = [], None
    for ph in plan:
        for s in ph['syllabes']:
            fin_mot = s['i'] is None or evts[s['i']].get('syl', 'single') in ('end', 'single')
            debut_s = s['phones'][0][1] if s['phones'] else s['t0']
            fin_s = s['phones'][-1][2] if s['phones'] else s['t1']
            if cur is None:
                cur = {'debut': debut_s, 'fin': fin_s, 'syllabes': []}
                out.append(cur)
            cur['syllabes'].append(s)
            cur['fin'] = fin_s
            if fin_mot and cur['fin'] - cur['debut'] > duree * 0.8:
                cur = None
        if cur is not None and cur['fin'] - cur['debut'] > duree * 0.5:
            cur = None  # une phrase entière : on coupe au silence plutôt qu'au milieu de la suivante
    return out


# --- mesure principale : vraisemblance des sons prévus ------------------------------------------------

def trames_de(d, f, debut, n):
    """Indices des trames (centre CENTRE + k * TRAME après debut) de l'intérieur du son [d, f] ; au moins une."""
    b = min(oc.BORD, (f - d) / 4)
    k0 = int(np.ceil((d + b - debut - oc.CENTRE) / oc.TRAME))
    k1 = int(np.floor((f - b - debut - oc.CENTRE) / oc.TRAME))
    if k1 < k0:
        k0 = k1 = int(round(((d + f) / 2 - debut - oc.CENTRE) / oc.TRAME))
    return np.arange(max(0, k0), min(n - 1, k1) + 1)


RIVAUX = os.environ.get('CP_RIVAUX', 'classe')  # essai : 'tous' ou 'classe'
FORME = os.environ.get('CP_FORME', 'log')  # essai : 'log' ou 'proba'


def score_son(lp, fam, oreille):
    """Une voyelle n'est comparée qu'aux voyelles, une consonne qu'aux consonnes et au silence (probabilités
    renormalisées dans la classe). Score : exp(moyenne sur les trames de [log p(famille prévue) - log p(la plus
    probable)]), de 0 à 1 ; 1 = la famille prévue est la plus probable partout."""
    if not len(lp):
        return None
    if isinstance(fam, tuple):  # voyelle entre deux familles : la mieux reconnue des deux
        return max(score_son(lp, f, oreille) for f in fam)
    if RIVAUX == 'classe':
        rivaux = oreille.voyelles if est_voyelle_famille(fam) else oreille.consonnes
        lp = lp[:, rivaux]
        lp = lp - np.logaddexp.reduce(lp, axis=1, keepdims=True)
        k = rivaux.index(oreille.indice[fam])
    else:
        k = oreille.indice[fam]
    if FORME == 'proba':
        return float(np.mean(np.exp(lp[:, k])))
    return float(np.exp(np.mean(lp[:, k] - lp.max(1))))


def _connue(fa, oreille):
    """Famille (ou tuple de familles voisines) jugeable par l'oreille."""
    fs = fa if isinstance(fa, tuple) else (fa,)
    return all(f not in MUETS and f in oreille.indice for f in fs)


def mesure_phrase(oreille, a16, ph, evts, langues):
    """Une phrase : [{i, texte, langue, phones: [[api, score, noyau]], voyelle, score}]."""
    d0 = max(0.0, ph['debut'] - MARGE)
    x = a16[int(d0 * SR):int((ph['fin'] + MARGE) * SR)]
    if len(x) < SR // 4:
        return []
    lp = oreille.logprobas(x)
    out = []
    for s in ph['syllabes']:
        if s['i'] is None:
            continue
        phones, w, v, tok_noyau = [], [], None, None
        for tok, d, f, noyau in s['phones']:
            api = ipa_de(tok)
            morceaux_ = [x for x in (parties(api, d, f) if api else []) if _connue(x[0], oreille)]
            sc = [score_son(lp[trames_de(a, b, d0, len(lp))], fa, oreille) for fa, a, b in morceaux_]
            sc = [x for x in sc if x is not None]
            if not sc:
                continue
            sc = float(np.mean(sc))
            phones.append([api, round(sc, 3), bool(noyau), round(f - d, 3)])
            w.append(POIDS_VOYELLE if noyau else 1.0)
            if noyau:
                v, tok_noyau = sc, tok
        if not phones:
            continue
        out.append({'i': s['i'], 'texte': evts[s['i']].get('texte', ''), 'langue': langues.get(s['i'], '?'),
                    'phones': phones, 'voyelle': None if v is None else round(v, 3),
                    'score': round(sum(p[1] * x for p, x in zip(phones, w)) / sum(w), 3),
                    'hauteur': evts[s['i']]['pitch'], 'duree': round(s['t1'] - s['t0'], 2),
                    'jetons': [t for t, _, _, _ in s['phones']], 'noyau': tok_noyau})
    return out


def mesure_ligne(oreille, audio, sr, evts, syl, tmap, reglages, respirer=True, langues=None, garder=None,
                 durees_de=None, p=None):
    """Une ligne chantée : audio brut (n'importe quelle fréquence, float ou int16), évènements et syllabes
    (comme dans projet.taches), carte des temps, réglages du projet (langues, latin...). garder : indices
    d'évènements ; seules les phrases qui en contiennent sont mesurées (temps calculés sur toute la ligne).
    Renvoie {'syllabes': [...], 'score', 'voyelles', 'faibles', 'n'}."""
    if audio.dtype == np.int16:
        audio = audio.astype(np.float32) / 32767
    a16 = audio if sr == SR else resample_poly(audio.astype(np.float64), SR // math.gcd(SR, sr),
                                                 sr // math.gcd(SR, sr)).astype(np.float32)
    if langues is None:
        _, rap = paroles.Prononciation(reglages).ligne(evts)
        langues = {i: r['langue'] for r in rap for i in r['idx']}
    syls = []
    for ph in plan_ligne(evts, syl, tmap, respirer, durees_de, p):
        if garder is None or any(s['i'] in garder for s in ph['syllabes']):
            syls += mesure_phrase(oreille, a16, ph, evts, langues)
    sc = [s['score'] for s in syls]
    vo = [s['voyelle'] for s in syls if s['voyelle'] is not None]
    return {'syllabes': syls, 'score': round(float(np.mean(sc)), 4) if sc else None,
            'voyelles': round(float(np.mean(vo)), 4) if vo else None,
            'faibles': int(sum(x < SEUIL for x in sc)), 'n': len(sc)}


def rend_phrase_seule(bank, evts, syl, tmap, p, garder):
    """Audio de la ligne (44,1 kHz) où seule est chantée la phrase qui contient les évènements garder, rendue
    avec le vrai silence qui la précède dans la ligne (même rendu que chant.rend_ligne pour cette phrase)."""
    out = np.zeros(int((tmap.total + 2) * chant.SR), np.float32)
    t_debut = tmap(evts[min(garder)]['t'])
    for gap, notes in chant.phrases(evts, tmap, p.get('transpose', 0), syl):
        if abs(notes[0]['t0'] - t_debut) > 1e-6:
            continue
        t0, wav = chant.rend_phrase(bank, notes, gap, p)
        wav = wav.astype(np.float32)
        s = int(round(t0 * chant.SR))
        if s < 0:
            wav, s = wav[-s:], 0
        fade = min(len(wav), 512)
        wav[:fade] *= np.linspace(0, 1, fade)
        wav[-fade:] *= np.linspace(1, 0, fade)
        out[s:s + len(wav)] += wav[:len(out) - s]
    return out


def rechante(P, x, tmap, f, fils=2):
    """Rechante une ligne (même rendu que controle_chant.py) et garde l'audio 16 kHz dans f."""
    a = chant.rend_ligne(chant.Banque(x['banque'], x['style'], fils), x['evts'], x['syl'], tmap, x['p'])
    a16 = (np.clip(resample_poly(a.astype(np.float64), 160, 441), -1, 1) * 32767).astype(np.int16)
    np.save(f, a16)
    return a16


def mesure_projet(oreille, P, dossier_stems=None, rechanter=False):
    """Toutes les lignes d'un projet déjà chanté par controle_chant.py (audio 16 kHz dans <projet>/stems16).
    Une ligne dont paroles.py a changé les sons depuis le rendu n'a plus d'audio (clé changée) : rechantée si
    rechanter, sinon notée « audio absent »."""
    d = Path(dossier_stems) if dossier_stems else P.dir / 'stems16'
    tmap, taches = P.taches(1.0)
    out = {}
    for x in taches:
        f = d / f"{x['cle']}.npy"
        if not f.exists() and rechanter:
            rechante(P, x, tmap, f)
        if not f.exists():
            out[x['nom']] = {'erreur': 'audio absent'}
            continue
        out[x['nom']] = mesure_ligne(oreille, np.load(f), SR, x['evts'], x['syl'], tmap, P.etat['reglages'],
                                     x['p']['respirations'])
    return out


# --- second avis : Whisper (mots compris, par morceau ; lent et peu fiable par syllabe sur le chant) --------

class OreilleMots:
    def __init__(self, modele=MODELE_WHISPER, fils=2):
        os.environ.setdefault('HF_HUB_DISABLE_SYMLINKS_WARNING', '1')
        from faster_whisper import WhisperModel
        self.nom = modele
        self.w = WhisperModel(modele, device='cpu', compute_type='int8', cpu_threads=fils,
                              download_root=str(Path(CACHE_MODELES).resolve()))

    def mots(self, x, langue):
        """[(mot, début, fin)] compris dans x (16 kHz), temps en s depuis le début de x. Sans indice sur le texte
        attendu (pas d'invite) : on veut ce qui s'entend, pas ce qu'on espère."""
        import ctranslate2
        ctranslate2.set_random_seed(1)  # les reprises à température > 0 tirent au sort : toujours le même tirage
        segs, _ = self.w.transcribe(x.astype(np.float32), language=langue, beam_size=5,
                                    temperature=TEMPERATURES, compression_ratio_threshold=2.0,
                                    repetition_penalty=REPETITION, condition_on_previous_text=False,
                                    word_timestamps=True, vad_filter=False)
        return [(w.word.strip(), float(w.start), float(w.end)) for s in segs for w in (s.words or [])]


def sons_compris(mots, pron, langue, decalage):
    """Mots compris -> [(famille, temps)] par les règles de paroles.py, temps répartis dans le mot."""
    out = []
    for mot, d, f in mots:
        for m in re.split(r"[\s\-]+", mot):
            m = paroles.nettoie_syllabe(m)
            if not m or not re.search(r'\w', m):
                continue
            try:
                ph = pron.api_mot(m, langue)
            except Exception:  # noqa: BLE001 - un mot compris illisible n'arrête pas la mesure
                continue
            fams = [famille(p) for p in ph]
            fams = [x for x in fams if x and x not in MUETS]
            for k, fa in enumerate(fams):
                out.append((fa, decalage + d + (f - d) * (k + 0.5) / len(fams)))
    return out


def aligne(prevus, compris, tolerance=TOLERANCE):
    """Alignement (distance d'édition) des sons prévus [(famille, début, fin)] sur les sons compris
    [(famille, temps)] ; renvoie, pour chaque son prévu, True s'il est retrouvé (même famille, à sa place dans
    la suite, et à moins de tolerance s de sa fenêtre de temps)."""
    n, m = len(prevus), len(compris)
    D = np.zeros((n + 1, m + 1))
    D[:, 0] = np.arange(n + 1)
    D[0, :] = np.arange(m + 1)
    ok = np.zeros((n, m), bool)
    for i, (fa, d, f) in enumerate(prevus):
        for j, (fb, t) in enumerate(compris):
            ok[i, j] = fa == fb and d - tolerance <= t <= f + tolerance
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i, j] = min(D[i - 1, j - 1] + (0 if ok[i - 1, j - 1] else 1), D[i - 1, j] + 1, D[i, j - 1] + 1)
    trouve = [False] * n
    i, j = n, m
    while i > 0 and j > 0:
        if D[i, j] == D[i - 1, j - 1] + (0 if ok[i - 1, j - 1] else 1):
            trouve[i - 1] = bool(ok[i - 1, j - 1])
            i, j = i - 1, j - 1
        elif D[i, j] == D[i - 1, j] + 1:
            i -= 1
        else:
            j -= 1
    return trouve


def score_syllabe(phones):
    """phones : [[api, retrouvé, noyau]] -> score 0..1 (None si rien à juger)."""
    if not phones:
        return None
    w = [POIDS_VOYELLE if n else 1.0 for _, _, n in phones]
    return sum(float(p) * x for (_, p, _), x in zip(phones, w)) / sum(w)


def mesure_morceau_mots(oreille, a16, mc, evts, langues, pron, tolerance=TOLERANCE):
    """Un morceau : syllabes [{i, texte, langue, phones, score}] et les mots compris."""
    syls = [s for s in mc['syllabes'] if s['i'] is not None]
    if not syls:
        return [], ''
    compte = {}
    for s in syls:
        L = langues.get(s['i'], 'la')
        compte[L] = compte.get(L, 0) + 1
    langue = max(compte, key=compte.get)
    a = max(0.0, mc['debut'] - MARGE)
    x = a16[int(a * SR):int((mc['fin'] + MARGE) * SR)]
    if len(x) < SR // 4:
        return [], ''
    mots = oreille.mots(x, 'la' if langue == 'la' else langue)
    compris = sons_compris(mots, pron, langue, a)
    prevus, ou = [], []
    for k, s in enumerate(syls):
        for tok, d, f, noyau in s['phones']:
            api = ipa_de(tok)
            fa = famille(api) if api else None
            if fa is None or fa in MUETS:
                continue
            prevus.append((fa, d, f))
            ou.append((k, api, noyau))
    trouve = aligne(prevus, compris, tolerance)
    par_syl = [[] for _ in syls]
    for (k, api, noyau), t in zip(ou, trouve):
        par_syl[k].append([api, int(t), bool(noyau)])
    out = []
    for s, ph in zip(syls, par_syl):
        sc = score_syllabe(ph)
        if sc is None:
            continue
        out.append({'i': s['i'], 'texte': evts[s['i']].get('texte', ''), 'langue': langues.get(s['i'], '?'),
                    'phones': ph, 'score': round(sc, 3)})
    return out, ' '.join(m for m, _, _ in mots)


def mesure_ligne_mots(oreille, audio, sr, evts, syl, tmap, reglages, respirer=True, langues=None,
                 tolerance=TOLERANCE):
    """Une ligne chantée : audio brut (n'importe quelle fréquence, float ou int16), évènements et syllabes
    (comme dans projet.taches), carte des temps, réglages du projet (langues, latin...).
    Renvoie {'syllabes': [...], 'compris': [texte par morceau], 'score', 'faibles', 'n'}."""
    if audio.dtype == np.int16:
        audio = audio.astype(np.float32) / 32767
    a16 = audio if sr == SR else resample_poly(audio.astype(np.float64), SR // 100, sr // 100).astype(np.float32)
    pron = paroles.Prononciation(reglages)
    if langues is None:
        _, rap = pron.ligne(evts)
        langues = {i: r['langue'] for r in rap for i in r['idx']}
    syls, compris = [], []
    for mc in morceaux(plan_ligne(evts, syl, tmap, respirer), evts):
        s, txt = mesure_morceau_mots(oreille, a16, mc, evts, langues, pron, tolerance)
        syls += s
        compris.append(txt)
    sc = [s['score'] for s in syls]
    return {'syllabes': syls, 'compris': compris, 'score': round(float(np.mean(sc)), 4) if sc else None,
            'faibles': int(sum(x < SEUIL for x in sc)), 'n': len(sc)}


# --- juge d'une synthèse modifiée (chantier 02) ---------------------------------------------------------
# Écart apparié : même phrase, rendu de référence de la base (20 passes, float32, gardé dans stems16) contre
# rendu par le chant.py du dépôt où l'on lance la commande, avec les réglages donnés. Le rendu de DiffSinger est
# tiré au sort : deux rendus sains de la même phrase diffèrent (calibration sur les chants « validation »,
# voir le rapport 03). On juge la moyenne sur beaucoup de phrases.

BRUIT_PHRASE = 0.09  # écart apparié d'une phrase rendue saine autrement : 95 % au-dessus de -BRUIT_PHRASE (mel)


def juge(oreille, n_lignes, jeu='reglage', racine=RACINE_BASE, reglages_voix=None, phrases=2, graine=1,
         entree='livraisons/03/controle_chant.json', sortie=None):
    """n_lignes lignes tirées des chants déjà chantés de la base (jeu 'reglage' ou 'controle', hors chants appris
    par l'oreille), phrases par ligne ;
    reglages_voix : ce qui change dans p (ex. {'steps': 8}). Renvoie et affiche l'écart moyen."""
    import random
    import abime_paroles as ap
    rng = random.Random(graine)
    chants = json.loads(Path(entree).read_text(encoding='utf-8'))
    lignes = sorted((f, r['projet'], nom) for f, r in chants.items()
                    if r.get('lignes') and jeux.jeu(f) == jeu and f not in oreille.chants for nom in r['lignes'])
    rng.shuffle(lignes)
    res, banques, t0 = [], {}, time.time()
    for f, pid, nom in lignes[:n_lignes]:
        P = _projet(pid, racine)
        tmap, taches = P.taches(1.0)
        x = next(t for t in taches if t['nom'] == nom)
        stem = P.dir / 'stems16' / f"{x['cle']}.npy"
        cand = ap.phrases_candidates(x['evts'], x['syl'], tmap)
        if not stem.exists() or not cand:
            continue
        sain = np.load(stem)
        reg = P.etat['reglages']
        _, rap = paroles.Prononciation(reg).ligne(x['evts'])
        langues = {i: r['langue'] for r in rap for i in r['idx']}
        cle_b = (x['banque'], x['style'])
        if cle_b not in banques:
            banques.clear()
            banques[cle_b] = chant.Banque(*cle_b, 2)
        p = dict(x['p'], **(reglages_voix or {}))
        for ph in rng.sample(cand, min(phrases, len(cand))):
            syl_m = {i: x['syl'][i] for i in ph if i in x['syl']}
            m = functools.partial(mesure_ligne, oreille, evts=x['evts'], syl=x['syl'], tmap=tmap, reglages=reg,
                                  respirer=p['respirations'], langues=langues, garder=set(ph))
            ref = m(sain, sr=SR)
            t1 = time.time()
            dd = None
            if p.get('durees') in ('modele', 'repartition'):  # temps des consonnes du rendu testé (chantier voix 3)
                def dd(notes, b=banques[cle_b], p=p):
                    return chant.durees_phrase(b, [dict(n, midi=n['midi'] + p.get('transpose', 0)) for n in notes], p)
            test = m(rend_phrase_seule(banques[cle_b], x['evts'], x['syl'], tmap, p, ph), sr=chant.SR, durees_de=dd)
            if ref['score'] is None or test['score'] is None:
                continue
            L = max(set(langues.get(i, '?') for i in syl_m), key=[langues.get(i, '?') for i in syl_m].count)
            res.append({'fichier': f, 'ligne': nom, 'langue': L, 'ref': ref['score'], 'test': test['score'],
                        'ecart': round(test['score'] - ref['score'], 4), 'rendu_s': round(time.time() - t1, 2)})
        print(f"{len(res)} phrases ({time.time() - t0:.0f} s)", flush=True)
    e = np.array([r['ecart'] for r in res])
    out = {'jeu': jeu, 'reglages_voix': reglages_voix or {}, 'phrases': len(res),
           'ecart_moyen': round(float(e.mean()), 4) if len(e) else None,
           'erreur_type': round(float(e.std(ddof=1) / np.sqrt(len(e))), 4) if len(e) > 1 else None,
           'phrases_sous_bruit': round(float(np.mean(e < -BRUIT_PHRASE)), 4) if len(e) else None,
           'par_langue': {L: {'phrases': int(sum(r['langue'] == L for r in res)),
                              'ref': round(float(np.mean([r['ref'] for r in res if r['langue'] == L])), 4),
                              'test': round(float(np.mean([r['test'] for r in res if r['langue'] == L])), 4)}
                          for L in sorted({r['langue'] for r in res})},
           'rendu_s': round(float(sum(r['rendu_s'] for r in res)), 1)}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if sortie:
        Path(sortie).write_text(json.dumps(dict(out, detail=res if jeu == 'reglage' else None), ensure_ascii=False,
                                           indent=1), encoding='utf-8')
    return out


# --- résumés ---------------------------------------------------------------------------------------

def defauts_paroles(res, appris=(), jeu='reglage', min_n=20):
    """Défauts systématiques (jeu donné, hors chants appris) : score de la voyelle par langue et jeton de la voix,
    par langue et octave, par langue et durée de note ; du plus faible au plus fort."""
    acc = {}
    for f, lignes in res.items():
        if f in appris or jeux.jeu(f) != jeu:
            continue
        for r in lignes.values():
            for s in r.get('syllabes', []):
                if s.get('voyelle') is None or 'noyau' not in s:
                    continue
                L, noyau = s['langue'], s['noyau']
                h = s['hauteur']
                for cle in (('voyelle', L, noyau), ('octave', L, f'{12 * (h // 12)}-{12 * (h // 12) + 11}'),
                            ('durée', L, '< 0,3 s' if s['duree'] < 0.3 else '0,3-1 s' if s['duree'] < 1 else
                             '>= 1 s')):
                    acc.setdefault(cle, []).append(s['voyelle'])
    out = sorted(((k, len(v), float(np.mean(v))) for k, v in acc.items() if len(v) >= min_n),
                 key=lambda x: (x[0][0], x[2]))
    for (fam, L, val), n, m in out:
        print(f'  {fam:8s} {L:3s} {str(val):12s} {n:6d} syllabes, voyelle {m:.3f}')
    return out


def resume(res, seuil=SEUIL, appris=()):
    """res : {fichier: {ligne: mesure}} -> par jeu et par langue : syllabes, score moyen, part de faibles. Les
    chants appris par l'oreille (appris) sont comptés à part : leur score est flatté."""
    acc = {}
    for f, lignes in res.items():
        jeu = 'appris' if f in appris else jeux.jeu(f)
        for r in lignes.values():
            for s in r.get('syllabes', []):
                for k in ((jeu, s['langue']), (jeu, 'toutes')):
                    a = acc.setdefault(k, [0, 0.0, 0])
                    a[0] += 1
                    a[1] += s['score']
                    a[2] += s['score'] < seuil
    return {f'{j}/{L}': {'syllabes': n, 'score': round(t / n, 4), 'faibles': round(fa / n, 4)}
            for (j, L), (n, t, fa) in sorted(acc.items())}


def affiche_resume(res, appris=(), controle=False):
    """Le contrôle n'est affiché qu'avec controle=True (mesure finale, jamais pendant le réglage)."""
    for k, v in resume(res, appris=appris).items():
        if k.startswith('controle/') and not controle:
            continue
        print(f"  {k:22s} {v['syllabes']:7d} syllabes  score {v['score']:.3f}  faibles {v['faibles']:.1%}")


def _projet(ident, racine):
    projet.RACINE = Path(racine).resolve()
    return projet.Projet(ident)


def base(entree, sortie, racine, oreille, jeu=None, rechanter=False, montrer_controle=False):
    chants = json.loads(Path(entree).read_text(encoding='utf-8'))
    sortie = Path(sortie)
    tout = json.loads(sortie.read_text(encoding='utf-8')) if sortie.exists() else {}
    for f, r in chants.items():
        if f in tout or 'projet' not in r or (jeu and jeux.jeu(f) != jeu):
            continue
        t0 = time.time()
        try:
            tout[f] = mesure_projet(oreille, _projet(r['projet'], racine), rechanter=rechanter)
        except Exception as e:  # noqa: BLE001
            print(Path(f).name, 'ERREUR', type(e).__name__, e, flush=True)
            continue
        sc = [s['score'] for x in tout[f].values() for s in x.get('syllabes', [])]
        if jeux.controle(f) and not montrer_controle:
            print(f'controle {len(tout)}: (chiffres cachés pendant le réglage)', flush=True)
        else:
            print(f"{jeux.jeu(f)} {len(tout)}: {len(sc)} syllabes, score {np.mean(sc) if sc else 0:.3f}, "
                  f"faibles {np.mean(np.array(sc) < SEUIL) if sc else 0:.1%} ({time.time() - t0:.0f} s)", flush=True)
        tmp = sortie.with_suffix('.tmp')
        tmp.write_text(json.dumps(tout, ensure_ascii=False), encoding='utf-8')
        tmp.replace(sortie)
    affiche_resume(tout, oreille.chants, montrer_controle)


if __name__ == '__main__':
    opts = dict(a[2:].partition('=')[::2] for a in sys.argv[1:] if a.startswith('--'))
    pos = [a for a in sys.argv[1:] if not a.startswith('--')]
    racine = opts.get('racine', RACINE_BASE)
    if pos[0] == 'defauts':
        z = np.load(oc.sonde_chemin(opts.get('oreille', OREILLE)))
        defauts_paroles(json.loads(Path(pos[1] if len(pos) > 1 else 'livraisons/03/controle_paroles.json')
                                   .read_text(encoding='utf-8')), {str(x) for x in z['chants']})
        sys.exit()
    if pos[0] == 'resume':
        z = np.load(oc.sonde_chemin(opts.get('oreille', OREILLE)))
        affiche_resume(json.loads(Path(pos[1] if len(pos) > 1 else 'livraisons/03/controle_paroles.json')
                                  .read_text(encoding='utf-8')), {str(x) for x in z['chants']}, 'controle' in opts)
        sys.exit()
    oreille = oc.Oreille(opts.get('oreille', OREILLE), int(opts.get('fils', 2)))
    if pos[0] == 'projet':
        P = _projet(pos[1], racine)
        if jeux.controle(P.etat['fichier']):
            print('(projet du contrôle : seul le résumé est affiché)')
        res = mesure_projet(oreille, P)
        for nom, r in res.items():
            print(nom, r.get('score'), f"{r.get('faibles')}/{r.get('n')} faibles")
            if jeux.controle(P.etat['fichier']):
                continue
            for s in r.get('syllabes', []):
                if s['score'] < SEUIL:
                    print('   ', s['texte'], s['langue'], s['score'], s['phones'])
    elif pos[0] == 'base':
        if opts.get('moteur') == 'carte' or opts.get('vocodeur') == 'morceaux':  # lignes rechantées (--rechanter)
            import controle_chant
            controle_chant._sans_reserve_memoire()
            if opts.get('moteur') == 'carte':
                import gpu_chant
                gpu_chant.carte(True, morceaux=True)
            else:
                import vocodeur_morceaux
                vocodeur_morceaux.partout(True)
        base(opts.get('entree', 'livraisons/03/controle_chant.json'),
             opts.get('sortie', 'livraisons/03/controle_paroles.json'), racine, oreille, opts.get('jeu'),
             'rechanter' in opts, 'controle' in opts)
    elif pos[0] == 'juge':
        rv = {k: (float(v) if '.' in v else int(v)) for k, v in opts.items() if k in ('steps', 'gender', 'tension',
                                                                                     'vibrato')}
        rv.update({k: v for k, v in opts.items() if k in ('hauteur', 'durees', 'souffle')})
        juge(oreille, int(pos[1]), opts.get('jeu', 'reglage'), racine, rv, int(opts.get('phrases', 2)),
             sortie=opts.get('sortie'))
    elif pos[0] == 'remesure':
        import abime_paroles
        abime_paroles.remesure(oreille, pos[1], opts.get('sortie', f"livraisons/03/abime_{oreille.trait}.json"), racine)
    elif pos[0] == 'abime':
        import abime_paroles
        abime_paroles.main(oreille, int(pos[1]), int(pos[2]) if len(pos) > 2 else 1, racine,
                           opts.get('sortie', f"livraisons/03/abime_{oreille.trait}.json"), int(opts.get('phrases', 2)))
