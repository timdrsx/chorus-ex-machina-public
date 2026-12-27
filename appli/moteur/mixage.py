"""Mixages : ta ligne en avant (ou seule), le chœur entier, clics de décompte, piano guide."""
import contextlib
import functools
import io
import os
import sys
import wave
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction as F
from pathlib import Path

import numpy as np

from . import cession

SR = 44100
INSTRUMENTS = 'Instruments (piano)'  # nom de l'accompagnement dans le lecteur de répétition
ETOUFFOIR = 0.09      # s : extinction d'une corde de piano, touche relâchée (divisée par e)
SANS_ETOUFFOIR = 89   # note MIDI (fa6) à partir de laquelle un piano n'a plus d'étouffoirs
DEBIT_LECTEUR = 96    # kbit/s, en mono : voix séparées du lecteur de répétition
VERSION_REPERE = 1    # format de repere.json : à augmenter s'il change (la page demande alors de régénérer)

# Crédits écrits dans chaque MP3 (étiquette ID3v2.3 placée devant les trames : le son n'est pas touché).
# Format exigé par LUNAI : « <personnage> from LUNAI Project ».
CREDITS_VOIX = {'albus': 'Albus Korde from LUNAI Project', 'llane': 'Llane Crow from LUNAI Project'}
CREDITS_LOGICIELS = ('Chorus ex machina (AGPL-3.0). Voix : DiffSinger (OpenVPI, Apache-2.0). Logiciels : Pyodide '
                     '(MPL-2.0), ONNX Runtime (MIT), eSpeak NG (GPL-3.0), LAME (LGPL), PyMuPDF (AGPL-3.0), '
                     'music21 (BSD-3-Clause), Verovio (LGPL-3.0), homr (AGPL-3.0). '
                     'Piano : Salamander Grand Piano, Alexander Holm (CC BY 3.0, sons modifiés).')


def credit_voix(banque):
    b = str(banque or '').lower()
    return next((c for k, c in CREDITS_VOIX.items() if k in b), str(banque))


def etiquette_id3(titre, album, voix):
    """Étiquette ID3v2.3 (UTF-16) : titre, album, interprètes (voix LUNAI), crédits complets en commentaire."""
    def texte(ident, t):
        corps = b'\x01' + '\ufeff'.encode('utf-16-le') + t.encode('utf-16-le')
        return ident + len(corps).to_bytes(4, 'big') + b'\x00\x00' + corps
    interpretes = ' / '.join(dict.fromkeys(credit_voix(v) for v in voix)) or ' / '.join(CREDITS_VOIX.values())
    com = (b'\x01fra' + '\ufeff'.encode('utf-16-le') + b'\x00\x00' + '\ufeff'.encode('utf-16-le')
           + f'{interpretes}. {CREDITS_LOGICIELS}'.encode('utf-16-le'))
    cadres = (texte(b'TIT2', titre) + texte(b'TALB', album) + texte(b'TPE1', interpretes)
              + texte(b'TSSE', 'Chorus ex machina') + b'COMM' + len(com).to_bytes(4, 'big') + b'\x00\x00' + com)
    n = len(cadres)
    taille = bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])  # entier « synchsafe »
    return b'ID3\x03\x00\x00' + taille + cadres


def niveau(x, cible_db=-20):
    v = x[np.abs(x) > 1e-3]
    rms = np.sqrt((v ** 2).mean()) if len(v) else 1
    return x * (10 ** (cible_db / 20) / rms)


def db(x):
    return 10 ** (x / 20)


def clic(fort=False):
    t = np.arange(int(0.05 * SR)) / SR
    f = 2000 if fort else 1500
    return (np.sin(2 * np.pi * f * t) * np.exp(-t * 60) * 0.5).astype(np.float32)


def temps_battus(ts):
    """Pulsations par mesure et durée d'une pulsation (en noires) : 6/8 se bat en 2."""
    num, den = ts
    if den >= 8 and num % 3 == 0 and num > 3:
        return num // 3, F(12, den)
    return num, F(4, den)


