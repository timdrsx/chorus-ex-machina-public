"""Justesse des paroles lues sur les faux scans du banc (banc_scans.py), note par note de la vérité.

Pour chaque note de la vérité (lecture vectorielle du PDF) qui porte une syllabe, couplet par couplet, on regarde la
note lue que l'alignement des hauteurs lui associe (même association des portées que banc_scans.compare_page) :
- juste : même syllabe, même couplet ;
- couplet : la bonne syllabe est sur la note, mais rangée dans un autre couplet ;
- note : la bonne syllabe est lue sur une note voisine (note décalée, ou note elle-même perdue) ;
- fausse : la note porte une autre syllabe ;
- manquante : rien de tout cela (pas de syllabe, ou la note n'est pas retrouvée et la syllabe non plus).
On compare les lettres seules, sans casse ni ponctuation (« Jé- » = « jé »), accents compris (ils changent le son).
« en_trop » compte les syllabes lues sur des notes alignées qui n'en ont pas dans la vérité.

Lectures mesurées : Audiveris seul ; « retenu » = ce que garde l'appli après l'arbitre (arbitre.fusionne) et le
report des paroles d'Audiveris sur les portées prises chez homr (lecture._reporte_paroles), comme
lecture._seconde_lecture.

Usage : python -X utf8 essais/eval_paroles.py [reglage|controle] [--details] [--lecteurs=audiveris,homr]
                                              [--variantes=v1,v2] (voir VARIANTES)
  reglage : essais/banc_scans.json (chants du réglage) ; controle : essais/banc_scans_controle.json, totaux
  seulement (le détail par chant n'est affiché qu'avec --details, à ne pas utiliser pour diagnostiquer).
"""
import json
import os
import sys
import unicodedata
from collections import Counter
from fractions import Fraction as F
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / 'appli'))
sys.path.insert(0, str(ICI))
from moteur import arbitre, lecture, ocr_paroles, paroles_scan, place_paroles, rattache_paroles, texte_connu  # noqa: E402
import verite_pdf  # noqa: E402

LIGNES = None  # diagnostic : lignes de la vérité mal lues (manque, notes lues, vrai, lu)
EXEMPLES = None  # diagnostic : liste où noter les erreurs de traits d'union (essais/diag_traits.py)
CATEGORIES = ('juste', 'couplet', 'note', 'fausse', 'manquante')
VOISINAGE = 4  # notes lues de part et d'autre où chercher une syllabe déplacée
CACHE = ICI.parent / 'livraisons' / '05' / 'cache'


def ecrit_atomique(f, texte):
    """Écriture qui ne laisse jamais un fichier à moitié écrit (plusieurs mesures en parallèle)."""
    import time
    tmp = f.with_name(f'{f.name}.{os.getpid()}')
    tmp.write_text(texte, encoding='utf-8')
    for essai in range(50):  # sous Windows, le fichier peut être ouvert par un autre processus qui le lit
        try:
            os.replace(tmp, f)
            return
        except PermissionError:
            time.sleep(0.1 * (essai + 1))
    os.replace(tmp, f)


def lit_json(f):
    """Cache JSON lu malgré les autres processus qui l'écrivent (Windows : fichier momentanément verrouillé)."""
    import time
    for essai in range(50):
        try:
            return json.loads(f.read_text(encoding='utf-8')) if f.exists() else {}
        except PermissionError:
            time.sleep(0.1 * (essai + 1))
        except ValueError:
            return {}
    return {}


def lecteur_en_cache(lecteur, nom):
    """Lecteur de lignes dont les lectures sont gardées (livraisons/05/cache/ocr_<nom>.json, clé = image)."""
    import hashlib
    f = CACHE / f'ocr_{nom}.json'
    memo = lit_json(f)

    def lit(images):
        cles = [hashlib.md5(im.tobytes() + str(im.size).encode()).hexdigest() for im in images]
        manque = [im for im, k in zip(images, cles) if k not in memo]
        if manque:
            for k, r in zip([k for k in cles if k not in memo], lecteur(manque)):
                memo[k] = r
            f.parent.mkdir(parents=True, exist_ok=True)
            # plusieurs processus écrivent le même cache : on reprend ce que les autres y ont mis
            autres = lit_json(f)
            memo.update({k: v for k, v in autres.items() if k not in memo})
            ecrit_atomique(f, json.dumps(memo, ensure_ascii=False))
        return [memo[k] for k in cles]
    return lit


