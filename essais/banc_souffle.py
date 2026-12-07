"""Banc des respirations (chantier voix 3, étape B) : les phrases chantées sont-elles précédées d'un souffle audible,
à quel niveau, et le souffle laisse-t-il les attaques à leur place ?

Le juge « humain » de banc_naturel.py voit peu le souffle (il mesure surtout la hauteur). Ce banc mesure, sur les
rendus de l'échantillon de banc_naturel.py (mêmes fichiers .wav, mêmes lignes) :
  - pour chaque phrase précédée d'un silence d'au moins SILENCE_MIN s : le niveau le plus fort (trames de 20 ms) du
    silence, de la fin de la note d'avant (+ 60 ms de relâche) au début possible des consonnes d'attaque (0,2 s au
    plus avant la note), en dB sous le niveau médian du chant de la ligne ; « audible » au-dessus de AUDIBLE dB ;
  - part des phrases précédées d'un souffle audible, niveau médian des souffles audibles ;
  - même mesure sur le vrai chant (GTSinger) : départ de phrase = chant voisé après au moins SILENCE_MIN s sans
    hauteur (YIN), pour situer le niveau d'un vrai souffle ;
  - attaques : pour chaque phrase, montée du son autour de la première note (instant où le niveau atteint le niveau
    médian du chant moins 6 dB) et premier instant voisé (YIN, insensible au souffle), comparés entre deux rendus
    (écart médian et 95e centile, en ms ; deux tirages d'un même réglage diffèrent déjà).

Usage (depuis la racine, x64 .venv : scipy) :
  python -X utf8 essais/banc_souffle.py mesure <rendu> [--jeu=reglage]
  python -X utf8 essais/banc_souffle.py compare <rendu A> <rendu B> [--jeu=reglage]
  python -X utf8 essais/banc_souffle.py vrai
"""
import json
import sys
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(RACINE / 'essais'))

SILENCE_MIN = 0.3   # s
AUDIBLE = -40.0     # dB sous le niveau médian du chant
TRAME = 0.02        # s
RELACHE = 0.06      # s après la fin de la note d'avant
YIN_CENTRE = 266 / 16000  # s : centre de la fenêtre d'une trame YIN


def _rms_db(x, sr):
    t = int(TRAME * sr)
    n = len(x) // t
    if n == 0:
        return np.zeros(0)
    e = np.sqrt(np.mean(x[:n * t].reshape(n, t) ** 2, axis=1) + 1e-12)
    return 20 * np.log10(e)


def phrases_ligne(x):
    """[(silence avant, début de la 1re note, fin de la phrase)] en s de la ligne."""
    from moteur import chant
    out = []
    for gap, notes in chant.phrases(x['evts'], x['tmap'], x['p'].get('transpose', 0), x['syl']):
        out.append((gap, notes[0]['t0'], notes[-1]['t1']))
    return out


def mesure_ligne(audio, sr, x, dec, voisement=True):
    """Souffles et attaques d'une ligne rendue (audio commence à « dec » s de la ligne)."""
    db = _rms_db(audio, sr)
    if not len(db):
        return []
    f0 = None
    if voisement:
        import banc_naturel as B
        import verif_audio as VA
        f0 = VA.yin(B.a16k(audio, sr).astype(np.float64))
    chante = []
    phs = phrases_ligne(x)
    for _, a, b in phs:
        i, j = int((a - dec) / TRAME), int((b - dec) / TRAME)
        chante.append(db[max(0, i):max(0, j)])
    ref = float(np.median(np.concatenate(chante))) if chante else 0.0
    out = []
    for gap, a, _ in phs:
        if gap < SILENCE_MIN:
            continue
        g = min(gap, 3.0)
        w0 = a - g + RELACHE
        w1 = a - min(0.2, 0.35 * g) - 0.02
        if w1 - w0 < 0.06 or w0 - dec < 0:
            continue
        i, j = int((w0 - dec) / TRAME), int((w1 - dec) / TRAME)
        niveau = float(np.max(db[i:j])) - ref if j > i else None
        # attaque : premier instant (après a - 0,25 s) où le son dépasse ref - 6 dB
        k0 = max(0, int((a - 0.25 - dec) / TRAME))
        seg = db[k0:k0 + int(0.6 / TRAME)]
        hors = np.where(seg > ref - 6)[0]
        attaque = (k0 + hors[0]) * TRAME + dec - a if len(hors) else None
        # attaque voisée : premier instant voisé (YIN) après a - 0,25 s, insensible au souffle (non voisé)
        voisee = None
        if f0 is not None:
            k1 = max(0, int(round((a - 0.25 - dec - YIN_CENTRE) / 0.01)))
            v = np.where(~np.isnan(f0[k1:k1 + 60]))[0]
            voisee = round((k1 + v[0]) * 0.01 + YIN_CENTRE + dec - a, 3) if len(v) else None
        out.append({'t': round(a, 3), 'silence': round(gap, 3), 'niveau': None if niveau is None else round(niveau, 1),
                    'attaque': None if attaque is None else round(attaque, 3), 'voisee': voisee})
    return out