def piste_clics(n, partition, tmap, mode, decompte):
    """Clics de décompte avant le début (et, en mode « continu », à chaque temps)."""
    out = np.zeros(n, np.float32)
    depart = getattr(tmap, 'depart', 0)
    mes = [m for m in partition['mesures'] if m['debut'] >= depart] or partition['mesures']
    pleine = next((m for m in mes if m['duree'] == F(4 * m['ts'][0], m['ts'][1])), mes[0])
    nb, pulse = temps_battus(pleine['ts'])
    spq0 = 60.0 / tmap.qpm_a(mes[0]['debut'])
    beat_s = float(pulse) * spq0
    # grille calée sur le premier temps fort (après une éventuelle anacrouse)
    t_fort = tmap(pleine['debut'])
    pos = []
    k = 1
    while len(pos) < (decompte or nb) and k < 64:
        t = t_fort - k * beat_s
        if t < tmap(mes[0]['debut']) - 0.02:
            pos.append((t, k % nb == 0))  # accent sur les premiers temps
        k += 1
    for t, fort in pos:
        s = int(t * SR)
        if s >= 0:
            c = clic(fort)
            out[s:s + len(c)] += c[:max(0, n - s)]
    if mode == 'continu':
        for m in mes:
            nbm, pul = temps_battus(m['ts'])
            for b in range(int(m['duree'] / pul) or 1):
                s = int(tmap(m['debut'] + b * pul) * SR)
                c = clic(b == 0) * 0.7
                if 0 <= s < n:
                    out[s:s + len(c)] += c[:n - s]
    return out


@functools.lru_cache(maxsize=1)
def _enregistrements():
    """Notes de piano.npz (essais/fabrique_piano.py) : {note MIDI: (échantillons par seconde, fréquence, son)}."""
    with np.load(Path(__file__).with_name('piano.npz')) as d:
        notes = {}
        for m, sr, hz, gain in zip(d['midi'], d['sr'], d['hz'], d['gain']):
            octets = d[f'n{m}'].reshape(2, -1).T  # différences 16 bits, octets faibles puis forts
            son = np.cumsum(np.ascontiguousarray(octets).view('<i2').ravel(), dtype=np.int16)
            notes[int(m)] = int(sr), float(hz), son.astype(np.float32) * float(gain)
        return notes


def _touche(hauteur):
    """Son entier d'une touche : l'enregistrement le plus proche (au plus un demi-ton), amené à sa hauteur exacte."""
    notes = _enregistrements()
    sr, hz, son = notes[min(notes, key=lambda m: (abs(m - hauteur), m))]
    f = 440 * 2 ** ((hauteur - 69) / 12)
    n = round(len(son) * SR / sr * hz / f)
    spectre = np.fft.rfft(son)[:n // 2 + 1]
    return (np.fft.irfft(spectre, n) * (n / len(son))).astype(np.float32)


def touche_wav(hauteur):
    """La touche seule, 4 s au plus, en WAV : les écoutes de l'éditeur de notes la jouent dans la page."""
    son = _touche(hauteur)[:4 * SR].copy()
    k = min(SR // 2, len(son))
    son[-k:] *= np.linspace(1, 0, k)
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(son, -1, 1) * 32767).astype('<i2').tobytes())
    return buf.getvalue()


