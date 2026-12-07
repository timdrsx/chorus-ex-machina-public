"""Données d'entraînement du lecteur de scans : portées découpées dans de faux scans de nos PDF, avec leur vérité au
format des jetons de homr.

Source : les PDF du jeu de **réglage** que le lecteur vectoriel lit à 100 % (essais/eval_vect.json : fiab == 1,
perdues == 0, hors_chiffrage == 0). Le contrôle n'y entre jamais (vérifié par programme). Les chants des 30 premiers
rangs du banc de faux scans (essais/banc_scans.json, la partie « réglage » d'eval_arbitre.py) sont tenus à l'écart
de l'entraînement : ils servent à la validation pendant l'entraînement et à la mesure sur le réglage.

Chaque page est rendue plusieurs fois (variantes), chacune à une résolution et avec un profil d'abîmage tirés au sort
(entrainement/degradations.py) ; chaque portée est découpée comme homr le fait avant sa reconnaissance (4 interlignes
au-dessus et au-dessous, sans empiéter sur les portées voisines, 2 interlignes de part et d'autre), avec un peu de
jeu sur les bords. Vérité : entrainement/jetons.py.

Usage : python -X utf8 entrainement/donnees.py [variantes] [travailleurs] [--verifie] [--accolades]
  sorties dans livraisons/01/donnees : img/*.png, tok/*.tokens, index_entrainement.txt, index_validation.txt
  (lignes « image,jetons » comme les index de homr), chants.json (chants utilisés), meta.jsonl.
  --verifie : dessine la vérité (têtes de notes) sur quelques portées dans livraisons/01/donnees/verif.
  --jetons-seuls : réécrit seulement les vérités des portées déjà découpées (après un changement de jetons.py).
  --accolades : paires de portées (clé de sol au-dessus d'une clé de fa) lues ensemble, comme homr lit les deux
  portées d'une accolade (SATB sur deux portées, piano) : index_*_accolades.txt, meta_accolades.jsonl. homr 465
  lit ainsi la plupart de nos systèmes SATB sur deux portées ; sans ces exemples l'affinage n'y sert à rien.
"""
import hashlib
import json
import os
import sys
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from fractions import Fraction as F
from pathlib import Path, PureWindowsPath

import cv2
import numpy as np
import pymupdf

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(RACINE / 'essais'))
sys.path.insert(0, str(ICI))
import degradations as D  # noqa: E402
import jetons as J  # noqa: E402
import jeux  # noqa: E402
from moteur import texte_pdf, vectoriel  # noqa: E402

for _var in ('TMP', 'TEMP'):  # rien sur le disque C
    os.environ[_var] = str(next((p for p in RACINE.parents if p.name == 'Chorus ex machina'), RACINE.parent) / 'tmp')
SORTIE = RACINE / 'livraisons' / '01' / 'donnees'
GRAINE = 2026
TENUS_A_L_ECART = 30  # rangs du banc de faux scans servant de réglage à eval_arbitre.py


def chant(f):
    return str(PureWindowsPath(f).parent)


def pdf_lus_a_100(jeu='reglage'):
    ev = json.load(open(RACINE / 'essais' / 'eval_vect.json', encoding='utf-8'))
    return sorted(e['f'] for e in ev if e['jeu'] == jeu and e['fiab'] == 1.0 and e['perdues'] == 0
                  and e['hors_chiffrage'] == 0)


def partage():
    """(entraînement, validation) : PDF du réglage lus à 100 %, la validation étant les chants des premiers rangs du
    banc de faux scans. Refuse tout PDF du contrôle."""
    tous = pdf_lus_a_100('reglage')
    banc = json.load(open(RACINE / 'essais' / 'banc_scans.json', encoding='utf-8'))
    ecart = {chant(r['f']) for r in banc[:TENUS_A_L_ECART]}
    ent = [f for f in tous if chant(f) not in ecart]
    val = [f for f in tous if chant(f) in ecart]
    fuite = [f for f in ent + val if jeux.controle(f)]
    if fuite:
        raise SystemExit(f'PDF du contrôle dans les données : {fuite}')
    return ent, val


# --- vérité par système ---------------------------------------------------------------------------