def mesure(dossier, jeu='reglage', ecrire=True):
    import banc_naturel as B
    dossier = Path(dossier)
    meta = json.loads((dossier / 'rendu.json').read_text(encoding='utf-8'))
    res = {}
    for x in B.echantillon(jeu):
        if x['id'] not in meta['lignes']:
            continue
        audio, sr = B.lit_wav(dossier / f"{x['id']}.wav")
        res[x['id']] = mesure_ligne(audio, sr, x, meta['lignes'][x['id']]['decalage'])
    r = resume([s for v in res.values() for s in v])
    if ecrire:
        B._fusionne(dossier / 'note.json', {f'souffle_{jeu}': r})
    print(json.dumps({jeu: r}, ensure_ascii=False))
    return res, r


def resume(souffles):
    nv = np.array([s['niveau'] for s in souffles if s['niveau'] is not None])
    aud = nv[nv > AUDIBLE]
    par = {}
    for nom, lo, hi in (('0,3-0,6 s', 0.3, 0.6), ('0,6-1 s', 0.6, 1.0), ('1 s et plus', 1.0, 99)):
        v = np.array([s['niveau'] for s in souffles if s['niveau'] is not None and lo <= s['silence'] < hi])
        par[nom] = {'phrases': int(len(v)), 'part_audible': round(float(np.mean(v > AUDIBLE)), 3) if len(v) else None}
    return {'phrases': int(len(nv)), 'part_audible': round(float(np.mean(nv > AUDIBLE)), 3) if len(nv) else None,
            'niveau_median_audibles_db': round(float(np.median(aud)), 1) if len(aud) else None,
            'niveau_p90_db': round(float(np.percentile(nv, 90)), 1) if len(nv) else None, 'par_silence': par}


def compare(a, b, jeu='reglage'):
    ra, sa = mesure(a, jeu, False)
    rb, sb = mesure(b, jeu, False)
    out = {'A': sa, 'B': sb}
    for cle in ('attaque', 'voisee'):
        d = []
        for i in ra:
            ta = {s['t']: s for s in ra[i]}
            for s in rb.get(i, []):
                u = ta.get(s['t'])
                if u and u.get(cle) is not None and s.get(cle) is not None:
                    d.append(1000 * (s[cle] - u[cle]))
        d = np.array(d)
        out['attaques' if cle == 'attaque' else 'attaques_voisees'] = {
            'phrases': int(len(d)), 'ecart_median_ms': round(float(np.median(d)), 1) if len(d) else None,
            'ecart_abs_p95_ms': round(float(np.percentile(np.abs(d), 95)), 1) if len(d) else None,
            'part_a_plus_de_20ms': round(float(np.mean(np.abs(d) > 20)), 3) if len(d) else None}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out


def vrai():
    """Niveau du souffle avant les phrases du vrai chant (GTSinger)."""
    import banc_naturel as B
    import verif_audio as VA
    sv = []
    for _, f in B._fichiers_vrais():
        x, sr = B.lit_wav(f)
        x16 = B.a16k(x, sr)
        f0 = VA.yin(x16.astype(np.float64))
        v = ~np.isnan(f0)
        db = _rms_db(x16, B.SR16)
        vv = v[::2][:len(db)]
        ref = float(np.median(db[:len(vv)][vv])) if vv.any() else 0.0
        # départs de phrase : voisé après au moins SILENCE_MIN s non voisé
        i, n = 0, len(v)
        while i < n:
            if v[i]:
                j = i
                while j > 0 and not v[j - 1]:
                    j -= 1
                gap = (i - j) * 0.01
                if gap >= SILENCE_MIN and j > 0:
                    a = i * 0.01
                    w0, w1 = a - gap + RELACHE, a - min(0.2, 0.35 * gap) - 0.02
                    if w1 - w0 >= 0.06:
                        k, m = int(w0 / TRAME), int(w1 / TRAME)
                        sv.append({'t': a, 'silence': gap, 'niveau': round(float(np.max(db[k:m])) - ref, 1),
                                   'attaque': None})
                while i < n and v[i]:
                    i += 1
            else:
                i += 1
    r = resume(sv)
    print(json.dumps({'vrai_chant': r}, ensure_ascii=False))
    return r


def main(argv):
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], True) for a in argv[1:] if a.startswith('--'))
    pos = [a for a in argv[1:] if not a.startswith('--')]
    jeu = opts.get('jeu', 'reglage')
    if pos[0] == 'mesure':
        mesure(pos[1], jeu)
    elif pos[0] == 'compare':
        compare(pos[1], pos[2], jeu)
    elif pos[0] == 'vrai':
        vrai()
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv)