LEXIQUES = {}
JEU = ['reglage']


def lexique(nom):
    """« dev » : lexique du réglage sans les chants du banc (mesure honnête sur le banc du réglage) ; « appli » : celui
    de l'appli (tout le réglage)."""
    if nom == 'auto':
        nom = 'dev' if JEU[0] == 'reglage' else 'appli'
    if nom not in LEXIQUES:
        LEXIQUES[nom] = ocr_paroles.Lexique.charge(CACHE.parent / 'lexique_sans_banc.json' if nom == 'dev'
                                                   else ocr_paroles.LEXIQUE)
    return LEXIQUES[nom]


def image_audiveris(omr, pg):
    from PIL import Image
    return Image.open(omr / f'page{pg:03d}.png')


def relecture(lecteur, image=image_audiveris, **reglages):
    """Variante : paroles relues ligne par ligne sur la page qu'Audiveris a lue (ocr_paroles.relit)."""
    def variante(root, p):
        r = dict(reglages)
        if isinstance(r.get('lexique'), str):
            r['lexique'] = lexique(r['lexique'])
        omr = Path(p['lecteurs']['audiveris']['xml']).parent
        livres = sorted(omr.glob('essai*/*.omr'))
        if not livres:
            return 0
        return ocr_paroles.relit(root, livres[-1], lambda pg: image(omr, pg), lecteur, **r)
    return variante


def rattachement(ecart):
    """Variante : syllabes rattachées à l'attaque la plus proche (rattache_paroles.rattache)."""
    def variante(root, p):
        omr = Path(p['lecteurs']['audiveris']['xml']).parent
        livres = sorted(omr.glob('essai*/*.omr'))
        return rattache_paroles.rattache(root, livres[-1], ecart) if livres else 0
    return variante


def oubliees(root, p):
    """Variante : lignes de paroles prises pour du texte, relues par le lecteur de lignes (rattache_paroles)."""
    omr = Path(p['lecteurs']['audiveris']['xml']).parent
    livres = sorted(omr.glob('essai*/*.omr'))
    return rattache_paroles.lignes_oubliees(root, livres[-1], lambda pg: image_audiveris(omr, pg),
                                            lecteur_en_cache(ocr_paroles.reseau_lignes, 'reseau')) if livres else 0


def hors_boites(root, p):
    """Variante : syllabes lues hors des boîtes d'Audiveris, posées sur l'attaque libre la plus proche."""
    omr = Path(p['lecteurs']['audiveris']['xml']).parent
    livres = sorted(omr.glob('essai*/*.omr'))
    return rattache_paroles.syllabes_hors_boites(root, livres[-1], lambda pg: image_audiveris(omr, pg),
                                                 lecteur_en_cache(ocr_paroles.reseau_lignes, 'reseau')) if livres else 0


LIGNES_LUES = {}  # id(racine) -> lignes lues entières (place_paroles), écrites à côté du MusicXML de la variante


def placement(lecteur, lexique_=None, **reglages):
    """Variante : lignes relues sur toute la largeur et posées par programmation dynamique (place_paroles) ; les
    lignes entières sont gardées pour être reposées sur les notes de homr (retenu), comme dans l'appli."""
    def variante(root, p):
        omr = Path(p['lecteurs']['audiveris']['xml']).parent
        livres = sorted(omr.glob('essai*/*.omr'))
        lex = lexique(lexique_) if isinstance(lexique_, str) else lexique_
        return place_paroles.relit_et_place(root, livres[-1], lambda pg: image_audiveris(omr, pg), lecteur,
                                            lexique=lex, lignes_lues=LIGNES_LUES.setdefault(id(root), []),
                                            **reglages) if livres else 0
    return variante


CORPUS = {}
CRNN = [os.environ.get('CHORUS_CRNN', str(CACHE.parent / 'ocr_paroles_ep0.onnx'))]


