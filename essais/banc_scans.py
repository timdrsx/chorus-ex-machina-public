"""Banc des lecteurs d'images (Audiveris, homr) sur de faux scans dont on connaît la vérité.

On prend des PDF numériques que le lecteur vectoriel lit parfaitement (eval_vect.json : fiabilité 100 %, aucune
tête perdue, aucune mesure hors chiffrage), on en fait des images abîmées comme de vrais scans, on les fait lire
par chaque lecteur, page par page, et on compare à la lecture vectorielle.

Comparaison par portée, indépendante des barres de mesure (les lecteurs en perdent ou en inventent) : les notes de
chaque portée, dans l'ordre (temps, hauteur), sont alignées sur celles de la vérité par programmation dynamique.
Chaque note de la vérité est retrouvée (même hauteur) ou non, avec ou sans la bonne durée ; on garde le résultat
par mesure de la vérité, pour savoir quel lecteur gagne où.

Usage : python -X utf8 essais/banc_scans.py N [resultats.json] [controle] [k/m]
        N chants tirés au sort dans le jeu de réglage (ou de contrôle avec « controle ») ; « k/m » ne fait que les
        chants de rang k modulo m (plusieurs processus en parallèle, chacun avec son fichier de résultats).
"""
import io
import json
import os
import random
import shutil
import subprocess
import sys
import time
import traceback
from fractions import Fraction as F
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

ICI = Path(__file__).resolve().parent
# délai d'Audiveris par étape bien plus long que dans l'appli : le banc ne doit pas dépendre de la charge de la machine
os.environ.setdefault('CHORUS_DELAI_AUDIVERIS', '1800')
sys.path.insert(0, str(ICI.parent / 'appli'))
from moteur import arbitre, lecture, vectoriel  # noqa: E402

HOMR = next((p for p in (ICI / 'venv_homr' / 'Scripts' / 'homr.exe', ICI / 'venv_homr' / 'bin' / 'homr') if p.exists()),
            Path(lecture.HOMR[-1]) if lecture.HOMR else ICI / 'venv_homr' / 'bin' / 'homr')
TRAVAIL = ICI / 'banc_scans_travail'


def chemin_local(x):
    """Chemin d'un fichier du banc (relatif à la racine du projet, ou absolu)."""
    x = Path(x)
    return x if x.is_absolute() else ICI.parent / x


def xml_homr(lecteurs):
    """MusicXML de la page lu par le homr de l'appli (chantier 07r) : homr 0.7.0 (lecteurs['homr']['xml']) ou, si
    l'appli lit avec le code principal de homr (lecture.HOMR_617), sa lecture à côté (.../homr617/scan.musicxml,
    essais/lit_homr617.py). None si la page n'a pas cette lecture."""
    x = lecteurs.get('homr', {}).get('xml')
    if not x:
        return None
    if getattr(lecture, 'HOMR_617', False):  # un moteur d'avant le chantier 07r n'a que homr 0.7.0
        x = chemin_local(x).parent.parent / 'homr617' / 'scan.musicxml'
        return str(x) if x.exists() else None
    return x


DPI =(150, 200, 300)  # un tiers des vrais scans de la base est à 150 dpi ou moins
DPI_DEFAUT = 200


def faux_scan(page, dpi, graine):
    """Image en gris d'une page, de travers, floue, grisée, bruitée, compressée en JPEG."""
    rng = np.random.default_rng(graine)
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    im = Image.frombytes('L', (pix.width, pix.height), pix.samples)
    im = im.rotate(rng.uniform(-0.8, 0.8), resample=Image.BICUBIC, fillcolor=255)
    im = im.filter(ImageFilter.GaussianBlur(0.5 + 0.4 * rng.random()))
    a = np.asarray(im).astype(np.float32)
    a = a * 0.92 + 12 + rng.normal(0, 9, a.shape)
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=60)
    return Image.open(buf)


