"""Relecture des paroles d'un scan par un meilleur lecteur de texte, en gardant ce qu'Audiveris a bien fait.

Audiveris trouve les lignes de paroles, découpe les syllabes et les pose sur les notes ; sa reconnaissance de
caractères (Tesseract, modèles « standard », syllabe par syllabe) se trompe souvent de lettres. On relit donc chaque
ligne de paroles entière sur l'image de la page, avec un lecteur de lignes (réseau entraîné sur nos paroles,
entrainement/ocr_crnn.py, ou à défaut Tesseract « best »), et chaque lettre lue revient à la syllabe d'Audiveris sous
laquelle elle se trouve (boîtes du livre .omr d'Audiveris). Mot par mot, un lexique appris sur le réglage choisit
entre la lecture d'Audiveris et celle du lecteur.

Correspondance MusicXML <-> livre .omr : système par système, les syllabes du livre (rangées par ligne puis de gauche
à droite) et les paroles du MusicXML (par portée, couplet, mesure, position) sont les mêmes textes dans le même
ordre ; on les aligne sur leur texte.
"""
import difflib
import re
import unicodedata
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ICI = Path(__file__).resolve().parent
OUTILS = ICI.parent / 'outils'
TESSERACT = next((str(p) for p in (OUTILS / 'tesseract' / 'tesseract.exe', Path(r'C:\Program Files\Tesseract-OCR\tesseract.exe'))
                  if p.exists()), shutil.which('tesseract'))
TESSDATA = next((p for p in (OUTILS / 'tessdata_best', ICI.parent.parent / 'livraisons' / '05' / 'tessdata_best')
                 if p.exists()), None)
ECART = 40  # pixels blancs entre deux lignes empilées
PAR_APPEL = 30  # lignes empilées au plus par appel de Tesseract
TIRETS = '-–—_'
LEXIQUE = ICI / 'paroles_lexique.json'
BONUS_MOT = 3.0  # un mot entier connu vaut plus que des syllabes connues prises une à une
EGALITE = 0.01  # à vraisemblance égale, la lecture préférée (celle du lecteur de lignes) l'emporte


def forme(texte):
    """Forme d'une syllabe pour le lexique : lettres seules, en minuscules, accents gardés."""
    return ''.join(c for c in unicodedata.normalize('NFC', texte or '').lower() if c.isalpha())


def lignes_omr(omr):
    """Syllabes du livre d'Audiveris : [(n° de page, [système : [syllabe]])], une syllabe = dict(ligne, x, w, haut,
    h, v). Les lignes sont numérotées dans le système, de haut en bas."""
    z = zipfile.ZipFile(omr)
    pages = []
    for nom in z.namelist():
        m = re.fullmatch(r'sheet#(\d+)/sheet#\d+\.xml', nom)
        if not m:
            continue
        root = ET.fromstring(z.read(nom))
        systemes = []
        for sy in root.iter('system'):
            syl = []
            for it in sy.iter('lyric-item'):
                if it.get('kind') != 'Syllable':
                    continue
                b, loc = it.find('bounds'), it.find('location')
                syl.append({'portee': int(it.get('staff')), 'x': int(b.get('x')), 'w': int(b.get('w')),
                            'haut': int(b.get('y')), 'h': int(b.get('h')), 'base': int(loc.get('y')),
                            'v': it.get('value') or '', 'syl': (it.get('syllabic') or 'single').lower()})
            syl.sort(key=lambda s: (s['portee'], s['base']))
            ligne, prec = 0, None
            for s in syl:
                if prec is not None and (s['portee'] != prec['portee'] or s['base'] - prec['base'] > 0.4 * s['h'] + 4):
                    ligne += 1
                s['ligne'] = ligne
                prec = s
            syl.sort(key=lambda s: (s['ligne'], s['x']))
            systemes.append(syl)
        pages.append((int(m.group(1)), systemes))
    return sorted(pages)


def paroles_xml(root):
    """Paroles placées (default-y) du MusicXML, par système (tous les systèmes de toutes les pages, dans l'ordre)."""
    systemes = []
    for pi, part in enumerate(root.findall('part')):
        si = -1
        for mi, m in enumerate(part.findall('measure')):
            if si < 0 or m.find('print[@new-system="yes"]') is not None or m.find('print[@new-page="yes"]') is not None:
                si += 1
            while len(systemes) <= si:
                systemes.append([])
            for n in m.findall('note'):
                for ly in n.findall('lyric'):
                    if ly.get('default-y') is not None and ly.find('text') is not None:
                        num = ly.get('number') or '1'
                        systemes[si].append((pi, int(num) if num.isdigit() else 1, mi,
                                             float(n.get('default-x') or 0), ly))
    return [[x[-1] for x in sorted(s, key=lambda x: x[:4])] for s in systemes]


