"""Banc du chantier voix 1 : courbe de hauteur faite main (chant.f0_courbe) ou prédite par le modèle de la voix
(moteur/hauteur.py, p['hauteur'] = 'modele').

Les chants viennent des PDF numériques bien lus de la base (comme controle_chant.py et banc_synthese.py). Chaque
ligne est rendue sur ses EXTRAIT premières secondes, comme dans l'appli (Banque par défaut, cache de phrases par
voix), et l'on garde le son (16 kHz) et la courbe de f0 envoyée au vocodeur.

Mesures, note par note (notes d'au moins 0,3 s pour la forme de la courbe) :
  - justesse : controle_chant.controle_ligne (médiane chantée à 50 cents de la note) ; écart médian chanté (YIN)
    à la note, en cents, et part des notes à 20 cents ;
  - forme de la courbe dessinée : variabilité dans le cœur de la note (écart type, cents), arrivée sur la note
    (temps après le début de la note où la courbe entre à 50 cents), dépassement ou préparation aux transitions ;
  - variabilité chantée (YIN) dans le cœur des notes, et sa part « lente » (sous 3 Hz) et vibrato (4 à 8 Hz) ;
  - coût : secondes de calcul par seconde chantée, dont le modèle de hauteur.

Usage (depuis la racine) :
  python -X utf8 essais/banc_hauteur.py prepare N [M] [graine]    N chants du réglage (M du contrôle) : lecture
  essais\\arm64.cmd -X utf8 essais/banc_hauteur.py rend NOM [jeu] [processus] [cle=val ...]
        rend toutes les lignes des chants préparés avec p complété de cle=val (ex. hauteur=modele expr=0.8) ;
        en ARM64 natif (sans scipy) ; NOM nomme la configuration
  python -X utf8 essais/banc_hauteur.py mesure NOM [jeu]       mesures (x64 : scipy)
  python -X utf8 essais/banc_hauteur.py compare NOM1 NOM2 [jeu]
Tout va dans livraisons/voix-naturelle/hauteur/ (hors git).
"""
import hashlib
import json
import os
import pickle
import random
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, 'appli')
sys.path.insert(0, 'essais')
from moteur import chant  # noqa: E402

LIV = Path('livraisons/voix-naturelle/hauteur')
CHANTS = LIV / 'chants'
RENDUS = LIV / 'rendus'
EXTRAIT = 30.0
NOTE_MIN = 0.3  # s : notes dont on mesure la forme


def ident(f):
    return hashlib.sha1(f.encode('utf-8')).hexdigest()[:10]


def extrait(evts, tmap, fin):
    """Évènements de la ligne jusqu'à « fin » secondes (les notes qui commencent après sont coupées)."""
    return [e for e in evts if tmap(e['t']) < fin]


# --- préparation (x64) ----------------------------------------------------------------------------

def prepare(n_reg, n_ctl, graine):
    from moteur import projet
    import jeux
    ev = json.load(open('essais/eval_vect.json', encoding='utf-8'))
    bons = sorted(x['f'] for x in ev if (x.get('fiab') or 0) >= 0.98 and x.get('paroles'))
    random.Random(graine).shuffle(bons)
    projet.RACINE = (LIV / 'projets').resolve()
    projet.RACINE.mkdir(parents=True, exist_ok=True)
    CHANTS.mkdir(parents=True, exist_ok=True)
    pris = {'reglage': [], 'controle': []}
    for f in sorted(CHANTS.glob('*.pkl')):
        d = pickle.loads(f.read_bytes())
        pris[d['jeu']].append(d['f'])
    voulu = {'reglage': n_reg, 'controle': n_ctl}
    for f in bons:
        j = jeux.jeu(f)
        if len(pris[j]) >= voulu[j] or f in pris[j]:
            continue
        try:
            P = projet.Projet.creer(Path(f).name, Path(f).read_bytes())
            P.lire()
            if P.etat.get('statut') != 'pret':
                continue
            tmap, taches = P.taches(1.0)
        except Exception as e:  # noqa: BLE001
            print(Path(f).name, 'ERREUR', e, flush=True)
            continue
        if not taches:
            continue
        debut = min(tmap(e['t']) for t in taches for e in t['evts'] if e['pitch'] is not None)
        for t in taches:
            t['evts'] = extrait(t['evts'], tmap, debut + EXTRAIT)
        d = {'f': f, 'jeu': j, 'id': ident(f), 'tmap': tmap, 'taches': taches}
        (CHANTS / f"{d['id']}.pkl").write_bytes(pickle.dumps(d))
        pris[j].append(f)
        print(j, len(pris[j]), Path(f).name, len(taches), 'lignes', flush=True)


