"""homr (lecture des scans) appelé comme une bibliothèque, avec la place de ses notes sur la page (chantier 07h).

Sert à deux endroits, avec le même code :
  - lancé comme programme par l'interpréteur de homr (« python homr_lecteur.py page.png », environnement de homr
    natif ou sous WSL ; lecture._homr), il écrit page.musicxml (le même que « homr page.png », sans le titre) et
    page.positions.json (positions_page : portées et attaques en pixels de la page, pour poser les paroles sans
    Audiveris, paroles_homr.py) ;
  - dans le navigateur (site, navigateur/homr_page.mjs), sous Pyodide.

Le code Python de homr 0.7.0 (préparation de l'image, portées, notes, écriture du MusicXML) tourne tel quel sous
Pyodide ; seul son appui natif, onnxruntime, est remplacé par un faux module dont les sessions envoient le calcul
ailleurs :
  - dans le navigateur, à onnxruntime-web (homr_page.mjs : segmentation et encodeur en WebGPU ou WASM, décodeur en
    WASM, car ses nœuds fusionnés SkipLayerNormalization échouent en WebGPU, note d'étude interne) ;
  - en Python natif, au vrai onnxruntime (MoteurNatif) : même chemin de code, pour comparer au navigateur.

Les trois modèles sont ceux de homr 0.7.0 en float32 (segnet_308, encodeur et décodeur du modèle 396), comme homr
sur le processeur. Pas de recherche du titre (homr la confie à RapidOCR, un autre lecteur ONNX, dans un fil) : le
titre reste vide ; l'appli ne s'en sert pas pour les notes.

Le cache du décodeur (32 tenseurs qui grandissent à chaque pas) reste du côté du moteur : Python n'en tient que des
poignées (Poignee), pour ne pas le recopier à chaque pas.

installe(moteur) branche homr sur lecture._homr dans le navigateur (lecture.omr lit les scans par homr seul).
Ce module n'importe rien du moteur au chargement : l'interpréteur de homr le lance seul.
"""
import os
import sys
import time
import types
from pathlib import Path

import numpy as np

GENRES = (('segnet', 'segmentation'), ('encoder', 'encodeur'), ('decoder', 'decodeur'),
          # code principal de homr (modèle 617) : relations des portées (systèmes), morceaux de portée, chiffres
          ('staff_relations', 'relations'), ('staff_pieces', 'pieces'), ('numbers', 'chiffres'))
# petits modèles du code principal de homr : toutes leurs sorties rendues à Python, demandées par run(None, ...)
PETITS = ('relations', 'pieces', 'chiffres')
MOTIFS = {'segmentation': 'segmentation/segnet_*.onnx', 'encodeur': 'transformer/encoder_*[0-9a-f].onnx',
          'decodeur': 'transformer/decoder_*[0-9a-f].onnx', 'relations': 'staff_relations/staff_relations_*.onnx',
          'pieces': 'staff_relations/staff_pieces_*.onnx', 'chiffres': 'number_recognition/numbers_*.onnx'}
SORTIES_LEGERES = ('out_rhythms', 'out_pitchs', 'out_lifts', 'out_positions', 'out_articulations', 'out_slurs',
                   'attention', 'output')
STATS = {'appels': {}, 'secondes': {}}


def genre_de(chemin):
    nom = Path(chemin).name
    return next((g for motif, g in GENRES if nom.startswith(motif)), None)


class Poignee:
    """Tenseur gardé par le moteur (cache du décodeur) : Python n'en a que le numéro."""

    def __init__(self, n, forme=None):
        self.n, self.forme = n, forme

    def numpy(self):
        raise RuntimeError('tenseur gardé par le moteur : non lisible depuis Python')


class _Valeur:
    """OrtValue : un tableau numpy ou une poignée."""

    def __init__(self, x):
        self.x = x

    def numpy(self):
        return self.x.numpy() if isinstance(self.x, Poignee) else self.x

    @staticmethod
    def ortvalue_from_numpy(a, *args, **kwargs):
        return _Valeur(np.ascontiguousarray(a))