def corpus(nom):
    """« latin » : textes liturgiques latins de l'appli ; « reglage » : textes des PDF du réglage
    (essais/corpus_paroles.py), sans les chants du banc quand on mesure le banc du réglage."""
    if nom not in CORPUS:
        if nom == 'latin':
            CORPUS[nom] = texte_connu.latin()
        else:
            from pathlib import PureWindowsPath
            exclus = set()
            if JEU[0] == 'reglage':
                exclus = {str(PureWindowsPath(r['f']).parent) for r in json.load(open(BANCS['reglage'], encoding='utf-8'))}
            CORPUS[nom] = texte_connu.de_json(CACHE.parent.parent / '05b' / 'corpus_reglage.json', exclus)
    return CORPUS[nom]


def connu(*noms):
    """Variante : lignes rapprochées d'un texte connu (texte_connu.corrige)."""
    def variante(root, p):
        return texte_connu.corrige(root, [corpus(n) for n in noms])
    return variante


# variantes de la lecture des paroles d'Audiveris, appliquées à son MusicXML (racine, page du banc) avant lecture,
# dans l'ordre donné
VARIANTES = {
    'couplets': lambda root, p: paroles_scan.renumerote_couplets(root, retire_parasites=False),
    'couplets+parasites': lambda root, p: paroles_scan.renumerote_couplets(root),
    'rattache': rattachement(0.6),
    'oubliees': oubliees,
    'hors-boites': hors_boites,
    'rattache-e03': rattachement(0.3),
    'rattache-e10': rattachement(1.0),
    # Tesseract « best » (français), lettres rendues aux syllabes d'Audiveris, choix par le lexique : « auto » =
    # lexique du réglage sans les chants du banc pour le banc du réglage, celui de l'appli pour le contrôle
    'tesseract': relecture(lecteur_en_cache(lambda ims: ocr_paroles.tesseract_lignes(ims, 'fra'), 'tesseract_best_fra'),
                           lexique='auto', marge=0.3),
    # lecteur de lignes entraîné (entrainement/ocr_crnn.py, livraisons/05/ocr_paroles.onnx), seul ou avec Tesseract
    'reseau': relecture(lecteur_en_cache(ocr_paroles.reseau_lignes, 'reseau'), lexique='auto', marge=0.3),
    'reseau-seul': relecture(lecteur_en_cache(ocr_paroles.reseau_lignes, 'reseau'), marge=0.3),
    'reseau+tesseract': relecture([lecteur_en_cache(ocr_paroles.reseau_lignes, 'reseau'),
                                   lecteur_en_cache(lambda ims: ocr_paroles.tesseract_lignes(ims, 'fra'),
                                                    'tesseract_best_fra')], lexique='auto', marge=0.3),
    # reconnaissance PP-OCRv5 latin (PaddleOCR, ONNX), seule ou départagée par le lexique
    'ppocr': relecture(lecteur_en_cache(ocr_paroles.ppocr_lignes, 'ppocr'), lexique='auto', marge=0.3),
    'ppocr-seul': relecture(lecteur_en_cache(ocr_paroles.ppocr_lignes, 'ppocr'), marge=0.3),
    'place-ppocr': placement(lecteur_en_cache(ocr_paroles.ppocr_lignes, 'ppocr_large')),
    'place-ppocr-lex': placement(lecteur_en_cache(ocr_paroles.ppocr_lignes, 'ppocr_large'), 'auto'),
    'place-ctc-bandes': placement(lambda ims: lecteur_en_cache(ocr_paroles.ppocr_decodeur(lexique('auto')),
                                                               f'ppocr_ctc2_{JEU[0]}')(ims), 'auto', cherche_bandes=True),
    # PP-OCR décodé avec le lexique + lecteur de lignes réentraîné ici (livraisons/05/ocr_paroles_<point>.onnx)
    'place-ctc-crnn-bandes': placement([
        lambda ims: lecteur_en_cache(ocr_paroles.ppocr_decodeur(lexique('auto')), f'ppocr_ctc2_{JEU[0]}')(ims),
        lambda ims: lecteur_en_cache(lambda x: ocr_paroles.reseau_lignes(x, CRNN[0]), f'crnn_{Path(CRNN[0]).stem}_large')(ims)],
        'auto', cherche_bandes=True),
    'place-ppocr-lex-bandes': placement(lecteur_en_cache(ocr_paroles.ppocr_lignes, 'ppocr_large'), 'auto',
                                        cherche_bandes=True),
    'connu-latin': connu('latin'),
    'connu': connu('latin', 'reglage'),
    'tesseract-seul': relecture(lecteur_en_cache(lambda ims: ocr_paroles.tesseract_lignes(ims, 'fra'),
                                                 'tesseract_best_fra'), marge=0.3),
}
BANCS = {'reglage': ICI / 'banc_scans.json', 'controle': ICI / 'banc_scans_controle.json'}


