"""Paroles des scans sur le chemin du site (homr seul + paroles_homr.pose, PP-OCR seul : le site n'a pas le lecteur de
lignes réentraîné), page par page, syllabe juste sur la bonne note (eval_paroles.compare_paroles).

  python -X utf8 essais/banc_paroles_site.py faux [reglage|controle] [--avant] [-j=3]
      faux scans (vérité exacte, tirée du PDF) dont la lecture de homr 617 et la place de ses notes sont en cache
      (essais/banc_scans*_travail/*/p*/homr617) ; au réglage, lectures de homr 0.7.0 (livraisons/07p/faux/reglage).
  python -X utf8 essais/banc_paroles_site.py vrais [reglage|controle] [--avant] [-j=3]
      vrais scans de banc_vrais_scans.py ; vérité APPROCHÉE : lectures de Claude déjà en cache (chantier S,
      livraisons/S/cache, aucun appel neuf), rattachées aux pages par leurs notes seules. Claude se trompe sur
      quelques syllabes : comparer un avant et un après, ne pas lire le chiffre comme une justesse exacte.
  --avant : réglages d'avant le chantier « paroles des vrais scans » (pose 1,5 / 2,5, bandes non resserrées,
      confiance sur tous les caractères).

Contrôle : totaux seulement, rien n'est affiché ni écrit par chant. Lectures de PP-OCR en cache
(livraisons/paroles-vrais-scans/ocr_banc). Résultat : livraisons/paroles-vrais-scans/banc_<mode>_<jeu>_<avant|apres>.json
"""
import hashlib
import json
import os
import pickle
import shutil
import sys
import tempfile
import time
import warnings
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

os.environ.setdefault('CHORUS_ORT_FILS', '2')
ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
ARGS = sys.argv[1:]
sys.argv = sys.argv[:1]  # banc_vrais_scans lit sys.argv à l'import
sys.path.insert(0, str(RACINE / 'appli'))
sys.path.insert(0, str(ICI))
import eval_paroles as E  # noqa: E402
from moteur import arbitre, lecture, lecture_ia, ocr_paroles, paroles_homr, vectoriel  # noqa: E402
from moteur import place_paroles as PP  # noqa: E402

SORTIE = RACINE / 'livraisons' / 'paroles-vrais-scans'
NOTES_COMMUNES = 0.8  # part des notes de la page de Claude retrouvées dans la nôtre pour que ce soit la même page


def reglages_avant():
    paroles_homr.RESSERRE = False
    paroles_homr.SAUT, paroles_homr.ECART = PP.SAUT_SYLLABE, PP.ECART_MAX
    paroles_homr.confiance_sur = list


def lecteurs(cle):
    """PP-OCR + lexique du chemin du site, lectures gardées sur disque par bande (cle : un fichier par page)."""
    (lit, *_), lexique = paroles_homr.lecteurs_et_lexique()
    f = SORTIE / 'ocr_banc' / f"{cle}_{'serre' if paroles_homr.RESSERRE else 'brut'}.pkl"
    memo = pickle.loads(f.read_bytes()) if f.exists() else {}

    def en_cache(images):
        ks = [hashlib.md5(i.tobytes() + str(i.size).encode()).hexdigest() for i in images]
        neufs = {k: i for k, i in zip(ks, images) if k not in memo}
        if neufs:
            memo.update(zip(neufs, lit(list(neufs.values()))))
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(pickle.dumps(memo))
        return [memo[k] for k in ks]
    return [en_cache], lexique