class _Liaison:
    """io_binding d'onnxruntime : entrées et sorties nommées, calcul par run_with_iobinding."""

    def __init__(self, session):
        self.session, self.entrees, self.noms_sorties, self.sorties = session, {}, [], []

    def bind_cpu_input(self, nom, a):
        self.entrees[nom] = np.ascontiguousarray(a)

    def bind_ortvalue_input(self, nom, v):
        self.entrees[nom] = v.x

    def bind_output(self, nom, *args, **kwargs):
        if nom not in self.noms_sorties:
            self.noms_sorties.append(nom)

    def get_outputs(self):
        return self.sorties


class _Entree:
    def __init__(self, nom):
        self.name = nom


def faux_onnxruntime(moteur):
    """Module « onnxruntime » pour homr : moteur(genre, entrées {nom: numpy | Poignee}, noms des sorties) rend une
    liste (numpy pour les sorties légères, Poignee pour le cache du décodeur)."""

    class InferenceSession:
        def __init__(self, chemin, sess_options=None, providers=None, **kwargs):
            self.genre = genre_de(chemin)
            if self.genre is None:
                raise NotImplementedError(f'modèle de homr non pris en charge : {chemin}')

        def get_inputs(self):
            return [_Entree('input')]

        def get_outputs(self):
            return [_Entree('output')]

        def get_providers(self):
            return ['CPUExecutionProvider']

        def io_binding(self):
            return _Liaison(self)

        def run_with_iobinding(self, iobinding=None, run_options=None):
            li = iobinding
            noms = li.noms_sorties or ['output']
            t = time.perf_counter()
            li.sorties = [_Valeur(x) for x in moteur(self.genre, li.entrees, noms)]
            STATS['appels'][self.genre] = STATS['appels'].get(self.genre, 0) + 1
            STATS['secondes'][self.genre] = STATS['secondes'].get(self.genre, 0) + time.perf_counter() - t
            # le décodeur relie de nouvelles entrées à chaque pas : celles du pas fini ne servent plus
            li.entrees = {}

        def run(self, noms, feed, run_options=None):
            # run(None, ...) : toutes les sorties ([] pour le moteur) pour les petits modèles, « output » sinon
            noms = list(noms) if noms else ([] if self.genre in PETITS else ['output'])
            t = time.perf_counter()
            out = [x for x in moteur(self.genre, dict(feed), noms)]
            STATS['appels'][self.genre] = STATS['appels'].get(self.genre, 0) + 1
            STATS['secondes'][self.genre] = STATS['secondes'].get(self.genre, 0) + time.perf_counter() - t
            return out

    m = types.ModuleType('onnxruntime')
    m.InferenceSession = InferenceSession
    m.OrtValue = _Valeur
    m.SessionOptions = lambda: types.SimpleNamespace(intra_op_num_threads=0, graph_optimization_level=None)
    m.get_available_providers = lambda: ['CPUExecutionProvider']
    m.set_default_logger_severity = lambda n: None
    m.preload_dlls = lambda *a, **k: None
    return m


class MoteurNatif:
    """Le vrai onnxruntime (processeur), derrière la même interface que le navigateur : poignées comprises."""

    def __init__(self, dossier_homr, fils=0):
        import onnxruntime as ort  # le vrai, importé avant d'installer le faux
        self.ort, self.dossier, self.fils, self.s, self.gardes, self.n = ort, Path(dossier_homr), fils, {}, {}, 0

    def session(self, genre):
        if genre not in self.s:
            f = sorted(self.dossier.glob(MOTIFS[genre]))[0]
            so = self.ort.SessionOptions()
            so.intra_op_num_threads = self.fils  # 0 : tous les cœurs, comme homr
            self.s[genre] = self.ort.InferenceSession(str(f), so, providers=['CPUExecutionProvider'])
        return self.s[genre]

    def __call__(self, genre, entrees, noms):
        feed = {}
        for k, v in entrees.items():
            feed[k] = self.gardes.pop(v.n) if isinstance(v, Poignee) else v
        if not noms:
            noms = [o.name for o in self.session(genre).get_outputs()]
        sorties = self.session(genre).run(noms, feed)
        out = []
        for nom, x in zip(noms, sorties):
            if nom in SORTIES_LEGERES or genre in PETITS:
                out.append(x)
            else:
                self.n += 1
                self.gardes[self.n] = x
                out.append(Poignee(self.n, x.shape))
        return out


