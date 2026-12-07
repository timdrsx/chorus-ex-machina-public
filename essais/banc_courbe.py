"""Banc rapide de la courbe de hauteur (chantier voix 3, étape A) : le juge « humain » de banc_naturel.py sans
synthèse.

Le vocodeur reçoit la courbe de hauteur telle quelle (chant.rend_phrase : f0 va au modèle acoustique et au
vocodeur) : la hauteur entendue est la courbe envoyée. Le juge « humain » regarde surtout cette hauteur (dérive,
vibrato, micro-variations, transitions) et une mesure du spectre (flux). On peut donc le rejouer sur des courbes
seules :
  1. « brut » : prédictions brutes du modèle de hauteur (hauteur.predit) de chaque phrase de l'échantillon de
     banc_naturel.py, pour un réglage (expr, passes_hauteur) ; quelques minutes au lieu de 12 à 23 min de rendu ;
  2. « note » : garde_justesse rejouée avec des constantes données, courbe de chaque ligne posée sur les trames
     voisées d'un rendu de base (YIN du vrai son), mesures de hauteur de banc_naturel.mesures_hauteur, flux repris du
     rendu de base, puis juge humain et écart au vrai chant ; comparaison appariée des configurations.

Ce n'est qu'un crible : un réglage retenu est ensuite rendu et noté par banc_naturel.py (réglage, puis une mesure
du contrôle).

Usage (depuis la racine) :
  essais\\arm64.cmd -X utf8 essais/banc_courbe.py brut NOM [--jeu=reglage] [--reglages=expr=0.8,passes_hauteur=5]
  python -X utf8 essais/banc_courbe.py note --base=<rendu> [--jeu=reglage] CONF [CONF ...]
        CONF = NOM[:cle=val;cle=val] ; cle = constante de hauteur.py (BORNE_COEUR, DEPASSEMENT, ARRIVEE...) ou
        dosage (mélange avec la courbe faite main) ; « main:» = courbe faite main seule. La première CONF sert de
        référence aux comparaisons.
Tout va dans livraisons/voix-naturelle/courbe/ (hors git).
"""
import json
import os
import pickle
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(RACINE / 'essais'))
from moteur import chant  # noqa: E402

DOSSIER = RACINE / 'livraisons' / 'voix-naturelle' / 'courbe'
YIN_CENTRE = 266  # échantillons (16 kHz) entre le début d'une trame YIN et le centre de sa fenêtre
YIN_FENETRE = 0.0  # s : lissage imitant la fenêtre de YIN ; 0 : la courbe telle quelle, plus proche du juge sur le son (calibré)


def _echantillon(jeu):
    import banc_naturel as B
    return B.echantillon(jeu)


def _brut_ligne(job):
    from moteur import hauteur
    x, reglages = job
    p = dict(x['p'], **reglages)
    bank = chant.Banque(x['banque'], x['style'], 1)
    mh = hauteur.modele(x['banque'], x['style'], 1)
    out = []
    for _, gap, notes in chant.phrases_ligne(x['evts'], x['syl'], x['tmap'], p):
        seq = chant.plan_phonemes(notes, gap, chant.respiration(p), notes[0].get('avant'),
                                   chant.durees_phrase(bank, notes, p))
        sing0 = next(s for ph, s, _ in seq if ph != 'AP')
        sing1 = seq[-1][2]
        debut = seq[0][1] if seq[0][0] == 'AP' else sing0
        t0 = seq[0][1] - 0.25
        seq = [('SP', t0, seq[0][1])] + seq + [('SP', seq[-1][2], seq[-1][2] + 0.2)]
        bounds = [round((s - t0) * chant.FPS) for _, s, _ in seq] + [round((seq[-1][2] - t0) * chant.FPS)]
        durs = [max(1, bounds[i + 1] - bounds[i]) for i in range(len(seq))]
        n = sum(durs)
        tok = [bank.token(ph) for ph, _, _ in seq]
        main = chant.f0_courbe(notes, n, t0, p.get('vibrato', 1.0), p.get('glisse', 1.0))
        t = time.time()
        pred = hauteur.predit(mh, [a for a, _ in tok], [b for _, b in tok], durs, notes, t0,
                              float(p.get('expr', hauteur.EXPR)), int(p.get('passes_hauteur', hauteur.PASSES)))
        out.append({'t0': t0, 'debut': debut, 'fin': sing1, 'secondes': time.time() - t,
                    'notes': [{'t0': nt['t0'], 't1': nt['t1'], 'midi': nt['midi']} for nt in notes],
                    'pred': pred.astype(np.float32), 'main': main.astype(np.float32)})
    return x['id'], out