def lue(png, xml, positions, cle):
    """Page de homr avec ses paroles posées, relue comme le fait l'appli."""
    tmp = Path(tempfile.mkdtemp())
    try:
        (tmp / 'homr').mkdir()
        shutil.copy(png, tmp / 'homr' / 'page001.png')
        shutil.copy(positions, tmp / 'homr' / 'page001.positions.json')
        x = tmp / 'page.musicxml'
        racine = ET.parse(xml).getroot()
        for note in racine.iter('note'):  # une lecture de l'appli garde ses paroles : on repart des notes
            for ly in note.findall('lyric'):
                note.remove(ly)
        ET.ElementTree(racine).write(x, encoding='utf-8', xml_declaration=True)
        ls, lexique = lecteurs(cle)
        paroles_homr.pose(x, tmp, [1], lecteurs=ls, lexique=lexique)
        return lecture.lire_musicxml(x, 'omr', reprises=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def pages_faux(jeu):
    out = []
    # les données du banc sont hors git : dans le dépôt principal si ce worktree ne les a pas
    for r in json.load(open(donnees(E.BANCS[jeu].name), encoding='utf-8')):
        for k, p in enumerate(r['pages'], 1):
            x = Path(p['lecteurs'].get('homr', {}).get('xml') or '')
            if len(x.parts) < 4:
                continue
            rel = Path(*x.parts[-5:-2])  # banc_scans*_travail/NNN/pK
            d = donnees(rel)
            png, x, pos = d / 'scan.png', d / 'homr617' / 'scan.musicxml', d / 'homr617' / 'scan.positions.json'
            if jeu == 'reglage':  # k-ième page du chant, dans l'ordre du banc
                h = SORTIE.parent / '07p' / 'faux' / 'reglage' / rel.parts[1] / 'omr' / 'homr'
                png, x, pos = (h / f'page{k:03d}{e}' for e in ('.png', '.musicxml', '.positions.json'))
            if pos.exists() and x.exists() and png.exists():
                out.append((r['f'], p['mesures'], str(png), str(x), str(pos), f'faux_{jeu}_{rel.parts[1]}_{k}'))
    return out


def donnees(rel):
    p = ICI / rel
    return p if p.exists() else Path(os.environ['CHORUS_DONNEES']) / 'essais' / rel


def page_faux(a):
    f, mesures, png, xml, pos, cle = a
    ref = vectoriel.lire_modele(f if Path(f).is_absolute() else str(RACINE / f))
    return dict(E.compare_paroles(ref, set(mesures), lue(png, xml, pos, cle)), pages=1)


def modeles_claude():
    """Lectures de Claude en cache, en modèles de l'appli (hauteurs écrites ou réelles : les deux essais)."""
    out = []
    for f in sorted((SORTIE.parent / 'S' / 'cache').glob('*.json')):
        rep = json.loads(f.read_text(encoding='utf-8'))
        rep, modele = rep['reponse'], rep['compte'].get('modele')
        for reelles in (True, False):
            x = Path(tempfile.mkdtemp()) / 'ia.musicxml'
            try:
                lecture_ia.ecrit_musicxml(rep, x, reelles=reelles)
                M = lecture.lire_musicxml(x, 'omr', reprises=False)
            except Exception:  # noqa: BLE001 - réponse inexploitable
                continue
            finally:
                shutil.rmtree(x.parent, ignore_errors=True)
            n = sum(len(p['notes']) for p in M['portees'])
            s = sum(len(E._syls(k)) for p in M['portees'] for k in p['notes'])
            if n >= 20 and s >= 10:
                out.append((n, modele, M))
    return out


def page_vraie(a):
    nom, pg, png, xml, pos, claude = a
    M = lue(png, xml, pos, f'vrais_{nom}_{pg}')
    meilleur = (0.0, None)
    for n, _, C in pickle.loads(Path(claude).read_bytes()):
        if not NOTES_COMMUNES <= n / max(1, sum(len(x['notes']) for x in M['portees'])) <= 1 / NOTES_COMMUNES:
            continue
        ici = sum(j is not None for ref, _, lien in E.associe(C, {m['n'] for m in C['mesures']}, M) for j in lien)
        total = sum(len(E._triees(p)) for p in C['portees'])
        # la page de Claude dans la nôtre et la nôtre dans celle de Claude : deux pages de tailles voisines
        part = ici / max(total, sum(len(E._triees(p)) for p in M['portees']), 1)
        if part > meilleur[0]:
            meilleur = (part, C)
    if meilleur[0] < NOTES_COMMUNES:
        return {'sans_verite': 1}
    C = meilleur[1]
    return dict(E.compare_paroles(C, {m['n'] for m in C['mesures']}, M), pages=1)


def pages_vraies(jeu):
    import banc_vrais_scans as B
    import cv2
    import pymupdf
    from moteur import nettoyage
    claude = SORTIE / 'claude_modeles.pkl'
    if not claude.exists():
        claude.write_bytes(pickle.dumps(modeles_claude()))
    out = []
    for nom, scan, _, j in B.tous_scans():
        if j != jeu:
            continue
        for h in sorted((SORTIE.parent / '07q' / 'omr617' / nom / 'homr').glob('page*')):
            pg = int(h.name[4:])
            if not (h / 'page.positions.json').exists() or not (h / 'page.musicxml').exists():
                continue
            png = SORTIE / 'pages' / f'{nom}_{pg}.png'
            if not png.exists():
                png.parent.mkdir(parents=True, exist_ok=True)
                cv2.imencode('.png', nettoyage.rend_page(pymupdf.open(str(scan))[pg - 1]))[1].tofile(str(png))
            out.append((nom, pg, str(png), str(h / 'page.musicxml'), str(h / 'page.positions.json'), str(claude)))
    return out


def fait(a):
    mode, avant, tache = a
    warnings.filterwarnings('ignore')
    if avant:
        reglages_avant()
    try:
        return (page_faux if mode == 'faux' else page_vraie)(tache)
    except Exception as e:  # noqa: BLE001 - comptée, sans nommer le chant
        return {'echec': 1, 'erreur_' + type(e).__name__: 1}


def main():
    mode = 'vrais' if 'vrais' in ARGS else 'faux'
    jeu = 'controle' if 'controle' in ARGS else 'reglage'
    avant = '--avant' in ARGS
    j = next((int(a[3:]) for a in ARGS if a.startswith('-j=')), 3)
    t0 = time.time()
    taches = (pages_faux if mode == 'faux' else pages_vraies)(jeu)
    assert taches, 'aucune page : données hors git absentes (CHORUS_DONNEES = racine du dépôt principal)'
    tot, parts = Counter(), []
    with ProcessPoolExecutor(j) as ex:
        for c in ex.map(fait, [(mode, avant, t) for t in taches]):
            tot.update(c)
            parts.append((c.get('juste', 0), c.get('verite', 0), c.get('en_trop', 0)))
    n = max(1, tot['verite'])
    print(f"{mode} {jeu} {'avant' if avant else 'après'} : {tot['pages']} pages mesurées sur {len(taches)} "
          f"(sans vérité {tot['sans_verite']}, échecs {tot['echec']}) ; {tot['juste']}/{tot['verite']} syllabes "
          f"justes sur la bonne note = {tot['juste'] / n:.1%} ; en trop {tot['en_trop']} ; "
          + ', '.join(f'{k} {tot[k] / n:.1%}' for k in E.CATEGORIES if k != 'juste') + f' ({time.time() - t0:.0f} s)')
    f = SORTIE / f"banc_{mode}_{jeu}_{'avant' if avant else 'apres'}.json"
    # parts : compteurs par page dans l'ordre du banc, sans nom (pages en gain, en recul)
    f.write_text(json.dumps({'total': tot, 'parts': parts, 'secondes': round(time.time() - t0)}), encoding='utf-8')


if __name__ == '__main__':
    main()