def moteur_navigateur():
    """Calcul par onnxruntime-web (globalThis.chorusHomr.onnx de homr_page.mjs) ; Python attend la promesse (JSPI)."""
    import js
    from pyodide.ffi import run_sync, to_js

    from . import cession

    def moteur(genre, entrees, noms):
        # le calcul en WASM ne rend jamais la main au Worker : sans cette cession, l'examen d'un autre fichier ou la
        # liste des projets attendait la fin de la page (plus d'une minute)
        cession.cede()
        cession.verifie()  # partition supprimée pendant sa lecture : on s'arrête ici, pas à la page suivante
        cles = list(entrees)
        tableaux = [entrees[k] if not isinstance(entrees[k], Poignee) else None for k in cles]
        poignees = [entrees[k].n if isinstance(entrees[k], Poignee) else -1 for k in cles]
        res = run_sync(js.chorusHomr.onnx(genre, to_js(cles), tableaux, to_js(poignees), to_js(noms)))
        out = []
        for r in res:  # noms vide (run(None, ...) d'un petit modèle) : toutes les sorties rendues par le moteur
            if r.poignee >= 0:
                out.append(Poignee(int(r.poignee), [int(d) for d in r.dims]))
            else:
                dt = {'float32': np.float32, 'int64': np.int64, 'float16': np.float16, 'int32': np.int32,
                      'bool': np.bool_, 'uint8': np.uint8}[r.type]
                out.append(np.frombuffer(r.data.to_bytes(), dtype=dt).reshape([int(d) for d in r.dims]).copy())
        return out
    return moteur


def importe_homr(moteur, dossier=None):
    """Importe homr avec le faux onnxruntime (le module de la synthèse, s'il est installé, est remis après) ; sans
    recherche du titre (RapidOCR et son fil) ni téléchargement des poids. Rend le module homr.main."""
    if dossier is not None and str(dossier) not in sys.path:
        sys.path.insert(0, str(dossier))
    avant = sys.modules.get('onnxruntime')
    faux = sys.modules['onnxruntime'] = faux_onnxruntime(moteur)
    try:
        titre = types.ModuleType('homr.title_detection')
        titre.detect_title = lambda debug, staff: _Fait('')
        titre.download_ocr_weights = lambda: None
        sys.modules['homr.title_detection'] = titre
        tele = types.ModuleType('homr.download_utils')
        tele.download_file = tele.unzip_file = lambda *a, **k: None
        sys.modules['homr.download_utils'] = tele
        try:
            import lzma  # noqa: F401
        except ImportError:  # Pyodide : lzma n'y sert qu'au cache de segmentation de homr, jamais utilisé ici
            sys.modules['lzma'] = types.ModuleType('lzma')
        try:
            import pypdfium2  # noqa: F401
        except ImportError:  # Pyodide : le code principal de homr l'importe pour lire les PDF, jamais ici
            sys.modules['pypdfium2'] = types.ModuleType('pypdfium2')
        import homr.main as hm
        import homr.segmentation.inference_segnet  # noqa: F401 - liés au faux module dès maintenant
        import homr.transformer.decoder_inference  # noqa: F401
        import homr.transformer.encoder_inference  # noqa: F401
        import importlib
        # code principal (617) seulement : ses petits modèles importent onnxruntime à l'ouverture de leur session,
        # bien après cet import ; leur session est donc prise ici au faux module
        for nom, classe in (('homr.staff_relations', 'StaffRelationModel'), ('homr.number_recognition', 'NumberReader')):
            try:
                c = getattr(importlib.import_module(nom), classe)
            except (ImportError, AttributeError):
                continue
            c.__init__ = _ouvre_faux(faux, c.__init__.__defaults__)
        _aligne_parties()
    finally:
        if avant is not None:
            sys.modules['onnxruntime'] = avant
        else:
            del sys.modules['onnxruntime']
    return hm