def chants(jeu):
    out = []
    for f in sorted(CHANTS.glob('*.pkl')):
        d = pickle.loads(f.read_bytes())
        if d['jeu'] == jeu:
            out.append(d)
    return out


# --- rendu (ARM64 natif) --------------------------------------------------------------------------

class Espion:
    """Garde la f0 envoyée au vocodeur pour chaque appel (même méthode run que la session)."""

    def __init__(self, s):
        self.s, self.f0 = s, []

    def __getattr__(self, nom):
        return getattr(self.s, nom)

    def run(self, noms, feed, options=None):
        self.f0.append(np.asarray(feed['f0'][0], np.float32).copy())
        return self.s.run(noms, feed, options)


def _rend(job):
    from moteur import hauteur
    os.environ.setdefault('OMP_NUM_THREADS', '1')
    d, banque, style, noms, extra, sortie = job
    bank = chant.Banque(banque, style, 1)
    esp = Espion(bank.vocoder)
    bank.vocoder = esp
    t_mod = [0.0]
    pred = hauteur.predit

    def chrono(*a, **k):
        t = time.perf_counter()
        r = pred(*a, **k)
        t_mod[0] += time.perf_counter() - t
        return r
    hauteur.predit = chrono
    tmap = d['tmap']
    cache, courbes = {}, {}
    res = {}
    for x in d['taches']:
        if x['nom'] not in noms:
            continue
        p = dict(x['p'], **extra)
        t = time.perf_counter()
        for key, gap, ph in chant.phrases_ligne(x['evts'], x['syl'], tmap, p):
            if key not in cache:
                esp.f0 = []
                cache[key] = chant.rend_phrase(bank, ph, gap, p)
                courbes[key] = (cache[key][0], esp.f0[0])
        cles = [k for k, _, _ in chant.phrases_ligne(x['evts'], x['syl'], tmap, p)]
        audio = chant.assemble(cache, cles, tmap)
        duree = time.perf_counter() - t
        # f0 dessinée de la ligne, sur la grille des trames (NaN hors phrases)
        n = int(tmap.total * chant.FPS) + 1
        f0 = np.full(n, np.nan, np.float32)
        for k in cles:
            t0, c = courbes[k]
            a = int(round(t0 * chant.FPS))
            lo, hi = max(0, a), min(n, a + len(c))
            if hi > lo:
                f0[lo:hi] = c[lo - a:hi - a]
        # 16 kHz par décimation simple après moyenne (scipy absent en ARM64) : la mesure rééchantillonne
        a16 = np.interp(np.arange(int(len(audio) * 16000 / chant.SR)) * chant.SR / 16000, np.arange(len(audio)),
                        audio)
        cle = f"{d['id']}_{x['nom']}".replace('/', '_').replace(' ', '_')
        np.save(sortie / f'{cle}.son.npy', (np.clip(a16, -1, 1) * 32767).astype(np.int16))
        np.save(sortie / f'{cle}.f0.npy', f0)
        chante = sum(e['dur'] for e in x['evts'] if e['pitch'] is not None)
        res[x['nom']] = {'cle': cle, 'calcul': duree, 'chante_noires': float(chante)}
    res['_modele_hauteur'] = t_mod[0]
    return d['id'], banque, style, res


