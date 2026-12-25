"""Fabrique appli/moteur/piano.npz : le piano de l'appli, d'après « Salamander Grand Piano » (Yamaha C5, Alexander Holm,
CC BY 3.0, https://github.com/sfzinstruments/SalamanderGrandPiano, nuance 8 sur 16, une note toutes les tierces mineures).

    python -X utf8 essais/fabrique_piano.py <dossier des FLAC : A0.flac, C1.flac, Ds1.flac...>

Chaque note : un seul micro (la somme des deux se creuse dans l'aigu), attaque calée à 2 ms du début, hauteur mesurée
gardée à côté du son (mixage._touche ramène au tempérament égal, la3 = 440 Hz, celui des voix), force égalisée d'une
note à l'autre (un micro seul en entend certaines 8 dB trop bas), fin en fondu, 14 bits. La fréquence d'échantillonnage
et la durée gardées dépendent du registre. Le son est rangé en différences, octets faibles et forts séparés : le fichier
compressé est plus petit."""
import io
import sys
from pathlib import Path

import av
import numpy as np

RACINE = Path(__file__).resolve().parent.parent
SORTIE = RACINE / 'appli' / 'moteur' / 'piano.npz'
PLEIN = 8191       # 14 bits
AVANCE = 0.002     # s gardées avant l'attaque


def lit(f):
    with av.open(str(f)) as c:
        sr = c.streams.audio[0].rate
        conv = av.AudioResampler(format='fltp', layout='stereo', rate=sr)
        x = np.concatenate([g.to_ndarray() for t in c.decode(audio=0) for g in conv.resample(t)], axis=1)
    return sr, x[0].astype(np.float64)


def frequence(x, sr, f0):
    """Fondamentale mesurée : pics des premiers partiels (rang k à k·f·√(1+B·k²), corde raide), pondérés par leur force.
    La hauteur entendue d'une note grave vient des partiels 2 à 5, celle d'une note aiguë du premier."""
    seg = x[int(0.08 * sr):int(min(2.5, len(x) / sr) * sr)]
    N = 2 ** 20
    S = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), N))
    ks = [k for k in range(1, 7) if k * f0 < min(5000, sr / 2.3)] or [1]
    f, p = [], []
    for k in ks:
        a, b = (int(k * f0 * r * N / sr) for r in (2 ** (-.6 / 12), 2 ** (.6 / 12)))
        i = a + int(S[a:b].argmax())
        f.append(i * sr / N / k)
        p.append(S[i])
    return float(np.average(f, weights=p))


def rend(f):
    """(fréquence d'échantillonnage gardée, fréquence de la note, son 14 bits)"""
    nom = {'C': 0, 'Ds': 3, 'Fs': 6, 'A': 9}
    midi = nom[f.stem[:-1]] + 12 * (int(f.stem[-1]) + 1)
    sr, x = lit(f)
    env = np.abs(x)
    x = x[max(0, int(np.argmax(env > 0.03 * env.max())) - int(AVANCE * sr)):]
    duree = float(np.interp(midi, [21, 60, 84, 108], [9, 7, 4, 1.5]))
    x = x[:int(duree * sr)]
    n = int(AVANCE * sr)
    x[:n] *= np.linspace(0, 1, n)
    k = min(int(0.35 * duree * sr), len(x))
    x[-k:] *= np.cos(np.linspace(0, np.pi / 2, k)) ** 2
    hz = frequence(x, sr, 440 * 2 ** ((midi - 69) / 12))
    # graves : presque rien au-dessus de 8 kHz ; l'attaque des aigus en a besoin de 16
    garde = 24000 if midi < 48 else 32000
    m = round(len(x) * garde / sr)
    y = np.fft.irfft(np.fft.rfft(x)[:m // 2 + 1], m) * m / len(x)
    return midi, garde, hz, y, len(x), x, sr


def force(x, sr):
    """Niveau entendu de la première demi-seconde (pondération A), en dB."""
    x = x[:sr // 2]
    f = np.fft.rfftfreq(len(x), 1 / sr)
    a = 1.2589 * 12194 ** 2 * f ** 4 / ((f ** 2 + 20.6 ** 2) * (f ** 2 + 12194 ** 2)
                                        * np.sqrt((f ** 2 + 107.7 ** 2) * (f ** 2 + 737.9 ** 2)))
    return 10 * np.log10((np.abs(np.fft.rfft(x) * a) ** 2).sum() / len(x) ** 2)


def range_(y):
    """Différences successives, octets faibles puis forts (mixage._enregistrements les remet en son)."""
    d = np.diff(np.round(y).astype(np.int16), prepend=np.int16(0)).astype('<i2')
    return d.view(np.uint8).reshape(-1, 2).T.ravel()


def main():
    dossier = Path(sys.argv[1])
    notes = sorted((rend(f) for f in dossier.glob('*.flac')), key=lambda r: r[0])
    donnees = {'midi': np.array([r[0] for r in notes], np.int16), 'sr': np.array([r[1] for r in notes], np.int32),
               'hz': np.array([r[2] for r in notes], np.float64), 'gain': []}
    # la force suit une courbe douce le long du clavier (parabole ajustée, les notes aberrantes écartées)
    ks, fs = donnees['midi'].astype(float), np.array([force(r[5], r[6]) for r in notes])
    bons = np.ones(len(ks), bool)
    for _ in range(3):
        courbe = np.polyval(np.polyfit(ks[bons], fs[bons], 2), ks)
        bons = np.abs(fs - courbe) < 4
    for (midi, garde, hz, y, _, x, sr), corrige in zip(notes, courbe - fs):
        pic = float(np.abs(y).max())
        donnees['gain'].append(pic / PLEIN * 10 ** (corrige / 20))
        donnees[f'n{midi}'] = range_(y / pic * PLEIN)
        S = np.abs(np.fft.rfft(x)) ** 2
        coupe = S[int(garde / 2 * len(x) / sr):].sum() / S.sum()
        print(f'{midi:4d}  {len(y) / garde:4.1f} s  {garde} Hz  pic {pic:.3f}  '
              f'{1200 * np.log2(hz / 440) - 100 * (midi - 69):+6.1f} cents  force {corrige:+.1f} dB  perdu en haut {10 * np.log10(coupe + 1e-20):.0f} dB')
    donnees['gain'] = np.array(donnees['gain'], np.float32)
    b = io.BytesIO()
    np.savez_compressed(b, **donnees)
    SORTIE.write_bytes(b.getvalue())
    print(f'{SORTIE} : {len(b.getvalue()) / 1e6:.2f} Mo')


if __name__ == '__main__':
    main()
