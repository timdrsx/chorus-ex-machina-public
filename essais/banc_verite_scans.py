"""Banc des vrais scans contre les mesures certifiées du chantier 08 (étape 4) : la lecture du moteur est comparée aux
seules mesures sur lesquelles deux lectures indépendantes de l'image s'accordent.

Usage : python -X utf8 essais/banc_verite_scans.py [porte-b|reglage|controle|tout] [--seul=lucis,soleil] [-j=4]
            [--sortie=<f.json>] [--abime=0.1] [--omr]
        python -X utf8 essais/banc_verite_scans.py compare <avant.json> <apres.json>
  porte-b (par défaut) : les 7 vrais scans du réglage de la porte B (certification refaite depuis le cache, aucun appel).
  reglage, controle : les scans transcrits (livraisons/08/<jeu>/<empreinte>/certifie.json). Contrôle : totaux seulement.
  --omr : lance Audiveris et homr pour les scans dont la lecture n'est pas en cache (~45 s par page) ; sans cette
          option ils sont comptés à part et ne sont pas lus.
  --abime=p : abîme la lecture du moteur (une note sur 1/p changée d'un demi-ton) pour vérifier que le banc le voit.

Mesures rendues, sur les mesures certifiées :
  notes     attaque, durée et hauteur justes ; « hauteurs » : attaque et hauteur seules ; « en trop » : notes du moteur
            absentes de l'image. Une note tenue par-dessus la barre est coupée à la barre des deux côtés.
  paroles   syllabe juste au bon instant sur la bonne portée ; « ailleurs » : au bon instant sur une autre portée.
  octave    notes justes à une octave constante de la portée près, quand les deux lectures étaient d'accord sur l'octave.
BIAIS : une mesure certifiée est plutôt une mesure lisible. Le banc surestime la justesse du moteur ; il sert à comparer
un avant et un après.
"""
import hashlib
import json
import os
import random
import sys
import traceback
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import verite_scans as V

F = V.F
ICI = Path.cwd()
os.environ.setdefault('CHORUS_BANC_OMR', str(V.DONNEES / 'livraisons' / 'G' / 'omr'))
PROJETS_LUS = V.SORTIE / 'projets'
OMR = V.SORTIE / 'omr'  # lectures d'Audiveris et de homr des scans transcrits, par empreinte
TRANCHES = ((150, '150 dpi ou moins'), (250, '151 à 250 dpi'), (10 ** 6, 'plus de 250 dpi'))


# --- mesures certifiées : certifie.json ------------------------------------------------------------------------------

def _texte(x):
    return [str(v) if isinstance(v, F) else v for v in x]


def empreinte(f):
    """Dossier d'un scan transcrit : empreinte de son chemin dans la base (jamais de son contenu)."""
    f = Path(f)
    f = f.relative_to(V.DONNEES) if f.is_relative_to(V.DONNEES) else f
    return hashlib.sha256(f.as_posix().encode('utf-8')).hexdigest()[:16]


def resolution(pdf):
    import pymupdf
    page = pymupdf.open(str(pdf))[0]
    return round(max((i[2] / (page.rect.width / 72) for i in page.get_images()), default=0))


def fiche(scan):
    """Contenu de certifie.json : par page, portée et mesure, ce qui est certifié et la lecture A. La certification porte
    sur la portée entière (toutes ses voix). Les pages sans deux lectures en cache y sont, sans portée."""
    pages = []
    for n, png in enumerate(V.pages_scan(scan), 1):
        (ra, _), (rb, _) = V.lecture_a(png, True), V.lecture_b(png, True)
        portees = []
        for si, k, ms in (V.certifie(ra, rb) if ra and rb else []):
            meme = all(x['B'] is not None for x in ms)
            sure = meme and V.octave_commune([x['A'] for x in ms], [x['B'] for x in ms]) == 0
            portees.append({'systeme': si, 'portee': k, 'octave_sure': sure, 'mesures': [
                {'notes_certifiees': x['notes'], 'paroles_certifiees': x['paroles'], 'lectures': 1 + (x['B'] is not None),
                 'totaux': _texte(x['A']['totaux']), **{q: sorted((_texte(e) for e in x['A'][q]), key=str)
                                                      for q in ('notes', 'liees', 'syl')}} for x in ms]})
        pages.append({'page': n, 'lectures': (ra is not None) + (rb is not None), 'portees': portees})
    scan = Path(scan)
    chemin = scan.relative_to(V.DONNEES) if scan.is_relative_to(V.DONNEES) else scan
    return {'scan': chemin.as_posix(), 'dpi': resolution(scan), 'pages': pages}