def norme(texte):
    """Lettres seules, en minuscules, accents gardés."""
    return ''.join(c for c in unicodedata.normalize('NFC', texte or '').lower() if c.isalpha())


def _triees(portee, mesures=None):
    ns = [n for n in portee['notes'] if n.get('passage', 1) == 1 and (mesures is None or n['mesure'] in mesures)]
    return sorted(ns, key=lambda n: (F(n['t']), n['pitch']))


def _syls(n):
    return {int(c) if str(c).isdigit() else 1: norme(v['texte']) for c, v in (n.get('paroles') or {}).items()
            if norme(v['texte'])}


def effectives(notes):
    """Syllabes de chaque note, à défaut celles d'une autre note de la portée au même instant (comme lignes.py :
    une voix sans paroles prend celles écrites sous la portée au même instant). Une note « propres » a déjà les siennes
    (voix_paroles.py) : sans syllabe, c'est un mélisme, elle n'emprunte rien à l'autre voix."""
    propres = [_syls(n) for n in notes]
    instant = {}
    for n, s in zip(notes, propres):
        d = instant.setdefault(F(n['t']), {})
        for k, t in s.items():
            d.setdefault(k, t)
    return [s if s or n.get('propres') else dict(instant[F(n['t'])]) for n, s in zip(notes, propres)]


def associe(ref_modele, mesures, lu_modele):
    """Comme banc_scans.compare_page : (notes de la vérité, notes lues associées, alignement) par portée de la vérité."""
    lues = [_triees(p) for p in lu_modele['portees']]
    refs = [r for r in (_triees(p, mesures) for p in ref_modele['portees']) if r]
    couples = []
    for k, ref in enumerate(refs):
        for j, lu in enumerate(lues):
            if lu:
                a = arbitre.aligne([n['pitch'] for n in ref], [n['pitch'] for n in lu])
                couples.append((sum(x is not None for x in a), k, j, a))
    choix, pris = {}, set()
    for ok, k, j, a in sorted(couples, key=lambda c: -c[0]):
        if k not in choix and j not in pris:
            choix[k] = (j, a)
            pris.add(j)
    return [(ref, lues[choix[k][0]], choix[k][1]) if k in choix else (ref, [], [None] * len(ref))
            for k, ref in enumerate(refs)]


