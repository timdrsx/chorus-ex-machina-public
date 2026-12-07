"""Banc du fredonnement (« bouche fermée », chantier O) : quel jeton de la voix DiffSinger chanter ?

Des lignes réelles (réglage seulement) sont chantées entièrement sur un seul jeton par note (chaque attaque rechantée,
comme fredonne.py les marque), pour chaque candidat. Mesures, par candidat :
- notes justes (controle_chant.controle_ligne : hauteur médiane à 50 cents près) et notes voilées ou muettes ;
- « nasal » : part des trames intérieures des notes où l'oreille du juge (oreille_chant, familles de sons, toutes
  familles en concurrence) entend m ou n plutôt qu'une voyelle : une bouche fermée doit sonner nasale ;
- « aigus » : part de l'énergie au-dessus de 1 500 Hz dans les notes (bouche fermée : spectre sombre) ;
- « volume » : niveau RMS des notes rapporté au candidat « a » (une bouche fermée est plus douce, pas muette).

    python -X utf8 essais/banc_fredonne.py [--duree=25] [--candidats=a,fr/m,...] [--max=N] [--pdf=K] [pdf ...]
        [--projet=<ident>]
Par défaut : le projet (scan, réglage) et trois PDF numériques du réglage. Sortie
essais/banc_fredonne.json (hors git). Plus rapide en ARM64 natif (essais\\arm64.cmd).
"""
import json
import sys
import time
from fractions import Fraction as F
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant, lignes as mlignes, projet as mprojet, vectoriel  # noqa: E402
import controle_chant as cc  # noqa: E402
import jeux  # noqa: E402

CANDIDATS = {'a': (['it/a'], 0), 'fr/m': (['fr/m'], 0), 'it/m': (['it/m'], 0), 'en/m': (['en/m'], 0),
             'en/ng': (['en/ng'], 0), 'fr/n': (['fr/n'], 0), 'fr/ou': (['fr/ou'], 0), 'it/u': (['it/u'], 0)}
PROJET = ''  # à remplir avec ses propres fichiers
PDF = []  # à remplir avec ses propres fichiers


def lignes_projet(ident):
    P = mprojet.Projet(ident)
    tmap, taches = P.taches(1.0)
    return [(f'{ident[16:]}/{t["nom"]}', t['evts'], t['banque'], t['style'], t['p']['transpose'], tmap)
            for t in taches]


