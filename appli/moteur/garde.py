"""Garde-fous à l'entrée : un fichier déposé est examiné avant toute lecture.

Les fichiers déposés dans une appli publique sont imprévisibles (vides, abîmés, chiffrés, mal nommés, énormes).
On les écarte ici, vite et sans rien décoder en entier, avec un message qu'un choriste comprend, plutôt que de
laisser la lecture planter sur un message technique ou tourner pendant des heures.
"""
import io
import re
import zipfile
from pathlib import Path

TAILLE_MAX = 100 * 2**20      # la plus grosse partition de la base fait 27 Mo (scan de 4 pages)
PAGES_MAX = 150               # PDF numérique : 81 pages lues exactement en 36 à 55 s (200 pages : 16 s), ~200 Mo
PAGES_SCAN_MAX = 30           # scan : 20 à 40 s de reconnaissance optique par page
PIXELS_MAX = 80_000_000       # image : une page A4 à 600 points par pouce fait 35 millions de pixels
DEPLIE_MAX = 300 * 2**20      # archive .mxl / .mscz une fois décompressée

SIGNATURES = [(b'%PDF', 'un PDF', '.pdf'), (b'\x89PNG', 'une image PNG', '.png'),
              (b'\xff\xd8\xff', 'une image JPEG', '.jpg'), (b'II*\0', 'une image TIFF', '.tif'),
              (b'MM\0*', 'une image TIFF', '.tif'), (b'BM', 'une image BMP', '.bmp'),
              (b'PK\x03\x04', 'une archive (zip, .mxl, .mscz, ou document Word)', None),
              (b'GIF8', 'une image GIF', None), (b'RIFF', 'un fichier son ou vidéo', None),
              (b'ID3', 'un fichier son MP3', None),
              (b'\xd0\xcf\x11\xe0', 'un ancien document Office (Word, Excel)', None)]
EXPORTER = "Si vous avez la partition dans un logiciel de musique, exportez-la en MusicXML ou en PDF."


class FichierRefuse(Exception):
    """Le fichier ne peut pas être lu ; le message s'adresse directement au choriste."""


def examine(nom, data):
    """Lève FichierRefuse si le fichier ne peut pas donner une partition ; renvoie un petit résumé sinon."""
    ext = Path(nom).suffix.lower()
    if not data:
        raise FichierRefuse("Le fichier est vide (0 octet) : il s'est sans doute mal enregistré ou mal téléchargé. "
                            "Enregistrez-le à nouveau, puis redéposez-le.")
    if len(data) > TAILLE_MAX:
        raise FichierRefuse(f'Le fichier est trop lourd (plus de {TAILLE_MAX // 2**20} Mo). Pour un scan, rescannez '
                            'à 300 points par pouce, en noir et blanc ou en niveaux de gris.')
    if ext == '.pdf':
        return _pdf(data)
    if ext in ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp'):
        return _image(data, ext)
    if ext in ('.musicxml', '.xml'):
        return _xml(data, ('score-partwise', 'score-timewise'), 'MusicXML')
    if ext == '.mscx':
        return _xml(data, ('museScore',), 'MuseScore')
    if ext in ('.mxl', '.mscz'):
        return _archive(data, ext)
    return {}


def _nature(data):
    """Ce que le fichier est vraiment, d'après ses premiers octets : (description, extension) ou (None, None)."""
    for sig, quoi, ext in SIGNATURES:
        if data.startswith(sig):
            return quoi, ext
    debut = data[:400].lstrip(b'\xef\xbb\xbf \t\r\n').lower()
    if debut.startswith(b'<?xml') or debut.startswith(b'<score-') or b'<score-partwise' in debut:
        return 'un fichier XML (peut-être un MusicXML)', '.musicxml'
    if debut.startswith(b'<!doctype html') or debut.startswith(b'<html'):
        return 'une page web', None
    return None, None


