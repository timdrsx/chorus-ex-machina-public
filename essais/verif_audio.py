"""Vérifie une ligne lue dans une partition grâce à l'enregistrement de ce pupitre.

On extrait les notes chantées (ou jouées) de l'enregistrement, puis on cherche chaque phrase
de la ligne lue dans cette suite de notes (alignement local : l'enregistrement peut
répéter le refrain, chanter les couplets dans un autre ordre, être transposé).
Résultat : la part des notes de la partition retrouvées dans l'enregistrement.
"""
import numpy as np

SR = 16000
HOP = 160  # 10 ms


def charge(chemin, sr=SR, duree_max=600):
    import av
    with av.open(str(chemin)) as c:
        flux = c.streams.audio[0]
        rs = av.AudioResampler(format='flt', layout='mono', rate=sr)
        morceaux = []
        for trame in c.decode(flux):
            for t in rs.resample(trame):
                morceaux.append(t.to_ndarray().reshape(-1))
            if sum(len(m) for m in morceaux) > duree_max * sr:
                break
    return np.concatenate(morceaux) if morceaux else np.zeros(1, np.float32)


def yin(x, sr=SR, fmin=60, fmax=1100, seuil=0.15):
    """Hauteur (MIDI, NaN si non voisé) toutes les 10 ms."""
    W = int(sr / fmin) * 2
    tmin, tmax = int(sr / fmax), int(sr / fmin)
    n = (len(x) - W - tmax) // HOP
    if n <= 0:
        return np.full(0, np.nan)
    out = np.full(n, np.nan)
    rms_ref = np.sqrt(np.mean(x ** 2)) + 1e-9
    for i in range(n):
        s = i * HOP
        fr = x[s:s + W + tmax]
        if np.sqrt(np.mean(fr[:W] ** 2)) < 0.12 * rms_ref:
            continue
        a = fr[:W]
        # fonction de différence par FFT
        L = 1 << int(np.ceil(np.log2(W + tmax)))
        A = np.fft.rfft(fr, L)
        B = np.fft.rfft(a[::-1], L)
        corr = np.fft.irfft(A * B, L)[W - 1:W - 1 + tmax + 1]
        cum = np.cumsum(fr ** 2)
        e0 = cum[W - 1]
        et = cum[W - 1 + np.arange(tmax + 1)] - np.concatenate([[0], cum[:tmax]])
        d = e0 + et - 2 * corr
        d[0] = 0
        cmnd = d[1:] * np.arange(1, tmax + 1) / (np.cumsum(d[1:]) + 1e-12)
        cmnd = np.concatenate([[1], cmnd])
        cand = np.where(cmnd[tmin:] < seuil)[0]
        if not len(cand):
            continue
        t = cand[0] + tmin
        while t + 1 <= tmax and cmnd[t + 1] < cmnd[t]:
            t += 1
        if 1 <= t < tmax:  # interpolation parabolique
            a_, b_, c_ = cmnd[t - 1], cmnd[t], cmnd[t + 1]
            t = t + 0.5 * (a_ - c_) / (a_ - 2 * b_ + c_ + 1e-12)
        out[i] = 69 + 12 * np.log2(sr / t / 440)
    return out


def notes_audio(midi, duree_min=0.1):
    """Suite de notes (MIDI entier) : plages de hauteur stable."""
    m = midi.copy()
    # diapason de l'enregistrement (chanteur un peu bas, piano accordé autrement) : on recentre sur le demi-ton
    v = m[~np.isnan(m)]
    if len(v):
        ang = 2 * np.pi * (v - np.round(v))
        m = m - np.angle(np.mean(np.exp(1j * ang))) / (2 * np.pi)
    # lissage médian sur 5 trames
    k = 5
    p = np.pad(m, k // 2, mode='edge')
    lisse = np.array([np.nanmedian(p[i:i + k]) if not np.all(np.isnan(p[i:i + k])) else np.nan for i in range(len(m))])
    r = np.round(lisse)
    out, debut = [], 0
    for i in range(1, len(r) + 1):
        if i == len(r) or not (r[i] == r[debut] or (np.isnan(r[i]) and np.isnan(r[debut]))):
            if not np.isnan(r[debut]) and (i - debut) * HOP / SR >= duree_min:
                out.append(int(r[debut]))
            debut = i
    return out


def sans_repetitions(seq):
    return [x for i, x in enumerate(seq) if i == 0 or x != seq[i - 1]]


def transposition(score, audio):
    """Décalage (demi-tons, modulo l'octave) qui rapproche le mieux les deux répertoires de hauteurs."""
    hs = np.bincount(np.array(score) % 12, minlength=12)
    ha = np.bincount(np.array(audio) % 12, minlength=12)
    return int(np.argmax([np.dot(hs, np.roll(ha, -k)) for k in range(12)]))


def local(a, b):
    """Alignement local (Smith-Waterman) : nombre de notes de a retrouvées dans b."""
    n, m = len(a), len(b)
    if not n or not m:
        return 0
    H = np.zeros((n + 1, m + 1))
    M = np.zeros((n + 1, m + 1), int)
    for i in range(1, n + 1):
        ai = a[i - 1]
        for j in range(1, m + 1):
            eg = ai == b[j - 1]
            d = H[i - 1, j - 1] + (2 if eg else -1)
            u, l = H[i - 1, j] - 1, H[i, j - 1] - 1
            best = max(0, d, u, l)
            H[i, j] = best
            if best == 0:
                M[i, j] = 0
            elif best == d:
                M[i, j] = M[i - 1, j - 1] + eg
            elif best == u:
                M[i, j] = M[i - 1, j]
            else:
                M[i, j] = M[i, j - 1]
    i, j = np.unravel_index(np.argmax(H), H.shape)
    return int(M[i, j])


def phrases_ligne(evts, longueur_min=3):
    """Phrases de la ligne lue (coupées aux silences), en suites de hauteurs sans répétitions."""
    out, cur = [], []
    for e in evts:
        if e['pitch'] is None:
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(e['pitch'])
    if cur:
        out.append(cur)
    out = [sans_repetitions(p) for p in out]
    # phrases trop courtes : regroupées avec la suivante
    fusion, acc = [], []
    for p in out:
        acc += p
        if len(acc) >= 6:
            fusion.append(sans_repetitions(acc))
            acc = []
    if acc:
        fusion.append(sans_repetitions(acc))
    return [p for p in fusion if len(p) >= longueur_min]


def score(evts, audio_notes):
    """Part des notes de la ligne retrouvées dans l'enregistrement (0..1), et détail par phrase.

    L'enregistrement peut être dans un autre ton : on garde la meilleure des 12 transpositions.
    """
    ph = phrases_ligne(evts)
    tout = [x for p in ph for x in p]
    if not tout or not audio_notes:
        return 0.0, []
    base = sans_repetitions(audio_notes)
    meilleur = (-1, [])
    for k in range(12):
        b = [(x + k) % 12 for x in base]
        det = [(local([x % 12 for x in p], b), len(p)) for p in ph]
        s = sum(x for x, _ in det) / sum(n for _, n in det)
        if s > meilleur[0]:
            meilleur = (s, det)
    return meilleur