def systemes(fi):
    """[[portée]] de haut en bas du scan ; une portée : {'octave_sure', 'mesures': [mesure en fractions]}."""
    out = []
    for p in fi['pages']:
        for si in sorted({x['systeme'] for x in p['portees']}):
            out.append([{'octave_sure': x['octave_sure'], 'mesures': [
                dict(m, totaux=[F(t) for t in m['totaux']], notes={(F(t), F(d), h) for t, d, h in m['notes']},
                     liees={(F(t), h) for t, h in m['liees']}, syl={(F(t), s) for t, s in m['syl']})
                for m in x['mesures']]} for x in p['portees'] if x['systeme'] == si])
    return out


# --- lecture du moteur ---------------------------------------------------------------------------------------------

def colonnes(partition):
    """[{portée: {'notes', 'syl'}}] : une entrée par mesure écrite de la partition. Les passages d'une reprise ne
    comptent qu'une fois, mais les paroles de tous les passages sont réunies ; une note tenue est coupée à la barre."""
    import eval_paroles
    mes = partition['mesures']
    cle = {m['n']: (m.get('orig', m['n']) if m.get('orig') is not None else m['n']) for m in mes}
    rang, out, bornes = {}, [], []
    for m in mes:
        if cle[m['n']] not in rang:
            rang[cle[m['n']]] = len(out)
            out.append({k: {'notes': set(), 'syl': set()} for k in range(len(partition['portees']))})
        bornes.append((F(m['debut']), F(m['debut']) + F(m['duree']), rang[cle[m['n']]], m.get('passage', 1) == 1))
    for k, p in enumerate(partition['portees']):
        for n in p['notes']:
            t, fin = F(n['t']), F(n['t']) + F(n['dur'])
            for a, b, r, premier in bornes:
                if b <= t or a >= fin:
                    continue
                if premier:
                    out[r][k]['notes'].add((max(t, a) - a, min(fin, b) - max(t, a), n['pitch']))
                if a <= t:
                    for x in (n.get('paroles') or {}).values():
                        s = eval_paroles.norme(x.get('texte') if isinstance(x, dict) else x)
                        if s:
                            out[r][k]['syl'].add((t - a, s))
    return out


def abime(cols, part, graine=0):
    """La même lecture, une note sur 1/part montée d'un demi-ton (contrôle du banc)."""
    alea = random.Random(graine)
    return [{k: dict(m, notes={(t, d, h + (alea.random() < part)) for t, d, h in sorted(m['notes'])})
             for k, m in c.items()} for c in cols]


# --- comparaison -----------------------------------------------------------------------------------------------------

def _sac(mesures):
    return Counter((t, h % 12) for m in mesures for t, _, h in m['notes'])