def rend(nom, jeu, processus, extra):
    sortie = RENDUS / nom
    sortie.mkdir(parents=True, exist_ok=True)
    jobs = []
    for d in chants(jeu):
        groupes = {}
        for x in d['taches']:
            groupes.setdefault((x['banque'], x['style']), []).append(x['nom'])
        for (b, s), noms in groupes.items():
            jobs.append((d, b, s, noms, extra, sortie))
    jobs.sort(key=lambda j: -sum(len(x['evts']) for x in j[0]['taches'] if x['nom'] in j[3]))
    t = time.time()
    out = {}
    with ProcessPoolExecutor(processus) as ex:
        for i, (cid, b, s, res) in enumerate(ex.map(_rend, jobs)):
            out.setdefault(cid, {}).update({k: v for k, v in res.items() if k != '_modele_hauteur'})
            out[cid].setdefault('_modele_hauteur', 0.0)
            out[cid]['_modele_hauteur'] += res['_modele_hauteur']
            print(f'{i + 1}/{len(jobs)} {cid} {b}/{s} {time.time() - t:.0f} s', flush=True)
    (sortie / f'rendu_{jeu}.json').write_text(json.dumps({'extra': extra, 'mur': time.time() - t, 'chants': out},
                                                         indent=1), encoding='utf-8')
    print(f'fini en {time.time() - t:.0f} s', flush=True)


# --- prédictions brutes et réglage hors ligne de garde_justesse ------------------------------------

def _brut(job):
    """Prédictions brutes du modèle de hauteur pour chaque phrase (sans acoustique ni vocodeur)."""
    from moteur import hauteur
    d, banque, style, noms, extra = job
    bank = chant.Banque(banque, style, 1)
    mh = hauteur.modele(banque, style, 1)
    out, vus = [], set()
    for x in d['taches']:
        if x['nom'] not in noms:
            continue
        p = dict(x['p'], **extra)
        for key, gap, notes in chant.phrases_ligne(x['evts'], x['syl'], d['tmap'], p):
            if key in vus:
                continue
            vus.add(key)
            seq = chant.plan_phonemes(notes, gap, p.get('respirations', True))
            t0 = seq[0][1] - 0.25
            seq = [('SP', t0, seq[0][1])] + seq + [('SP', seq[-1][2], seq[-1][2] + 0.2)]
            bounds = [round((s - t0) * chant.FPS) for _, s, _ in seq] + [round((seq[-1][2] - t0) * chant.FPS)]
            durs = [max(1, bounds[i + 1] - bounds[i]) for i in range(len(seq))]
            tok = [bank.token(ph) for ph, _, _ in seq]
            pred = hauteur.predit(mh, [a for a, _ in tok], [b for _, b in tok], durs, notes, t0,
                                  p.get('expr', hauteur.EXPR), int(p.get('passes_hauteur', hauteur.PASSES)))
            out.append({'chant': d['id'], 'banque': banque, 'notes': [dict(n, ph=None) for n in notes], 't0': t0,
                        'pred': pred.astype(np.float32)})
    return out


def brut(nom, jeu, processus, extra):
    jobs = []
    for d in chants(jeu):
        groupes = {}
        for x in d['taches']:
            groupes.setdefault((x['banque'], x['style']), []).append(x['nom'])
        for (b, s), noms in groupes.items():
            jobs.append((d, b, s, noms, extra))
    t = time.time()
    out = []
    with ProcessPoolExecutor(processus) as ex:
        for r in ex.map(_brut, jobs):
            out += r
    (LIV / 'bruts').mkdir(parents=True, exist_ok=True)
    (LIV / 'bruts' / f'{nom}_{jeu}.pkl').write_bytes(pickle.dumps(out))
    print(f'{len(out)} phrases en {time.time() - t:.0f} s', flush=True)