def lignes_pdf(f):
    if jeux.jeu(f) != 'reglage':
        raise SystemExit(f'{f} : jeu de contrôle, interdit pour régler')
    part = vectoriel.lire_modele(f)
    st = mlignes.structure_auto(part)
    L = mlignes.toutes(part, st)
    fin = part['mesures'][-1]['debut'] + part['mesures'][-1]['duree']
    tmap = chant.CarteTemps(fin, part['tempos'])
    out = []
    for nom, x in L.items():
        ps = sorted(e['pitch'] for e in x['evts'] if e['pitch'] is not None)
        if not ps:
            continue
        med = ps[len(ps) // 2]
        bank = 'llane' if med >= 60 else 'albus'
        lo, hi = mprojet.MEDIANE_OK[bank]
        tr = 0
        while med + tr < lo and tr < 24:
            tr += 12
        while med + tr > hi and tr > -24:
            tr -= 12
        out.append((f'{Path(f).stem[:20]}/{nom}', x['evts'], bank, 'lady' if bank == 'llane' else 'standard', tr,
                    tmap))
    return out


def coupe(evts, tmap, duree):
    """Évènements de la ligne jusqu'à « duree » secondes (la phrase en cours est finie)."""
    out = []
    for e in evts:
        if tmap(e['t']) > duree and e['pitch'] is None:
            break
        out.append(e)
    return out


def mesure(audio, evts, tmap, transpose, oreille, ref_rms=None):
    r = cc.controle_ligne(audio, evts, tmap, transpose)
    a16 = resample_poly(audio.astype(np.float64), 160, 441).astype(np.float32)
    lp = oreille.logprobas(a16)
    nas = [oreille.indice[f] for f in ('m', 'n') if f in oreille.indice]
    voy = oreille.voyelles
    trames_n = trames_v = 0
    e_haut = e_tot = 0.0
    rms = []
    for e in evts:
        if e['pitch'] is None:
            continue
        t0, t1 = tmap(e['t']), tmap(e['t'] + e['dur'])
        a, b = t0 + min(0.08, 0.3 * (t1 - t0)), t1 - min(0.05, 0.15 * (t1 - t0))
        if b - a < 0.06:
            continue
        k0, k1 = int((a - 0.0125) / 0.02), int((b - 0.0125) / 0.02)
        z = lp[max(0, k0):max(0, k1)]
        if len(z):
            best = z.argmax(1)
            trames_n += int(np.isin(best, nas).sum())
            trames_v += len(z)
        x = audio[int(a * chant.SR):int(b * chant.SR)]
        if len(x) > 2048:
            S = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
            fr = np.fft.rfftfreq(len(x), 1 / chant.SR)
            e_haut += float(S[fr > 1500].sum())
            e_tot += float(S.sum())
            rms.append(float(np.sqrt(np.mean(x ** 2))))
    voilees = sum(1 for d in r['defauts'] if d['type'] in ('voilée', 'muette'))
    return {'notes': r['notes'], 'jugees': r['jugees'], 'justes': r['justes'], 'voilees': voilees,
            'nasal': trames_n / max(1, trames_v), 'aigus': e_haut / max(e_tot, 1e-12),
            'rms': float(np.mean(rms)) if rms else 0.0}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
    duree = float(opts.get('duree', 25))
    cands = opts.get('candidats', ','.join(CANDIDATS)).split(',')
    import oreille_chant
    oreille = oreille_chant.Oreille('mel')
    n_max = int(opts.get('max', 99))  # lignes au plus par source (une ligne par pupitre suffit)
    lignes = lignes_projet(opts.get('projet', PROJET))[-n_max:]
    for f in args or PDF[:int(opts.get('pdf', len(PDF)))]:
        lignes += lignes_pdf(f)[:n_max]
    res, banques, t_debut = {}, {}, time.time()
    for nom, evts, bank, style, tr, tmap in lignes:
        evts = coupe(evts, tmap, duree)
        if sum(e['pitch'] is not None for e in evts) < 4:
            continue
        if (bank, style) not in banques:
            banques[(bank, style)] = chant.Banque(bank, style)
        p = {'transpose': tr, 'gender': 0.0, 'tension': 0.0, 'steps': 20, 'vibrato': 1.0, 'respirations': True}
        res[nom] = {}
        for c in cands:
            toks, nuc = CANDIDATS[c]
            syl = {i: (tuple(toks), nuc, (toks[nuc],)) for i, e in enumerate(evts) if e['pitch'] is not None}
            audio = chant.rend_ligne(banques[(bank, style)], evts, syl, tmap, p)
            audio = audio[:int((tmap(evts[-1]['t'] + evts[-1]['dur']) + 1.0) * chant.SR)]  # la fenêtre seule
            res[nom][c] = mesure(audio, evts, tmap, tr, oreille)
        ref = res[nom].get('a', {}).get('rms') or 1.0
        for c in res[nom]:
            res[nom][c]['volume'] = res[nom][c]['rms'] / ref
        print(nom, {c: (f"{v['justes']}/{v['jugees']}", round(v['nasal'], 2), round(v['aigus'], 3),
                        round(v['volume'], 2)) for c, v in res[nom].items()}, f'{time.time() - t_debut:.0f} s',
              flush=True)
    tot = {}
    for c in cands:
        xs = [r[c] for r in res.values()]
        tot[c] = {'justes': sum(x['justes'] for x in xs), 'jugees': sum(x['jugees'] for x in xs),
                  'notes': sum(x['notes'] for x in xs), 'voilees': sum(x['voilees'] for x in xs),
                  'nasal': round(float(np.mean([x['nasal'] for x in xs])), 3),
                  'aigus': round(float(np.mean([x['aigus'] for x in xs])), 4),
                  'volume': round(float(np.mean([x['volume'] for x in xs])), 3)}
        t = tot[c]
        print(f"{c:7s} justes {t['justes']}/{t['jugees']} ({100 * t['justes'] / max(1, t['jugees']):.1f} %), "
              f"voilées {t['voilees']}, nasal {t['nasal']:.3f}, aigus {t['aigus']:.4f}, volume {t['volume']:.2f}")
    Path('essais/banc_fredonne.json').write_text(json.dumps({'total': tot, 'lignes': res}, ensure_ascii=False,
                                                            indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
