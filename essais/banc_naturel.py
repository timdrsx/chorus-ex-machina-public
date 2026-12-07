"""Banc du naturel de la voix chantée (chantier voix 0) : la synthèse sonne-t-elle naturelle ou robotique ?

Personne n'écoute les rendus : ce banc rend un échantillon fixe de lignes chantées avec des réglages donnés, puis
les note automatiquement, en séparant réglage et contrôle (essais/jeux.py).

Juges (validation : rapport interne, commande « valide ») : des mesures objectives de la
courbe de hauteur et du spectre (dérive dans les notes, vibrato et sa régularité, micro-variations, transitions,
variation spectrale), sur des tranches de 6 s, comparées aux mêmes mesures sur du vrai chant a cappella (GTSinger,
CC BY-NC-SA 4.0, extraits « Control_Group » de 8 chanteurs en français, anglais et italien) :
  - « humain » (juge principal) : probabilité « vrai chant » d'une régression logistique (juge_humain.json) ;
  - « ecart » : distance des médianes aux médianes du vrai chant, en interquartiles (z_* : mesure par mesure).
  - « utmos » : UTMOS22 strong (MOS de la parole, MIT, ONNX), pour information seulement : il ne voit pas le vibrato
    coupé et préfère un rendu à 2 passes de diffusion.

Données (hors git) : livraisons/voix-naturelle/ (échantillon, poids du juge, vrai chant, rendus, référence).

Commandes (depuis la racine du projet, Python x64 .venv ; la synthèse et UTMOS passent d'eux-mêmes en ARM64 natif
si .venv-arm64 existe, comme l'appli) :
  python -X utf8 essais/banc_naturel.py prepare [--graine=1]
        lit les partitions choisies et fige l'échantillon (une fois ; ~10 min, projets gardés en cache)
  python -X utf8 essais/banc_naturel.py rend [--reglages=hauteur=modele,expression=modele] --sortie=<dossier>
        [--jeu=reglage|controle|tout]   rend l'échantillon (clés inconnues de chant.py passées à p sans effet)
  python -X utf8 essais/banc_naturel.py note <dossier>        juges humain, ecart, utmos -> <dossier>/note.json
  python -X utf8 essais/banc_naturel.py justesse <dossier>    notes justes (logique de controle_chant.py)
  python -X utf8 essais/banc_naturel.py compare <A> <B>       écarts B - A par jeu, appariés ligne par ligne
  python -X utf8 essais/banc_naturel.py tout [--reglages=...] --sortie=<dossier>   rend, note, justesse, compare à
        la référence (livraisons/voix-naturelle/reference.json)
  python -X utf8 essais/banc_naturel.py vrai                 prépare les mesures du vrai chant (une fois)
  python -X utf8 essais/banc_naturel.py valide <ref> <degrade1> ... [--sortie=f.json]   validation des juges
Sorties JSON ; les chiffres du contrôle ne sont jamais détaillés ligne par ligne.
"""
import json
import os
import pickle
import random
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
DONNEES = RACINE / 'livraisons' / 'voix-naturelle'
ECHANTILLON = DONNEES / 'echantillon.pkl'
REFERENCE = DONNEES / 'reference.json'
UTMOS = DONNEES / 'utmos22_strong.onnx'
VRAI = DONNEES / 'vrai'
SR16 = 16000
DUREE_LIGNE = 120.0  # secondes de chant gardées par ligne
TRANCHE = 6.0  # secondes par tranche notée par UTMOS
# quotas par langue (une ligne par chant) ; le contrôle n'a presque pas d'anglais
QUOTAS = {'reglage': {'fr': 9, 'la': 6, 'en': 3}, 'controle': {'fr': 8, 'la': 5, 'en': 1}}
PUPITRES = ('sop', 'tén', 'alt', 'bas')  # ordre de rotation : les deux voix (llane en haut, albus en bas)


def _jeux():
    sys.path.insert(0, str(RACINE / 'essais'))
    import jeux
    return jeux


def _moteur():
    sys.path.insert(0, str(RACINE / 'appli'))
    from moteur import chant, projet
    return chant, projet


# --- échantillon ----------------------------------------------------------------------------------------------

def _pupitre(nom):
    low = nom.lower().replace('ten', 'tén')
    return next((p for p in PUPITRES if p in low), None)