def dessin(nom, jeu, reglages):
    """garde_justesse rejouée sur les prédictions brutes ; mesures de la courbe dessinée, dont la médiane sur la
    fenêtre de controle_chant (approximation de la justesse chantée)."""
    from moteur import hauteur
    for k, v in reglages.items():
        setattr(hauteur, k, v)
    ph = pickle.loads((LIV / 'bruts' / f'{nom}_{jeu}.pkl').read_bytes())
    st = {'ecart_cc': [], 'ecart_cc_breves': [], 'sd': [], 'sd_longues': [], 'pas': [], 'max': [], 'brut_cc': []}
    for x in ph:
        notes, t0 = x['notes'], x['t0']
        y = hauteur.garde_justesse(x['pred'].astype(np.float64), notes, t0)
        tt = t0 + np.arange(len(y)) / chant.FPS
        for nt in notes:
            d = nt['t1'] - nt['t0']
            a, b = nt['t0'] + min(0.08, 0.3 * d), nt['t1'] - min(0.05, 0.15 * d)
            m = (tt >= a) & (tt < b)
            if m.sum() < 2:
                continue
            e = 100 * (np.median(y[m]) - nt['midi'])
            st['ecart_cc'].append(abs(e))
            st['brut_cc'].append(abs(100 * (np.median(x['pred'][m]) - nt['midi'])))
            if d < 0.35:
                st['ecart_cc_breves'].append(abs(e))
            c = y[m] - nt['midi']
            st['max'].append(100 * np.max(np.abs(c)))
            if d >= NOTE_MIN:
                st['sd'].append(100 * np.std(c))
                st['pas'].append(100 * np.mean(np.abs(np.diff(c))))
                if d >= 1.0:
                    st['sd_longues'].append(100 * np.std(c))
    r = {'notes': len(st['ecart_cc']),
         'cc_sup_25': float(np.mean(np.array(st['ecart_cc']) > 25)),
         'cc_sup_25_brut': float(np.mean(np.array(st['brut_cc']) > 25)),
         'cc_p99': _q(st['ecart_cc'], 99), 'cc_max': _q(st['ecart_cc'], 100),
         'cc_breves_p99': _q(st['ecart_cc_breves'], 99),
         'sd_med': _q(st['sd'], 50), 'sd_longues_med': _q(st['sd_longues'], 50), 'pas_med': _q(st['pas'], 50),
         'max_p90': _q(st['max'], 90)}
    print(json.dumps(reglages), json.dumps({k: round(v, 3) for k, v in r.items()}), flush=True)
    return r


# --- mesures (x64) --------------------------------------------------------------------------------

def _midi(hz):
    with np.errstate(divide='ignore', invalid='ignore'):
        return 69 + 12 * np.log2(np.asarray(hz, np.float64) / 440.0)