def piano(evts, tmap, transpose, n):
    """La ligne jouée au piano à queue (enregistrements de Salamander Grand Piano), aux hauteurs exactes des voix."""
    out = np.zeros(n, np.float32)
    touches = {}  # hauteur -> son de la touche : un accompagnement rejoue mille fois les mêmes
    for e in evts:
        if e['pitch'] is None:
            continue
        cession.cede()  # site : moteur.cession
        h = e['pitch'] + transpose
        if h not in touches:
            touches[h] = _touche(h)
        t0, t1 = tmap(e['t']), tmap(F(e['t']) + F(e['dur']))
        s = int(t0 * SR)
        if s >= n:
            continue
        # touche relâchée : l'étouffoir éteint la corde en un instant ; les plus aiguës n'en ont pas
        tenue = max(int((t1 - t0) * SR), 0)
        L = len(touches[h]) if h >= SANS_ETOUFFOIR else tenue + int(6 * ETOUFFOIR * SR)
        seg = touches[h][:min(L, n - s)].copy()
        if h < SANS_ETOUFFOIR and len(seg) > tenue:
            t = np.arange(len(seg) - tenue) / SR
            seg[tenue:] *= np.exp(-t / ETOUFFOIR) * np.clip(6 - t / ETOUFFOIR, 0, 1)
        out[s:s + len(seg)] += seg
    return out


def accompagnement(evts, tmap, n, volume_db):
    """Les instruments au piano, volume_db sous le niveau d'une voix."""
    return niveau(piano(evts, tmap, 0, n), -20 + volume_db)


def mp3(chemin, gauche, droite=None, debit=160, etiquette=b'', ecrit=None):
    droite = gauche if droite is None else droite
    st = np.stack([gauche, droite], 1)
    pic = np.abs(st).max()
    if pic > 0.95:
        st *= 0.95 / pic
    _ecrit(chemin, etiquette, st, debit, ecrit)


# Site : encode les MP3 dans des Workers à part, plusieurs à la fois (site_web._Mp3Ensemble) : ajoute(chemin, étiquette, pcm, débit,
# ecrit) écrit le fichier plus tard, finit() attend tous les fichiers, oublie() les abandonne. None : l'un après l'autre, ici.
ENSEMBLE = [None]


def _ecrit(chemin, etiquette, son, debit, ecrit=None):
    """Écrit le MP3 d'un son déjà à son niveau ; ecrit() est appelé quand le fichier est là (progression)."""
    if ENSEMBLE[0] is not None:
        ENSEMBLE[0].ajoute(Path(chemin), etiquette, _pcm(son), debit, ecrit)
    else:
        Path(chemin).write_bytes(etiquette + _encode(son, debit))
        if ecrit:
            ecrit()
    cession.cede()


def _pcm(son):
    return (son * 32767).astype(np.int16)


def _encode(son, debit):
    """Trames MP3 d'un son (échantillons, canaux) déjà à son niveau."""
    # importé ici : la synthèse en Python ARM64 (synthese_externe) charge ce module sans encoder de MP3, et Windows
    # peut y refuser l'extension non signée de lameenc (Smart App Control, rapport interne)
    import lameenc
    enc = lameenc.Encoder()
    enc.set_bit_rate(debit)
    enc.set_in_sample_rate(SR)
    enc.set_channels(son.shape[1])
    enc.set_quality(2)
    return enc.encode(_pcm(son).tobytes()) + enc.flush()


def _ensemble(taches, n):
    """Résultats des tâches (mixer et encoder un MP3 de n échantillons), dans l'ordre. Sur l'ordinateur, plusieurs à la
    fois : l'encodeur et NumPy ne tiennent pas le verrou de Python, et chaque fichier est le même, octet pour octet, que
    l'un après l'autre. Moins de tâches ensemble pour un long chant (~40 octets par échantillon chacune, 2 Go en tout).
    Un appelant qui s'arrête (génération annulée) abandonne celles qui n'ont pas commencé."""
    fils = min(len(taches), os.cpu_count() or 1, 8, max(1, int(2e9 / (40 * max(n, 1)))))
    if fils < 2 or sys.platform == 'emscripten':  # (Pyodide : pas de fils)
        try:
            yield from (t() for t in taches)
            if ENSEMBLE[0] is not None:
                ENSEMBLE[0].finit()
        finally:
            if ENSEMBLE[0] is not None:
                ENSEMBLE[0].oublie()  # rien après finit() ; génération annulée : les fichiers en cours ne s'écrivent pas
        return
    with ThreadPoolExecutor(fils) as ex:
        try:
            yield from (f.result() for f in [ex.submit(t) for t in taches])
        finally:
            ex.shutdown(wait=False, cancel_futures=True)  # puis « with » attend les tâches en cours