PARTIES_EN_HAUT = True  # code principal de homr : système réduit rangé dans les parties du haut (chantier 07q)


def _aligne_parties():
    """Code principal de homr (617) : quand le nombre de portées change d'un système à l'autre sans qu'il sache dire
    à quelles parties vont celles d'un système réduit (Kyrie à 2 portées puis Gloria à 4), homr lit chaque portée à
    part, bout à bout dans une seule partie : pupitres et paroles sont perdus pour toute la page. Ici, comme homr
    0.7.0, les portées d'un système réduit vont aux parties du haut, dans l'ordre (les autres parties s'y taisent),
    mais une accolade vue par homr reste une accolade : « voix, piano » puis « trois voix, piano », le piano du
    premier système va au piano, pas à la deuxième voix (_places)."""
    try:
        import homr.staff_parsing as sp
    except ImportError:
        return
    avant = getattr(sp, '_assign_parts', None)
    if avant is None or getattr(avant, 'chorus', False):
        return

    def _assign_parts(staffs):
        r = avant(staffs)
        if r is None and PARTIES_EN_HAUT:
            r = _places([tuple(bool(getattr(s, 'is_grandstaff', False)) for s in row.staffs) for row in staffs])
        return r
    _assign_parts.chorus = True
    sp._assign_parts = _assign_parts


def _places(formes):
    """Parties des portées de chaque système. formes : par système, une accolade (True) ou une portée seule (False)
    par portée de homr. Les parties sont celles d'un système le plus fourni ; un système réduit y prend les premières
    places de même forme, dans l'ordre, ou à défaut les parties du haut."""
    from itertools import combinations
    n = max(map(len, formes))
    grandes = [f for f in formes if len(f) == n]
    out = []
    for f in formes:
        rang = tuple(range(len(f)))
        out.append(rang if len(f) == n else next(
            (c for g in grandes for c in combinations(range(n), len(f)) if tuple(g[k] for k in c) == f), rang))
    return out


def _ouvre_faux(faux, defauts):
    def __init__(self, path=(defauts or (None,))[0]):
        self.session = faux.InferenceSession(path, providers=['CPUExecutionProvider'])
    return __init__


class _Fait:
    def __init__(self, x):
        self.x = x

    def result(self, *a):
        return self.x


def lit_page(hm, png, positions=True):
    """homr sur une image (comme « homr page.png ») : écrit page.musicxml à côté ; le rend, ou None.
    positions : écrit aussi page.positions.json (positions_page), la place des portées et des attaques sur l'image."""
    import dataclasses
    principal_ = _homr_principal(hm)
    if principal_:  # code principal de homr (modèle 617) : un champ de plus, title_detection, coupé
        n = len(dataclasses.fields(hm.ProcessingConfig))
        config = hm.ProcessingConfig(*([False] * 4 + [-1] + [False] * (n - 5)))
    else:
        config = hm.ProcessingConfig(False, False, False, False, -1, False, False, False)
    args = hm.XmlGeneratorArguments(False, None, None)
    xml = Path(png).with_suffix('.musicxml')
    rel = ((_ReleveMain if principal_ else _Releve)(hm)) if positions else None
    try:
        hm.process_image(str(png), config, args)
    except Exception:  # noqa: BLE001 - comme homr en ligne de commande : pas de MusicXML
        import traceback
        traceback.print_exc()
        return None
    finally:
        if rel is not None:
            rel.retire()
    if rel is not None and xml.exists():
        import json
        try:
            pos = rel.positions()
            if 'largeur' not in pos:  # code principal : pixels de l'image donnée à homr, telle quelle
                mesures_par_imgpos(pos, xml.read_text(encoding='utf-8'))
                import cv2
                h, w = cv2.imread(str(png), cv2.IMREAD_GRAYSCALE).shape[:2]
                pos['largeur'], pos['hauteur'] = w, h
            Path(png).with_suffix('.positions.json').write_text(json.dumps(pos), encoding='utf-8')
        except Exception:  # noqa: BLE001 - les positions sont un plus : le MusicXML reste
            import traceback
            traceback.print_exc()
    return xml if xml.exists() else None