def prepare(graine=1):
    """Choisit les chants (PDF numériques bien lus, avec paroles), une ligne par chant, et fige l'échantillon :
    évènements de la ligne (fenêtre de DUREE_LIGNE s), syllabes, carte des temps, voix et réglages."""
    chant, projet = _moteur()
    jeux = _jeux()
    projet.RACINE = DONNEES / 'projets'
    projet.RACINE.mkdir(parents=True, exist_ok=True)
    ev = json.load(open(RACINE / 'essais' / 'eval_vect.json', encoding='utf-8'))
    bons = sorted(x['f'] for x in ev if (x.get('fiab') or 0) >= 0.98 and x.get('paroles'))
    random.Random(graine).shuffle(bons)
    reste = {j: dict(q) for j, q in QUOTAS.items()}
    tour = {'reglage': 0, 'controle': 0}
    lignes, vus = [], set()
    deja = {}  # projets déjà lus par un passage précédent (prepare se relance sans tout relire)
    for d in projet.RACINE.iterdir():
        try:
            o = (d / 'origine.txt').read_text(encoding='utf-8')
            deja[o] = projet.Projet(d.name)
        except (OSError, KeyError):
            pass
    # langue principale déjà trouvée par controle_chant.py (évite de lire des partitions pour rien)
    try:
        connues = {f: (r.get('langues') or [None])[0] for f, r in json.loads(
            (RACINE / 'livraisons' / '03' / 'controle_chant_tout.json').read_text(encoding='utf-8')).items()}
    except (OSError, ValueError):
        connues = {}
    for f in bons:
        jeu = jeux.jeu(f)
        dossier = str(Path(f).parent)
        if not any(reste[jeu].values()) or dossier in vus or not (RACINE / f).exists():
            continue
        if f not in deja and reste[jeu].get(connues.get(f), 1) <= 0:
            continue  # langue déjà connue (controle_chant) et quota plein : inutile de lire la partition
        try:
            P = deja.get(f)
            if P is None:
                P = projet.Projet.creer(Path(f).name, (RACINE / f).read_bytes())
                P.lire()
                (P.dir / 'origine.txt').write_text(f, encoding='utf-8')
            if P.etat.get('statut') != 'pret':
                continue
            langue = (P.etat['reglages'].get('langues') or ['?'])[0]
            if reste[jeu].get(langue, 0) <= 0:
                continue
            tmap, taches = P.taches(1.0)
        except Exception as e:  # noqa: BLE001
            print('lecture échouée', type(e).__name__, e, flush=True)
            continue
        voulu = PUPITRES[tour[jeu] % len(PUPITRES)]
        taches = [t for t in taches if sum(e['pitch'] is not None for e in t['evts']) >= 20 and t['syl']]
        if not taches:
            continue
        t = next((t for t in taches if _pupitre(t['nom']) == voulu), taches[0])
        notes = [e for e in t['evts'] if e['pitch'] is not None]
        debut = tmap(notes[0]['t'])
        garde = {i for i, e in enumerate(t['evts'])
                 if e['pitch'] is not None and tmap(e['t'] + e['dur']) <= debut + DUREE_LIGNE}
        evts = [e if i in garde else dict(e, pitch=None) for i, e in enumerate(t['evts'])]
        fin = max(tmap(e['t'] + e['dur']) for i, e in enumerate(t['evts']) if i in garde)
        lignes.append({'id': f'{jeu[0]}{len(lignes):02d}', 'jeu': jeu, 'fichier': f, 'langue': langue,
                       'nom': t['nom'], 'banque': t['banque'], 'style': t['style'], 'p': t['p'], 'evts': evts,
                       'syl': {i: s for i, s in t['syl'].items() if i in garde}, 'tmap': tmap,
                       'debut': debut, 'fin': fin})
        vus.add(dossier)
        reste[jeu][langue] -= 1
        tour[jeu] += 1
        print(f"{lignes[-1]['id']} {jeu} {langue} {t['banque']} {fin - debut:.0f} s"
              + ('' if jeu == 'controle' else f"  {Path(f).name} / {t['nom']}"), flush=True)
        if not any(any(q.values()) for q in reste.values()):
            break
    DONNEES.mkdir(parents=True, exist_ok=True)
    ECHANTILLON.write_bytes(pickle.dumps({'graine': graine, 'lignes': lignes}))
    for jeu in ('reglage', 'controle'):
        ls = [x for x in lignes if x['jeu'] == jeu]
        print(f"{jeu}: {len(ls)} lignes, {sum(x['fin'] - x['debut'] for x in ls) / 60:.1f} min, "
              f"{sorted({(x['langue'], x['banque']) for x in ls})}")


def echantillon(jeu='tout'):
    _moteur()  # la carte des temps (chant.CarteTemps) est dans le fichier
    lignes = pickle.loads(ECHANTILLON.read_bytes())['lignes']
    return [x for x in lignes if jeu == 'tout' or x['jeu'] == jeu]


# --- rendu ----------------------------------------------------------------------------------------------------

def _valeur(v):
    for typ in (int, float):
        try:
            return typ(v)
        except ValueError:
            pass
    return {'true': True, 'false': False}.get(v.lower(), v)


def lit_reglages(texte):
    """« hauteur=modele,vibrato=0 » -> {'hauteur': 'modele', 'vibrato': 0}."""
    return {k.strip(): _valeur(v.strip()) for k, v in (x.split('=', 1) for x in (texte or '').split(',') if x)}


