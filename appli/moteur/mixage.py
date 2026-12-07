"""Mixages : ta ligne en avant (ou seule), le chœur entier, clics de décompte, piano guide."""
from fractions import Fraction as F
from pathlib import Path

import numpy as np

SR = 44100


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


def piano(evts, tmap, transpose, n):
    """Doublure au piano (synthèse simple) de la ligne, pour repérer les hauteurs."""
    out = np.zeros(n, np.float32)
    for e in evts:
        if e['pitch'] is None:
            continue
        t0, t1 = tmap(e['t']), tmap(F(e['t']) + F(e['dur']))
        f0 = 440 * 2 ** ((e['pitch'] + transpose - 69) / 12)
        L = int((min(t1 - t0, 4) + 0.15) * SR)
        t = np.arange(L) / SR
        env = np.minimum(t / 0.004, 1) * np.exp(-t * 1.8)
        env *= np.clip(((t1 - t0) + 0.12 - t) / 0.12, 0, 1)
        sig = sum(a * np.sin(2 * np.pi * f0 * h * t) * np.exp(-t * h * 0.7)
                  for h, a in ((1, 1), (2, 0.45), (3, 0.25), (4, 0.12), (5, 0.06)))
        s = int(t0 * SR)
        if s < n:
            seg = (sig * env * 0.25).astype(np.float32)
            out[s:s + L] += seg[:n - s]
    return out


def mp3(chemin, gauche, droite=None, debit=160):
    droite = gauche if droite is None else droite
    st = np.stack([gauche, droite], 1)
    pic = np.abs(st).max()
    if pic > 0.95:
        st *= 0.95 / pic
    # importé ici : la synthèse en Python ARM64 (synthese_externe) charge ce module sans encoder de MP3, et Windows
    # peut y refuser l'extension non signée de lameenc (Smart App Control, rapport interne)
    import lameenc
    enc = lameenc.Encoder()
    enc.set_bit_rate(debit)
    enc.set_in_sample_rate(SR)
    enc.set_channels(2)
    enc.set_quality(2)
    data = enc.encode((st * 32767).astype(np.int16).tobytes()) + enc.flush()
    Path(chemin).write_bytes(data)


def mixe(stems, lignes, partition, tmap, transposes, r, dossier, titre, suffixe='', progres=None):
    """Écrit les MP3 demandés. stems : {ligne: audio}. Renvoie la liste des fichiers."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    n = max(len(x) for x in stems.values())
    vol = {k: db(r['voix'].get(k, {}).get('volume', 0)) for k in stems}
    stems = {k: np.pad(niveau(v), (0, n - len(v))) * vol[k] for k, v in stems.items()}
    clics = piste_clics(n, partition, tmap, r.get('metronome', 'decompte'), r.get('decompte')) \
        * db(r.get('clics_db', -14))
    noms = list(stems)
    pan = {k: -0.6 + 1.2 * i / max(len(noms) - 1, 1) for i, k in enumerate(noms)}
    fichiers = []
    sorties = r.get('sorties', ['avec_choeur', 'seule', 'tutti'])
    debit = r.get('debit', 160)
    if 'tutti' in sorties:
        g = sum(stems[k] * (1 - pan[k]) / 2 * 0.6 for k in noms) + clics
        d = sum(stems[k] * (1 + pan[k]) / 2 * 0.6 for k in noms) + clics
        f = dossier / f'{titre} - Tutti{suffixe}.mp3'
        mp3(f, g, d, debit)
        fichiers.append(f)
    autres_db = db(r.get('autres_db', -10))
    piano_db = r.get('piano_db')
    for i, k in enumerate(noms):
        moi = stems[k]
        if piano_db is not None:
            moi = moi + niveau(piano(lignes[k]['evts'], tmap, transposes.get(k, 0), n), -20) * db(piano_db)
        if 'avec_choeur' in sorties:
            autres = [o for o in noms if o != k]
            if r.get('stereo') == 'separe':
                fond = sum(stems[o] for o in autres) * autres_db * 0.7
                g, d = moi + clics + fond * 0.15, moi * 0.25 + fond + clics
            else:
                g = moi + sum(stems[o] * (1 - pan[o]) / 2 for o in autres) * autres_db + clics
                d = moi + sum(stems[o] * (1 + pan[o]) / 2 for o in autres) * autres_db + clics
            f = dossier / f'{titre} - {k}{suffixe}.mp3'
            mp3(f, g, d, debit)
            fichiers.append(f)
        if 'seule' in sorties:
            f = dossier / f'{titre} - {k} (seule){suffixe}.mp3'
            mp3(f, moi + clics, None, debit)
            fichiers.append(f)
        if progres:
            progres(i + 1, len(noms))
    return fichiers