def aligne(lues, cols):
    """Rang, dans la lecture du moteur, de chaque mesure du scan (ou None), sans jamais revenir en arrière : on
    maximise les notes communes, puis les mesures laissées entre deux mesures placées se suivent quand il y en a autant
    des deux côtés. Une mesure que le moteur a perdue reste sans rang : ses notes comptent comme manquantes."""
    a, b = [_sac(c) for c in lues], [_sac(c.values()) for c in cols]
    n, m = len(a), len(b)
    S = [[2 * sum((x & y).values()) / max(1, sum(x.values()) + sum(y.values())) for y in b] for x in a]
    T = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            T[i][j] = max(T[i - 1][j], T[i][j - 1], T[i - 1][j - 1] + S[i - 1][j - 1])
    out, i, j = [None] * n, n, m
    while i and j:
        if S[i - 1][j - 1] and T[i][j] == T[i - 1][j - 1] + S[i - 1][j - 1]:
            i, j = i - 1, j - 1
            out[i] = j
        elif T[i][j] == T[i - 1][j]:
            i -= 1
        else:
            j -= 1
    places = [(-1, -1)] + [(i, j) for i, j in enumerate(out) if j is not None] + [(n, m)]
    for (i0, j0), (i1, j1) in zip(places, places[1:]):
        if i1 - i0 == j1 - j0:
            for d in range(1, i1 - i0):
                out[i0 + d] = j0 + d
    return out


def fond(m):
    """Notes d'une mesure certifiée, une note liée à la suivante n'en faisant qu'une."""
    from banc_verite_vrais import fond_liaisons
    return fond_liaisons(m['notes'], m['liees'])


def _portees_serrees(moteur, imprimees):
    """Système imprimé serré (S/A, T/B) que le moteur range sur une ligne par pupitre : chaque paire de lignes voisines,
    réunie, est aussi une réponse possible pour une portée imprimée. Seulement si deux fois plus de lignes que de portées
    imprimées y chantent. Sans cela, deux voix bien séparées seraient à moitié fausses."""
    ks = [k for k, ms in sorted(moteur.items()) if any(m['notes'] for m in ms)]
    if len(ks) != 2 * imprimees:
        return {}
    return {1000 + a: [{q: x[q] | y[q] for q in ('notes', 'syl')} for x, y in zip(moteur[a], moteur[b])]
            for a, b in zip(ks[::2], ks[1::2])}


def juge(syst, cols):
    """Compteur d'un scan : ses systèmes (systemes()) contre les colonnes du moteur (colonnes())."""
    c = Counter()
    lues = [[p['mesures'][j] for p in s if j < len(p['mesures'])] for s in syst
            for j in range(max((len(p['mesures']) for p in s), default=0))]
    rangs, debut = aligne(lues, cols), 0
    vide = {'notes': set(), 'syl': set()}
    for s in syst:
        n = max((len(p['mesures']) for p in s), default=0)
        ici = rangs[debut:debut + n]
        debut += n
        ks = sorted(cols[0]) if cols else []
        moteur = {k: [cols[r][k] if r is not None else vide for r in ici] for k in ks}
        moteur.update(_portees_serrees(moteur, len(s)))
        lien = V.apparie([p['mesures'] for p in s], moteur) if ks else {}
        for i, p in enumerate(s):
            k, o = lien.get(i, (None, 0))
            c['portees'] += 1
            c['portees_perdues'] += k is None and any(m['notes'] for m in p['mesures'])
            for j, m in enumerate(p['mesures']):
                y = moteur[k][j] if k is not None else vide
                c['mesures'] += 1
                c['mesures_perdues'] += ici[j] is None and bool(m['notes'])
                if m['notes_certifiees']:
                    lu = y['notes']
                    vrai = min((V.decale(m['notes'], o), V.decale(fond(m), o)), key=lambda x: len(x ^ lu))
                    c['mesures_certifiees'] += 1
                    c['mesures_justes'] += vrai == lu
                    c['notes'] += len(vrai)
                    c['notes_justes'] += len(vrai & lu)
                    c['notes_en_trop'] += len(lu - vrai)
                    c['hauteurs_justes'] += len({(t, h) for t, _, h in vrai} & {(t, h) for t, _, h in lu})
                    c['notes_octave'] += len(vrai & lu) if o and p['octave_sure'] else 0
                if m['paroles_certifiees']:
                    partout = set().union(*(x[j]['syl'] for x in moteur.values())) if moteur else set()
                    c['syllabes'] += len(m['syl'])
                    c['syllabes_justes'] += len(m['syl'] & y['syl'])
                    c['syllabes_ailleurs'] += len((m['syl'] - y['syl']) & partout)
                    c['syllabes_en_trop'] += len(y['syl'] - m['syl'])
    return c