def _homr_principal(hm):
    """Vrai pour le code principal de homr (après 0.7.1 : modèle 617, relations des portées, chiffres), dont les notes
    portent déjà leur place sur l'image d'entrée (EncodedSymbol.image_coordinates)."""
    return hasattr(hm, 'detect_single_staffs')


def mesures_par_imgpos(pos, texte):
    """Code principal de homr : chaque attaque prend le rang de mesure de la note du MusicXML écrite à la même place
    (commentaire « imgpos: x, y », la place que homr donne à la note sur l'image). Le compte des barres du flux de homr
    ne suffit pas : une partie absente d'un système (deuxième chœur pendant le Kyrie) y est remplie de mesures de
    silences dans le MusicXML, pas dans le flux. Une attaque sans note à sa place garde son rang compté."""
    import re
    parts = re.split(r'<part\s+id=', texte)[1:]
    for v, (corps, attaques) in enumerate(zip(parts, pos.get('parties', []))):
        place = []  # (x, y, rang de la mesure) ; homr arrondit la place à sa façon : au plus près, à 2 pixels
        for k, m in enumerate(re.split(r'<measure\b', corps)[1:]):
            place += [(float(x), float(y), k) for x, y in re.findall(r'imgpos:\s*(-?[\d.]+),\s*(-?[\d.]+)', m)]
        for a in attaques:
            if a.get('x') is not None and place:
                d, k = min((abs(x - a['x']) + abs(y - a['y']), k) for x, y, k in place)
                if d <= 2:
                    a['mesure'] = k