def lit_systemes(f):
    """Lecture vectorielle du PDF, avec la géométrie de chaque système (pages, portées, clés, armures, chiffrages
    imprimés) relevée au passage dans vectoriel._systeme."""
    systemes = []
    orig = vectoriel._systeme

    def espion(pno, sst, idx, gl, verts, polys, courbes, syl, taille_tetes, parties, mesures, qdebut, chiffrage,
               cles_courantes, armures, *reste):
        n0 = len(mesures)
        r = orig(pno, sst, idx, gl, verts, polys, courbes, syl, taille_tetes, parties, mesures, qdebut, chiffrage,
                 cles_courantes, armures, *reste)
        if r is not None:
            chif = [(g.x, g.y) for g in gl if g.c in vectoriel.CHIFFRES or g.c in (vectoriel.C_BARRE, vectoriel.C_PLEIN)]
            systemes.append({
                'page': pno, 'mesures': [m['n'] for m in mesures[n0:]], 'parties': list(idx), 'chif': chif,
                'portees': [{'top': st.top,
                             'bottom': st.bottom, 'x0': st.x0, 'x1': st.x1, 'sp': st.sp} for st in sst],
                'cles': [cles_courantes.get(p, ('G', 2, 0)) for p in idx],
                'armures': [sum(armures.get(p, {}).values()) for p in idx]})
        return r

    vectoriel._systeme = espion
    try:
        r = vectoriel.lit(f)
    finally:
        vectoriel._systeme = orig
    return r, systemes


def mesures_portee(r, s, k):
    """Mesures de la portée k du système s pour jetons.py, ou None si la lecture y est douteuse."""
    p = s['parties'][k]
    st = s['portees'][k]
    sp = st['sp']
    mes = {m['n']: m for m in r['mesures']}
    notes = [n for n in r['parties'][p]['notes'] if n['mesure'] in s['mesures'] and n.get('_k') == k]
    sil = [x for x in r['parties'][p]['silences'] if x['mesure'] in s['mesures'] and x.get('_k') == k]
    if not notes or any(n.get('_recit') for n in notes):
        return None
    if any(a.get('portee') == p and a.get('mesure') in {str(n) for n in s['mesures']} for a in r['alertes']):
        return None
    sortie = []
    for n_m in s['mesures']:
        m = mes[n_m]
        d0 = F(m['debut'])
        nm = [dict(n, on=F(n['t']) - d0) for n in notes if n['mesure'] == n_m]
        sm = [dict(x, on=F(x['t']) - d0) for x in sil if x['mesure'] == n_m]
        a, _b = m['x']
        debut = min([n['_x'] for n in nm] + [x['_x'] for x in sm] + [m['x'][1]])
        imprime = any(a - sp <= x < debut and st['top'] - 0.5 * sp < y < st['bottom'] + 0.5 * sp for x, y in s['chif'])
        sortie.append({'duree': F(m['duree']), 'chiffrage': tuple(m['ts']) if imprime else None, 'notes': nm,
                       'silences': sm})
    return sortie


def verite_portee(r, s, k):
    """Jetons de la portée k du système s, ou None si elle sort de ce que l'on sait écrire."""
    sortie = mesures_portee(r, s, k)
    try:
        return J.portee(s['cles'][k], s['armures'][k], sortie) if sortie else None
    except J.Inexprimable:
        return None


def verite_accolade(r, s, k):
    """Jetons des portées k et k + 1 lues ensemble (accolade, « grand staff » de homr), ou None. Seulement une
    portée en clé de sol (ou d'ut) au-dessus d'une portée en clé de fa : SATB sur deux portées, piano."""
    if k + 1 >= len(s['portees']) or s['cles'][k][0] == 'F' or s['cles'][k + 1][0] != 'F':
        return None
    haut, bas = mesures_portee(r, s, k), mesures_portee(r, s, k + 1)
    if not haut or not bas:
        return None
    try:
        return J.accolade(s['cles'][k:k + 2], s['armures'][k:k + 2], (haut, bas))
    except J.Inexprimable:
        return None


# --- images ---------------------------------------------------------------------------------------

def region(st, voisines, s, jeu_bords):
    """Cadre de la portée en pixels, comme homr (staff_parsing._calculate_region), bords un peu décalés."""
    sp = st['sp']
    dessus = max([v['bottom'] for v in voisines if v['bottom'] < st['top']], default=-1e9)
    dessous = min([v['top'] for v in voisines if v['top'] > st['bottom']], default=1e9)
    x0, x1 = st['x0'] - 2 * sp, st['x1'] + 2 * sp
    y0, y1 = max(st['top'] - 4 * sp, dessus), min(st['bottom'] + 4 * sp, dessous)
    j = jeu_bords * sp
    return [v * s / 72 for v in (x0 + j[0], y0 + j[1], x1 + j[2], y1 + j[3])]