# --- un scan, de bout en bout -------------------------------------------------------------------------------------------

def a_lire(jeux, seul=None):
    """[(nom, jeu, chemin du scan, dossier des lectures en cache, fiche)] ; porte B : fiche refaite depuis le cache."""
    out = []
    if 'porte-b' in jeux:
        import banc_verite_vrais as W
        for nom, scan, _, jeu in W.B.tous_scans():
            if nom in W.NOMS and (not seul or nom in seul):
                assert jeu == 'reglage'
                f = V.SORTIE / 'porte-b' / nom / 'certifie.json'
                fi = fiche(W.local(scan))
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(fi, ensure_ascii=False), encoding='utf-8')
                out.append((nom, jeu, W.local(scan), Path(os.environ['CHORUS_BANC_OMR']) / nom, fi))
    for jeu in ('reglage', 'controle'):
        for f in sorted((V.SORTIE / jeu).glob('*/certifie.json')) if jeu in jeux else ():
            fi = json.loads(f.read_text(encoding='utf-8'))
            if not seul or f.parent.name in seul:
                out.append((f.parent.name, jeu, V.DONNEES / fi['scan'], OMR / f.parent.name, fi))
    return out


def lit_moteur(nom, scan, cache, omr=False):
    """Partition lue par l'appli, Audiveris et homr pris au cache ; None si le cache n'a rien et que omr est faux."""
    import banc_vrais_scans as B
    from moteur import lecture, ocr_paroles
    if not omr:
        if not (cache / 'essai0' / 'fait').exists():
            return None

        def jamais(*a, **k):
            raise RuntimeError('lecture absente du cache (relancer avec --omr)')
        lecture._vrais_lecteurs = (jamais, jamais)
        # l'appli demande si les lecteurs sont installés avant de s'en servir : le cache en tient lieu
        lecture.AUDIVERIS, lecture.HOMR = lecture.AUDIVERIS or ['cache'], lecture.HOMR or ['cache']
        lecture.HOMR_617 = (cache / 'homr617').exists() and os.environ.get('CHORUS_HOMR617') != '0'
    if ocr_paroles.MODELE and not Path(ocr_paroles.MODELE).with_suffix('.json').exists():
        ocr_paroles.MODELE = None  # réseau sans son alphabet : il arrêterait la lecture de toutes les paroles
    B.branche_cache(cache)
    P = B.lit(scan, PROJETS_LUS / nom)
    if P.etat.get('erreur'):
        raise ValueError(P.etat['erreur'])
    return P.partition


def un_scan(args):
    nom, jeu, scan, cache, fi, omr, part = args
    base = Counter(pages=len(fi['pages']), pages_deux_lectures=sum(p['lectures'] == 2 for p in fi['pages']))
    try:
        partition = lit_moteur(nom, scan, Path(cache), omr)
        if partition is None:
            return nom, jeu, fi['dpi'], Counter(sans_omr=1), None
        cols = colonnes(partition)
        return nom, jeu, fi['dpi'], base + juge(systemes(fi), abime(cols, part) if part else cols), None
    except Exception:  # noqa: BLE001 - compté et montré, jamais ignoré
        return nom, jeu, fi['dpi'], Counter(echecs=1), traceback.format_exc()


# --- résumé ------------------------------------------------------------------------------------------------------------

def _part(a, b):
    return f'{100 * a / b:.1f} %' if b else '-'