class _ReleveMain:
    """_Releve pour le code principal de homr : même page.positions.json. homr y ramène lui-même chaque note sur
    l'image d'entrée (page_to_input_image) : on ne relève que la boîte de chaque portée, ramenée de même, et les
    voix finales ; les instants viennent de group_into_chords (début de chaque groupe dans la mesure)."""

    def __init__(self, hm):
        import homr.staff_parsing as sp
        self.hm, self.sp = hm, sp
        self.portees, self.voix, self.rangs = {}, None, []
        self.avant = (sp.parse_staff_image, hm.generate_xml, hm.parse_staffs)

        def parse_staffs(debug, staffs, *a, **k):
            self.rangs = list(staffs)  # systèmes de la page (MultiStaff), de haut en bas
            return self.avant[2](debug, staffs, *a, **k)

        def parse_staff_image(debug, index, staff, image, regions, config, page_to_input_image=None, *a, **k):
            vers = page_to_input_image or (lambda p: p)
            res = self.avant[0](debug, index, staff, image, regions, config, *([page_to_input_image] if
                                page_to_input_image is not None else []), *a, **k)
            g, h = vers((float(staff.min_x), float(staff.min_y)))
            d, b = vers((float(staff.max_x), float(staff.max_y)))
            x0, y0 = vers((float(staff.min_x), 0.0))
            x1, y1 = vers((float(staff.min_x), float(staff.average_unit_size)))
            self.portees[index] = {'gauche': float(g), 'droite': float(d), 'haut': float(h), 'bas': float(b),
                                   'interligne': float(abs(y1 - y0))}
            # système de la portée : homr ne numérote pas ses portées voix × système quand un système en a moins
            sy = next((r for r, row in enumerate(self.rangs) if any(x is staff for x in row.staffs)), None)
            if sy is not None:
                self.portees[index]['systeme'] = sy
            for s_ in res:
                s_.portee_homr = index
            return res

        def generate_xml(args, staffs, title, *a, **k):
            self.voix = staffs
            return self.avant[1](args, staffs, title, *a, **k)
        sp.parse_staff_image, hm.generate_xml, hm.parse_staffs = parse_staff_image, generate_xml, parse_staffs

    def retire(self):
        self.sp.parse_staff_image, self.hm.generate_xml, self.hm.parse_staffs = self.avant

    def positions(self):
        """Comme _Releve.positions ; échelle 1 (pixels de l'image donnée à homr), jamais recadrée."""
        from homr.music_xml.tokens import group_into_chords
        out = {'echelle': 1.0, 'recadree': False, 'portees': {str(i): p for i, p in self.portees.items()},
               'parties': []}
        for voix in self.voix or []:
            attaques, mesure, rang, pleine = [], 0, 0, False
            for g in group_into_chords(voix):
                if g.is_barline():
                    # barre en tête de chaque portée (début de système) : ne ferme pas une mesure vide
                    if pleine:
                        mesure, rang, pleine = mesure + 1, 0, False
                    continue
                if not g.is_notes():
                    continue
                pleine = True
                s_ = next((z for z in g.symbols if getattr(z, 'image_coordinates', None) is not None), g.symbols[0])
                c = getattr(s_, 'image_coordinates', None)
                x, y = (float(c[0]), float(c[1])) if c is not None else (None, None)
                attaques.append({'portee': getattr(s_, 'portee_homr', None), 'mesure': mesure, 'rang': rang,
                                 't': float(4 * g.start), 'x': x, 'y': y,
                                 'silence': all(z.rhythm.startswith('rest') for z in g.symbols)})
                rang += 1
            out['parties'].append(attaques)
        # voix (partie) de chaque portée : celle dont les attaques y sont
        for v, attaques in enumerate(out['parties']):
            for a in attaques:
                p = out['portees'].get(str(a['portee']))
                if p is not None:
                    p.setdefault('voix', v)
        return out