def lit_audiveris(png, dossier):
    """Comme dans l'appli : le scan arrive en PDF, que le nettoyage rend à 300 dpi."""
    dossier.mkdir(parents=True, exist_ok=True)
    im = Image.open(png)
    doc = pymupdf.open()
    pg = doc.new_page(width=im.width * 72 / im.info.get('dpi', (DPI_DEFAUT,))[0],
                      height=im.height * 72 / im.info.get('dpi', (DPI_DEFAUT,))[0])
    pg.insert_image(pg.rect, filename=str(png))
    doc.save(str(dossier / 'scan.pdf'))
    lu, _ = lecture.omr(dossier / 'scan.pdf', dossier, seconde=False)
    return lu


def lit_homr(png, dossier):
    dossier.mkdir(parents=True, exist_ok=True)
    f = dossier / png.name
    shutil.copy(png, f)
    p = subprocess.run([str(HOMR), str(f)], capture_output=True, timeout=1800, env={**os.environ, 'PYTHONUTF8': '1'})
    out = f.with_suffix('.musicxml')
    if not out.exists():
        fin = p.stderr.decode('utf-8', 'replace')[-300:]
        panne = any(x in fin for x in ('MemoryError', 'bad allocation', 'Failed to allocate', 'not enough memory'))
        raise RuntimeError('homr n\'a rien produit' + (' (MemoryError)' if panne else ''))
    return out


LECTEURS = {'audiveris': lit_audiveris, 'homr': lit_homr}


# --- comparaison ---------------------------------------------------------------------------------

def notes_portee(portee, mesures=None):
    """Notes d'une portée, premier passage, dans l'ordre (temps, hauteur) : (hauteur, durée, mesure)."""
    ns = [n for n in portee['notes'] if n.get('passage', 1) == 1 and (mesures is None or n['mesure'] in mesures)]
    ns.sort(key=lambda n: (F(n['t']), n['pitch']))
    return [(n['pitch'], F(n['dur']), n['mesure']) for n in ns]


def aligne(ref, lu):
    """Pour chaque note de la référence, l'indice de la note lue de même hauteur associée, ou None."""
    return arbitre.aligne([r[0] for r in ref], [x[0] for x in lu])


def compare_page(ref_modele, mesures, lu_modele):
    """Par portée de la vérité : la portée lue qui lui correspond, et le détail par mesure.

    Une portée lue ne sert qu'à une portée de la vérité (association gloutonne, meilleurs couples d'abord) : un
    lecteur qui met tout le système sur une seule portée ne retrouve qu'un pupitre, pas tous."""
    lues = [notes_portee(p) for p in lu_modele['portees']]
    refs = [(k, p, notes_portee(p, mesures)) for k, p in enumerate(ref_modele['portees'])]
    refs = [r for r in refs if r[2]]
    couples = []
    for k, _, ref in refs:
        for j, lu in enumerate(lues):
            if lu:
                a = aligne(ref, lu)
                couples.append((sum(x is not None for x in a), k, j, a))
    choix, pris = {}, set()
    for ok, k, j, a in sorted(couples, key=lambda c: -c[0]):
        if k not in choix and j not in pris:
            choix[k] = (ok, j, a, lues[j])
            pris.add(j)
    res = []
    for k, p, ref in refs:
        meilleur = choix.get(k)
        par_mesure = {}
        for i, (h, d, me) in enumerate(ref):
            c = par_mesure.setdefault(me, [0, 0, 0])
            c[0] += 1
            if meilleur and meilleur[2][i] is not None:
                c[1] += 1
                c[2] += meilleur[3][meilleur[2][i]][1] == d
        res.append({'portee': k, 'nom': p['nom'], 'notes': len(ref), 'lue': meilleur[1] if meilleur else None,
                    'hauteur': sum(c[1] for c in par_mesure.values()),
                    'rythme': sum(c[2] for c in par_mesure.values()),
                    'en_trop': (len(meilleur[3]) - meilleur[0]) if meilleur else 0,
                    'mesures': {m: c for m, c in sorted(par_mesure.items())}})
    return res


# --- banc ----------------------------------------------------------------------------------------