def _mauvaise_extension(data, attendu, ext_attendue=None):
    quoi, ext = _nature(data)
    if quoi and ext != ext_attendue:
        conseil = f' Renommez-le en « {ext} » puis redéposez-le.' if ext else f' {EXPORTER}'
        return FichierRefuse(f"Ce fichier porte le nom d'{attendu} mais c'est en fait {quoi}.{conseil}")
    return FichierRefuse(f"Ce fichier n'est pas {attendu} lisible : il est abîmé, ou ce n'est pas une partition. "
                         f'{EXPORTER}')


def _pdf(data):
    import pymupdf
    if b'%PDF' not in data[:1024]:
        raise _mauvaise_extension(data, 'un PDF', '.pdf')
    try:
        doc = pymupdf.open(stream=data, filetype='pdf')
    except Exception:  # noqa: BLE001 - toute erreur d'ouverture veut dire « PDF abîmé »
        raise FichierRefuse('Ce PDF est abîmé ou incomplet : il ne s\'ouvre pas. Téléchargez-le ou exportez-le à '
                            'nouveau.') from None
    with doc:
        if doc.needs_pass:
            raise FichierRefuse('Ce PDF est protégé par un mot de passe : il ne peut pas être lu. Ouvrez-le avec son '
                                'mot de passe et enregistrez une copie sans protection (Imprimer > « Enregistrer au '
                                'format PDF »), ou demandez la partition sans protection.')
        n = len(doc)
        if n == 0:
            raise FichierRefuse("Ce PDF ne contient aucune page : il est abîmé ou incomplet. Téléchargez-le ou "
                                "exportez-le à nouveau.")
        if n > PAGES_MAX:
            raise FichierRefuse(f'Ce PDF a {n} pages : c\'est trop pour une seule partition ({PAGES_MAX} pages au '
                                'plus). Si c\'est un recueil, gardez seulement les pages du chant voulu (par exemple '
                                'avec « Imprimer > pages … > Enregistrer au format PDF »).')
        scans, grande, blanches = 0, 0.0, 0
        for page in doc:
            try:
                images, dessins = page.get_images(), len(page.get_drawings())
                blanche = not images and not dessins and not page.get_text('text').strip()
            except Exception:  # noqa: BLE001
                raise FichierRefuse(f'La page {page.number + 1} de ce PDF est abîmée. Téléchargez-le ou exportez-le '
                                    'à nouveau.') from None
            r = page.rect
            grande = max(grande, r.width * r.height)
            scans += bool(images) and dessins < 50  # même critère que nettoyage.est_scan
            blanches += blanche
        if blanches == n:
            quoi = 'Ce PDF ne contient que des pages blanches' if n > 1 else 'La page de ce PDF est blanche'
            raise FichierRefuse(f"{quoi} : il n'y a rien à lire. Vérifiez que c'est le bon fichier, ou exportez-le à "
                                "nouveau.")
        if scans > PAGES_SCAN_MAX:
            raise FichierRefuse(f'Ce PDF scanné a {n} pages : la reconnaissance optique prendrait trop longtemps '
                                f'({PAGES_SCAN_MAX} pages au plus, environ 30 secondes chacune). Gardez seulement '
                                'les pages du chant voulu.')
        # pages rendues à 300 points par pouce pour la reconnaissance optique : (300 / 72)² pixels par point²
        if scans and grande * (300 / 72) ** 2 > PIXELS_MAX * 2:
            raise FichierRefuse('Les pages de ce PDF sont immenses (format affiche) : la reconnaissance optique ne '
                                'peut pas les traiter. Exportez ou scannez la partition au format A4.')
        return {'pages': n, 'scans': scans}