def _places(stems, r):
    """Lignes à leur niveau et de même longueur, et place de chacune dans la stéréo du chœur (-0,6 à 0,6)."""
    n = max(len(x) for x in stems.values())
    vol = {k: db(r['voix'].get(k, {}).get('volume', 0)) for k in stems}
    stems = {k: np.pad(niveau(v), (0, n - len(v))) * vol[k] for k, v in stems.items()}
    return n, stems, {k: -0.6 + 1.2 * i / max(len(stems) - 1, 1) for i, k in enumerate(stems)}


def voix_separees(stems, r, dossier, titre, au_piano=(), instruments=None, places=None, ecrit=None):
    """Un MP3 mono par ligne, sans clics, pour le lecteur de répétition (chantier 11) : la page les mélange. Un seul
    facteur pour toutes (celui de mp3() est propre à chaque fichier et fausserait l'équilibre). Renvoie le facteur et,
    par ligne, son nom, son fichier, sa place dans la stéréo du Tutti et si elle est jouée au piano. instruments : leur son
    (accompagnement), en dernier et au centre, marqué « instruments » (ce n'est la voix de personne)."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    n, stems, pan = places or _places(stems, r)
    stems, pan = dict(stems), dict(pan)
    if instruments is not None:
        stems[INSTRUMENTS], pan[INSTRUMENTS] = instruments[:n], 0.0
    facteur = float(min(1.0, 0.95 / max(max(float(np.abs(x).max()) for x in stems.values()), 1e-9)))
    voix, taches = [], []
    for i, (k, x) in enumerate(stems.items()):
        joue = instruments is not None and k == INSTRUMENTS
        piano_seul = joue or k in au_piano
        f = dossier / f'voix-{i + 1}.mp3'
        credits = [] if piano_seul else [r['voix'].get(k, {}).get('banque')]
        taches.append(lambda f=f, x=x, tag=etiquette_id3(k, titre, credits): _ecrit(
            f, tag, (x * facteur)[:, None], DEBIT_LECTEUR, ecrit))
        voix.append({'nom': k, 'fichier': f.name, 'place': round(float(pan[k]), 4), 'piano': piano_seul})
        if joue:
            voix[-1]['instruments'] = True
    for _ in _ensemble(taches, n):
        pass
    return facteur, voix


def repere(lignes, partition, tmap, voix, facteur, duree):
    """Repère de temps du lecteur de répétition : où tombe chaque mesure, chaque temps et chaque note dans les pistes,
    en secondes, avec la carte du mixage (décompte, introduction sautée, « rit. », points d'orgue). Les mesures sont
    celles de controle.musicxml, reprises et couplets déroulés, dans le même ordre ; une mesure d'introduction qui n'est
    pas rendue n'a pas de temps (None)."""
    s = lambda q: round(float(tmap(q)), 4)
    depart = getattr(tmap, 'depart', 0)
    mesures = []
    for m in partition['mesures']:
        rendue = m['debut'] >= depart
        nb, pulse = temps_battus(m['ts'])
        mesures.append({'num': str(m['num']), 'passage': int(m['passage']),
                        'debut': s(m['debut']) if rendue else None,
                        'fin': s(m['debut'] + m['duree']) if rendue else None,
                        'temps': [s(m['debut'] + b * pulse) for b in range(int(m['duree'] / pulse) or 1)]
                        if rendue else []})
    return {'version': VERSION_REPERE, 'duree': round(float(duree), 4), 'facteur': facteur, 'mesures': mesures,
            'voix': [dict(v, notes=[[s(e['t']), s(F(e['t']) + F(e['dur'])), int(e['pitch'])]
                                    for e in lignes.get(v['nom'], {'evts': []})['evts'] if e['pitch'] is not None]) for v in voix]}


def debuts_mesures(partition, tmap):
    """Début de chaque mesure en secondes (None : introduction non rendue), puis la fin de la dernière."""
    mes = partition['mesures']
    s = [round(float(tmap(m['debut'])), 4) if m['debut'] >= getattr(tmap, 'depart', 0) else None for m in mes]
    return s + [round(float(tmap(mes[-1]['debut'] + mes[-1]['duree'])), 4)]


def mixe(stems, lignes, partition, tmap, transposes, r, dossier, titre, suffixe='', progres=None, au_piano=(),
          instruments=None, places=None, ecrit=None):
    """Écrit les MP3 demandés. stems : {ligne: audio} ; places : ce qu'en a déjà tiré _places. Renvoie la liste des fichiers. au_piano : lignes jouées au
    piano et non chantées (réglage 'seulement') : elles restent dans le chœur, sans fichiers à elles ni crédit de
    voix. instruments : leur son (accompagnement), au centre du tutti et de « ta ligne + le chœur », jamais dans « seule »."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    n, stems, pan = places or _places(stems, r)
    clics = piste_clics(n, partition, tmap, r.get('metronome', 'decompte'), r.get('decompte')) \
        * db(r.get('clics_db', -14))
    joue = 0 if instruments is None else np.pad(instruments[:n], (0, max(0, n - len(instruments))))
    noms = list(stems)
    fichiers = []
    sorties = r.get('sorties', ['avec_choeur', 'seule', 'tutti'])
    debit = r.get('debit', 160)
    banque = {k: r['voix'].get(k, {}).get('banque') for k in noms}
    tag = lambda f, ks: etiquette_id3(f.stem, titre, [banque[x] for x in ks if x not in au_piano])
    chantes = [k for k in noms if k not in au_piano]

    def tutti():
        g = sum(stems[k] * (1 - pan[k]) / 2 * 0.6 for k in noms) + joue * 0.3 + clics
        d = sum(stems[k] * (1 + pan[k]) / 2 * 0.6 for k in noms) + joue * 0.3 + clics
        f = dossier / f'{titre} - Tutti{suffixe}.mp3'
        mp3(f, g, d, debit, tag(f, noms), ecrit)
        return [f]
    autres_db = db(r.get('autres_db', -10))
    piano_db = r.get('piano_db')

    def ligne(k):
        faits = []
        moi = stems[k]
        if piano_db is not None:
            moi = moi + niveau(piano(lignes[k]['evts'], tmap, transposes.get(k, 0), n), -20) * db(piano_db)
        if 'avec_choeur' in sorties:
            autres = [o for o in noms if o != k]
            if r.get('stereo') == 'separe':
                fond = (sum(stems[o] for o in autres) + joue) * autres_db * 0.7
                g, d = moi + clics + fond * 0.15, moi * 0.25 + fond + clics
            else:
                g = moi + sum(stems[o] * (1 - pan[o]) / 2 for o in autres) * autres_db + joue * autres_db / 2 + clics
                d = moi + sum(stems[o] * (1 + pan[o]) / 2 for o in autres) * autres_db + joue * autres_db / 2 + clics
            f = dossier / f'{titre} - {k}{suffixe}.mp3'
            mp3(f, g, d, debit, tag(f, noms), ecrit)
            faits.append(f)
        if 'seule' in sorties:
            f = dossier / f'{titre} - {k} (seule){suffixe}.mp3'
            mp3(f, moi + clics, None, debit, tag(f, [k]), ecrit)
            faits.append(f)
        return faits
    taches = [tutti] * ('tutti' in sorties)
    # closing : génération annulée par progres, les tâches en cours finissent avant que les pistes soient effacées
    with contextlib.closing(_ensemble(taches + [functools.partial(ligne, k) for k in chantes], n)) as faites:
        for i, faits in enumerate(faites, 1 - len(taches)):
            fichiers += faits
            if progres and i > 0:
                progres(i, len(chantes))
    return fichiers