def aligne_suites(a, b):
    """Distance d'édition entre deux suites et paires (i, j) d'éléments égaux de l'alignement optimal."""
    n, m = len(a), len(b)
    D = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        D[i][0] = i
    for j in range(m + 1):
        D[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i][j] = min(D[i - 1][j] + 1, D[i][j - 1] + 1, D[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
    paires, i, j = [], n, m
    while i and j:
        if D[i][j] == D[i - 1][j - 1] + (a[i - 1] != b[j - 1]) and (a[i - 1] == b[j - 1] or D[i][j] != D[i - 1][j] + 1):
            if a[i - 1] == b[j - 1]:
                paires.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif D[i][j] == D[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return D[n][m], paires[::-1]


def _distance(a, b):
    return aligne_suites(a, b)[0] if a and b else len(a) + len(b)


def _suites_ligne(notes, indices):
    """Paroles d'une ligne, couplet par couplet : {couplet: [(instant, syllabe, syllabic)]}, une syllabe par instant
    (celle de la première note de l'instant qui en porte une, comme effectives)."""
    out = {}
    for i in sorted(indices, key=lambda i: (F(notes[i]['t']), notes[i]['pitch'])):
        for c, v in (notes[i].get('paroles') or {}).items():
            k = int(c) if str(c).isdigit() else 1
            t = norme(v['texte'])
            s = out.setdefault(k, [])
            if t and (not s or s[-1][0] != F(notes[i]['t'])):
                s.append((F(notes[i]['t']), t, v.get('syl') or 'single'))
    return out


def _mots(suite):
    """Mots d'une suite de syllabes (syllabic begin/middle/end/single)."""
    mots, cur = [], ''
    for _, t, sy in suite:
        if sy in ('begin', 'single') and cur:
            mots.append(cur)
            cur = ''
        cur += t
        if sy in ('end', 'single'):
            mots.append(cur)
            cur = ''
    return mots + ([cur] if cur else [])


def compare_texte(ref, lu, lien, systeme_de):
    """Texte des lignes de paroles, sans regarder sur quelle note tombe chaque syllabe (chiffre a) : une ligne = une
    portée, un couplet, un système de la vérité. La partie de la lecture qui lui correspond va de la première note
    lue alignée sur ce système à la première alignée sur le suivant (toute syllabe lue tombe dans une ligne) ; on y
    prend le couplet lu le plus proche (les numéros de couplet ne comptent pas ici). Renvoie (compteur, {(instant,
    couplet de la vérité) dont la syllabe est lue juste dans sa ligne})."""
    c, ok = Counter(), set()
    groupes = {}
    for i, n in enumerate(ref):
        groupes.setdefault(systeme_de.get(n['mesure'], 0), []).append(i)
    ordre = sorted(groupes)
    debuts = []
    for s in ordre:
        js = [lien[i] for i in groupes[s] if lien[i] is not None]
        debuts.append(min(js) if js else None)
    # bornes croissantes : un système sans note alignée prend la borne du suivant
    bornes, suivant = [None] * len(ordre), len(lu)
    for k in range(len(ordre) - 1, -1, -1):
        suivant = min(suivant, debuts[k]) if debuts[k] is not None else suivant
        bornes[k] = suivant
    bornes[0] = 0
    for k, s in enumerate(ordre):
        fin = bornes[k + 1] if k + 1 < len(ordre) else len(lu)
        vrai = _suites_ligne(ref, groupes[s])
        lues = _suites_ligne(lu, range(bornes[k], max(bornes[k], fin)))
        pris = set()
        for kv, sv in sorted(vrai.items()):
            a = [t for _, t, _ in sv]
            choix = min((kl for kl in lues if kl not in pris),
                        key=lambda kl: (_distance(a, [t for _, t, _ in lues[kl]]), kl != kv), default=None)
            sl = lues[choix] if choix is not None else []
            if choix is not None:
                pris.add(choix)
            b = [t for _, t, _ in sl]
            d, paires = aligne_suites(a, b) if b else (len(a), [])
            c['lignes'] += 1
            c['lignes_justes'] += d == 0
            c['syll'] += len(a)
            c['syll_justes'] += len(paires)
            c['syll_en_trop'] += len(b) - len(paires)
            # syllabes de la vérité sans aucune syllabe lue en face (perdues) / lues autrement (fausses)
            c['syll_perdues'] += max(0, len(a) - len(b))
            c['syll_lignes_vides'] += len(a) if not b else 0
            # ligne vide alors que des notes de la portée lue sont là : ligne de paroles non vue
            c['syll_lignes_vides_notes_lues'] += len(a) if not b and fin > bornes[k] else 0
            c['syll_fausses'] += len(a) - len(paires) - max(0, len(a) - len(b))
            if LIGNES is not None and len(paires) < len(a):
                LIGNES.append((len(a) - len(paires), fin > bornes[k], ' '.join(a), ' '.join(b)))
            c['lettres'] += len(''.join(a))
            c['lettres_err'] += _distance(''.join(a), ''.join(b))
            mv, ml = _mots(sv), _mots(sl)
            c['mots'] += len(mv)
            c['mots_err'] += _distance(mv, ml)
            ok.update((sv[i][0], kv) for i, _ in paires)
            # traits d'union : parmi les syllabes lues justes dans leur ligne, même place dans le mot
            # (begin / middle / end / single) ; une erreur ici fait mal prononcer le mot en aval
            for i, j in paires:
                v, l = sv[i][2], sl[j][2]
                c['trait_base'] += 1
                c['trait_ok'] += v == l
                if v != l:
                    c[f'trait_err_{v}>{l}'] += 1
                    if EXEMPLES is not None:
                        EXEMPLES.append((v, l, i, j, [(t, y) for _, t, y in sv], [(t, y) for _, t, y in sl]))
    return c, ok


def systemes(ref_modele):
    """{numéro de mesure: rang du système} d'après la page et le haut des mesures de la vérité."""
    cles = {}
    for m in ref_modele['mesures']:
        cles[m['n']] = (m.get('page', 0), round(m.get('ytop') or 0))
    rangs = {k: r for r, k in enumerate(sorted(set(cles.values())))}
    return {n: rangs[k] for n, k in cles.items()}


def compare_paroles(ref_modele, mesures, lu_modele):
    """Compte des syllabes de la vérité par catégorie (CATEGORIES), plus « en_trop » et « verite » ; texte des
    lignes (compare_texte, clés « lignes », « syll », « syll_justes », « lettres », « mots »...) et placement sachant
    le bon texte (« place_ok » syllabes justes parmi « place_base » syllabes dont le texte est lu juste)."""
    c = Counter()
    sys_de = systemes(ref_modele)
    for ref, lu, lien in associe(ref_modele, mesures, lu_modele):
        syl_lu, syl_ref = effectives(lu), effectives(ref)
        ct, texte_ok = compare_texte(ref, lu, lien, sys_de)
        c += ct
        # place estimée dans la lecture de chaque note de la vérité, même perdue : la dernière note alignée avant
        avant, places = 0, []
        for j in lien:
            avant = j if j is not None else avant
            places.append(avant)
        for n, vrai, j, pl in zip(ref, syl_ref, lien, places):
            if j is not None:
                c['en_trop'] += sum(1 for k in syl_lu[j] if k not in vrai)
            for k, t in vrai.items():
                c['verite'] += 1
                ici = syl_lu[j] if j is not None else {}
                bon_texte = (F(n['t']), k) in texte_ok
                c['place_base'] += bon_texte
                c['place_ok'] += bon_texte and ici.get(k) == t
                if ici.get(k) == t:
                    c['juste'] += 1
                else:
                    if t in ici.values():
                        cat = 'couplet'
                    elif any(t in syl_lu[i].values()
                             for i in range(max(0, pl - VOISINAGE), min(len(lu), pl + VOISINAGE + 1)) if i != j):
                        cat = 'note'
                    elif ici:
                        cat = 'fausse'
                    else:
                        cat = 'manquante'
                        c['manquante_note_perdue'] += j is None
                    c[cat] += 1
                    if bon_texte:
                        c['place_err_' + cat + ('_perdue' if j is None else '')] += 1
    return c


# --- ce que garde l'appli : arbitre et report des paroles ---------------------------------------

def retenu(lus, poids=arbitre.POIDS, xml_audiveris=None):
    """Modèle d'une page tel que lecture._seconde_lecture l'écrit : arbitre, puis paroles d'Audiveris reportées sur
    les portées prises chez un autre lecteur ; si la page prend les mesures de l'autre lecteur, une portée
    d'Audiveris sans partenaire se tait."""
    A = lus.get('audiveris')
    if A is None:
        return arbitre.fusionne(lus, poids)[0]
    M, j = arbitre.fusionne(lus, poids)
    if M is None:
        return A
    pos_a = lecture._position(A)
    if j['base'] == 'audiveris':
        portees, grille = {i: M['portees'][i] for i, _, _ in j['remplacees']}, A
        # une portée d'Audiveris descendue d'une octave par l'arbitre garde ses notes et ses paroles (déjà dans M)
        A = dict(A, portees=[M['portees'][i] if i in j.get('octaves', []) and i not in portees else p
                             for i, p in enumerate(A['portees'])])
        en_place = True
    else:
        H = lus[j['base']]
        paires = arbitre.apparie(A, H)
        couples = [(a, h) for a, h in paires if a is not None and h is not None]
        for a, h in zip(sorted(a for a, h in paires if h is None), sorted(h for a, h in paires if a is None)):
            if all((a - a2) * (h - h2) > 0 for a2, h2 in couples):
                couples.append((a, h))
        en_place = len(M['mesures']) == len(A['mesures'])
        if en_place:
            portees, grille = {a: arbitre._recale(M['portees'][h], M, A) for a, h in couples}, A
        else:
            portees, grille = {a: M['portees'][h] for a, h in couples}, M
    pos_g = lecture._position(grille)
    lignes = place_paroles.lit_lignes(ocr_paroles.lignes_lues(xml_audiveris)) if xml_audiveris else {}
    ancres = place_paroles.ancres(xml_audiveris) if lignes and en_place else None
    reportees = {i: lecture._reporte_paroles(A['portees'][i]['notes'], pos_a, portees[i]['notes'], pos_g)
                 for i in portees}
    if ancres:
        reportees.update(place_paroles.reporte_lignes(lignes, ancres, reportees, pos_g))
    sortie = []
    for i, p in enumerate(A['portees']):
        if i in portees:
            sortie.append(dict(p, notes=reportees[i]))
        elif en_place:
            sortie.append(p)
        else:
            sortie.append(dict(p, notes=[]))
    return dict(grille, portees=sortie)


# --- banc -----------------------------------------------------------------------------------------

def xml_variante(p, variantes):
    """MusicXML d'Audiveris de la page p après les variantes données (fichier dans livraisons/05/cache)."""
    src = Path(p['lecteurs']['audiveris']['xml'])
    if not variantes:
        return src
    import xml.etree.ElementTree as ET
    root = ET.parse(src).getroot()
    for v in variantes:
        VARIANTES[v](root, p)
    # un fichier par processus : d'autres mesures (autre moteur) peuvent tourner en même temps
    dst = CACHE / '_'.join(variantes) / f'{os.getpid()}_{src.relative_to(src.anchor).as_posix().replace("/", "_")}'
    dst.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(dst, encoding='utf-8', xml_declaration=True)
    lignes = LIGNES_LUES.pop(id(root), None)
    ocr_paroles.lignes_lues(dst).unlink(missing_ok=True)
    if lignes:
        place_paroles.ecrit_lignes(lignes, ocr_paroles.lignes_lues(dst))
    return dst


def mesure_chant(r, lecteurs=('audiveris', 'homr'), variantes=(), jeu='reglage'):
    """Compteurs d'un chant : ({lecture: Counter}, {dpi: Counter de la lecture retenue})."""
    JEU[0] = jeu
    ref = None
    par_chant = {'audiveris': Counter(), 'retenu': Counter()}
    par_dpi = {}
    for p in r['pages']:
        try:
            xa = xml_variante(p, variantes) if 'xml' in p['lecteurs'].get('audiveris', {}) else None
            import banc_scans as B  # homr : la lecture du homr de l'appli (0.7.0 ou 617, banc_scans.xml_homr)
            xs = {k: B.xml_homr(p['lecteurs']) if k == 'homr' else p['lecteurs'].get(k, {}).get('xml')
                  for k in lecteurs}
            lus = {k: lecture.lire_musicxml(xa if k == 'audiveris' else Path(x), 'omr', reprises=False)
                   for k, x in xs.items() if x}
        except Exception as e:  # noqa: BLE001
            print(f"page sautée : {Path(r['f']).stem} p{p['page']} : {type(e).__name__}: {e}", file=sys.stderr)
            continue
        ref = ref or verite_pdf.lire(r['f'])
        mesures = set(p['mesures'])
        m = retenu(lus, xml_audiveris=xa if variantes else None) if lus else None
        # une page qu'un lecteur n'a pas lue : toutes ses syllabes manquent
        vide = {'portees': []}
        cr = compare_paroles(ref, mesures, m or vide)
        par_chant['audiveris'] += compare_paroles(ref, mesures, lus.get('audiveris', vide))
        par_chant['retenu'] += cr
        par_dpi.setdefault(p.get('dpi'), Counter()).update(cr)
    return par_chant, par_dpi


def _mesure_chant(args):
    import warnings
    warnings.filterwarnings('ignore')
    return mesure_chant(*args)


def mesure_banc(R, lecteurs=('audiveris', 'homr'), details=False, variantes=(), travailleurs=1):
    """Totaux par lecture (« audiveris », « retenu », puis la lecture retenue par résolution du faux scan) sur un
    banc, avec les variantes de lecture des paroles ; en parallèle sur « travailleurs » processus."""
    tot = {'audiveris': Counter(), 'retenu': Counter()}
    par_dpi = {}
    taches = [(r, tuple(lecteurs), tuple(variantes), JEU[0]) for r in R]
    if travailleurs > 1:
        os.environ.setdefault('CHORUS_ORT_FILS', '1')
        from concurrent.futures import ProcessPoolExecutor
        ex = ProcessPoolExecutor(travailleurs)
        resultats = ex.map(_mesure_chant, taches, chunksize=1)
    else:
        resultats = map(_mesure_chant, taches)
    for r, (par_chant, dpis) in zip(R, resultats):
        for nom in tot:
            tot[nom] += par_chant[nom]
        for d, c in dpis.items():
            par_dpi.setdefault(d, Counter()).update(c)
        if details:
            print(f"{Path(r['f']).stem[:40]:40s} " + ' | '.join(f'{nom} {resume(c)}' for nom, c in par_chant.items()),
                  flush=True)
    for d in sorted(par_dpi, key=str):
        tot[f'retenu {d} dpi'] = par_dpi[d]
    return tot


def resume(c):
    n = max(1, c['verite'])
    return f"{c['juste'] / n:.1%} juste ({c['verite']} syll.)"


def chiffres(c):
    """Les trois chiffres : (a) texte des lignes (syllabes lues justes dans leur ligne, erreurs par lettre et par
    mot), (b) placement sachant le bon texte, et le chiffre final (syllabe juste sur la bonne note)."""
    def q(a, b):
        return c[a] / max(1, c[b])
    return {'texte_syll': q('syll_justes', 'syll'), 'err_lettres': q('lettres_err', 'lettres'),
            'err_mots': q('mots_err', 'mots'), 'lignes_justes': q('lignes_justes', 'lignes'),
            'placement': q('place_ok', 'place_base'), 'final': q('juste', 'verite'), 'traits': q('trait_ok', 'trait_base')}


def tableau(tot):
    lignes = []
    for nom, c in tot.items():
        n = max(1, c['verite'])
        x = chiffres(c)
        lignes.append(f"{nom:16s} {c['verite']:6d} syll. | " + ' '.join(f'{k} {c[k] / n:5.1%}' for k in CATEGORIES)
                      + f" | dont note perdue {c['manquante_note_perdue'] / n:.1%} | en trop {c['en_trop']}")
        lignes.append(f"{'':16s} (a) texte : syllabes {x['texte_syll']:.1%}, erreurs lettres {x['err_lettres']:.1%}, "
                      f"mots {x['err_mots']:.1%}, lignes justes {x['lignes_justes']:.1%} ({c['lignes']}) | "
                      f"(b) placement {x['placement']:.1%} | final {x['final']:.1%}")
        lignes.append(f"{'':16s}     erreurs de placement : " + ', '.join(
            f"{k[10:]} {v / max(1, c['place_base']):.1%}" for k, v in sorted(c.items()) if k.startswith('place_err_')))
        lignes.append(f"{'':16s}     syllabes perdues {c['syll_perdues'] / max(1, c['syll']):.1%}, "
                      f"fausses {c['syll_fausses'] / max(1, c['syll']):.1%}, en trop {c['syll_en_trop']}, "
                      f"dans des lignes sans rien de lu {c['syll_lignes_vides'] / max(1, c['syll']):.1%} "
                      f"(notes lues {c['syll_lignes_vides_notes_lues'] / max(1, c['syll']):.1%})")
        lignes.append(f"{'':16s}     traits d'union justes {x['traits']:.1%} ({c['trait_base']} syll.) : " + ', '.join(
            f"{k[10:]} {v / max(1, c['trait_base']):.1%}" for k, v in sorted(c.items(), key=lambda kv: -kv[1])
            if k.startswith('trait_err_')))
    return '\n'.join(lignes)


if __name__ == '__main__':
    jeu = 'controle' if 'controle' in sys.argv[1:] else 'reglage'
    JEU[0] = jeu
    lecteurs = next((a.split('=', 1)[1].split(',') for a in sys.argv[1:] if a.startswith('--lecteurs=')),
                    ['audiveris', 'homr'])
    R = json.load(open(BANCS[jeu], encoding='utf-8'))
    import warnings
    warnings.filterwarnings('ignore')
    variantes = next((a.split('=', 1)[1].split(',') for a in sys.argv[1:] if a.startswith('--variantes=')), [])
    travailleurs = next((int(a.split('=', 1)[1]) for a in sys.argv[1:] if a.startswith('-j=')), 1)
    tot = mesure_banc(R, lecteurs, variantes=variantes, travailleurs=travailleurs,
                      details='--details' in sys.argv or (jeu == 'reglage' and '--chants' in sys.argv))
    print(f"{jeu} ({len(R)} chants){' variantes ' + ','.join(variantes) if variantes else ''}")
    print(tableau(tot))