def cadre_accolade(s, k):
    """Cadre commun des portées k et k + 1, comme homr fusionne les deux portées d'une accolade (Staff.merge)."""
    h, b = s['portees'][k], s['portees'][k + 1]
    return {'top': h['top'], 'bottom': b['bottom'], 'x0': min(h['x0'], b['x0']), 'x1': max(h['x1'], b['x1']),
            'sp': (h['sp'] + b['sp']) / 2}


def un_pdf(f, variantes, graine, verifie=False, accolades=False):
    """Toutes les portées utilisables d'un PDF (ou, avec accolades, les paires de portées lues ensemble), en
    « variantes » tirages chacune. Renvoie les lignes de méta."""
    r, systemes = lit_systemes(f)
    if r is None:
        return []
    cle = hashlib.md5(f.encode('utf-8')).hexdigest()[:10]
    rng0 = np.random.default_rng([graine, int(cle, 16)])
    doc = pymupdf.open(f)
    meta = []
    par_page = {}
    for i, s in enumerate(systemes):
        par_page.setdefault(s['page'], []).append((i, s))
    for pno, liste in par_page.items():
        if accolades:
            unites = [(i, s, (k, k + 1), verite_accolade(r, s, k), cadre_accolade(s, k), f'a{k}')
                      for i, s in liste for k in range(len(s['portees']) - 1)]
        else:
            unites = [(i, s, (k,), verite_portee(r, s, k), s['portees'][k], f'k{k}')
                      for i, s in liste for k in range(len(s['portees']))]
        unites = [u for u in unites if u[3]]
        if not unites:
            continue
        voisines = [st for _, s in liste for st in s['portees']]
        for v in range(variantes):
            rng = np.random.default_rng(rng0.integers(1 << 62))
            dpi = D.tire_dpi(rng)
            profil = str(rng.choice(D.PROFILS, p=D.POIDS_PROFILS))
            pix = doc[pno].get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
            a = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
            sp_px = float(np.median([st['sp'] for st in voisines])) * dpi / 72
            a = D.page(a, rng, profil, sp_px)
            for i, s, ks, lignes, st, suffixe in unites:
                x0, y0, x1, y1 = region(st, voisines, dpi, rng.uniform(-0.4, 0.4, 4))
                marge = 2 * st['sp'] * dpi / 72
                X0, Y0 = int(max(0, x0 - marge)), int(max(0, y0 - marge))
                X1, Y1 = int(min(a.shape[1], x1 + marge)), int(min(a.shape[0], y1 + marge))
                im = D.geometrie(a[Y0:Y1, X0:X1].copy(), rng, profil, st['sp'] * dpi / 72)
                cx0, cy0 = int(max(0, x0) - X0), int(max(0, y0) - Y0)
                im = im[cy0:cy0 + int(y1 - max(0, y0)), cx0:cx0 + int(x1 - max(0, x0))]
                im = D.finition(im, rng, profil)
                nom = f'{cle}_p{pno + 1}_v{v}_s{i}_{suffixe}'
                cv2.imencode('.png', im)[1].tofile(str(SORTIE / 'img' / f'{nom}.png'))
                (SORTIE / 'tok' / f'{nom}.tokens').write_text('\n'.join(lignes), encoding='utf-8', newline='\n')
                meta.append({'nom': nom, 'f': f, 'page': pno + 1, 'systeme': i, 'portee': ks[0],
                             'accolade': len(ks) == 2, 'dpi': dpi, 'profil': profil,
                             'partie': ' + '.join(r['parties'][s['parties'][k]]['nom'] for k in ks)})
                if verifie and v == 0 and i == liste[0][0]:  # premier système de chaque page
                    dessine(im, r, s, ks, dpi, (X0 + cx0, Y0 + cy0), nom)
    return meta


def dessine(im, r, s, ks, dpi, origine, nom):
    """La vérité redessinée sur la portée : un rond par tête (vert voix principale, rouge seconde voix)."""
    c = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
    for k in ks:
        p = s['parties'][k]
        for n in r['parties'][p]['notes']:
            if n['mesure'] in s['mesures'] and n.get('_k') == k:
                x, y = n['_x'] * dpi / 72 - origine[0], n['_y'] * dpi / 72 - origine[1]
                cv2.circle(c, (int(x), int(y)), max(3, int(s['portees'][k]['sp'] * dpi / 72 / 2)),
                           (0, 160, 0) if n['voix'] == '1' else (0, 0, 220), 1)
    (SORTIE / 'verif').mkdir(exist_ok=True)
    cv2.imencode('.png', c)[1].tofile(str(SORTIE / 'verif' / f'{nom}.png'))