def brut(nom, jeu, reglages):
    lignes = _echantillon(jeu)
    t = time.time()
    res = {}
    with ProcessPoolExecutor(min(12, os.cpu_count() or 2)) as ex:
        for i, phs in ex.map(_brut_ligne, [(x, reglages) for x in lignes]):
            res[i] = phs
    DOSSIER.mkdir(parents=True, exist_ok=True)
    meta = {'reglages': reglages, 'jeu': jeu, 'secondes': round(time.time() - t, 1),
            'modele_secondes': round(sum(ph['secondes'] for v in res.values() for ph in v), 1)}
    (DOSSIER / f'brut_{nom}.pkl').write_bytes(pickle.dumps({'meta': meta, 'lignes': res}))
    print(f'{sum(len(v) for v in res.values())} phrases en {meta["secondes"]} s (modèle : {meta["modele_secondes"]} s '
          f'de calcul) -> brut_{nom}.pkl', flush=True)


# --- courbes rejouées -----------------------------------------------------------------------------------------

def courbe_phrase(ph, conf):
    """Courbe (MIDI par trame chant.FPS) de la phrase avec la configuration conf (constantes de hauteur.py)."""
    from moteur import hauteur
    if conf.get('main'):
        return 69 + 12 * np.log2(ph['main'].astype(np.float64) / 440.0)
    anciens = {}
    for k, v in conf.items():
        if k.isupper():
            anciens[k] = getattr(hauteur, k)
            setattr(hauteur, k, v)
    try:
        y = hauteur.garde_justesse(ph['pred'].astype(np.float64), ph['notes'], ph['t0'])
        a = float(conf.get('dosage', 1.0))
        if a < 1:
            m = 69 + 12 * np.log2(ph['main'].astype(np.float64) / 440.0)
            y = hauteur.recentre(a * y + (1 - a) * m, ph['notes'],
                                 hauteur.coeurs(hauteur.bornes_notes(ph['notes'], ph['t0'], len(y))))
    finally:
        for k, v in anciens.items():
            setattr(hauteur, k, v)
    return y


def courbe_ligne(phrases, conf, temps):
    """Hauteur (MIDI) de la ligne aux instants « temps » (s de la ligne), NaN hors des phrases chantées."""
    out = np.full(len(temps), np.nan)
    for ph in phrases:
        y = courbe_phrase(ph, conf)
        m = (temps >= ph['debut']) & (temps <= ph['fin'])
        if m.any():
            out[m] = np.interp(temps[m], ph['t0'] + np.arange(len(y)) / chant.FPS, y)
    return out


def _base(dossier, jeu):
    """Tranches du rendu de base : {id: [(début en s du fichier, yin MIDI 10 ms, flux)]}, en cache."""
    import banc_naturel as B
    import verif_audio as VA
    dossier = Path(dossier)
    f = dossier / 'courbe_base.pkl'
    if f.exists():
        return pickle.loads(f.read_bytes())
    tr, meta = B._tranches_rendu(dossier)
    out = {}
    for i, inf in meta['lignes'].items():
        x, sr = B.lit_wav(dossier / f'{i}.wav')
        x16 = B.a16k(x, sr)
        segs = B.tranches(x16)
        assert len(segs) == len(tr[i]), i
        out[i] = [(a / B.SR16, VA.yin(x16[a:b].astype(np.float64)), t.get('flux')) for (a, b), t in zip(segs, tr[i])]
    f.write_bytes(pickle.dumps(out))
    return out