def ecrit_wav(chemin, audio, sr):
    with wave.open(str(chemin), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


def lit_wav(chemin):
    """Mono float32 et fréquence ; 16 ou 24 bits (GTSinger), première voie si stéréo."""
    with wave.open(str(chemin), 'rb') as w:
        b, n, sw = w.readframes(w.getnframes()), w.getnchannels(), w.getsampwidth()
        sr = w.getframerate()
    if sw == 3:
        a = np.frombuffer(b, np.uint8).reshape(-1, 3).astype(np.int32)
        x = a[:, 0] | (a[:, 1] << 8) | (a[:, 2] << 16)
        x = (np.where(x >= 1 << 23, x - (1 << 24), x) / float(1 << 23)).astype(np.float32)
    else:
        x = np.frombuffer(b, np.int16).astype(np.float32) / 32767
    return x.reshape(-1, n)[:, 0].copy(), sr


def _commit():
    try:
        return subprocess.run(['git', 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True,
                              cwd=RACINE).stdout.strip()
    except OSError:
        return '?'


def rend(sortie, reglages=None, jeu='tout'):
    """Rend chaque ligne de l'échantillon avec p mis à jour par « reglages » ; <sortie>/<id>.wav (44,1 kHz, fenêtre
    de la ligne) et rendu.json. Toutes les phrases de toutes les lignes sont réparties entre les processus, en ARM64
    natif si possible (projet.synthese)."""
    chant, projet = _moteur()
    from moteur import synthese_externe
    reglages = reglages or {}
    sortie = Path(sortie)
    sortie.mkdir(parents=True, exist_ok=True)
    lignes = echantillon(jeu)
    t0 = time.time()
    a_rendre, par_ligne = {}, {}
    for x in lignes:
        p = dict(x['p'], **reglages)
        phs = chant.phrases_ligne(x['evts'], x['syl'], x['tmap'], p)
        par_ligne[x['id']] = [((x['banque'], x['style'], k), k) for k, _, _ in phs]
        for k, gap, notes in phs:
            a_rendre.setdefault((x['banque'], x['style'], k), (x['banque'], x['style'], notes, gap, p))
    ordre = sorted(a_rendre, key=lambda k: -(a_rendre[k][2][-1]['t1'] - a_rendre[k][2][0]['t0']))
    n = [0]

    def fait(k, r=None):
        n[0] += 1
        if n[0] % 50 == 0:
            print(f'  {n[0]}/{len(ordre)} phrases ({time.time() - t0:.0f} s)', flush=True)
    rendus = synthese_externe.rend(a_rendre, ordre, None, fait)
    moteur = 'arm64' if rendus is not None else 'local'
    if rendus is None:
        rendus = {}

        def garde(k, r):
            rendus[k] = r
            fait(k)
        projet.rend_phrases(a_rendre, ordre, None, garde)
    meta = {'reglages': reglages, 'commit': _commit(), 'moteur': moteur, 'quand': time.strftime('%Y-%m-%d %H:%M'),
            'lignes': {}}
    for x in lignes:
        cles = par_ligne[x['id']]
        audio = chant.assemble({k: rendus[c] for c, k in cles}, [k for _, k in cles], x['tmap'])
        a, b = int(max(0, x['debut'] - 0.5) * chant.SR), int((x['fin'] + 0.5) * chant.SR)
        ecrit_wav(sortie / f"{x['id']}.wav", audio[a:b], chant.SR)
        meta['lignes'][x['id']] = {'jeu': x['jeu'], 'langue': x['langue'], 'banque': x['banque'],
                                   'decalage': a / chant.SR}
    meta['secondes'] = round(time.time() - t0)
    (sortie / 'rendu.json').write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'{len(lignes)} lignes, {len(ordre)} phrases rendues en {meta["secondes"]} s ({moteur}) -> {sortie}')
    return meta


# --- justesse -------------------------------------------------------------------------------------------------

def justesse(dossier):
    """Notes justes de chaque ligne rendue (controle_chant.controle_ligne), par jeu."""
    import controle_chant as CC
    chant, _ = _moteur()
    dossier = Path(dossier)
    meta = json.loads((dossier / 'rendu.json').read_text(encoding='utf-8'))
    par = {}
    for x in echantillon():
        if x['id'] not in meta['lignes']:
            continue
        audio, sr = lit_wav(dossier / f"{x['id']}.wav")
        dec = meta['lignes'][x['id']]['decalage']
        tm = _Decale(x['tmap'], dec)
        r = CC.controle_ligne(audio, x['evts'], tm, x['p']['transpose'])
        par[x['id']] = {'jeu': x['jeu'], 'jugees': r['jugees'], 'justes': r['justes'],
                        'defauts': len(r['defauts'])}
    out = {}
    for jeu in ('reglage', 'controle'):
        rs = [r for r in par.values() if r['jeu'] == jeu]
        j, ok = sum(r['jugees'] for r in rs), sum(r['justes'] for r in rs)
        out[jeu] = {'lignes': len(rs), 'notes_jugees': j, 'justes': ok, 'part_juste': round(ok / max(1, j), 4)}
    res = {'justesse': out, 'reglage_par_ligne': {k: v for k, v in par.items() if v['jeu'] == 'reglage'}}
    _fusionne(dossier / 'note.json', res)
    print(json.dumps(out, ensure_ascii=False))
    return res


class _Decale:
    """Carte des temps décalée : le fichier rendu commence à « dec » secondes de la ligne."""

    def __init__(self, tmap, dec):
        self.tmap, self.dec = tmap, dec

    def __call__(self, x):
        return self.tmap(x) - self.dec


def _fusionne(chemin, res):
    tout = json.loads(chemin.read_text(encoding='utf-8')) if chemin.exists() else {}
    tout.update(res)
    chemin.write_text(json.dumps(tout, ensure_ascii=False, indent=1), encoding='utf-8')


# --- juges ----------------------------------------------------------------------------------------------------

def a16k(x, sr):
    from math import gcd
    from scipy.signal import resample_poly
    g = gcd(SR16, sr)
    return resample_poly(x.astype(np.float64), SR16 // g, sr // g).astype(np.float32)


def tranches(x16):
    """Fenêtres de TRANCHE s où l'on chante (au moins 60 % de trames de 20 ms au-dessus de -35 dB du pic)."""
    n = int(TRANCHE * SR16)
    t = 320
    e = np.sqrt(np.mean(x16[:len(x16) // t * t].reshape(-1, t) ** 2, axis=1) + 1e-12)
    actif = e > np.max(e, initial=1e-9) * 10 ** (-35 / 20)
    out = []
    for a in range(0, len(x16) - n // 2, n):
        b = min(len(x16), a + n)
        if b - a >= n // 2 and actif[a // t:b // t].mean() >= 0.6:
            out.append((a, b))
    return out


# UTMOS22 strong (ONNX) : prédicteur de MOS de la parole (1 à 5). Calcul en ARM64 natif si possible (3 processus
# de 4 fils), sinon ici.
def utmos(segments, processus=3, fils=4):
    """Note UTMOS de chaque segment (float32, 16 kHz)."""
    if not segments:
        return []
    sys.path.insert(0, str(RACINE / 'appli'))
    from moteur import synthese_externe
    py = synthese_externe.interpreteur()
    if py is None:
        return _utmos_ici(segments, fils * processus)
    exe, env = py
    import tempfile
    with tempfile.TemporaryDirectory(prefix='chorus_utmos_') as d:
        parts = [list(range(k, len(segments), processus)) for k in range(processus)]
        procs = []
        for k, idx in enumerate(parts):
            ent, sor = Path(d) / f'e{k}.pkl', Path(d) / f's{k}.pkl'
            ent.write_bytes(pickle.dumps([segments[i] for i in idx]))
            procs.append((idx, sor, subprocess.Popen([exe, '-X', 'utf8', str(Path(__file__).resolve()), '_utmos',
                                                      str(ent), str(sor), str(fils)], env=env, cwd=str(RACINE))))
        out = [None] * len(segments)
        for idx, sor, pr in procs:
            if pr.wait() != 0 or not sor.exists():
                print('UTMOS en ARM64 échoué : calcul ici', flush=True)
                return _utmos_ici(segments, fils * processus)
            for i, v in zip(idx, pickle.loads(sor.read_bytes())):
                out[i] = v
    return out


def _utmos_ici(segments, fils):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.intra_op_num_threads = fils
    s = ort.InferenceSession(str(UTMOS), so, providers=['CPUExecutionProvider'])
    return [float(s.run(None, {'wave': x[None].astype(np.float32)})[0][0]) for x in segments]


def _utmos_processus(entree, sortie, fils):
    segs = pickle.loads(Path(entree).read_bytes())
    Path(sortie).write_bytes(pickle.dumps(_utmos_ici(segs, int(fils))))


# Mesures objectives (sans partition : valent pour le vrai chant comme pour nos rendus). Hauteur YIN toutes les
# 10 ms ; « notes » = plages où la hauteur lissée ne saute pas de plus de 0,7 demi-ton en 50 ms.
MESURES = ('derive', 'vib_amp', 'vib_taux', 'vib_taux_var', 'vib_amp_var', 'part_vibrato', 'gigue', 'attaque',
           'transition', 'flux', 'voise')
VERSION_MESURES = 2  # à changer quand une mesure change : les caches (tranches.json) sont refaits sans UTMOS


def _moyenne_glissante(x, k):
    c = np.cumsum(np.concatenate([[0.0], x]))
    h = k // 2
    i = np.arange(len(x))
    a, b = np.clip(i - h, 0, len(x)), np.clip(i + h + 1, 0, len(x))
    return (c[b] - c[a]) / (b - a)


def notes_f0(f0):
    """[(début, fin)] en trames des plages stables (≥ 0,25 s) d'une courbe de hauteur MIDI (NaN = non voisé)."""
    from scipy.ndimage import median_filter
    out = []
    n = len(f0)
    i = 0
    while i < n:
        if np.isnan(f0[i]):
            i += 1
            continue
        j = i
        while j < n and not np.isnan(f0[j]):
            j += 1
        run = f0[i:j]
        if len(run) >= 25:
            sm = median_filter(run, 9, mode='nearest')
            saut = np.zeros(len(run), bool)
            saut[5:] = np.abs(sm[5:] - sm[:-5]) > 0.7
            a = 0
            while a < len(run):
                while a < len(run) and saut[a]:
                    a += 1
                b = a
                while b < len(run) and not saut[b]:
                    b += 1
                if b - a >= 25:
                    out.append((i + a, i + b))
                a = b
        i = j
    return out


def mesures(x16):
    """Mesures du chant d'un segment (16 kHz) : dict MESURES (NaN si rien à mesurer)."""
    sys.path.insert(0, str(RACINE / 'essais'))
    import verif_audio as VA
    f0 = VA.yin(x16.astype(np.float64))
    m = mesures_hauteur(f0)
    if len(f0):
        m['flux'] = flux(x16, f0)
    return m


def mesures_hauteur(f0):
    """Mesures de la courbe de hauteur (MIDI toutes les 10 ms, NaN = non voisé) : dict MESURES sans « flux ».
    Séparée du son pour banc_courbe.py (courbes rejouées sans synthèse)."""
    m = dict.fromkeys(MESURES, float('nan'))
    if not len(f0):
        return m
    m['voise'] = float(np.mean(~np.isnan(f0)))
    derive, vamp, vtaux, gigue, attaque, vibre, trans = [], [], [], [], [], [], []
    notes = notes_f0(f0)
    # transitions : temps (ms) entre deux notes voisines sans silence entre elles (glissé, préparation)
    for (_, b1), (a2, _) in zip(notes, notes[1:]):
        if a2 - b1 <= 40 and not np.isnan(f0[b1:a2]).any():
            trans.append(10.0 * (a2 - b1))
    for a, b in notes:
        c = 100 * f0[a:b]  # cents
        coeur = c[5:-5]
        if len(coeur) < 15:
            continue
        lent = _moyenne_glissante(coeur, 15)
        vite = coeur - lent
        derive.append(np.std(lent))
        gigue.append(np.median(np.abs(np.diff(coeur, 2))))
        attaque.append(np.mean(c[:8]) - np.median(coeur))
        if len(coeur) >= 60:
            vamp.append(np.std(vite))
            vibre.append(float(np.std(vite) > 8))
            if np.std(vite) > 8:
                spec = np.abs(np.fft.rfft((vite - vite.mean()) * np.hanning(len(vite)), 512))
                fr = np.fft.rfftfreq(512, 0.01)
                bande = (fr >= 3) & (fr <= 9)
                vtaux.append(fr[bande][np.argmax(spec[bande])])
    for nom, v in (('derive', derive), ('vib_amp', vamp), ('vib_taux', vtaux), ('gigue', gigue),
                   ('attaque', attaque), ('transition', trans)):
        if v:
            m[nom] = float(np.median(v))
    if vibre:
        m['part_vibrato'] = float(np.mean(vibre))
    if len(vtaux) >= 2:
        m['vib_taux_var'] = float(np.std(vtaux))
    if len(vamp) >= 2:
        m['vib_amp_var'] = float(np.std(vamp) / (np.mean(vamp) + 1e-9))
    return m


def flux(x16, f0):
    """Variation spectrale : distance médiane entre trames voisines (20 ms) du spectre log, trames voisées."""
    t = 320
    fr = x16[:len(x16) // t * t].reshape(-1, t) * np.hanning(t)
    lg = np.log(np.abs(np.fft.rfft(fr, axis=1))[:, 2:120] + 1e-6)
    v = ~np.isnan(f0[::2])
    k = min(len(v), len(lg))
    v, lg = v[:k], lg[:k]
    d = np.sqrt(np.mean(np.diff(lg, axis=0) ** 2, axis=1))
    vv = v[1:] & v[:-1]
    return float(np.median(d[vv])) if vv.sum() > 10 else float('nan')


def _mesures_job(seg):
    return mesures(seg)


def analyse(fichiers, connus=None):
    """{nom: [{'utmos', mesures...} par tranche]} pour des fichiers .wav [(nom, chemin)]. connus : un résultat
    précédent dont les notes UTMOS sont reprises (mêmes tranches) : seules les mesures sont refaites."""
    from concurrent.futures import ProcessPoolExecutor
    segs, ou = [], []
    for nom, f in fichiers:
        x, sr = lit_wav(f)
        x16 = a16k(x, sr)
        pic = np.max(np.abs(x16), initial=0)
        if pic > 0:
            x16 = x16 * (0.5 / pic)  # même niveau pour tous : UTMOS est sensible au volume
        for a, b in tranches(x16):
            segs.append(x16[a:b])
            ou.append(nom)
    t0 = time.time()
    anciens = [t.get('utmos') for nom, _ in fichiers for t in (connus or {}).get(nom, [])]
    if connus and len(anciens) == len(segs) and None not in anciens:
        notes = anciens
    else:
        notes = utmos(segs)
        print(f'  UTMOS : {len(segs)} tranches en {time.time() - t0:.0f} s', flush=True)
    t0 = time.time()
    with ProcessPoolExecutor(min(8, os.cpu_count() or 2)) as ex:
        ms = list(ex.map(_mesures_job, segs, chunksize=4))
    print(f'  mesures : {time.time() - t0:.0f} s', flush=True)
    out = {}
    for nom, m, u in zip(ou, ms, notes):
        out.setdefault(nom, []).append(dict(m, utmos=u))
    return out


def _cache(chemin, fichiers, plus_recent_que=None):
    """analyse(fichiers) gardée dans « chemin » (JSON) ; refaite si plus vieille que « plus_recent_que », et ses mesures
    seulement (UTMOS repris) si VERSION_MESURES a changé."""
    chemin = Path(chemin)
    ancien = None
    if chemin.exists() and (plus_recent_que is None or chemin.stat().st_mtime >= plus_recent_que.stat().st_mtime):
        ancien = json.loads(chemin.read_text(encoding='utf-8'))
        if ancien.pop('_version', 1) == VERSION_MESURES:
            return ancien
    res = analyse(fichiers, ancien)
    chemin.write_text(json.dumps(dict(res, _version=VERSION_MESURES), indent=0), encoding='utf-8')
    return res


# --- notes d'un rendu -----------------------------------------------------------------------------------------

VRAI_MESURES = DONNEES / 'vrai_mesures.json'
JUGE_HUMAIN = DONNEES / 'juge_humain.json'
# mesures retenues pour l'écart au vrai chant et le juge « humain » (choisies sur le réglage, rapport)
RETENUES = ('derive', 'vib_amp', 'vib_taux_var', 'vib_amp_var', 'part_vibrato', 'gigue', 'attaque', 'transition',
            'flux')


def _fichiers_vrais():
    return [(f'{f.parent.name}/{f.name}', f) for f in sorted(VRAI.glob('*/*.wav'))]


def vrai():
    """Mesures et notes UTMOS du vrai chant (une fois) -> VRAI_MESURES."""
    fs = _fichiers_vrais()
    res = _cache(VRAI_MESURES, fs)
    print(f'{len(fs)} extraits, {sum(len(v) for v in res.values())} tranches -> {VRAI_MESURES}')


def _vrai():
    return _cache(VRAI_MESURES, _fichiers_vrais())


def _tranches_rendu(dossier):
    """{id de ligne: [tranches]} d'un rendu (calculées une fois, gardées dans <dossier>/tranches.json)."""
    dossier = Path(dossier)
    f = dossier / 'tranches.json'
    meta = json.loads((dossier / 'rendu.json').read_text(encoding='utf-8'))
    return _cache(f, [(i, dossier / f'{i}.wav') for i in meta['lignes']], dossier / 'rendu.json'), meta


def _matrice(tranches):
    return np.array([[t.get(k, np.nan) if t.get(k) is not None else np.nan for k in RETENUES] for t in tranches],
                    float)


class Etalon:
    """Médiane et écart interquartile de chaque mesure retenue sur le vrai chant."""

    def __init__(self, vrai):
        X = _matrice([t for v in vrai.values() for t in v])
        self.med = np.nanmedian(X, axis=0)
        q1, q3 = np.nanpercentile(X, [25, 75], axis=0)
        self.iqr = np.maximum(q3 - q1, 1e-6)

    def z(self, tranches):
        """Écart réduit de la médiane de chaque mesure à celle du vrai chant."""
        X = _matrice(tranches)
        with np.errstate(all='ignore'):
            med = np.nanmedian(X, axis=0) if len(X) else np.full(len(RETENUES), np.nan)
        return (np.where(np.isnan(med), self.med, med) - self.med) / self.iqr

    def ecart(self, tranches):
        """Écart au vrai chant : moyenne quadratique des écarts réduits (0 = comme le vrai chant)."""
        return float(np.sqrt(np.mean(self.z(tranches) ** 2)))


def _prepare_X(tranches, etalon):
    X = _matrice(tranches)
    X = np.where(np.isnan(X), etalon.med, X)
    return (X - etalon.med) / etalon.iqr


def _logistique(X, y, l2=1.0, iters=3000, pas=0.1):
    w = np.zeros(X.shape[1] + 1)
    A = np.hstack([X, np.ones((len(X), 1))])
    poids = np.where(y == 1, 0.5 / max(1, y.sum()), 0.5 / max(1, (1 - y).sum()))  # classes équilibrées
    for _ in range(iters):
        p = 1 / (1 + np.exp(-np.clip(A @ w, -30, 30)))
        g = A.T @ (poids * (p - y)) + l2 * np.r_[w[:-1], 0] / len(X)
        w -= pas * g * 10
    return w


def _proba(w, X):
    return 1 / (1 + np.exp(-np.clip(np.hstack([X, np.ones((len(X), 1))]) @ w, -30, 30)))


def auc(pos, neg):
    """Aire sous la courbe ROC : probabilité qu'un positif ait une note plus haute qu'un négatif."""
    pos, neg = np.asarray(pos, float), np.asarray(neg, float)
    pos, neg = pos[~np.isnan(pos)], neg[~np.isnan(neg)]
    if not len(pos) or not len(neg):
        return float('nan')
    r = np.argsort(np.argsort(np.r_[pos, neg])) + 1.0
    # rangs moyens pour les ex aequo
    allv = np.r_[pos, neg]
    for v in np.unique(allv):
        m = allv == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def entraine_humain(dossier):
    """Juge « humain » : régression logistique vrai chant (1) contre nos rendus du réglage (0), sur les mesures
    retenues de chaque tranche. Validation croisée par groupe (chanteur ou ligne). -> JUGE_HUMAIN."""
    vr = _vrai()
    etalon = Etalon(vr)
    rendu, meta = _tranches_rendu(dossier)
    reg = {i: v for i, v in rendu.items() if meta['lignes'][i]['jeu'] == 'reglage'}
    groupes, X, y = [], [], []
    for nom, v in vr.items():
        X.append(_prepare_X(v, etalon))
        y += [1] * len(v)
        groupes += [nom.split('/')[0]] * len(v)
    for i, v in reg.items():
        X.append(_prepare_X(v, etalon))
        y += [0] * len(v)
        groupes += [i] * len(v)
    X, y, groupes = np.vstack(X), np.array(y, float), np.array(groupes)
    # validation croisée : 4 plis, chaque chanteur et chaque ligne entiers dans un pli
    noms = sorted(set(groupes))
    random.Random(1).shuffle(noms)
    pli = {g: k % 4 for k, g in enumerate(noms)}
    p = np.zeros(len(y))
    for k in range(4):
        test = np.array([pli[g] == k for g in groupes])
        w = _logistique(X[~test], y[~test])
        p[test] = _proba(w, X[test])
    w = _logistique(X, y)
    res = {'mesures': list(RETENUES), 'poids': w.tolist(), 'auc_croisee': round(auc(p[y == 1], p[y == 0]), 4),
           'entraine_sur': str(dossier), 'tranches_vrai': int(y.sum()), 'tranches_rendu': int((1 - y).sum())}
    JUGE_HUMAIN.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(res, ensure_ascii=False))
    return res


def _juges():
    etalon = Etalon(_vrai())
    w = np.array(json.loads(JUGE_HUMAIN.read_text(encoding='utf-8'))['poids']) if JUGE_HUMAIN.exists() else None
    return etalon, w


def _cles(w):
    return ('utmos',) + (('humain',) if w is not None else ()) + ('ecart',) + tuple('z_' + k for k in RETENUES)


def _stat(tranches, cle, etalon):
    """Note d'un ensemble de tranches (une ligne, un jeu entier, un tirage de lignes) : moyenne des tranches pour
    utmos et humain ; pour l'écart au vrai chant, médianes de l'ensemble (un écart moyen de lignes courtes serait
    dominé par leur variabilité)."""
    if not tranches:
        return float('nan')
    if cle in ('utmos', 'humain'):
        v = [t[cle] for t in tranches if t.get(cle) is not None]
        return float(np.mean(v)) if v else float('nan')
    if cle == 'ecart':
        return etalon.ecart(tranches)
    return float(etalon.z(tranches)[RETENUES.index(cle[2:])])


def _resume(tranches, etalon, w):
    return {'tranches': len(tranches), **{c: round(_stat(tranches, c, etalon), 4) for c in _cles(w)}}


def _avec_humain(rendu, etalon, w):
    """Ajoute à chaque tranche sa probabilité « humain » (juge entraîné)."""
    if w is not None:
        for v in rendu.values():
            if v:
                for t, p in zip(v, _proba(w, _prepare_X(v, etalon))):
                    t['humain'] = float(p)
    return rendu


def tranches_notees(dossier):
    """({id: tranches avec la note humain}, meta, etalon, w)."""
    etalon, w = _juges()
    rendu, meta = _tranches_rendu(dossier)
    return _avec_humain(rendu, etalon, w), meta, etalon, w


def note(dossier):
    rendu, meta, etalon, w = tranches_notees(dossier)
    out = {'reglages': meta['reglages'], 'commit': meta['commit']}
    for jeu in ('reglage', 'controle'):
        ids = [i for i in rendu if meta['lignes'][i]['jeu'] == jeu]
        if ids:
            out[jeu] = dict(lignes=len(ids), **_resume([t for i in ids for t in rendu[i]], etalon, w))
    vr = _avec_humain(_vrai(), etalon, w)
    out['vrai_chant'] = dict(extraits=len(vr), **_resume([t for v in vr.values() for t in v], etalon, w))
    res = {'naturel': out,
           'naturel_reglage_par_ligne': {i: _resume(v, etalon, w) for i, v in rendu.items()
                                         if meta['lignes'][i]['jeu'] == 'reglage'}}
    _fusionne(Path(dossier) / 'note.json', res)
    print(json.dumps({k: out[k] for k in ('reglage', 'controle', 'vrai_chant') if k in out}, ensure_ascii=False))
    return res


# sens de chaque note : +1 plus haut = plus naturel, -1 plus bas = plus naturel
SENS = {'utmos': 1, 'humain': 1, 'ecart': -1}


def _apparie(ra, rb, ids, cle, etalon, tirages=1000):
    """Écart B - A de la note de l'ensemble des lignes ids, intervalle à 95 % par tirage des lignes (avec remise),
    part des lignes où B fait mieux."""
    ids = [i for i in ids if ra.get(i) and rb.get(i)]
    if not ids:
        return None

    def pool(r, sel):
        return [t for i in sel for t in r[i]]
    a, b = _stat(pool(ra, ids), cle, etalon), _stat(pool(rb, ids), cle, etalon)
    if np.isnan(a) or np.isnan(b):
        return None
    rng = np.random.default_rng(0)
    boot = []
    for _ in range(tirages):
        k = [ids[j] for j in rng.integers(0, len(ids), len(ids))]
        boot.append(_stat(pool(rb, k), cle, etalon) - _stat(pool(ra, k), cle, etalon))
    lo, hi = np.nanpercentile(boot, [2.5, 97.5])
    d = np.array([_stat(rb[i], cle, etalon) - _stat(ra[i], cle, etalon) for i in ids])
    mieux = np.mean(np.sign(d[~np.isnan(d)]) * SENS[cle] > 0)
    s = SENS[cle]
    return {'A': round(a, 4), 'B': round(b, 4), 'B-A': round(b - a, 4), 'ic95': [round(float(lo), 4),
                                                                               round(float(hi), 4)],
            'B_mieux_lignes': round(float(mieux), 3),
            'verdict': ('B mieux' if (lo > 0 if s > 0 else hi < 0) else
                        'B moins bien' if (hi < 0 if s > 0 else lo > 0) else 'pas de différence sûre')}


def compare(a, b, sortie=None):
    """Compare deux rendus de l'échantillon (B - A), appariés ligne par ligne, par jeu."""
    ra, ma, etalon, w = tranches_notees(a)
    rb, _, _, _ = tranches_notees(b)
    out = {'A': str(a), 'B': str(b)}
    for jeu in ('reglage', 'controle'):
        ids = [i for i in ra if ma['lignes'][i]['jeu'] == jeu]
        out[jeu] = {c: _apparie(ra, rb, ids, c, etalon) for c in SENS if c in _cles(w)}
    ja, jb = Path(a) / 'note.json', Path(b) / 'note.json'
    if ja.exists() and jb.exists():
        xa = json.loads(ja.read_text(encoding='utf-8')).get('justesse')
        xb = json.loads(jb.read_text(encoding='utf-8')).get('justesse')
        if xa and xb:
            out['justesse'] = {j: {'A': xa[j]['part_juste'], 'B': xb[j]['part_juste']} for j in xa
                               if xa[j]['lignes'] and xb.get(j, {}).get('lignes')}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if sortie:
        Path(sortie).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    return out


# --- validation des juges (réglage seulement) -----------------------------------------------------------------

def valide(ref, autres, sortie=None):
    """Les juges séparent-ils le vrai chant de nos rendus, et classent-ils des dégradations connues ?
    ref : rendu de référence ; autres : [(nom, dossier)] — un second tirage de la référence (« bruit ») et des
    dégradations (vibrato coupé, paliers bruts, moins de passes...). Réglage seulement."""
    rendu, meta, etalon, w = tranches_notees(ref)
    vr = _avec_humain(_vrai(), etalon, w)
    ids = [i for i in rendu if meta['lignes'][i]['jeu'] == 'reglage']
    reg = [t for i in ids for t in rendu[i]]
    tv = [t for v in vr.values() for t in v]
    sep = {'tranches_vrai': len(tv), 'tranches_rendu': len(reg),
           'utmos': {'vrai': round(_stat(tv, 'utmos', etalon), 3), 'rendu': round(_stat(reg, 'utmos', etalon), 3),
                     'auc': round(auc([t['utmos'] for t in tv], [t['utmos'] for t in reg]), 4)},
           'ecart_par_tranche_auc': round(auc([-etalon.ecart([t]) for t in tv], [-etalon.ecart([t]) for t in reg]),
                                          4)}
    if JUGE_HUMAIN.exists():
        j = json.loads(JUGE_HUMAIN.read_text(encoding='utf-8'))
        sep['humain'] = {'auc_croisee': j['auc_croisee'], 'entraine_sur': j['entraine_sur']}
        if Path(j['entraine_sur']).resolve() != Path(ref).resolve():
            sep['humain']['auc_hors_entrainement'] = round(auc([t['humain'] for t in tv], [t['humain'] for t in reg]),
                                                           4)
    sep['mesures'] = {}
    for k in MESURES:
        a = [t[k] for t in tv if t.get(k) is not None]
        b = [t[k] for t in reg if t.get(k) is not None]
        sep['mesures'][k] = {'vrai_med': round(float(np.nanmedian(a)), 3) if a else None,
                             'rendu_med': round(float(np.nanmedian(b)), 3) if b else None,
                             'auc_vrai_plus_haut': round(auc(a, b), 4)}
    conds = {'reference': {'z': {k: round(_stat(reg, 'z_' + k, etalon), 3) for k in RETENUES}}}
    for nom, d in autres:
        rd, md, _, _ = tranches_notees(d)
        conds[nom] = {'reglages': md['reglages'],
                      **{c: _apparie(rendu, rd, ids, c, etalon) for c in SENS if c in _cles(w)},
                      'z': {k: round(_stat([t for i in ids for t in rd.get(i, [])], 'z_' + k, etalon), 3)
                            for k in RETENUES}}
    out = {'separation_vrai_rendu': sep, 'conditions_contre_reference': conds}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if sortie:
        Path(sortie).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    return out


# --- référence et passage complet -----------------------------------------------------------------------------

DOSSIER_REFERENCE = DONNEES / 'rendus' / 'reference'


def pose_reference(dossier, second=None):
    """Note et justesse du rendu « dossier » posées comme référence ; « second » : un autre tirage des mêmes
    réglages, qui donne le bruit du banc (deux rendus identiques diffèrent par le hasard du modèle)."""
    n = note(dossier)
    j = justesse(dossier)
    ref = {'dossier': str(Path(dossier)), 'quand': time.strftime('%Y-%m-%d %H:%M'),
           'naturel': n['naturel'], 'justesse': j['justesse']}
    if second:
        note(second)
        justesse(second)
        ref['bruit_second_tirage'] = compare(dossier, second)
    REFERENCE.write_text(json.dumps(ref, ensure_ascii=False, indent=1), encoding='utf-8')
    print('référence ->', REFERENCE)


def tout(sortie, reglages=None):
    """Rend l'échantillon avec les réglages, le note, contrôle la justesse et compare à la référence."""
    rend(sortie, reglages)
    note(sortie)
    justesse(sortie)
    ref = json.loads(REFERENCE.read_text(encoding='utf-8'))['dossier'] if REFERENCE.exists() else None
    if ref:
        return compare(ref, sortie, Path(sortie) / 'compare_reference.json')


# --- vrai chant (GTSinger, CC BY-NC-SA 4.0 : usage non commercial, jamais dans git) ---------------------------

GTSINGER = 'https://huggingface.co/datasets/AaronZ345/GTSinger'
CHANTEURS = ('French/FR-Soprano-1', 'French/FR-Tenor-1', 'English/EN-Alto-1', 'English/EN-Alto-2',
             'English/EN-Tenor-1', 'Italian/IT-Bass-1', 'Italian/IT-Bass-2', 'Italian/IT-Soprano-1')
PAR_CHANTEUR = 12


def _liste_hf(chemin):
    import re
    import urllib.request
    url, out = f"{GTSINGER.replace('/datasets/', '/api/datasets/')}/tree/main/{chemin}?recursive=true", []
    while url:
        r = urllib.request.urlopen(url, timeout=60)
        out += json.load(r)
        m = re.search(r'<([^>]+)>;\s*rel="next"', r.headers.get('Link') or '')
        url = m.group(1) if m else None
    return out


def telecharge_vrai(graine=1):
    """PAR_CHANTEUR extraits « Control_Group » (chant sans technique particulière) par chanteur, pris dans des
    chants différents autant que possible, tirés avec la graine ; dans VRAI/<chanteur>/."""
    import urllib.request
    choix = []
    for c in CHANTEURS:
        wavs = sorted(x['path'] for x in _liste_hf(c) if x['path'].endswith('.wav') and '/Control_Group/' in x['path'])
        par_chant = {}
        for w in wavs:
            par_chant.setdefault(w.split('/')[3], []).append(w)
        rng = random.Random(f'{graine}-{c}')
        chants = sorted(par_chant)
        rng.shuffle(chants)
        for v in par_chant.values():
            rng.shuffle(v)
        pris, k = [], 0
        while len(pris) < PAR_CHANTEUR and any(par_chant.values()):
            ch = chants[k % len(chants)]
            if par_chant[ch]:
                pris.append(par_chant[ch].pop())
            k += 1
        choix += pris
    for w in choix:
        dest = VRAI / w.split('/')[1] / (w.split('/')[3].replace(' ', '_') + '_' + Path(w).name)
        if dest.exists():
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        from urllib.parse import quote
        tmp = dest.with_suffix('.part')
        urllib.request.urlretrieve(f'{GTSINGER}/resolve/main/{quote(w)}', tmp)
        tmp.replace(dest)
        print(dest.relative_to(DONNEES), flush=True)
    (VRAI / 'sources.json').write_text(json.dumps({'source': GTSINGER, 'licence': 'CC BY-NC-SA 4.0',
                                                   'fichiers': choix}, ensure_ascii=False, indent=1),
                                       encoding='utf-8')
    print(len(choix), 'extraits')


# --- ligne de commande ----------------------------------------------------------------------------------------

def main(argv):
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], True) for a in argv[1:] if a.startswith('--'))
    pos = [a for a in argv[1:] if not a.startswith('--')]
    cmd = pos[0]
    if cmd == 'prepare':
        prepare(int(opts.get('graine', 1)))
    elif cmd == 'rend':
        rend(opts['sortie'], lit_reglages(opts.get('reglages')), opts.get('jeu', 'tout'))
    elif cmd == 'telecharge':
        telecharge_vrai(int(opts.get('graine', 1)))
    elif cmd == 'justesse':
        justesse(pos[1])
    elif cmd == 'vrai':
        vrai()
    elif cmd == 'entraine':
        entraine_humain(pos[1])
    elif cmd == 'note':
        note(pos[1])
    elif cmd == 'valide':
        valide(pos[1], [tuple(x.split('=', 1)) if '=' in x else (Path(x).name, x) for x in pos[2:]],
               opts.get('sortie'))
    elif cmd == 'reference':
        pose_reference(pos[1], pos[2] if len(pos) > 2 else None)
    elif cmd == 'tout':
        tout(opts['sortie'], lit_reglages(opts.get('reglages')))
    elif cmd == 'compare':
        compare(pos[1], pos[2], opts.get('sortie'))
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    if sys.argv[1] == '_utmos':  # processus de calcul (ARM64) : sans scipy
        _utmos_processus(*sys.argv[2:5])
        sys.exit(0)
    os.chdir(RACINE)
    main(sys.argv)