def correspondances(root, omr):
    """[(élément <lyric>, syllabe du livre, n° de page, n° de système)] pour les paroles qu'on retrouve dans le
    livre."""
    xml = paroles_xml(root)
    livre = [(pg, s) for pg, systemes in lignes_omr(omr) for s in systemes]
    if len(xml) != len(livre):
        return []
    out = []
    for si, (lys, (pg, syl)) in enumerate(zip(xml, livre)):
        a, b = [s['v'] for s in syl], [ly.findtext('text') or '' for ly in lys]
        for bloc in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
            for k in range(bloc.size):
                out.append((lys[bloc.b + k], syl[bloc.a + k], pg, si))
    return out


def boites_lignes(syllabes, marge=0.5):
    """Boîte de chaque ligne de paroles : {(page, système, ligne): (x0, y0, x1, y1)}."""
    boites = {}
    for cle, s in syllabes:
        x0, y0, x1, y1 = boites.get(cle, (s['x'], s['haut'], s['x'] + s['w'], s['haut'] + s['h']))
        boites[cle] = (min(x0, s['x']), min(y0, s['haut']), max(x1, s['x'] + s['w']), max(y1, s['haut'] + s['h']))
    out = {}
    for cle, (x0, y0, x1, y1) in boites.items():
        h = y1 - y0
        out[cle] = (int(x0 - marge * h), int(y0 - 0.25 * h), int(x1 + marge * h), int(y1 + 0.25 * h))
    return out