def mesure_ligne(x, tmap, son16, f0):
    from scipy.signal import resample_poly
    import controle_chant as CC
    audio = resample_poly(son16.astype(np.float64) / 32767, 441, 160)
    j = CC.controle_ligne(audio, x['evts'], tmap, x['p']['transpose'])
    t, yin = CC.hauteurs(audio)
    m = _midi(f0)
    notes = [(tmap(e['t']), tmap(e['t'] + e['dur']), e['pitch'] + x['p']['transpose'])
             for e in x['evts'] if e['pitch'] is not None]
    out = {'justes': j['justes'], 'jugees': j['jugees'], 'defauts': [d['type'] for d in j['defauts']],
           'notes': []}
    for k, (t0, t1, h) in enumerate(notes):
        d = t1 - t0
        r = {'h': h, 'd': round(d, 3)}
        # chanté : cœur comme controle_chant
        a, b = t0 + min(0.08, 0.3 * d), t1 - min(0.05, 0.15 * d)
        fr = yin[(t >= a) & (t < b)]
        if b - a >= 0.04 and len(fr) and np.mean(~np.isnan(fr)) >= 0.25:
            r['ecart_chante'] = float(100 * (np.nanmedian(fr) - h))
            if d >= NOTE_MIN:
                fv = fr[~np.isnan(fr)]
                r['sd_chante'] = float(100 * np.std(fv - np.median(fv)))
        # dessiné
        ia, ib = int(np.ceil(t0 * chant.FPS)), int(t1 * chant.FPS)
        seg = m[ia:ib]
        if d >= NOTE_MIN and len(seg) and not np.isnan(seg).any():
            c = seg[int(0.1 * chant.FPS):len(seg) - int(0.06 * chant.FPS)]
            if len(c) > 2:
                r['ecart_dessin'] = float(100 * (np.median(c) - h))
                r['sd_dessin'] = float(100 * np.std(c - np.median(c)))
                r['max_dessin'] = float(100 * np.max(np.abs(c - h)))
                r['pas_dessin'] = float(100 * np.mean(np.abs(np.diff(c))))  # mouvement moyen par trame (cents)
            dedans = np.abs(seg - h) <= 0.5
            if k > 0 and notes[k - 1][2] != h and abs(notes[k - 1][1] - t0) < 0.02:
                r['arrivee'] = float(np.argmax(dedans) / chant.FPS) if dedans.any() else d
                hp = notes[k - 1][2]
                debut = m[max(0, ia - int(0.15 * chant.FPS)):ia + int(0.15 * chant.FPS)]
                if len(debut) and not np.isnan(debut).any():
                    sens = np.sign(h - hp)
                    r['depasse'] = float(100 * max(0.0, np.max(sens * (debut - h))))
                    r['saut'] = int(h - hp)
        out['notes'].append(r)
    return out


def _mesure(job):
    d, nom, chemin = job
    res = {}
    for x in d['taches']:
        cle = f"{d['id']}_{x['nom']}".replace('/', '_').replace(' ', '_')
        s = Path(chemin) / f'{cle}.son.npy'
        if s.exists():
            res[x['nom']] = mesure_ligne(x, d['tmap'], np.load(s), np.load(Path(chemin) / f'{cle}.f0.npy'))
    return d['id'], res


def mesure(nom, jeu, processus=8):
    chemin = RENDUS / nom
    jobs = [(d, nom, str(chemin)) for d in chants(jeu)]
    out = {}
    with ProcessPoolExecutor(processus) as ex:
        for cid, res in ex.map(_mesure, jobs):
            out[cid] = res
    (chemin / f'mesure_{jeu}.json').write_text(json.dumps(out), encoding='utf-8')
    resume(nom, jeu, out)


def _q(v, q):
    return float(np.percentile(v, q)) if len(v) else float('nan')