def _image(data, ext):
    import warnings
    from PIL import Image
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', Image.DecompressionBombWarning)
            im = Image.open(io.BytesIO(data))  # lit seulement l'en-tête : taille connue sans décoder l'image
        largeur, hauteur = im.size
    except Image.DecompressionBombError:
        raise FichierRefuse(f'Cette image est immense (plus de {2 * Image.MAX_IMAGE_PIXELS // 1_000_000} millions '
                            f'de pixels ; {PIXELS_MAX // 1_000_000} millions au plus). Réduisez-la ou rescannez la '
                            'partition à 300 points par pouce.') from None
    except Exception:  # noqa: BLE001
        attendue = {'.jpeg': '.jpg', '.tiff': '.tif'}.get(ext, ext)
        raise _mauvaise_extension(data, f'une image {ext.lstrip(".").upper()}', attendue) from None
    if largeur * hauteur > PIXELS_MAX:
        raise FichierRefuse(f'Cette image est immense ({largeur} × {hauteur} pixels, {largeur * hauteur / 1e6:.0f} '
                            f'millions de pixels ; {PIXELS_MAX // 1_000_000} millions au plus). Réduisez-la ou '
                            'rescannez la partition à 300 points par pouce.')
    if min(largeur, hauteur) < 300:
        raise FichierRefuse(f'Cette image est trop petite ({largeur} × {hauteur} pixels) pour qu\'on y lise des '
                            'notes. Photographiez ou scannez la partition en plus grand (300 points par pouce).')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', Image.DecompressionBombWarning)
            Image.open(io.BytesIO(data)).verify()
    except Exception:  # noqa: BLE001
        raise FichierRefuse('Cette image est abîmée ou incomplète. Enregistrez-la à nouveau, puis redéposez-la.') \
            from None
    return {'pixels': largeur * hauteur}


class _Entites(Exception):
    pass


def _xml(data, racines, quoi):
    """Fichier bien formé, de la bonne racine, sans déclaration d'entité. Lecture au fil de l'eau (expat) : aucun
    arbre n'est construit, la mémoire reste bornée même pour 100 Mo de XML."""
    from xml.parsers import expat
    vues = []

    def debut(nom, attributs):
        if not vues:
            vues.append(nom.rsplit('}', 1)[-1].rsplit(':', 1)[-1])

    def entite(*args):  # entités en cascade (« milliard de rires ») : de quoi saturer la mémoire en quelques Ko
        raise _Entites
    p = expat.ParserCreate()
    p.StartElementHandler, p.EntityDeclHandler = debut, entite
    try:
        p.Parse(data, True)
    except _Entites:
        raise FichierRefuse(f"Ce fichier {quoi} contient des constructions qu'on n'accepte pas (entités XML). "
                            f'{EXPORTER}') from None
    except expat.ExpatError as e:
        if not _nature(data)[0] or _nature(data)[1] == '.musicxml':
            ou = f' (vers la ligne {e.lineno})' if getattr(e, 'lineno', None) else ''
            raise FichierRefuse(f"Ce fichier {quoi} est abîmé ou incomplet{ou} : il s'est sans doute mal "
                                'enregistré ou mal téléchargé. Exportez-le à nouveau depuis votre logiciel.') \
                from None
        raise _mauvaise_extension(data, f'un fichier {quoi}') from None
    racine = vues[0] if vues else None
    if racine not in racines:
        raise FichierRefuse(f"Ce fichier XML n'est pas une partition {quoi}. {EXPORTER}")
    return {}