def _lisse_yin(y, fps):
    """Moyenne glissante sur la fenêtre de YIN (la hauteur mesurée est une moyenne sur ~33 ms)."""
    k = max(1, int(round(YIN_FENETRE * fps)))
    if k < 2:
        return y
    ker = np.ones(k) / k
    return np.convolve(np.pad(y, (k // 2, k - 1 - k // 2), mode='edge'), ker, mode='valid')


def _tranches_conf(brut_lignes, base, decalages, conf, ids):
    import banc_naturel as B
    out = {}
    for i in ids:
        phs = brut_lignes[i]
        for ph in phs:
            if '_c' not in ph or ph['_c'][0] != id(conf):
                y = _lisse_yin(courbe_phrase(ph, conf), chant.FPS)
                ph['_c'] = (id(conf), y)
        ts = []
        for debut, yin, fl in base[i]:
            temps = decalages[i] + debut + (np.arange(len(yin)) * 160 + YIN_CENTRE) / B.SR16
            c = np.full(len(temps), np.nan)
            for ph in phs:
                m = (temps >= ph['debut']) & (temps <= ph['fin'])
                if m.any():
                    y = ph['_c'][1]
                    c[m] = np.interp(temps[m], ph['t0'] + np.arange(len(y)) / chant.FPS, y)
            c[np.isnan(yin)] = np.nan
            m = B.mesures_hauteur(c)
            m['flux'] = fl
            ts.append(m)
        out[i] = ts
    return out


def note(base, jeu, confs):
    import banc_naturel as B
    etalon, w = B._juges()
    meta = json.loads((Path(base) / 'rendu.json').read_text(encoding='utf-8'))
    ids = [i for i, v in meta['lignes'].items() if jeu == 'tout' or v['jeu'] == jeu]
    dec = {i: meta['lignes'][i]['decalage'] for i in ids}
    yb = _base(base, jeu)
    res, bruts = {}, {}
    for nom, conf in confs:
        b = conf['_brut']
        if b not in bruts:
            bruts[b] = pickle.loads((DOSSIER / f'brut_{b}.pkl').read_bytes())['lignes']
        t = time.time()
        tr = B._avec_humain(_tranches_conf(bruts[b], yb, dec, conf, ids), etalon, w)
        res[nom] = tr
        r = B._resume([x for i in ids for x in tr[i]], etalon, w)
        print(f'{nom:28s} humain {r["humain"]:.4f}  ecart {r["ecart"]:.4f}  ' +
              ' '.join(f'{k[2:]} {r[k]:+.2f}' for k in r if k.startswith('z_')) + f'  ({time.time() - t:.0f} s)',
              flush=True)
    a = confs[0][0]
    comp = {}
    for nom, _ in confs[1:]:
        comp[nom] = {c: B._apparie(res[a], res[nom], ids, c, etalon) for c in ('humain', 'ecart')}
        h = comp[nom]['humain']
        print(f'{nom} - {a} : humain {h["B-A"]:+.4f} [{h["ic95"][0]:+.4f}, {h["ic95"][1]:+.4f}] {h["verdict"]}, '
              f'lignes mieux {h["B_mieux_lignes"]:.2f} ; ecart {comp[nom]["ecart"]["B-A"]:+.4f}', flush=True)
    return res, comp


def _conf(texte):
    """« nom[@brut][:cle=val;cle=val] » -> (texte, conf) ; brut : prédictions brutes (défaut : nom ; « ref » pour
    « main »)."""
    import banc_naturel as B
    tete, _, reste = texte.partition(':')
    conf = {k.strip(): B._valeur(v.strip()) for k, v in (x.split('=', 1) for x in reste.split(';') if x)}
    nom, _, b = tete.partition('@')
    if nom == 'main':
        conf['main'] = True
    conf['_brut'] = b or ('ref' if nom == 'main' else nom)
    return texte, conf


def main(argv):
    import banc_naturel as B
    opts = dict(a[2:].split('=', 1) if '=' in a else (a[2:], True) for a in argv[1:] if a.startswith('--'))
    pos = [a for a in argv[1:] if not a.startswith('--')]
    jeu = opts.get('jeu', 'reglage')
    if pos[0] == 'brut':
        brut(pos[1], jeu, B.lit_reglages(opts.get('reglages', '')))
    elif pos[0] == 'note':
        note(opts['base'], jeu, [_conf(c) for c in pos[1:]])
    else:
        print(__doc__)


if __name__ == '__main__':
    main(sys.argv)