def tesseract_lignes(images, langues='fra', tessdata=None, psm=6):
    """Lettres lues sur chaque image d'une ligne : [[(lettre, x0, x1, confiance)]] (x dans l'image de la ligne).
    Les lignes sont empilées dans une seule image pour un seul appel de Tesseract."""
    from PIL import Image
    if not images:
        return []
    if len(images) > PAR_APPEL:
        # une image trop haute fait échouer Tesseract : par paquets de lignes
        return [r for k in range(0, len(images), PAR_APPEL)
                for r in tesseract_lignes(images[k:k + PAR_APPEL], langues, tessdata, psm)]
    larg = max(im.width for im in images) + 2 * ECART
    haut = sum(im.height for im in images) + ECART * (len(images) + 1)
    page = Image.new('L', (larg, haut), 255)
    y, places = ECART, []
    for im in images:
        page.paste(im.convert('L'), (ECART, y))
        places.append((y, y + im.height))
        y += im.height + ECART
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / 'lignes.png'
        page.save(f)
        cmd = [TESSERACT, str(f), str(Path(tmp) / 'sortie'), '-l', langues, '--psm', str(psm),
               '-c', 'hocr_char_boxes=1', '-c', 'tessedit_create_hocr=1']
        if tessdata or TESSDATA:
            cmd[3:3] = ['--tessdata-dir', str(tessdata or TESSDATA)]
        r = subprocess.run(cmd, capture_output=True, timeout=600,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        sortie = Path(tmp) / 'sortie.hocr'
        if not sortie.exists():
            raise RuntimeError(f"Tesseract n'a rien produit : {r.stderr.decode('utf-8', 'replace')[-300:]}")
        hocr = sortie.read_text(encoding='utf-8')
    out = [[] for _ in images]
    for m in re.finditer(r"x_bboxes (\d+) (\d+) (\d+) (\d+); x_conf ([\d.]+)[^>]*>([^<]*)<", hocr):
        x0, y0, x1, y1 = map(int, m.groups()[:4])
        conf, c = float(m.group(5)), m.group(6)
        if not c.strip():
            continue
        c = c.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&#39;', "'")
        cy = (y0 + y1) / 2
        k = next((i for i, (a, b) in enumerate(places) if a - ECART / 2 <= cy < b + ECART / 2), None)
        if k is not None:
            out[k].append((c, x0 - ECART, x1 - ECART, conf))
    return out




def _modele_installe(chemins):
    """Premier réseau de lignes complet : avec son alphabet (.json) à côté. Sans lui, il arrêtait en silence toute la
    relecture des paroles d'un scan."""
    return next((p for p in chemins if p.exists() and p.with_suffix('.json').exists()), None)


MODELE = _modele_installe((OUTILS / 'ocr_paroles' / 'ocr_paroles.onnx',
                           ICI.parent.parent / 'livraisons' / '05' / 'ocr_paroles.onnx'))
_SESSIONS = {}


def reseau_lignes(images, modele=None):
    """Lecteur de lignes entraîné sur nos paroles (entrainement/ocr_crnn.py, ONNX) : même sortie que
    tesseract_lignes, [[(lettre, x0, x1, confiance)]] ; chaque lettre est placée à la colonne où le réseau la sort."""
    import json
    import cv2
    import numpy as np
    import onnxruntime as ort
    modele = Path(modele or MODELE)
    if modele not in _SESSIONS:
        reglages = json.loads(modele.with_suffix('.json').read_text(encoding='utf-8'))
        _SESSIONS[modele] = (ort.InferenceSession(str(modele), providers=['CPUExecutionProvider']), reglages)
    sess, r = _SESSIONS[modele]
    haut, pas, alphabet = r['haut'], r['pas'], r['alphabet']
    out = []
    for im in images:
        a = np.asarray(im.convert('L'))
        h, w = a.shape
        larg = max(pas * 2, int(round(w * haut / h)))
        larg += (-larg) % pas
        x = 1.0 - cv2.resize(a, (larg, haut), interpolation=cv2.INTER_AREA if h > haut else cv2.INTER_LINEAR
                             ).astype(np.float32) / 255.0
        logp = sess.run(None, {'image': x[None, None]})[0][0]  # [classes, colonnes]
        best = logp.argmax(0)
        ech = w / larg * pas  # pixels de la ligne par colonne de sortie
        lettres, prec, debut = [], 0, 0
        for t, k in enumerate(list(best) + [0]):
            if k != prec:
                if prec:
                    c = (debut + t) / 2 * ech
                    conf = float(np.exp(logp[prec, debut:t].max())) * 100
                    lettres.append((alphabet[prec - 1], c - ech / 2, c + ech / 2, conf))
                debut = t
            prec = k
        out.append(lettres)
    return out


PPOCR = next((p for p in (OUTILS / 'ppocr' / 'latin_PP-OCRv5_rec_mobile.onnx',
                          ICI.parent.parent / 'livraisons' / '05b' / 'ppocr' / 'latin_PP-OCRv5_rec_mobile.onnx')
              if p.exists()), None)
PPOCR_HAUT = 48


def _ppocr_session(modele=None):
    import onnxruntime as ort
    modele = Path(modele or PPOCR)
    if modele not in _SESSIONS:
        import os
        from . import accelerateur

        def opts():
            o = ort.SessionOptions()
            # plusieurs processus en parallèle (bancs) : un fil chacun (CHORUS_ORT_FILS), sinon tous les cœurs
            o.intra_op_num_threads = int(os.environ.get('CHORUS_ORT_FILS', 0))
            return o
        # processeur, ou carte graphique si accelerateur.py la retient pour ce rôle (aucun par défaut, chantier H)
        sess = accelerateur.session(modele, opts, 'ppocr')
        alphabet = [''] + sess.get_modelmeta().custom_metadata_map['character'].splitlines() + [' ']
        _SESSIONS[modele] = (sess, alphabet)
    return _SESSIONS[modele]


BLANC_MAX = 0.6  # hauteurs de bande : un blanc plus large est ramené à cette largeur avant la lecture
TRAIT_PROLONGE = 0.9  # hauteurs de bande : un trait horizontal au moins aussi long n'est pas un trait d'union
ENCRE = 140  # niveau de gris sous lequel un point de la bande est de l'encre


def resserre(image):
    """Bande de paroles aux syllabes très espacées, ramenée à une ligne de texte ordinaire : PP-OCR saute des lettres
    quand de grands blancs séparent les syllabes (« Fi r st No-el »). Les traits de prolongation des mélismes sont
    effacés, puis chaque blanc de plus de BLANC_MAX hauteur de bande est ramené à cette largeur. Renvoie (image
    resserrée, abscisse d'origine de chacune de ses colonnes)."""
    import cv2
    import numpy as np
    from PIL import Image
    g = np.asarray(image.convert('L')).copy()
    h, w = g.shape
    traits = cv2.morphologyEx((g < ENCRE).astype(np.uint8), cv2.MORPH_OPEN,
                              np.ones((1, max(8, int(TRAIT_PROLONGE * h))), np.uint8))
    g[cv2.dilate(traits, np.ones((3, 3), np.uint8)) > 0] = 255
    blanc = max(4, int(BLANC_MAX * h))
    garde = np.ones(w, bool)
    encre = np.flatnonzero((g < ENCRE).any(0))
    if len(encre):
        bords = [0, *(int(x) for x in encre), w - 1]
        for a, b in zip(bords, bords[1:]):
            if b - a - 1 > blanc:
                garde[a + 1 + blanc // 2:b - (blanc - blanc // 2)] = False
    xs = np.flatnonzero(garde)
    return Image.fromarray(g[:, xs]), xs


def lit_resserre(images, lit):
    """Lettres lues par « lit » sur les bandes resserrées, rendues à leur place sur les bandes d'origine."""
    out = []
    for image in images:
        im, xs = resserre(image)

        def x(v):
            return float(xs[min(len(xs) - 1, max(0, int(v)))])
        out.append([(c, x(a), x(b), conf) for c, a, b, conf in lit([im])[0]])
    return out


def ppocr_decodeur(lexique, poids=None, modele=None, serre=False):
    """Lecteur PP-OCR dont chaque syllabe est départagée par le lexique (decodage_ctc) ; « serre » : bandes
    resserrées avant la lecture (resserre)."""
    from . import decodage_ctc
    _, alphabet = _ppocr_session(modele)
    dec = decodage_ctc.Decodeur(lexique, alphabet, **({} if poids is None else {'poids': poids}))

    def lit(images):
        return ppocr_lignes(images, modele, decodeur=dec)
    return (lambda images: lit_resserre(images, lit)) if serre else lit


def ppocr_lignes(images, modele=None, decodeur=None):
    """Reconnaissance de texte PP-OCRv5 « latin » (PaddleOCR, Apache-2.0, ONNX de RapidOCR) : même sortie que
    tesseract_lignes ; l'alphabet est dans les métadonnées du modèle (CTC : 0 = blanc, puis l'alphabet, puis
    l'espace)."""
    import numpy as np
    sess, alphabet = _ppocr_session(modele)
    out = []
    for im in images:
        g = im.convert('RGB')
        w, h = g.size
        larg = max(16, int(round(w * PPOCR_HAUT / h)))
        larg += (-larg) % 8
        a = np.asarray(g.resize((larg, PPOCR_HAUT)), np.float32) / 255.0
        x = ((a - 0.5) / 0.5).transpose(2, 0, 1)[None]
        p = sess.run(None, {'x': x})[0][0]  # [colonnes, classes] (probabilités)
        best = p.argmax(1)
        ech = w / len(best)
        if decodeur is not None:
            em = decodeur.decode(np.log(p + 1e-9))
            out.append([(c, d * ech, f * ech, float(p[int(d):max(int(d) + 1, int(round(f))), decodeur.classe[c]].max()) * 100
                         if c in decodeur.classe else 0.0) for c, d, f in em])
            continue
        lettres, prec, debut = [], 0, 0
        for t, k in enumerate(list(best) + [0]):
            if k != prec:
                if prec and prec < len(alphabet):
                    c = (debut + t) / 2 * ech
                    lettres.append((alphabet[prec], c - ech / 2, c + ech / 2, float(p[debut:t, prec].max()) * 100))
                debut = t
            prec = k
        out.append(lettres)
    return out


def repartit(lettres, syllabes, x0, marge=0.3, confiance=0):
    """Lettres lues sur une ligne (x relatifs à x0) rendues aux syllabes d'Audiveris de cette ligne : chaque lettre
    va à la syllabe dont la boîte contient son milieu (à défaut la plus proche, à moins de « marge » hauteurs) ;
    les lettres hors de toute syllabe (traits, bruit entre les mots) sont écartées. Renvoie {indice: texte}."""
    out = {}
    for c, a, b, conf in lettres:
        if c in TIRETS or conf < confiance:
            continue
        cx = x0 + (a + b) / 2
        best, dist = None, None
        for i, s in enumerate(syllabes):
            d = max(s['x'] - cx, cx - s['x'] - s['w'], 0)
            if dist is None or d < dist:
                best, dist = i, d
        if best is not None and dist <= marge * syllabes[best]['h']:
            out[best] = out.get(best, '') + c
    return out


class Lexique:
    """Fréquences des syllabes et des mots chantés (essais/lexique_paroles.py, réglage seulement) et trigrammes de
    lettres (lettres.Langue) : départagent les lectures d'une syllabe."""
    def __init__(self, syllabes, mots, langue=None):
        self.syl, self.mots, self.langue = syllabes, mots, langue

    @classmethod
    def charge(cls, chemin=LEXIQUE):
        import json
        from . import lettres
        d = json.loads(Path(chemin).read_text(encoding='utf-8'))
        return cls(d['syllabes'], d['mots'], lettres.langue())

    def syllabe(self, t):
        """Vraisemblance d'une syllabe : log de sa fréquence si elle est connue, sinon coût de ses lettres."""
        import math
        f = forme(t)
        if not f:
            return -6.0
        if f in self.syl:
            return math.log(1 + self.syl[f])
        return -self.langue.cout(f) / (len(f) + 1) if self.langue else -3.0

    def mot(self, syllabes):
        import math
        w = ''.join(forme(t) for t in syllabes)
        return BONUS_MOT + math.log(1 + self.mots[w]) if w in self.mots else 0.0


def choisit(candidats, syllabiques, lexique, prefere=1, accord=0.0):
    """Lecture retenue de chaque syllabe d'une ligne : candidats[i] = textes possibles de la syllabe i (le n°
    « prefere » gagne les égalités) ; les syllabes d'un même mot (begin ... end) sont choisies ensemble, d'après
    le lexique des mots puis celui des syllabes. accord : bonus par lecteur de plus qui a lu la même syllabe (vote
    entre lecteurs ; 0 = pas de vote)."""
    from itertools import product
    out, mot = [], []

    def options(i):
        o, voix = {}, {}
        for k, t in enumerate(candidats[i]):
            f = forme(t)
            if f:
                voix[f] = voix.get(f, 0) + 1
                if f not in o or k == prefere:
                    o[f] = (k == prefere, t)
        return [(p, t, voix[forme(t)]) for p, t in o.values()] or [(False, candidats[i][0], 0)]

    def ferme():
        if not mot:
            return
        opts = [options(i) for i in mot]
        combos = product(*opts) if _taille(opts) <= 512 else [tuple(o[0] for o in opts)]

        def score(c):
            textes = [t for _, t, _ in c]
            return (lexique.mot(textes) + sum(map(lexique.syllabe, textes)) + EGALITE * sum(p for p, _, _ in c)
                    + accord * sum(max(0, v - 1) for _, _, v in c))
        out.extend(t for _, t, _ in max(combos, key=score))
        mot.clear()

    for i, sy in enumerate(syllabiques):
        if sy in ('begin', 'single') or not mot:
            ferme()
        mot.append(i)
        if sy in ('end', 'single'):
            ferme()
    ferme()
    return out


def _taille(options):
    n = 1
    for o in options:
        n *= len(o)
    return n


def relit(root, omr, images, lecteur=tesseract_lignes, lexique=None, **reglages):
    """Remplace le texte des paroles du MusicXML (racine ET) par celui du lecteur de lignes, syllabe par syllabe ;
    avec un lexique, chaque syllabe garde la lecture d'Audiveris ou prend celle d'un des lecteurs (liste possible)
    selon le lexique. omr : livre d'Audiveris ; images(n° de page) -> image PIL de la page qu'Audiveris a lue.
    Renvoie le nombre de syllabes changées."""
    lecteurs = lecteur if isinstance(lecteur, (list, tuple)) else [lecteur]
    corr = correspondances(root, omr)
    if not corr:
        return 0
    par_ligne = {}  # (page, système, ligne) -> [(élément <lyric>, syllabe du livre)]
    for ly, s, pg, si in corr:
        par_ligne.setdefault((pg, si, s['ligne']), []).append((ly, s))
    cles = [k for k in par_ligne if images(k[0]) is not None]
    boites = boites_lignes([(k, s) for k in cles for _, s in par_ligne[k]])
    pages = {pg: images(pg) for pg in {k[0] for k in cles}}
    crops = [pages[k[0]].crop(boites[k]) for k in cles]
    lus = [lit(crops) for lit in lecteurs]
    changees = 0
    for n, k in enumerate(cles):
        ss = [s for _, s in par_ligne[k]]
        lys = [ly for ly, _ in par_ligne[k]]
        textes = [repartit(lu[n], ss, boites[k][0], **reglages) for lu in lus]
        if lexique is None:
            choix = [textes[0].get(i) for i in range(len(lys))]
        else:
            # candidats : Audiveris, puis chaque lecteur (« » s'il n'a rien lu là) ; le premier lecteur est préféré
            cands = [[ly.findtext('text') or ''] + [t.get(i, '') for t in textes] for i, ly in enumerate(lys)]
            choix = choisit(cands, [ly.findtext('syllabic') or 'single' for ly in lys], lexique)
        for ly, t in zip(lys, choix):
            if t and t != (ly.findtext('text') or ''):
                ly.find('text').text = t
                changees += 1
    return changees


def page_grise(gris, normalise=True):
    """Page en niveaux de gris dans la géométrie de la page binarisée lue par Audiveris (nettoyage.nettoie : même
    redressement, même mise à l'échelle), fond égalisé : les lettres y sont moins abîmées que par la binarisation."""
    import cv2
    from . import nettoyage
    h, w = gris.shape
    a = nettoyage.angle(gris)
    if abs(a) >= 0.1:
        M = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1)
        gris = cv2.warpAffine(gris, M, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    il = nettoyage.interligne(gris)
    if il and (il < 16 or il > 34):
        f = nettoyage.INTERLIGNE_VISEE / il
        gris = cv2.resize(gris, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC if f > 1 else cv2.INTER_AREA)
    if not normalise:
        return gris
    fond = cv2.morphologyEx(gris, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (31, 31)))
    return cv2.divide(gris, fond, scale=255)


def lecteurs_installes():
    """Lecteur de lignes à utiliser : le réseau entraîné sur nos paroles s'il est là (meilleur que Tesseract, et
    l'ajouter à Tesseract fait moins bien que lui seul), sinon Tesseract « best »."""
    if MODELE is not None:
        return [reseau_lignes]
    return [tesseract_lignes] if TESSERACT and TESSDATA else []


def lignes_lues(xml):
    """Fichier des lignes de paroles lues entières (place_paroles.ecrit_lignes) qui accompagne un MusicXML."""
    return Path(xml).with_suffix('.lignes.json')


def relit_fichier(xml, omr, dossier_pages, lecteurs=None):
    """Paroles du MusicXML d'Audiveris reprises avec son livre .omr.

    Avec PP-OCR (appli/outils/ppocr, chantier 05b) : syllabes rattachées à l'attaque qu'elles surmontent, puis
    chaque ligne de paroles (vue par Audiveris ou repérée sur l'image) relue sur toute la largeur, décodée avec le
    lexique et posée sur les attaques par programmation dynamique (place_paroles), puis rapprochée des textes
    liturgiques latins (texte_connu).

    Sans PP-OCR (chantier 05) : rattachement, syllabes lues hors des boîtes d'Audiveris, texte relu par le lecteur de
    lignes (lecteurs_installes() par défaut) et départagé par le lexique, lignes prises pour du texte ordinaire.

    Le fichier est réécrit s'il change ; sans livre .omr, rien ne change. Les lignes posées par place_paroles sont
    notées entières à côté (lignes_lues(xml)) pour être reposées sur les notes de homr. Renvoie le nombre de
    syllabes changées."""
    from PIL import Image
    from . import place_paroles, rattache_paroles, texte_connu
    lignes_lues(xml).unlink(missing_ok=True)
    if not Path(omr).exists():
        return 0

    def image(pg):
        f = Path(dossier_pages) / f'page{pg:03d}.png'
        return Image.open(f) if f.exists() else None
    root = ET.parse(xml).getroot()
    n = rattache_paroles.rattache(root, omr)
    lexique = Lexique.charge() if LEXIQUE.exists() else None
    if lecteurs is None and PPOCR is not None and lexique is not None:
        # le lecteur de lignes entraîné sur nos paroles, s'il est installé, vote avec PP-OCR
        lecteurs = [ppocr_decodeur(lexique)] + ([reseau_lignes] if MODELE is not None else [])
        lignes = []
        n += place_paroles.relit_et_place(root, omr, image, lecteurs, lexique=lexique, cherche_bandes=True,
                                          lignes_lues=lignes)
        n += texte_connu.corrige(root, texte_connu.latin())
        if lignes:
            place_paroles.ecrit_lignes(lignes, lignes_lues(xml))
    else:
        lecteurs = lecteurs_installes() if lecteurs is None else lecteurs
        if lecteurs:
            n += rattache_paroles.syllabes_hors_boites(root, omr, image, lecteurs[0])
            n += relit(root, omr, image, lecteurs, lexique=lexique)
            n += rattache_paroles.lignes_oubliees(root, omr, image, lecteurs[0])
    if n:
        ET.ElementTree(root).write(xml, encoding='utf-8', xml_declaration=True)
    return n