def _archive(data, ext):
    quoi = 'MuseScore (.mscz)' if ext == '.mscz' else 'MusicXML compressé (.mxl)'
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise _mauvaise_extension(data, f'un fichier {quoi}')
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = z.infolist()
            if sum(i.file_size for i in infos) > DEPLIE_MAX:
                raise FichierRefuse(f'Ce fichier {quoi} est anormalement gros une fois ouvert. {EXPORTER}')
            noms = [i.filename.lower() for i in infos]
            if z.testzip() is not None:
                raise zipfile.BadZipFile
    except FichierRefuse:
        raise
    except Exception:  # noqa: BLE001 - BadZipFile, zlib.error, lzma.LZMAError, EOFError… : toujours « abîmé »
        raise FichierRefuse(f'Ce fichier {quoi} est abîmé ou incomplet. Enregistrez-le ou exportez-le à nouveau.') \
            from None
    attendu = ('.mscx',) if ext == '.mscz' else ('.musicxml', '.xml')
    if not any(n.endswith(attendu) for n in noms if not n.startswith('meta-inf/')):
        if any(n.startswith('word/') for n in noms):
            raise FichierRefuse(f"Ce fichier est un document Word, pas un fichier {quoi}. {EXPORTER}")
        raise FichierRefuse(f"Ce fichier {quoi} ne contient pas de partition. {EXPORTER}")
    return {}


# --- messages d'erreur pour un choriste -------------------------------------------------------------

TECHNIQUE = re.compile(r'Traceback|Error\b|Exception|NoneType|object has no|Errno|\[Win|OpenCV|^[A-Z]\w+: ', re.M)
TRADUCTIONS = [
    (r'CalledProcessError.*(MuseScore|mscore)',
     "MuseScore n'a pas pu ouvrir ce fichier : il est peut-être abîmé, ou enregistré par une version de MuseScore "
     "plus récente que celle de cet appareil. Ouvrez-le dans MuseScore et exportez-le en MusicXML (Fichier > "
     "Exporter), puis déposez le fichier exporté."),
    (r'TimeoutExpired',
     "La lecture a pris beaucoup trop de temps et a été abandonnée. Essayez avec moins de pages, ou avec un fichier "
     "MusicXML exporté depuis votre logiciel."),
    (r'MemoryError|bad allocation|Insufficient memory|Out ?Of ?Memory|Unable to allocate',
     "La partition est trop lourde pour la mémoire de cet appareil. Fermez d'autres applications et réessayez, ou "
     "déposez moins de pages."),
    (r'Too large image',
     "Les pages sont trop grandes pour la reconnaissance optique. Rescannez la partition au format A4, à 300 points "
     "par pouce."),
    (r'Fichier MusicXML illisible',
     "Ce fichier MusicXML est abîmé ou incomplet : il s'est sans doute mal enregistré ou mal téléchargé. "
     "Exportez-le à nouveau depuis votre logiciel."),
    (r'No space left|disk full|ENOSPC|\[Errno 28\]',
     "L'espace de stockage de cet appareil est plein : libérez de la place, puis réessayez."),
    # calcul des modèles (onnxruntime, onnxruntime-web en WebGPU ou WASM) : la partition, déjà lue, n'y est pour rien
    (r'OrtRun|ONNXRuntimeError|onnxruntime|WebGPU|GPUDevice|GPUBuffer',
     "Le moteur de calcul des voix a rencontré une erreur interne : votre partition n'y est pour rien. Relancez la "
     "génération ; si cela recommence, rechargez la page (ou relancez l'appli) et signalez le problème avec le détail "
     "technique."),
]
INCONNUE = ("cette partition contient quelque chose que l'appli ne sait pas encore traiter. Essayez de l'exporter en "
            "MusicXML (ou en PDF) depuis votre logiciel, ou déposez une autre version de la partition.")
# génération : la partition est déjà lue ; la déposer à nouveau ou l'exporter autrement n'y changerait rien
GENERATION = ("un cas imprévu s'est produit pendant le calcul des voix. Relancez la génération ; si cela recommence, "
              "signalez le problème avec le détail technique.")


def pour_choriste(texte, quoi='La lecture', conseil=INCONNUE):
    """(message compréhensible, détail technique ou None). Un message déjà clair est gardé tel quel."""
    texte = str(texte or '').strip()
    for motif, message in TRADUCTIONS:
        if re.search(motif, texte, re.I | re.S):
            return message, texte or None
    if texte and not TECHNIQUE.search(texte):
        return texte, None
    return f'{quoi} a échoué : {conseil}', texte or None