class _Releve:
    """Relève, pendant que homr lit une page, ce qu'il faut pour placer ses notes sur l'image (paroles sans
    Audiveris) : tailles de l'image (homr la redimensionne), boîte de chaque portée, zone découpée pour le décodeur,
    et les voix finales (symboles avec la position (x, y) que le décodeur donne sur l'image de la portée)."""

    def __init__(self, hm):
        import homr.staff_parsing as sp
        self.hm, self.sp = hm, sp
        self.tailles, self.portees, self.voix = [], {}, None
        self.avant = (hm.autocrop, hm.resize_image, sp.parse_staff_image, hm.generate_xml)

        def autocrop(img):
            out = self.avant[0](img)
            self.tailles.append(('origine', img.shape[:2]))
            self.tailles.append(('recadree', out.shape[:2]))
            return out

        def resize_image(img):
            out = self.avant[1](img)
            self.tailles.append(('redimensionnee', out.shape[:2]))
            return out

        def parse_staff_image(debug, index, staff, image, regions, config):
            region = sp._calculate_region(staff, regions)
            dims = sp.get_tr_omr_canvas_size((int(region[3] - region[1]), int(region[2] - region[0])))
            res = self.avant[2](debug, index, staff, image, regions, config)
            self.portees[index] = {'region': [float(v) for v in region], 'canevas': [int(dims[0]), int(dims[1])],
                                   'gauche': float(staff.min_x), 'droite': float(staff.max_x),
                                   'haut': float(staff.min_y), 'bas': float(staff.max_y),
                                   'interligne': float(staff.average_unit_size)}
            for s in res:
                s.portee_homr = index
            return res

        def generate_xml(args, staffs, title):
            self.voix = staffs
            return self.avant[3](args, staffs, title)
        hm.autocrop, hm.resize_image, sp.parse_staff_image, hm.generate_xml = (autocrop, resize_image,
                                                                               parse_staff_image, generate_xml)

    def retire(self):
        self.hm.autocrop, self.hm.resize_image, self.sp.parse_staff_image, self.hm.generate_xml = self.avant

    def positions(self):
        """{'echelle', 'recadree', 'portees': {indice: boîte en pixels de la page}, 'parties': [[attaque]]} ; une
        attaque = {'portee', 'mesure' (rang dans la partie, à partir de 0), 'rang' (dans la mesure), 't' (noires
        depuis le début de la mesure), 'x', 'y' (pixels de la page, None si le décodeur n'en donne pas), 'silence'}.
        Mesures comptées comme music_xml_generator.build_measures (barres, reprises)."""
        from homr.music_xml_generator import add_tuplet_start_stop, group_into_chords
        t = dict(self.tailles)
        (H0, W0), (H1, W1), (H2, W2) = t['origine'], t['recadree'], t.get('redimensionnee', t['recadree'])
        e = W1 / W2  # pixels de la page par pixel de l'image de homr (redimensionnée)
        out = {'echelle': e, 'recadree': (H0, W0) != (H1, W1), 'largeur': W0, 'hauteur': H0, 'portees': {},
               'parties': []}
        for i, p in self.portees.items():
            out['portees'][str(i)] = {'gauche': p['gauche'] * e, 'droite': p['droite'] * e, 'haut': p['haut'] * e,
                                      'bas': p['bas'] * e, 'interligne': p['interligne'] * e}

        def vers_page(i, c):
            p = self.portees.get(i)
            if p is None or c is None or len(c) < 2 or any(v != v for v in c[:2]):
                return None, None
            r, (cw, ch) = p['region'], p['canevas']
            x = r[0] + float(c[0]) * (r[2] - r[0]) / cw
            yoff = (self.sp.tr_omr_max_height - ch) // 2
            y = r[1] + (float(c[1]) - yoff) * (r[3] - r[1]) / ch
            return x * e, y * e
        for voix in self.voix or []:
            attaques, mesure, temps, rang = [], 0, 0, 0
            for g in add_tuplet_start_stop(group_into_chords(voix)):
                s = g.symbols[0]
                r = s.rhythm
                if r.startswith(('note', 'rest')):
                    i = getattr(s, 'portee_homr', None)
                    x, y = vers_page(i, getattr(s, 'coordinates', None))
                    attaques.append({'portee': i, 'mesure': mesure, 'rang': rang, 't': float(4 * temps),
                                     'x': x, 'y': y, 'silence': all(z.rhythm.startswith('rest') for z in g.symbols)})
                    rang += 1
                    temps += g.get_duration()
                elif 'barline' in r or r in ('repeatStart', 'repeatEnd', 'repeatEndStart'):
                    mesure, temps, rang = mesure + 1, 0, 0
            out['parties'].append(attaques)
        return out


def principal(images):
    """Python natif (essais, et homr de l'appli sous WSL) : homr de ce paquet sur des images, avec les positions."""
    import homr
    hm = importe_homr(MoteurNatif(Path(homr.__file__).parent))
    for f in images:
        print(lit_page(hm, Path(f)), flush=True)



def installe(moteur, dossier=None):
    """Branche homr (calculé par moteur) sur la lecture des scans de l'appli : lecture.omr lit par homr seul."""
    hm = importe_homr(moteur, dossier)
    from . import lecture
    lecture.HOMR = ['homr (page)']
    lecture.HOMR_WSL = None
    lecture.HOMR2 = []
    lecture.LECTEURS_SCANS = 'homr'

    def _homr(png, programme=None):
        return lit_page(hm, Path(png))
    lecture._homr = _homr
    return hm

if __name__ == '__main__':
    principal(sys.argv[1:])