def rejetons(f, metas):
    """Réécrit les vérités (tok/*.tokens) des portées déjà découpées d'un PDF, sans refaire les images (les jetons ne
    dépendent que de la lecture vectorielle). Renvoie (réécrites, changées, devenues inexprimables)."""
    r, systemes = lit_systemes(f)
    n = changees = perdues = 0
    for m in metas:
        s = systemes[m['systeme']]
        lignes = (verite_accolade if m.get('accolade') else verite_portee)(r, s, m['portee'])
        tok = SORTIE / 'tok' / f"{m['nom']}.tokens"
        if lignes is None:
            perdues += 1
            continue
        texte = '\n'.join(lignes)
        changees += tok.read_text(encoding='utf-8') != texte
        tok.write_text(texte, encoding='utf-8', newline='\n')
        n += 1
    return n, changees, perdues


def _rejetons(f, metas):
    try:
        return f, rejetons(f, metas), None
    except Exception as e:  # noqa: BLE001
        return f, (0, 0, 0), f'{type(e).__name__}: {e}'


def _travail(f, variantes, graine, verifie, accolades):
    try:
        return f, un_pdf(f, variantes, graine, verifie, accolades), None
    except Exception as e:  # noqa: BLE001
        return f, [], f'{type(e).__name__}: {e}\n{traceback.format_exc()}'


if __name__ == '__main__':
    os.chdir(RACINE)  # chemins des PDF relatifs à la racine du projet (eval_vect.json)
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    variantes = int(args[0]) if args else 4
    travailleurs = int(args[1]) if len(args) > 1 else 3
    verifie = '--verifie' in sys.argv
    accolades = '--accolades' in sys.argv
    suffixe = '_accolades' if accolades else ''
    ent, val = partage()
    if '--jetons-seuls' in sys.argv:
        par_pdf = {}
        for nom in ('meta.jsonl', 'meta_accolades.jsonl'):
            for li in (SORTIE / nom).read_text(encoding='utf-8').splitlines():
                m = json.loads(li)
                par_pdf.setdefault(m['f'], []).append(m)
        bilan = [0, 0, 0]
        # un seul processus : la relecture vectorielle est rapide, et un groupe de processus s'est déjà bloqué ici
        # (mode économie : processus mis en pause puis repris)
        for i, (f, ms) in enumerate(par_pdf.items()):
            f, res, err = _rejetons(f, ms)
            if err:
                print(f'ERREUR {f}: {err}', flush=True)
            bilan = [a + b for a, b in zip(bilan, res)]
            print(f'[{i + 1}/{len(par_pdf)}] {Path(f).stem[:40]:40s} {res}', flush=True)
        print(f'vérités réécrites {bilan[0]}, changées {bilan[1]}, devenues inexprimables {bilan[2]}', flush=True)
        sys.exit(0)
    for d in ('img', 'tok'):
        (SORTIE / d).mkdir(parents=True, exist_ok=True)
    (SORTIE / 'chants.json').write_text(json.dumps({'entrainement': ent, 'validation': val}, ensure_ascii=False,
                                                   indent=1), encoding='utf-8')
    print(f'{len(ent)} PDF pour l\'entraînement ({len({chant(f) for f in ent})} chants), {len(val)} pour la '
          f'validation ; aucun du contrôle', flush=True)
    jeu_de = {f: 'entrainement' for f in ent} | {f: 'validation' for f in val}
    index = {'entrainement': [], 'validation': []}
    toutes = []
    with ProcessPoolExecutor(travailleurs) as ex:
        futs = [ex.submit(_travail, f, variantes, GRAINE + accolades, verifie, accolades) for f in ent + val]
        for i, fut in enumerate(as_completed(futs)):
            f, meta, err = fut.result()
            if err:
                print(f'ERREUR {f}: {err}', flush=True)
            for m in meta:
                m['jeu'] = jeu_de[f]
                index[m['jeu']].append(f"{SORTIE / 'img' / (m['nom'] + '.png')},{SORTIE / 'tok' / (m['nom'] + '.tokens')}")
            toutes += meta
            print(f'[{i + 1}/{len(futs)}] {Path(f).stem[:40]:40s} {len(meta)} portées{suffixe}', flush=True)
    for jeu, lignes in index.items():
        (SORTIE / f'index_{jeu}{suffixe}.txt').write_text('\n'.join(sorted(lignes)) + '\n', encoding='utf-8', newline='\n')
    with open(SORTIE / f'meta{suffixe}.jsonl', 'w', encoding='utf-8', newline='\n') as fm:
        for m in toutes:
            fm.write(json.dumps(m, ensure_ascii=False) + '\n')
    print({k: len(v) for k, v in index.items()})