def resume(nom, jeu, out=None):
    chemin = RENDUS / nom
    if out is None:
        out = json.loads((chemin / f'mesure_{jeu}.json').read_text(encoding='utf-8'))
    notes = [n for c in out.values() for li in c.values() for n in li['notes']]
    justes = sum(li['justes'] for c in out.values() for li in c.values())
    jugees = sum(li['jugees'] for c in out.values() for li in c.values())
    defauts = {}
    for c in out.values():
        for li in c.values():
            for t in li['defauts']:
                defauts[t] = defauts.get(t, 0) + 1

    def col(k, filtre=lambda n: True):
        return np.array([n[k] for n in notes if k in n and filtre(n)])
    ec = np.abs(col('ecart_chante'))
    r = {
        'justes': justes, 'jugees': jugees, 'part_juste': round(justes / max(1, jugees), 5), 'defauts': defauts,
        'ecart_chante_med': _q(ec, 50), 'ecart_chante_p90': _q(ec, 90), 'a_20_cents': float(np.mean(ec <= 20)),
        'ecart_chante_grave': _q(np.abs(col('ecart_chante', lambda n: n['h'] < 42)), 50),
        'sd_chante_med': _q(col('sd_chante'), 50),
        'sd_chante_longues': _q(col('sd_chante', lambda n: n['d'] >= 1.0), 50),
        'ecart_dessin_max': _q(np.abs(col('ecart_dessin')), 100),
        'sd_dessin_med': _q(col('sd_dessin'), 50), 'sd_dessin_longues': _q(col('sd_dessin', lambda n: n['d'] >= 1.0),
                                                                           50),
        'max_dessin_p90': _q(col('max_dessin'), 90), 'pas_dessin_med': _q(col('pas_dessin'), 50),
        'arrivee_med': _q(col('arrivee'), 50), 'arrivee_p90': _q(col('arrivee'), 90),
        'arrivee_saut_grand': _q(col('arrivee', lambda n: abs(n.get('saut', 0)) >= 5), 50),
        'depasse_med': _q(col('depasse'), 50), 'depasse_p90': _q(col('depasse'), 90),
        'notes': len(notes),
    }
    rendu = chemin / f'rendu_{jeu}.json'
    if rendu.exists():
        R = json.loads(rendu.read_text(encoding='utf-8'))
        calc = sum(v['calcul'] for c in R['chants'].values() for k, v in c.items() if k != '_modele_hauteur')
        mod = sum(c.get('_modele_hauteur', 0.0) for c in R['chants'].values())
        r['calcul_s'] = round(calc, 1)
        r['modele_hauteur_s'] = round(mod, 1)
        r['part_modele'] = round(mod / max(calc, 1e-9), 4)
        r['mur_s'] = round(R['mur'], 1)
    (chemin / f'resume_{jeu}.json').write_text(json.dumps(r, indent=1, ensure_ascii=False), encoding='utf-8')
    print(nom, jeu, json.dumps(r, ensure_ascii=False, indent=1), flush=True)
    return r


def compare(a, b, jeu):
    ra, rb = resume(a, jeu), resume(b, jeu)
    print(f'{"":24s} {a:>14s} {b:>14s}')
    for k in ra:
        if isinstance(ra[k], (int, float)):
            print(f'{k:24s} {ra[k]:14.4f} {rb.get(k, float("nan")):14.4f}')
    print('défauts', ra['defauts'], rb['defauts'])


if __name__ == '__main__':
    a = sys.argv[1:]
    if a[0] == 'prepare':
        prepare(int(a[1]), int(a[2]) if len(a) > 2 else 0, int(a[3]) if len(a) > 3 else 1)
    elif a[0] == 'rend':
        pos = [x for x in a[1:] if '=' not in x]
        extra = {}
        for x in a[1:]:
            if '=' in x:
                k, v = x.split('=', 1)
                try:
                    v = float(v)
                except ValueError:
                    pass
                extra[k] = v
        rend(pos[0], pos[1] if len(pos) > 1 else 'reglage', int(pos[2]) if len(pos) > 2 else 12, extra)
    elif a[0] in ('brut', 'dessin'):
        pos = [x for x in a[1:] if '=' not in x]
        extra = {}
        for x in a[1:]:
            if '=' in x:
                k, v = x.split('=', 1)
                try:
                    v = float(v)
                except ValueError:
                    pass
                extra[k] = v
        if a[0] == 'brut':
            brut(pos[0], pos[1] if len(pos) > 1 else 'reglage', int(pos[2]) if len(pos) > 2 else 12, extra)
        else:
            dessin(pos[0], pos[1] if len(pos) > 1 else 'reglage', extra)
    elif a[0] == 'mesure':
        mesure(a[1], a[2] if len(a) > 2 else 'reglage')
    elif a[0] == 'resume':
        resume(a[1], a[2] if len(a) > 2 else 'reglage')
    elif a[0] == 'compare':
        compare(a[1], a[2], a[3] if len(a) > 3 else 'reglage')