def un_chant(f, rang):
    ref = vectoriel.lire_modele(f)
    doc = pymupdf.open(f)
    rng = random.Random(f)
    out = {'f': f, 'pages': []}
    for pno, page in enumerate(doc, 1):
        mesures = {m['n'] for m in ref['mesures'] if m.get('page') == pno and m.get('passage', 1) == 1}
        if not mesures:
            continue
        dpi = rng.choice(DPI)
        dossier = TRAVAIL / f'{rang:03d}' / f'p{pno}'
        shutil.rmtree(dossier, ignore_errors=True)
        dossier.mkdir(parents=True)
        png = dossier / 'scan.png'
        faux_scan(page, dpi, rng.randrange(1 << 30)).save(png, dpi=(dpi, dpi))
        rp = {'page': pno, 'dpi': dpi, 'mesures': sorted(mesures), 'lecteurs': {},
              'notes': sum(len(notes_portee(p, mesures)) for p in ref['portees'])}
        for nom, lit in LECTEURS.items():
            t = time.time()
            try:
                xml = lit(png, dossier / nom)
                lu = lecture.lire_musicxml(Path(xml), 'omr', reprises=False)
                rp['lecteurs'][nom] = {'s': round(time.time() - t), 'xml': str(xml),
                                       'portees': compare_page(ref, mesures, lu)}
            except Exception as e:  # noqa: BLE001
                traceback.print_exc()
                rp['lecteurs'][nom] = {'s': round(time.time() - t), 'erreur': f'{type(e).__name__}: {e}'}
        out['pages'].append(rp)
    return out


def bilan(r):
    """Part des notes de la vérité retrouvées (hauteur, puis hauteur et durée) ; une page en échec compte zéro."""
    n = sum(p['notes'] for p in r['pages'])
    txt = []
    for nom in LECTEURS:
        po = [x for p in r['pages'] for x in p['lecteurs'].get(nom, {}).get('portees', [])]
        h, d = sum(x['hauteur'] for x in po), sum(x['rythme'] for x in po)
        txt.append(f'{nom} {h / max(1, n):4.0%} haut. {d / max(1, n):4.0%} ryth.')
    return ' | '.join(txt)


def choisis(n, jeu='reglage'):
    ev = json.load(open(ICI / 'eval_vect.json', encoding='utf-8'))
    ok = [e['f'] for e in ev if e['jeu'] == jeu and e['fiab'] == 1.0 and e['perdues'] == 0
          and e['hors_chiffrage'] == 0]
    random.Random(0).shuffle(ok)
    return ok[:n]


if __name__ == '__main__':
    n = int(sys.argv[1])
    sortie = Path(sys.argv[2]) if len(sys.argv) > 2 else ICI / 'banc_scans.json'
    jeu = 'controle' if 'controle' in sys.argv[3:] else 'reglage'
    k, m = next((tuple(map(int, a.split('/'))) for a in sys.argv[3:] if '/' in a), (0, 1))
    if jeu == 'controle':
        TRAVAIL = ICI / 'banc_scans_controle_travail'
    tous = json.load(open(sortie, encoding='utf-8')) if sortie.exists() else []
    # une panne de la machine (mémoire épuisée) n'est pas une erreur de lecture : le chant est refait ; avec
    # --refait, tout chant dont une page a échoué chez un lecteur est refait (machine trop chargée : Audiveris
    # dépasse ses délais ou manque de mémoire)
    tous = [r for r in tous if 'MemoryError' not in json.dumps(r, ensure_ascii=False)
            and not ('--refait' in sys.argv and (r.get('erreur') or any('erreur' in x for p in r['pages']
                                                                         for x in p['lecteurs'].values())))]
    faits = {r['f'] for r in tous}
    for i, f in enumerate(choisis(n, jeu)):
        if f in faits or i % m != k:
            continue
        t = time.time()
        try:
            r = un_chant(f, i)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            r = {'f': f, 'erreur': f'{type(e).__name__}: {e}', 'pages': []}
        r['rang'] = i
        tous.append(r)
        json.dump(tous, open(sortie, 'w', encoding='utf-8'), ensure_ascii=False, indent=1, default=str)
        print(f'[{i + 1}/{n}] {Path(f).stem[:40]:40s} {round(time.time() - t):4d}s  {bilan(r)}', flush=True)