def ligne(c):
    return (f"mesures certifiées {_part(c['mesures_certifiees'], c['mesures'])} de {c['mesures']}, entièrement justes "
            f"{_part(c['mesures_justes'], c['mesures_certifiees'])} | notes justes {_part(c['notes_justes'], c['notes'])} de "
            f"{c['notes']}, en trop {_part(c['notes_en_trop'], c['notes'])}, hauteurs {_part(c['hauteurs_justes'], c['notes'])}, "
            f"à l'octave {c['notes_octave']} | syllabes justes {_part(c['syllabes_justes'], c['syllabes'])} de {c['syllabes']}, "
            f"ailleurs {_part(c['syllabes_ailleurs'], c['syllabes'])}, en trop {_part(c['syllabes_en_trop'], c['syllabes'])} | "
            f"perdues : {c['portees_perdues']} portées sur {c['portees']}, {c['mesures_perdues']} mesures")


def tranche(dpi):
    return next(t for borne, t in TRANCHES if dpi <= borne)


def resume(resultats):
    """Sortie JSON : totaux par jeu et par résolution ; détail par scan au réglage seulement."""
    out = {'jeux': {}, 'resolutions': {}, 'scans': {}}
    for nom, jeu, dpi, c, _ in resultats:
        out['jeux'].setdefault(jeu, Counter()).update(c)
        out['resolutions'].setdefault(jeu, {}).setdefault(tranche(dpi), Counter()).update(c)
        if jeu == 'reglage':
            out['scans'][nom] = c
    return out


def compare(avant, apres):
    """Lignes « avant -> après » de deux sorties, par jeu puis par scan du réglage qui change."""
    out = []
    for quoi in ('jeux', 'scans'):
        for k in avant[quoi]:
            a, b = Counter(avant[quoi][k]), Counter(apres[quoi].get(k, {}))
            if quoi == 'jeux' or a != b:
                out.append(f"{k:22s} " + ', '.join(
                    f"{t} {_part(a[x], a[y])} -> {_part(b[x], b[y])}" for t, x, y in (
                        ('notes', 'notes_justes', 'notes'), ('en trop', 'notes_en_trop', 'notes'),
                        ('mesures', 'mesures_justes', 'mesures_certifiees'),
                        ('syllabes', 'syllabes_justes', 'syllabes'))))
    return out


if __name__ == '__main__':
    libres = [a for a in sys.argv[1:] if not a.startswith('-')]
    opt = dict(a.lstrip('-').split('=', 1) for a in sys.argv[1:] if a.startswith('-') and '=' in a)
    if libres[:1] == ['compare']:
        print('\n'.join(compare(*(json.loads((ICI / f).read_text(encoding='utf-8')) for f in libres[1:3]))))
        sys.exit()
    jeux = set(libres or ['porte-b'])
    if jeux == {'tout'}:
        jeux = {'porte-b', 'reglage', 'controle'}
    if jeux - {'porte-b', 'reglage', 'controle'}:
        sys.exit(__doc__)
    taches = [(*x, '--omr' in sys.argv, float(opt.get('abime', 0)))
              for x in a_lire(jeux, set(opt['seul'].split(',')) if 'seul' in opt else None)]
    taches.sort(key=lambda x: -len(x[4]['pages']))  # les plus longs d'abord
    with ProcessPoolExecutor(int(opt.get('j', 4))) as ex:
        resultats = list(ex.map(un_scan, taches))
    for nom, jeu, dpi, c, erreur in resultats:
        if jeu == 'reglage':
            print(f'{nom:16s} {dpi:4d} dpi | {ligne(c)}' if not erreur else f'{nom:16s} ÉCHEC {erreur}', flush=True)
    r = resume(resultats)
    for jeu, c in sorted(r['jeux'].items()):
        print(f"TOTAL {jeu} | scans sans lecture en cache {c['sans_omr']}, échecs {c['echecs']} | {ligne(c)}")
        for t, x in sorted(r['resolutions'][jeu].items()):
            print(f"   {t} : mesures certifiées {_part(x['mesures_certifiees'], x['mesures'])}, notes justes "
                  f"{_part(x['notes_justes'], x['notes'])}, syllabes justes {_part(x['syllabes_justes'], x['syllabes'])}")
    if 'sortie' in opt:
        (ICI / opt['sortie']).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding='utf-8')
    sys.exit(1 if any(x[4] for x in resultats) else 0)
