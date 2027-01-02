"""Correction de la partition lue, note par note, directement dans son MusicXML.

Le fichier d'édition (edition.musicxml) est une copie de ce qui a été lu (reconnaissance
optique, MusicXML, export MuseScore), où chaque note, silence et mesure porte un
identifiant : l'affichage (Verovio) les conserve, un clic désigne donc l'élément exact.
Chaque modification est précédée d'une sauvegarde (annulation possible).
"""
import shutil
import xml.etree.ElementTree as ET
import zipfile
from fractions import Fraction as F
from pathlib import Path

from . import doute, fredonne

TYPES = {'whole': F(4), 'half': F(2), 'quarter': F(1), 'eighth': F(1, 2), '16th': F(1, 4), '32nd': F(1, 8),
         '64th': F(1, 16), 'breve': F(8)}
PAS = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
DEMI = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
NOMS_FR = {'C': 'Do', 'D': 'Ré', 'E': 'Mi', 'F': 'Fa', 'G': 'Sol', 'A': 'La', 'B': 'Si'}
TYPES_FR = {'whole': 'ronde', 'half': 'blanche', 'quarter': 'noire', 'eighth': 'croche', '16th': 'double croche',
            '32nd': 'triple croche', '64th': 'quadruple croche', 'breve': 'carrée'}
ALT = {-2: '𝄫', -1: '♭', 0: '♮', 1: '♯', 2: '𝄪'}
ACC_XML = {-2: 'flat-flat', -1: 'flat', 0: 'natural', 1: 'sharp', 2: 'double-sharp'}
# opérations qui touchent aux notes d'une mesure : la mesure compte ensuite comme relue (doute.py)
OPS_NOTES = ('hauteur', 'duree', 'silence', 'supprime', 'ajoute', 'liaison', 'voix', 'nolet')
# figures des silences qu'on fabrique (la plus longue d'abord) : (type, points, durée en noires)
FIGURES_SILENCES = sorted(((t, p, v * (2 - F(1, 2 ** p))) for t, v in TYPES.items() if t != 'breve' for p in (0, 1)),
                          key=lambda x: -x[2])


class ErreurEdition(Exception):
    pass


def becarres_inutiles(root):
    """Retire les bécarres qui n'annulent rien : la note n'est altérée ni par l'armure, ni plus tôt dans
    la mesure ou dans la précédente (même portée). Les bécarres de précaution entre parenthèses restent.
    Renvoie le nombre de bécarres retirés."""
    ordre = {1: 'FCGDAEB', -1: 'BEADGCF'}
    retires = 0
    for part in root.iter('part'):
        fifths = {}
        avant = set()
        for m in part.findall('measure'):
            for f in m.iterfind('attributes/key'):
                fi = int(f.findtext('fifths') or 0)
                for st in (f.get('number'),) if f.get('number') else (None,):
                    fifths[st] = fi
            notes = [el for el in m.iter('note') if el.find('pitch') is not None]
            alteres = set()
            for el in notes:
                st = el.findtext('staff')
                fi = fifths.get(st, fifths.get(None, 0))
                pas = el.findtext('pitch/step')
                arm = (1 if fi > 0 else -1) if pas in ordre[1 if fi > 0 else -1][:abs(fi)] else 0
                if float(el.findtext('pitch/alter') or 0) or arm:
                    alteres.add((st, pas))
            for el in notes:
                acc = el.find('accidental')
                if acc is None or acc.text != 'natural' or 'yes' in (acc.get('parentheses'), acc.get('bracket'),
                                                                       acc.get('cautionary'), acc.get('editorial')):
                    continue
                cle = (el.findtext('staff'), el.findtext('pitch/step'))
                if cle not in alteres and cle not in avant and not float(el.findtext('pitch/alter') or 0):
                    el.remove(acc)
                    retires += 1
            avant = alteres
    return retires


def decoupe_paroles(texte):
    """« Ky-ri-e e-le-i-son » -> [(syllabe, syllabic) ou None]. Mots séparés par des espaces, syllabes par « - » ;
    « _ » = une note sans syllabe (mélisme) ; « Chris- _ -te » : le mot continue après le mélisme. Une ligne qui
    commence par « -te » (ou « _ _ -te ») continue le mot d'avant (syllabe de fin)."""
    out = []
    for mot in texte.replace('–', '-').replace('‑', '-').split():
        if set(mot) <= {'_'}:
            out.extend([None] * len(mot))
            continue
        suite = mot.startswith('-')
        continue_apres = mot.endswith('-')
        # « tié__ » (trait de prolongation recopié) : la syllabe seule ; les notes tenues se marquent par « _ »
        parts = [p.strip('_') for p in mot.strip('-').split('-') if p.strip('_')]
        if not parts:
            continue
        for i, s in enumerate(parts):
            # « -ri » continue toujours un mot (celui d'avant, ou celui de la ligne précédente en tête de ligne)
            debut = i == 0 and not suite
            fin = i == len(parts) - 1 and not continue_apres
            out.append((s, 'single' if debut and fin else 'begin' if debut else 'end' if fin else 'middle'))
    return out


def _rang(numero):
    """Ordre des couplets (« 1 », « 2 », « 10 » ; un numéro non chiffré après les autres)."""
    return (0, int(numero)) if str(numero).isdigit() else (1, str(numero))


class Edition:
    def __init__(self, dossier):
        self.dossier = Path(dossier)
        self.fichier = self.dossier / 'edition.musicxml'
        self.histo = self.dossier / 'historique'
        # repérage des mesures douteuses (doute.py) : dossier « omr » de la lecture d'un scan, décalage des mesures
        # d'une partie dans la partition entière, première page du scan affichée par ce projet
        self.omr, self.decalage, self.premiere_page = None, 0, 1
        # fichier d'avant la séparation des portées (separation.py) : celui auquel les lecteurs du scan se comparent
        self.origine = self.dossier / 'edition_origine.musicxml'
        self.boites = None  # PDF lu exactement : fonction qui donne la place des mesures lues (projet.boites)

    @property
    def existe(self):
        return self.fichier.exists()

    # --- création -----------------------------------------------------------------
    @staticmethod
    def _racine(source):
        source = Path(source)
        if source.suffix.lower() != '.mxl':
            return ET.parse(source).getroot()
        with zipfile.ZipFile(source) as z:
            cont = ET.fromstring(z.read('META-INF/container.xml'))
            return ET.fromstring(z.read(cont.find('.//{*}rootfile').get('full-path')))

    def cree(self, source, origine=None, entier=False):
        """Copie le MusicXML lu (décompressé) et numérote chaque élément. origine : le fichier d'avant la séparation des
        portées, si source est séparé ; entier : ses mesures sont celles de la partition entière, pas de cette partie."""
        root = self._racine(source)
        if root.tag != 'score-partwise':
            raise ErreurEdition('Seul le MusicXML « partwise » peut être corrigé ici.')
        shutil.rmtree(self.histo, ignore_errors=True)
        self.origine.unlink(missing_ok=True)
        if origine is not None and root.get('separee') == '1':
            avant = self._racine(origine)
            if entier:
                avant.set('entier', '1')
            ET.ElementTree(avant).write(self.origine, encoding='utf-8', xml_declaration=True)
        self.root = root
        self._numerote()
        self._pose_rangs()
        self._ecrit()

    def _numerote(self):
        n = 0
        for pi, part in enumerate(self.root.findall('part')):
            for mi, m in enumerate(part.findall('measure')):
                m.set('id', f'm{pi}-{mi}')
                for el in m.findall('note'):
                    n += 1
                    el.set('id', f'e{n}')
        self.root.set('prochain-id', str(n + 1))

    def _pose_rangs(self):
        """Chaque mesure garde son rang dans la partition lue (attribut « lu ») : une mesure ajoutée n'en a pas, une
        mesure retirée emporte le sien. Le repérage (doute.py) relie ainsi les mesures corrigées à celles des lecteurs
        et à leur place sur le scan, même après un ajout ou un retrait. Une fois par fichier (avant le premier ajout ou
        retrait d'un fichier fait plus tôt, les rangs sont encore ceux de la lecture)."""
        if self.root.get('rangs') == '1':
            return
        for part in self.root.findall('part'):
            for mi, m in enumerate(part.findall('measure')):
                m.set('lu', str(mi))
        self.root.set('rangs', '1')

    def _nouvel_id(self):
        n = int(self.root.get('prochain-id', '100000'))
        self.root.set('prochain-id', str(n + 1))
        return f'e{n}'

    def charge(self):
        self.root = ET.parse(self.fichier).getroot()
        if self.root.get('becarres') != '1':
            # fichiers créés avant le nettoyage des bécarres : une seule fois, sans étape d'annulation
            becarres_inutiles(self.root)
            self.root.set('becarres', '1')
            self._ecrit()
        return self

    def _ecrit(self):
        becarres_inutiles(self.root)
        self.root.set('becarres', '1')
        ET.ElementTree(self.root).write(self.fichier, encoding='utf-8', xml_declaration=True)

    def _sauve_histo(self):
        self.histo.mkdir(exist_ok=True)
        n = len(list(self.histo.glob('*.musicxml')))
        shutil.copy(self.fichier, self.histo / f'{n:04d}.musicxml')
        # on garde les 200 dernières étapes
        for f in sorted(self.histo.glob('*.musicxml'))[:-200]:
            f.unlink()

    @property
    def retablir(self):
        """Étapes annulées, qu'on peut rétablir (la dernière annulée en dernier)."""
        return self.histo / 'retablir'

    def _restaure(self):
        """Revient à l'étape précédente ; renvoie False s'il n'y en a pas (le fichier courant ne bouge pas)."""
        etapes = sorted(self.histo.glob('*.musicxml')) if self.histo.exists() else []
        if not etapes:
            return False
        shutil.move(etapes[-1], self.fichier)
        return True

    def annule(self):
        """Annule la dernière correction ; elle se rétablit ensuite par retablit()."""
        etapes = sorted(self.histo.glob('*.musicxml')) if self.histo.exists() else []
        if not etapes:
            raise ErreurEdition('Rien à annuler.')
        self.retablir.mkdir(parents=True, exist_ok=True)
        n = len(list(self.retablir.glob('*.musicxml')))
        shutil.copy(self.fichier, self.retablir / f'{n:04d}.musicxml')
        self._restaure()
        return self.charge()

    def retablit(self):
        """Refait la dernière correction annulée (l'annulation elle-même s'annule ensuite)."""
        etapes = sorted(self.retablir.glob('*.musicxml')) if self.retablir.exists() else []
        if not etapes:
            raise ErreurEdition('Rien à rétablir.')
        self._sauve_histo()
        shutil.move(etapes[-1], self.fichier)
        return self.charge()

    # --- lecture des éléments ------------------------------------------------------
    def _trouve(self, ident):
        for pi, part in enumerate(self.root.findall('part')):
            for mi, m in enumerate(part.findall('measure')):
                for k, el in enumerate(list(m)):
                    if el.tag == 'note' and el.get('id') == ident:
                        return pi, mi, part, m, el
        raise ErreurEdition(f'Élément introuvable : {ident}')

    def _mesure(self, ident):
        pi, mi = (int(x) for x in ident[1:].split('-'))
        part = self.root.findall('part')[pi]
        return pi, mi, part, part.findall('measure')[mi]

    @staticmethod
    def _divisions(part, jusqua):
        div = 1
        for m in part.findall('measure'):
            for a in m.findall('attributes'):
                d = a.find('divisions')
                if d is not None:
                    div = int(d.text)
            if m is jusqua:
                break
        return div

    @staticmethod
    def _ql(el):
        """Durée (en noires) d'une note d'après son type, ses points et son n-olet."""
        t = el.find('type')
        if t is None:
            return None
        ql = TYPES.get(t.text, F(1))
        d = len(el.findall('dot'))
        ql *= 2 - F(1, 2 ** d)
        tm = el.find('time-modification')
        if tm is not None:
            ql *= F(int(tm.find('normal-notes').text), int(tm.find('actual-notes').text))
        return ql

    def _accord(self, m, el):
        """La note et les autres notes de son accord (dans l'ordre du fichier)."""
        enfants = list(m)
        i = enfants.index(el)
        while i > 0 and enfants[i].find('chord') is not None:
            i -= 1
        out = [enfants[i]]
        j = i + 1
        while j < len(enfants) and enfants[j].tag == 'note' and enfants[j].find('chord') is not None:
            out.append(enfants[j])
            j += 1
        return out

    def info(self, el, pi, mi, m):
        p = el.find('pitch')
        d = {'id': el.get('id'), 'portee': pi, 'mesure': mi, 'num': m.get('number'),
             'voix': (el.findtext('voice') or '1'), 'silence': el.find('rest') is not None,
             # silence invisible (« print-object="no" ») : l'éditeur le montre en gris pour qu'on puisse le retirer
             'cache': el.get('print-object') == 'no',
             'accord': el.find('chord') is not None, 'type': el.findtext('type'), 'points': len(el.findall('dot')),
             'nolet': el.find('time-modification') is not None,
             'lie': [t.get('type') for t in el.findall('tie')],
             'po': el.find('notations/fermata') is not None,
             'paroles': {ly.get('number', '1'): (ly.findtext('text') or '') + ('-' if ly.findtext('syllabic') in
                                                                                ('begin', 'middle') else '')
                         for ly in el.findall('lyric')},
             # syllabe qui continue un mot (« -ri », « -e ») : pour réécrire un passage qui commence au milieu d'un mot
             'suite': [ly.get('number', '1') for ly in el.findall('lyric')
                       if ly.findtext('syllabic') in ('middle', 'end')]}
        if p is not None:
            st, octv = p.findtext('step'), int(p.findtext('octave'))
            alt = int(float(p.findtext('alter') or 0))
            d.update(step=st, octave=octv, alter=alt, midi=12 * (octv + 1) + DEMI[st] + alt)
        nom = TYPES_FR.get(d['type'] or '', d['type'] or '?') + (' pointée' if d['points'] == 1 else
                                                                  ' double pointée' if d['points'] == 2 else '')
        if d['nolet']:
            tm = el.find('time-modification')
            a, b = tm.findtext('actual-notes'), tm.findtext('normal-notes')
            d['nolet'] = [int(a or 3), int(b or 2)]
            # en mots de choriste : « 3 dans le temps de 2 », le triolet seulement nommé
            nom += ' (triolet)' if d['nolet'] == [3, 2] else f" ({a} dans le temps de {b})"

        if d['silence']:
            d['texte'] = f'Silence : {nom.replace("ronde", "pause").replace("blanche", "demi-pause")}'
        else:
            d['texte'] = f"{NOMS_FR[d['step']]}{ALT.get(d['alter'], '') if d['alter'] else ''}{d['octave']} · {nom}"
        return d

    def index(self):
        """Toutes les notes, dans l'ordre, portée par portée, et les mesures suspectes."""
        portees = []
        for pi, part in enumerate(self.root.findall('part')):
            ids = []
            for mi, m in enumerate(part.findall('measure')):
                for el in m.findall('note'):
                    if el.find('grace') is None:
                        ids.append(self.info(el, pi, mi, m))
            portees.append(ids)
        lu = doute.lit(self.root)
        ctx = self.contexte()
        try:
            doutes = doute.doutes(self.root, ctx, seuil=0.0)
        except Exception:  # noqa: BLE001 - le repérage aide, il ne doit jamais empêcher de corriger
            import traceback
            traceback.print_exc()
            doutes = []
        # compte des temps de chaque voix de chaque mesure : [attendu, {voix: fin}] par partie et par mesure
        comptes = [[None] * len(lu['mesures']) for _ in self.root.findall('part')]
        for p in lu['portees']:
            for mi, c in enumerate(p['mesures']):
                if mi < len(comptes[p['part']]):
                    x = comptes[p['part']][mi] or [float(c['attendu']), {}]
                    x[1].update({v: float(f) for v, f in c['fins'].items()})
                    comptes[p['part']][mi] = x
        portees_par_partie = [0] * len(comptes)
        for p in lu['portees']:
            portees_par_partie[p['part']] += 1
        return {'portees': portees, 'suspectes': self.suspectes(), 'doutes': doutes, 'seuil': doute.seuil_de(ctx),
                'niveaux': list(doute.niveaux_de(ctx)),
                'portees_par_partie': portees_par_partie, 'attributs': self.attributs(),
                'comptes': comptes, 'justes': sorted(f'{a}-{b}' for a, b in ctx.justes),
                'annulable': self.histo.exists() and any(self.histo.glob('*.musicxml')),
                'retablissable': self.retablir.exists() and any(self.retablir.glob('*.musicxml'))}

    def attributs(self):
        """Armure et chiffrage en vigueur à chaque mesure : [[[dièses (négatif : bémols), temps, unité], ...] par partie]
        (les menus de l'éditeur partent de ces valeurs : « appliquer » sans rien changer ne change rien)."""
        out = []
        for part in self.root.findall('part'):
            fifths, ts, l = 0, (4, 4), []
            for m in part.findall('measure'):
                for a in m.findall('attributes'):
                    k = a.find('key/fifths')
                    if k is not None:
                        try:
                            fifths = int(k.text)
                        except (TypeError, ValueError):
                            pass
                    t = a.find('time')
                    if t is not None and t.find('beats') is not None:
                        try:
                            ts = (int(t.findtext('beats').split('+')[0]), int(t.findtext('beat-type')))
                        except (TypeError, ValueError):
                            pass
                l.append([fifths, ts[0], ts[1]])
            out.append(l)
        return out

    def _attendu(self, part, jusqua):
        """Durée de la mesure selon le chiffrage en vigueur, en divisions."""
        div, ts = 1, (4, 4)
        for m in part.findall('measure'):
            for a in m.findall('attributes'):
                if a.find('divisions') is not None:
                    div = int(a.findtext('divisions'))
                t = a.find('time')
                if t is not None and t.find('beats') is not None:
                    try:
                        ts = (int(t.findtext('beats').split('+')[0]), int(t.findtext('beat-type')))
                    except (TypeError, ValueError):
                        pass
            if m is jusqua:
                break
        return F(4 * ts[0], ts[1]) * div

    def contexte(self):
        """Contexte du repérage des mesures douteuses (lectures des lecteurs d'un scan, s'il y en a)."""
        ctx = self._contexte_lecteurs()
        if self.root.get('separee') == '1' and self.origine.exists():
            ctx.origine = self.origine
        return ctx

    def _contexte_lecteurs(self):
        if self.omr is not None and Path(self.omr).exists():
            try:
                return doute.Contexte.depuis_omr(self.omr, self.root, self.decalage)
            except Exception:  # noqa: BLE001
                import traceback
                traceback.print_exc()
        return doute.Contexte(self.root)

    def places(self):
        """Place de chaque mesure sur les pages de l'original, {rang: boîte} : celle du scan (doute.places), ou celle
        que la lecture exacte d'un PDF a notée."""
        if self.omr is None and self.boites is not None:
            lues = self.boites()
            rangs = doute.rangs_corriges(self.root)
            if rangs is None:
                # aucune mesure ajoutée ni retirée : même nombre de mesures, sinon ce n'est pas cette lecture
                if len(self.root.find('part').findall('measure')) != len(lues):
                    return {}
                rangs = {k: k for k in range(len(lues))}
            elif max(rangs, default=0) >= len(lues):
                return {}
            return {mi: lues[k] for k, mi in rangs.items() if lues[k]}
        return doute.places(self.contexte(), self.premiere_page)

    def suspectes(self):
        """Mesures dont une voix ne remplit pas (ou déborde) la mesure indiquée par le chiffrage."""
        out = []
        for pi, part in enumerate(self.root.findall('part')):
            div, ts = 1, (4, 4)
            ms = part.findall('measure')
            for mi, m in enumerate(ms):
                for a in m.findall('attributes'):
                    if a.find('divisions') is not None:
                        div = int(a.findtext('divisions'))
                    t = a.find('time')
                    if t is not None and t.find('beats') is not None:
                        try:
                            ts = (int(t.findtext('beats').split('+')[0]), int(t.findtext('beat-type')))
                        except ValueError:
                            pass
                attendu = F(4 * ts[0], ts[1]) * div
                for v, fin in self._fins_voix(m).items():
                    if fin != attendu and not (mi in (0, len(ms) - 1) and fin < attendu):
                        out.append({'mesure': m.get('id'), 'num': m.get('number'), 'portee': pi, 'voix': v,
                                    'texte': f"voix {v} : {float(fin / div):g} temps au lieu de "
                                             f"{float(attendu / div):g}"})
        return out

    @staticmethod
    def _fins_voix(m):
        pos, fins, last = F(0), {}, F(0)
        for el in m:
            if el.tag == 'note':
                if el.find('grace') is not None:
                    continue
                d = F(int(el.findtext('duration') or 0))
                if el.find('chord') is not None:
                    pos = last
                last = pos
                pos += d
                v = el.findtext('voice') or '1'
                fins[v] = max(fins.get(v, 0), pos)
            elif el.tag == 'backup':
                pos -= int(el.findtext('duration'))
            elif el.tag == 'forward':
                pos += int(el.findtext('duration'))
        return fins

    # --- modifications ---------------------------------------------------------------
    def applique(self, op, ident, **kw):
        if not hasattr(self, 'op_' + op):
            raise ErreurEdition(f'Opération inconnue : {op}')
        self._sauve_histo()
        try:
            if op in OPS_NOTES:
                # la mesure corrigée compte comme relue : elle garde son doute seulement si le compte des temps ne tombe
                # pas juste (doute.py)
                pi, mi, _, _, _ = self._trouve(ident)
                self._ajoute_a('vues', f'{pi}-{mi}')
            res = getattr(self, 'op_' + op)(ident, **kw)
        except Exception:
            # la partition revient telle qu'avant, et ce qu'on avait annulé se rétablit encore
            self._restaure()
            self.charge()
            raise
        self._ecrit()
        # une nouvelle correction après une annulation : ce qu'on avait annulé ne se rétablit plus
        shutil.rmtree(self.retablir, ignore_errors=True)
        return res

    def _garde_retours(self, m):
        """Mémorise où chaque <backup> ramène, pour le recaler après un changement de durée."""
        pos, cibles, last = F(0), [], F(0)
        for el in m:
            if el.tag == 'note':
                d = F(int(el.findtext('duration') or 0))
                if el.find('chord') is not None:
                    pos = last
                last = pos
                pos += d
            elif el.tag == 'backup':
                pos -= int(el.findtext('duration'))
                cibles.append((el, pos))
            elif el.tag == 'forward':
                pos += int(el.findtext('duration'))
        return cibles

    def _recale(self, m, cibles):
        pos, last = F(0), F(0)
        cible = dict((id(e), c) for e, c in cibles)
        for el in list(m):
            if el.tag == 'note':
                d = F(int(el.findtext('duration') or 0))
                if el.find('chord') is not None:
                    pos = last
                last = pos
                pos += d
            elif el.tag == 'backup':
                c = cible.get(id(el), 0)
                el.find('duration').text = str(int(max(0, pos - c)))
                pos = min(pos, c)
            elif el.tag == 'forward':
                pos += int(el.findtext('duration'))

    def _modifie_duree(self, pi, part, m, notes, ql):
        div = self._divisions(part, m)
        d = ql * div
        if d.denominator != 1:
            self._multiplie_divisions(part, d.denominator)
            div = self._divisions(part, m)
            d = ql * div
        cibles = self._garde_retours(m)
        for el in notes:
            el.find('duration').text = str(int(d))
        self._recale(m, cibles)

    def _multiplie_divisions(self, part, k):
        for m in part.findall('measure'):
            for a in m.findall('attributes'):
                dv = a.find('divisions')
                if dv is not None:
                    dv.text = str(int(dv.text) * k)
            for el in m.iter():
                if el.tag == 'duration':
                    el.text = str(int(el.text) * k)

    def op_hauteur(self, ident, pas=0, octave=0, alter=None):
        pi, mi, part, m, el = self._trouve(ident)
        p = el.find('pitch')
        if p is None:
            raise ErreurEdition("Un silence n'a pas de hauteur : transformez-le d'abord en note.")
        st, octv = p.find('step'), p.find('octave')
        i = PAS.index(st.text) + int(pas)
        o = int(octv.text) + int(octave) + i // 7
        st.text, octv.text = PAS[i % 7], str(o)
        if alter == 'armure':
            alt = self._armure(part, m).get(st.text, 0)
            self._altere(el, alt, afficher=False)
        elif alter is not None:
            self._altere(el, int(alter))
        elif pas:
            # nouvelle hauteur : altération selon l'armure (on retire l'altération accidentelle)
            for x in p.findall('alter'):
                p.remove(x)
            acc = el.find('accidental')
            if acc is not None:
                el.remove(acc)
            alt = self._armure(part, m).get(st.text, 0)
            if alt:
                self._altere(el, alt, afficher=False)

    def _armure(self, part, jusqua):
        fifths = 0
        for m in part.findall('measure'):
            for a in m.findall('attributes'):
                k = a.find('key/fifths')
                if k is not None:
                    fifths = int(k.text)
            if m is jusqua:
                break
        ordre = 'FCGDAEB' if fifths > 0 else 'BEADGCF'
        return {s: (1 if fifths > 0 else -1) for s in ordre[:abs(fifths)]}

    def _altere(self, el, alt, afficher=True):
        p = el.find('pitch')
        for x in p.findall('alter'):
            p.remove(x)
        if alt:
            a = ET.Element('alter')
            a.text = str(alt)
            p.insert(1, a)
        acc = el.find('accidental')
        if acc is not None:
            el.remove(acc)
        if afficher:
            acc = ET.Element('accidental')
            acc.text = ACC_XML[alt]
            # l'ordre des éléments compte en MusicXML : après <type>, <dot>
            apres = [c for c in el if c.tag in ('type', 'dot')]
            pos = list(el).index(apres[-1]) + 1 if apres else len(el)
            el.insert(pos, acc)

    def op_duree(self, ident, type=None, points=None):
        pi, mi, part, m, el = self._trouve(ident)
        notes = self._accord(m, el)
        for n in notes:
            if type:
                t = n.find('type')
                if t is None:
                    t = ET.Element('type')
                    n.insert(self._place(n, 'type'), t)
                t.text = type
            if points is not None:
                for dt in n.findall('dot'):
                    n.remove(dt)
                pos = list(n).index(n.find('type')) + 1
                for _ in range(int(points)):
                    n.insert(pos, ET.Element('dot'))
            if n.find('rest') is not None and n.find('rest').get('measure') == 'yes':
                del n.find('rest').attrib['measure']
        ql = self._ql(notes[0])
        if ql is None:
            raise ErreurEdition('Choisissez d’abord une figure (noire, blanche…).')
        self._modifie_duree(pi, part, m, notes, ql)

    @staticmethod
    def _place(n, tag):
        ordre = ['grace', 'cue', 'chord', 'pitch', 'unpitched', 'rest', 'duration', 'tie', 'instrument', 'voice',
                 'type', 'dot', 'accidental', 'time-modification', 'stem', 'notehead', 'staff', 'beam', 'notations',
                 'lyric']
        k = ordre.index(tag)
        pos = 0
        for i, c in enumerate(n):
            if c.tag in ordre and ordre.index(c.tag) < k:
                pos = i + 1
        return pos

    def _reporte_syllabes(self, part, tete):
        """Les syllabes d'une note qui disparaît (supprimée, ou changée en silence) passent, couplet par couplet, à la
        note suivante de la même voix qui n'en a pas pour ce couplet, sinon à la précédente ; sinon elles sont perdues
        (l'éditeur de paroles les remet). Les paroles restent ainsi attachées aux notes chantées."""
        voix = tete.findtext('voice') or '1'
        attaques = [x for mm in part.findall('measure') for x in mm.findall('note')
                    if x is tete or self._porte_syllabe(x, voix)]
        k = next(i for i, x in enumerate(attaques) if x is tete)
        for ly in list(tete.findall('lyric')):
            tete.remove(ly)
            if (ly.findtext('text') or '').strip() == fredonne.MARQUE:
                continue  # « bouche fermée » disparaît avec sa note : la voisine n'est pas fredonnée pour autant
            num = ly.get('number', '1')
            libre = lambda x: not any(y.get('number', '1') == num for y in x.findall('lyric'))  # noqa: E731
            cible = next((x for x in attaques[k + 1:k + 2] if libre(x)), None)                 or next((x for x in attaques[max(0, k - 1):k] if libre(x)), None)
            if cible is None:
                continue
            avant = [y for y in cible.findall('lyric') if _rang(y.get('number', '1')) < _rang(num)]
            apres = [y for y in cible.findall('lyric') if _rang(y.get('number', '1')) > _rang(num)]
            pos = (list(cible).index(avant[-1]) + 1 if avant else list(cible).index(apres[0]) if apres else len(cible))
            cible.insert(pos, ly)

    def op_silence(self, ident):
        """Note -> silence (l'accord entier) ; silence -> note. Les syllabes de la note passent à sa voisine."""
        pi, mi, part, m, el = self._trouve(ident)
        if el.find('rest') is None:
            notes = self._accord(m, el)
            tete = notes[0]
            if tete.find("tie[@type='stop']") is None:
                self._reporte_syllabes(part, tete)
            for n in notes[1:]:
                m.remove(n)
            for tag in ('pitch', 'accidental', 'tie', 'stem', 'notehead', 'beam'):
                for x in tete.findall(tag):
                    tete.remove(x)
            nt = tete.find('notations')
            if nt is not None:
                tete.remove(nt)
            tete.insert(self._place(tete, 'rest'), ET.Element('rest'))
        else:
            r = el.find('rest')
            el.remove(r)
            p = ET.Element('pitch')
            st, oc = ET.SubElement(p, 'step'), ET.SubElement(p, 'octave')
            clef = self._cle(part, m)
            st.text, oc.text = ('D', '3') if clef == 'F' else ('B', '4')
            el.insert(self._place(el, 'pitch'), p)
            if el.find('type') is None:
                ql = F(int(el.findtext('duration'))) / self._divisions(part, m)
                t = ET.Element('type')
                t.text = next((k for k, v in TYPES.items() if v == ql), 'quarter')
                el.insert(self._place(el, 'type'), t)

    def _cle(self, part, jusqua):
        c = 'G'
        for m in part.findall('measure'):
            for a in m.findall('attributes'):
                s = a.find('clef/sign')
                if s is not None:
                    c = s.text
            if m is jusqua:
                break
        return c

    def op_supprime(self, ident):
        """Retire la note (une note d'accord, ou toute la note : la suite de la voix avance)."""
        pi, mi, part, m, el = self._trouve(ident)
        notes = self._accord(m, el)
        if len(notes) > 1:
            if el is notes[0]:
                notes[1].remove(notes[1].find('chord'))
                # la tête de l'accord porte les syllabes : elles passent à la nouvelle tête
                for ly in el.findall('lyric'):
                    el.remove(ly)
                    notes[1].append(ly)
            m.remove(el)
            return
        if el.find('rest') is None and el.find("tie[@type='stop']") is None:
            self._reporte_syllabes(part, el)
        cibles = self._garde_retours(m)
        m.remove(el)
        self._recale(m, cibles)

    def op_ajoute(self, ident, ou='apres'):
        """Nouvelle note : après ou avant celle-ci (même voix, même hauteur, même durée) ou dans son accord (une
        tierce au-dessus). Renvoie l'identifiant de la nouvelle note."""
        import copy
        pi, mi, part, m, el = self._trouve(ident)
        notes = self._accord(m, el)
        n = copy.deepcopy(notes[0])
        n.set('id', self._nouvel_id())
        for tag in ('lyric', 'tie', 'notations', 'beam'):
            for x in n.findall(tag):
                n.remove(x)
        enfants = list(m)
        if ou == 'accord':
            if el.find('pitch') is None:
                raise ErreurEdition('On ne peut pas ajouter une note à un silence.')
            n = copy.deepcopy(el)
            n.set('id', self._nouvel_id())
            for tag in ('lyric', 'tie', 'notations', 'beam'):
                for x in n.findall(tag):
                    n.remove(x)
            if n.find('chord') is None:
                n.insert(0, ET.Element('chord'))
            m.insert(enfants.index(notes[-1]) + 1, n)
            self.op_hauteur(n.get('id'), pas=2)
            return n.get('id')
        if ou not in ('apres', 'avant'):
            raise ErreurEdition(f'Place inconnue pour la nouvelle note : {ou}')
        for x in n.findall('chord'):
            n.remove(x)
        cibles = self._garde_retours(m)
        m.insert(enfants.index(notes[-1]) + 1 if ou == 'apres' else enfants.index(notes[0]), n)
        self._recale(m, cibles)
        return n.get('id')

    def op_liaison(self, ident):
        """Liaison de prolongation vers la note suivante de même hauteur (bascule)."""
        pi, mi, part, m, el = self._trouve(ident)
        p = el.find('pitch')
        if p is None:
            return
        deja = any(t.get('type') == 'start' for t in el.findall('tie'))
        suivante = self._suivante_meme_hauteur(part, m, el)
        self._tie(el, 'start', not deja)
        if suivante is not None:
            self._tie(suivante, 'stop', not deja)

    def _suivante_meme_hauteur(self, part, m, el):
        v = el.findtext('voice') or '1'
        cle = (el.findtext('pitch/step'), el.findtext('pitch/octave'), el.findtext('pitch/alter') or '0')
        vu = False
        for mm in part.findall('measure'):
            for x in mm.findall('note'):
                if x is el:
                    vu = True
                    continue
                if vu and (x.findtext('voice') or '1') == v and x.find('pitch') is not None:
                    if (x.findtext('pitch/step'), x.findtext('pitch/octave'), x.findtext('pitch/alter') or '0') == cle:
                        return x
                    if x.find('chord') is None:
                        return None
        return None

    def _tie(self, el, typ, mettre):
        for t in el.findall('tie'):
            if t.get('type') == typ:
                el.remove(t)
        nt = el.find('notations')
        if nt is not None:
            for t in nt.findall('tied'):
                if t.get('type') == typ:
                    nt.remove(t)
        if not mettre:
            return
        t = ET.Element('tie', type=typ)
        el.insert(self._place(el, 'tie'), t)
        if nt is None:
            nt = ET.Element('notations')
            el.insert(self._place(el, 'notations'), nt)
        ET.SubElement(nt, 'tied', type=typ)

    def op_point_orgue(self, ident):
        pi, mi, part, m, el = self._trouve(ident)
        tete = self._accord(m, el)[0]
        nt = tete.find('notations')
        f = nt.find('fermata') if nt is not None else None
        if f is not None:
            nt.remove(f)
            return
        if nt is None:
            nt = ET.Element('notations')
            tete.insert(self._place(tete, 'notations'), nt)
        ET.SubElement(nt, 'fermata', type='upright')

    def op_paroles(self, ident, texte='', couplet='1'):
        """Syllabe d'un couplet. Un tiret final (« glo- ») la lie à la suivante."""
        pi, mi, part, m, el = self._trouve(ident)
        tete = self._accord(m, el)[0]
        for ly in tete.findall('lyric'):
            if ly.get('number', '1') == str(couplet):
                tete.remove(ly)
        texte = texte.strip()
        if not texte:
            return
        lie = texte.endswith('-')
        texte = texte.rstrip('-').strip()
        prec = self._syllabe_precedente(part, tete, str(couplet))
        if lie:
            syl = 'middle' if prec else 'begin'
        else:
            syl = 'end' if prec else 'single'
        ly = ET.Element('lyric', number=str(couplet))
        ET.SubElement(ly, 'syllabic').text = syl
        ET.SubElement(ly, 'text').text = texte
        lyrics = tete.findall('lyric')
        pos = (list(tete).index(lyrics[-1]) + 1) if lyrics else len(tete)
        tete.insert(pos, ly)

    def _attaques(self, part, el):
        """Notes de la même voix qui portent une syllabe, à partir de el (comprise) : têtes d'accord, ni silences
        ni suites de liaison, dans l'ordre."""
        v = el.findtext('voice') or '1'
        depart = False
        out = []
        for m in part.findall('measure'):
            for x in m.findall('note'):
                if x is el:
                    depart = True
                if depart and self._porte_syllabe(x, v):
                    out.append(x)
        return out

    @staticmethod
    def _porte_syllabe(x, voix):
        """Note de cette voix qui peut porter une syllabe : tête d'accord, ni silence, ni appogiature, ni suite de
        liaison."""
        return not ((x.findtext('voice') or '1') != voix or x.find('chord') is not None
                    or x.find('rest') is not None or x.find('grace') is not None
                    or x.find("tie[@type='stop']") is not None)

    def op_paroles_ligne(self, ident, texte='', couplet='1', effacer_suite=False):
        """Pose une ligne de paroles (« Ky-ri-e e-le-i-son », « _ » = note sans syllabe, « Chris- _ -te » = mot
        coupé par un mélisme) sur les notes de la voix, à partir de cette note. Les notes suivantes gardent leurs
        paroles, sauf si effacer_suite."""
        pi, mi, part, m, el = self._trouve(ident)
        tete = self._accord(m, el)[0]
        if tete.find('rest') is not None:
            raise ErreurEdition('Choisissez une note (pas un silence) pour commencer la ligne de paroles.')
        syl = decoupe_paroles(texte)
        notes = self._attaques(part, tete)
        if len(syl) > len(notes):
            raise ErreurEdition(f'{len(syl)} syllabes pour {len(notes)} notes jusqu\'à la fin de la voix : '
                                f'retirez {len(syl) - len(notes)} syllabe(s) ou commencez plus tôt.')
        couplet = str(couplet)
        for k, n in enumerate(notes):
            if k >= len(syl) and not effacer_suite:
                break
            for ly in n.findall('lyric'):
                if ly.get('number', '1') == couplet:
                    n.remove(ly)
            s = syl[k] if k < len(syl) else None
            if s is None:
                continue
            ly = ET.Element('lyric', number=couplet)
            ET.SubElement(ly, 'syllabic').text = s[1]
            ET.SubElement(ly, 'text').text = s[0]
            lyrics = n.findall('lyric')
            n.insert((list(n).index(lyrics[-1]) + 1) if lyrics else len(n), ly)
        return {'poses': len(syl), 'notes': len(notes)}

    def _attaques_passage(self, part, voix, de, a):
        """Notes de la voix qui portent une syllabe dans les mesures de à a (indices, bornes comprises)."""
        out = []
        for mi, m in enumerate(part.findall('measure')):
            if mi < de or mi > a:
                continue
            out.extend(x for x in m.findall('note') if self._porte_syllabe(x, voix))
        return out

    def op_paroles_passage(self, ident, cibles=(), de=0, a=0, couplets=None, fermees=()):
        """Remplace les paroles d'un passage (mesures de à a, indices) sur une ou plusieurs voix d'un coup.
        cibles : [[portée, voix], ...] (la première est la voix corrigée, les autres reçoivent le même texte) ;
        couplets : {numéro: « Ky-ri-e e-lei-son »} (même écriture que paroles_ligne). Chaque note du passage
        reçoit la syllabe suivante ; les syllabes en trop sont laissées de côté, les notes en trop restent sans
        paroles pour ce couplet. fermees : couplets chantés bouche fermée (leur texte ne compte pas), chaque note de
        chaque voix y reçoit fredonne.MARQUE. Rien ne change hors du passage. Renvoie, par cible, notes et syllabes."""
        de, a = int(de), int(a)
        if a < de:
            de, a = a, de
        fermees = {str(c) for c in fermees or ()}
        couplets = {**(couplets or {}), **dict.fromkeys(fermees, '')}
        if not cibles:
            raise ErreurEdition('Choisissez la voix dont vous corrigez les paroles.')
        if not couplets:
            raise ErreurEdition('Aucun texte à poser.')
        parts = self.root.findall('part')
        out = []
        vues = set()
        for pi, voix in cibles:
            pi, voix = int(pi), str(voix)
            if (pi, voix) in vues:
                continue
            vues.add((pi, voix))
            if not 0 <= pi < len(parts):
                raise ErreurEdition(f'Portée introuvable : {pi + 1}')
            notes = self._attaques_passage(parts[pi], voix, de, a)
            if not notes:
                raise ErreurEdition(f'Aucune note de la voix {voix} (portée {pi + 1}) dans ces mesures.')
            bilan = {'portee': pi, 'voix': voix, 'notes': len(notes), 'couplets': {}}
            for couplet, texte in couplets.items():
                couplet = str(couplet)
                syl = [(fredonne.MARQUE, 'single')] * len(notes) if couplet in fermees else decoupe_paroles(texte or '')
                for k, n in enumerate(notes):
                    for ly in n.findall('lyric'):
                        if ly.get('number', '1') == couplet:
                            n.remove(ly)
                    s = syl[k] if k < len(syl) else None
                    if s is None:
                        continue
                    ly = ET.Element('lyric', number=couplet)
                    ET.SubElement(ly, 'syllabic').text = s[1]
                    ET.SubElement(ly, 'text').text = s[0]
                    # couplets rangés dans l'ordre sous la note
                    apres = [y for y in n.findall('lyric') if _rang(y.get('number', '1')) < _rang(couplet)]
                    avant = [y for y in n.findall('lyric') if _rang(y.get('number', '1')) > _rang(couplet)]
                    pos = (list(n).index(apres[-1]) + 1 if apres else list(n).index(avant[0]) if avant
                           else len(n))
                    n.insert(pos, ly)
                bilan['couplets'][couplet] = {'syllabes': len(syl), 'posees': min(len(syl), len(notes))}
            out.append(bilan)
        return out

    def _syllabe_precedente(self, part, tete, couplet):
        """Vrai si la syllabe précédente (même voix, même couplet) attend une suite."""
        v = tete.findtext('voice') or '1'
        prec = None
        for mm in part.findall('measure'):
            for x in mm.findall('note'):
                if x is tete:
                    return bool(prec is not None and prec.findtext('syllabic') in ('begin', 'middle'))
                if (x.findtext('voice') or '1') == v:
                    for ly in x.findall('lyric'):
                        if ly.get('number', '1') == couplet:
                            prec = ly
        return False

    def _ajoute_a(self, attr, cle, oter=False):
        cles = set((self.root.get(attr) or '').split())
        if oter:
            cles.discard(cle)
        else:
            cles.add(cle)
        if cles:
            self.root.set(attr, ' '.join(sorted(cles, key=lambda c: tuple(int(x) for x in c.split('-')))))
        elif attr in self.root.attrib:
            del self.root.attrib[attr]

    def op_juste(self, ident, parties=None, juste=True):
        """Marque la mesure (identifiant « m<partie>-<rang> ») comme relue et juste : son doute disparaît (doute.py).
        parties : les parties concernées (toutes par défaut) ; juste=False retire la marque."""
        pi, mi, _, _ = self._mesure(ident)
        n = len(self.root.findall('part'))
        for p in (range(n) if parties is None else [int(x) for x in parties]):
            if not 0 <= p < n:
                raise ErreurEdition(f'Portée introuvable : {p + 1}')
            self._ajoute_a('justes', f'{p}-{mi}', oter=not juste)

    def op_chiffrage(self, ident, temps=4, unite=4):
        """Chiffrage de mesure à partir de cette mesure, sur toutes les portées."""
        pi, mi, part0, m0 = self._mesure(ident)
        for part in self.root.findall('part'):
            m = part.findall('measure')[mi]
            a = self._attributs(m)
            for t in a.findall('time'):
                a.remove(t)
            t = ET.Element('time')
            ET.SubElement(t, 'beats').text = str(int(temps))
            ET.SubElement(t, 'beat-type').text = str(int(unite))
            ordre = ['footnote', 'level', 'divisions', 'key', 'time']
            pos = sum(1 for c in a if c.tag in ordre)
            a.insert(pos, t)

    def op_armure(self, ident, fifths=0, toutes=True):
        pi, mi, part0, m0 = self._mesure(ident)
        parts = self.root.findall('part') if toutes else [part0]
        for part in parts:
            m = part.findall('measure')[mi]
            a = self._attributs(m)
            for k in a.findall('key'):
                a.remove(k)
            k = ET.Element('key')
            ET.SubElement(k, 'fifths').text = str(int(fifths))
            pos = sum(1 for c in a if c.tag in ('footnote', 'level', 'divisions'))
            a.insert(pos, k)

    # --- la mesure vue voix par voix (corrections qui déplacent des notes d'une voix à l'autre) -------------------
    @staticmethod
    def _voix_mesure(m):
        """{voix: [[début, durée, [notes de l'accord]]]} (instants en divisions, dans l'ordre du fichier) et les
        autres éléments de la mesure avec leur instant [(instant, élément)]."""
        voix, autres = {}, []
        pos, der = F(0), None
        for el in m:
            if el.tag == 'note':
                if el.find('chord') is not None and der is not None:
                    der[2].append(el)
                    continue
                d = F(0) if el.find('grace') is not None else F(int(el.findtext('duration') or 0))
                der = [pos, d, [el]]
                voix.setdefault(el.findtext('voice') or '1', []).append(der)
                pos += d
            elif el.tag == 'backup':
                pos -= int(el.findtext('duration') or 0)
            elif el.tag == 'forward':
                pos += int(el.findtext('duration') or 0)
            else:
                autres.append((pos, el))
        return voix, autres

    @staticmethod
    def _barre_droite(el):
        return el.tag == 'barline' and el.get('location', 'right') == 'right'

    def _reecrit(self, m, voix, autres):
        """Réécrit la mesure voix après voix (<backup> entre les voix, <forward> pour un trou dans une voix) ; les
        éléments posés au début (attributs, indications) restent en tête, la barre de fin à la fin, ceux du milieu
        de la mesure à leur instant."""
        for el in list(m):
            m.remove(el)
        for t, e in autres:
            if t == 0 and not self._barre_droite(e):
                m.append(e)
        pos = F(0)

        def va(t, v=None):
            nonlocal pos
            if t != pos:
                e = ET.SubElement(m, 'forward' if t > pos else 'backup')
                ET.SubElement(e, 'duration').text = str(int(abs(t - pos)))
                if t > pos and v is not None:
                    ET.SubElement(e, 'voice').text = v
            pos = t

        for v, evs in voix.items():
            va(F(0))
            for debut, d, notes in sorted(evs, key=lambda e: e[0]):
                va(debut, v)
                for n in notes:
                    m.append(n)
                pos = debut + d
        for t, e in sorted(((t, e) for t, e in autres if t != 0 and not self._barre_droite(e)), key=lambda x: x[0]):
            va(t)
            m.append(e)
        for _, e in autres:
            if self._barre_droite(e):
                m.append(e)

    @staticmethod
    def _figures(duree, div):
        """Durée en divisions -> [(durée, type, points)] : silences les plus longs d'abord (un reste qu'aucune figure
        ne donne, dans un n-olet, garde sa durée sans figure)."""
        out, reste = [], F(duree)
        while reste > 0:
            for t, p, v in FIGURES_SILENCES:
                d = v * div
                if d <= reste and d.denominator == 1:
                    out.append((int(d), t, p))
                    reste -= d
                    break
            else:
                out.append((int(reste), None, 0))
                break
        return out

    def _silences(self, debut, duree, div, voix, staff=None):
        """Événements de silences visibles qui remplissent [debut, debut + duree) dans une voix."""
        out, t = [], F(debut)
        for d, typ, points in self._figures(duree, div):
            n = ET.Element('note', id=self._nouvel_id())
            ET.SubElement(n, 'rest')
            ET.SubElement(n, 'duration').text = str(d)
            ET.SubElement(n, 'voice').text = str(voix)
            if typ:
                ET.SubElement(n, 'type').text = typ
            for _ in range(points):
                ET.SubElement(n, 'dot')
            if staff:
                ET.SubElement(n, 'staff').text = staff
            out.append([t, F(d), [n]])
            t += d
        return out

    @staticmethod
    def _fin(evs):
        return max((e[0] + e[1] for e in evs), default=F(0))

    @staticmethod
    def _silence_seul(ev):
        return all(n.find('rest') is not None for n in ev[2])

    def _met_voix(self, n, voix):
        v = n.find('voice')
        if v is None:
            v = ET.Element('voice')
            n.insert(self._place(n, 'voice'), v)
        v.text = str(voix)

    def _repare_poutres(self, m):
        """Retire les ligatures qui ne s'ouvrent ou ne se ferment plus dans leur voix (après un déplacement de
        notes) : un groupe valide va d'un « begin » à un « end » sans note libre entre les deux."""
        def sans(groupe):
            for notes in groupe:
                for n in notes:
                    for b in n.findall('beam'):
                        n.remove(b)

        voix, _ = self._voix_mesure(m)
        for evs in voix.values():
            groupe = []
            for _, _, notes in sorted(evs, key=lambda e: e[0]):
                b = notes[0].find("beam[@number='1']")
                t = b.text if b is not None else None
                if t == 'begin':
                    sans(groupe)
                    groupe = [notes]
                elif t in ('continue', 'end') and groupe:
                    groupe.append(notes)
                    if t == 'end':
                        groupe = []
                elif t in ('continue', 'end'):
                    sans([notes])
                else:
                    sans(groupe)
                    groupe = []
            sans(groupe)

    def _delie(self, part, m, el):
        """Retire les liaisons de prolongation de la note et de ses partenaires (avant un changement de voix)."""
        if any(t.get('type') == 'start' for t in el.findall('tie')):
            s = self._suivante_meme_hauteur(part, m, el)
            if s is not None:
                self._tie(s, 'stop', False)
            self._tie(el, 'start', False)
        if any(t.get('type') == 'stop' for t in el.findall('tie')):
            v = el.findtext('voice') or '1'
            cle = (el.findtext('pitch/step'), el.findtext('pitch/octave'), el.findtext('pitch/alter') or '0')
            prec = None
            for mm in part.findall('measure'):
                for x in mm.findall('note'):
                    if x is el:
                        break
                    if (x.findtext('voice') or '1') == v and x.find('pitch') is not None and (
                            x.findtext('pitch/step'), x.findtext('pitch/octave'), x.findtext('pitch/alter') or '0') == cle:
                        prec = x
                else:
                    continue
                break
            if prec is not None:
                self._tie(prec, 'start', False)
            self._tie(el, 'stop', False)

    def _meme_entree(self, part, mi, evs, manque, div):
        """Une voix d'une autre portée commence la mesure par ce silence, puis chante exactement au rythme de evs (un
        silence invisible, de trop dans la lecture, ne compte pas)."""
        rythme = [(e[1] / div, self._silence_seul(e)) for e in evs]
        for autre in self.root.findall('part'):
            mesures = autre.findall('measure')
            if autre is part or mi >= len(mesures):
                continue
            d = self._divisions(autre, mesures[mi])
            for es in self._voix_mesure(mesures[mi])[0].values():
                es = [e for e in es if not all(n.get('print-object') == 'no' for n in e[2])]
                if (es and es[0][0] == 0 and self._silence_seul(es[0]) and es[0][1] / d == manque / div
                        and [(e[1] / d, self._silence_seul(e)) for e in es[1:]] == rythme):
                    return True
        return False

    def op_voix(self, ident, voix=None):
        """La note (et son accord) est chantée en même temps que les notes qui la suivent : elle passe, au même
        instant, dans une voix à part de la même portée (une voix qui n'y chante pas, sinon une nouvelle), avec des
        silences autour ; la suite de sa voix avance à sa place. Une voix complète qui devient trop courte reçoit le
        silence qui manque : au début si une autre voix de la portée commence par un silence de cette durée (elle
        chante alors en même temps que cette voix), ou une voix d'une autre portée au même rythme (l'éditeur montre une
        portée par pupitre) ; sinon à la fin. Renvoie la voix d'arrivée."""
        pi, mi, part, m, el = self._trouve(ident)
        div = self._divisions(part, m)
        attendu = self._attendu(part, m)
        voix_m, autres = self._voix_mesure(m)
        v = el.findtext('voice') or '1'
        evs = voix_m[v]
        k = next(i for i, e in enumerate(evs) if any(n is el for n in e[2]))
        debut, d, notes = evs[k]
        if notes[0].find('grace') is not None or not d:
            raise ErreurEdition('Une petite note (appoggiature) ne change pas de voix.')
        if self._silence_seul(evs[k]):
            raise ErreurEdition('Choisissez une note (pas un silence) : un silence se supprime.')
        staff = notes[0].findtext('staff')
        portee = [w for w, es in voix_m.items() if w != v and es and es[0][2][0].findtext('staff') == staff]
        if voix is None:
            libres = [w for w in portee if all(self._silence_seul(e) for e in voix_m[w])]
            nums = [int(w) for w in voix_m if w.isdigit()]
            voix = libres[0] if libres else str(max(nums, default=1) + 1)
        voix = str(voix)
        if voix == v:
            raise ErreurEdition('La note est déjà dans cette voix.')
        if voix in voix_m and not all(self._silence_seul(e) for e in voix_m[voix]):
            raise ErreurEdition(f'La voix {voix} chante déjà dans cette mesure.')
        fin_avant = self._fin(evs)
        del evs[k]
        for e in evs[k:]:
            e[0] -= d
        fin_apres = self._fin(evs)
        if fin_avant >= attendu > fin_apres:
            manque = attendu - fin_apres
            debut_silence = any(voix_m[w] and voix_m[w][0][0] == 0 and voix_m[w][0][1] == manque
                                and self._silence_seul(voix_m[w][0]) for w in portee if w != voix)
            debut_silence = debut_silence or self._meme_entree(part, mi, evs, manque, div)
            if debut_silence:
                for e in evs:
                    e[0] += manque
                evs[:0] = self._silences(0, manque, div, v, staff)
            else:
                evs.extend(self._silences(fin_apres, manque, div, v, staff))
        for n in notes:
            self._delie(part, m, n)
            self._met_voix(n, voix)
            for tag in ('stem', 'beam'):
                for x in n.findall(tag):
                    n.remove(x)
        arrivee = self._silences(0, debut, div, voix, staff) + [[debut, d, notes]]
        fin = debut + d
        if fin < attendu:
            arrivee += self._silences(fin, attendu - fin, div, voix, staff)
        voix_m[voix] = arrivee
        if not evs:
            del voix_m[v]
        self._reecrit(m, voix_m, autres)
        self._repare_poutres(m)
        return voix

    @staticmethod
    def _tuplet(notes, typ):
        return any(t.get('type') == typ for n in notes for t in n.findall('notations/tuplet'))

    def op_nolet(self, ident, n=3, dans=2):
        """Ces n notes (celle-ci et les suivantes de sa voix, dans la mesure ; un accord compte pour une) se chantent
        dans le temps de « dans » notes de leur figure : le triolet (n = 3, dans = 2) met trois croches dans un temps.
        Sur une note déjà groupée, le groupe se défait. Les durées suivent (la suite de la voix avance ou recule) ;
        renvoie le nombre de notes du groupe."""
        pi, mi, part, m, el = self._trouve(ident)
        n, dans = int(n), int(dans)
        voix_m, _ = self._voix_mesure(m)
        evs = [e for e in sorted(voix_m[el.findtext('voice') or '1'], key=lambda e: e[0])
               if e[2][0].find('grace') is None]
        k = next((i for i, e in enumerate(evs) if any(x is el for x in e[2])), None)
        if k is None:
            raise ErreurEdition('Une petite note (appoggiature) ne se groupe pas.')
        groupee = lambda e: e[2][0].find('time-modification') is not None  # noqa: E731
        if groupee(evs[k]):
            # le groupe de la note : de son début (crochet ouvert) à sa fin (crochet fermé), sans sortir des notes groupées
            a = k
            while a > 0 and groupee(evs[a - 1]) and not self._tuplet(evs[a][2], 'start'):
                a -= 1
            b = k
            while b + 1 < len(evs) and groupee(evs[b + 1]) and not self._tuplet(evs[b][2], 'stop'):
                b += 1
            groupe = evs[a:b + 1]
            for e in groupe:
                for x in e[2]:
                    for tm in x.findall('time-modification'):
                        x.remove(tm)
                    for nt in x.findall('notations'):
                        for t in nt.findall('tuplet'):
                            nt.remove(t)
                        if not len(nt):
                            x.remove(nt)
        else:
            if not (2 <= n <= 12 and 1 <= dans <= 16 and n != dans):
                raise ErreurEdition(f'Groupe impossible : {n} notes dans le temps de {dans}.')
            groupe = evs[k:k + n]
            if len(groupe) < n:
                raise ErreurEdition(f'Il faut {n} notes à la suite dans la mesure, celle-ci comprise : il en manque '
                                    f'{n - len(groupe)}. Ajoutez-les d\'abord.')
            if any(groupee(e) for e in groupe):
                raise ErreurEdition('Une de ces notes est déjà dans un groupe : défais-le d\'abord.')
            if any(x.find('type') is None for e in groupe for x in e[2]):
                raise ErreurEdition('Choisissez d\'abord la figure de chaque note (croche, noire…).')
            for e in groupe:
                for x in e[2]:
                    tm = ET.Element('time-modification')
                    ET.SubElement(tm, 'actual-notes').text = str(n)
                    ET.SubElement(tm, 'normal-notes').text = str(dans)
                    x.insert(self._place(x, 'time-modification'), tm)
            for e, typ in ((groupe[0], 'start'), (groupe[-1], 'stop')):
                x = e[2][0]
                nt = x.find('notations')
                if nt is None:
                    nt = ET.Element('notations')
                    x.insert(self._place(x, 'notations'), nt)
                ET.SubElement(nt, 'tuplet', type=typ, bracket='yes')
        for e in groupe:
            self._modifie_duree(pi, part, m, e[2], self._ql(e[2][0]))
        return len(groupe)

    # --- mesures entières, portées entières -----------------------------------------------------------------
    def _renumerote(self, rang, pas):
        """Après l'ajout (pas = 1 : la nouvelle mesure a ce rang) ou le retrait (pas = -1) de la mesure de ce rang :
        identifiants des mesures et marques « relue » / « juste » des mesures suivantes."""
        for pi, part in enumerate(self.root.findall('part')):
            for mi, m in enumerate(part.findall('measure')):
                m.set('id', f'm{pi}-{mi}')
        for attr in ('vues', 'justes'):
            cles = []
            for c in (self.root.get(attr) or '').split():
                p, r = (int(x) for x in c.split('-'))
                if pas < 0 and r == rang:
                    continue
                cles.append(f'{p}-{r + pas if (r >= rang if pas > 0 else r > rang) else r}')
            if cles:
                self.root.set(attr, ' '.join(sorted(set(cles), key=lambda c: tuple(int(x) for x in c.split('-')))))
            elif attr in self.root.attrib:
                del self.root.attrib[attr]

    @staticmethod
    def _numero_suivant(numero, pas):
        try:
            return str(int(numero) + pas)
        except (TypeError, ValueError):
            return numero

    def op_mesure(self, ident, ou='apres'):
        """Ajoute une mesure vide (un silence d'une mesure dans chaque portée) avant ou après celle-ci, dans toutes
        les portées. Renvoie l'identifiant de la nouvelle mesure de cette portée."""
        if ou not in ('apres', 'avant'):
            raise ErreurEdition(f'Place inconnue pour la nouvelle mesure : {ou}')
        self._pose_rangs()
        pi, mi, _, _ = self._mesure(ident)
        rang = mi + (1 if ou == 'apres' else 0)
        for part in self.root.findall('part'):
            ms = part.findall('measure')
            ref = ms[min(mi, len(ms) - 1)]
            div = self._divisions(part, ref)
            attendu = self._attendu(part, ref)
            # la nouvelle mesure prend le numéro de celle dont elle prend la place ; les suivantes avancent d'un cran
            nm = ET.Element('measure', number=ms[rang].get('number') if rang < len(ms)
                            else self._numero_suivant(ms[-1].get('number'), 1))
            # les portées de la partie (portées multiples d'un piano) ont chacune leur silence
            staves = sorted({n.findtext('staff') for n in ref.iter('note')} - {None}) or [None]
            for k, st in enumerate(staves):
                if k:
                    b = ET.SubElement(nm, 'backup')
                    ET.SubElement(b, 'duration').text = str(int(attendu))
                n = ET.SubElement(nm, 'note', id=self._nouvel_id())
                ET.SubElement(n, 'rest', measure='yes')
                ET.SubElement(n, 'duration').text = str(int(attendu))
                ET.SubElement(n, 'voice').text = '1' if st in (None, '1') else str(4 * (int(st) - 1) + 1)
                if st:
                    ET.SubElement(n, 'staff').text = st
            if ou == 'avant' and mi == 0:
                # la première mesure porte les attributs (clé, armure, chiffrage) : ils passent à la nouvelle
                for a in ref.findall('attributes'):
                    ref.remove(a)
                    nm.insert(0, a)
            idx = list(part).index(ms[rang]) if rang < len(ms) else len(part)
            part.insert(idx, nm)
            for m in part.findall('measure')[rang + 1:]:
                m.set('number', self._numero_suivant(m.get('number'), 1))
        self._renumerote(rang, 1)
        return f'm{pi}-{rang}'

    def op_supprime_mesure(self, ident):
        """Retire la mesure de toutes les portées (mesure lue en trop). Les attributs qu'elle porte (clé, armure,
        chiffrage) passent à la suivante ; les paroles de ses notes sont perdues."""
        self._pose_rangs()
        pi, mi, _, _ = self._mesure(ident)
        parts = self.root.findall('part')
        if len(parts[0].findall('measure')) <= 1:
            raise ErreurEdition('La partition n\'a plus qu\'une mesure.')
        for part in parts:
            ms = part.findall('measure')
            if mi >= len(ms):
                continue
            m = ms[mi]
            suivante = ms[mi + 1] if mi + 1 < len(ms) else None
            if suivante is not None:
                a_moi = [a for a in m.findall('attributes')]
                if a_moi:
                    a_sui = self._attributs(suivante)
                    ordre = ['footnote', 'level', 'divisions', 'key', 'time', 'staves', 'part-symbol', 'instruments',
                             'clef']
                    for a in a_moi:
                        for c in list(a):
                            if c.tag in ordre and a_sui.find(c.tag) is None:
                                pos = sum(1 for x in a_sui if x.tag in ordre and ordre.index(x.tag) < ordre.index(c.tag))
                                a_sui.insert(pos, c)
                for x in m.findall('print'):
                    if suivante.find('print') is None:
                        suivante.insert(0, x)
            part.remove(m)
            for x in part.findall('measure')[mi:]:
                x.set('number', self._numero_suivant(x.get('number'), -1))
        self._renumerote(mi, -1)

    def op_octave_portee(self, ident, octave=-1, a=None):
        """Toutes les notes de la portée, de cette mesure jusqu'à la fin (ou jusqu'à la mesure de rang a), une
        octave plus haut (octave = 1) ou plus bas (-1) : portée lue dans la mauvaise clé, ténor écrit une octave
        plus haut qu'il ne chante."""
        pi, mi, part, _ = self._mesure(ident)
        octave = int(octave)
        if octave not in (-2, -1, 1, 2):
            raise ErreurEdition('Une ou deux octaves, vers le haut ou vers le bas.')
        ms = part.findall('measure')
        fin = len(ms) - 1 if a is None else min(int(a), len(ms) - 1)
        n = 0
        for k in range(mi, fin + 1):
            for el in ms[k].findall('note'):
                o = el.find('pitch/octave')
                if o is not None:
                    o.text = str(int(o.text) + octave)
                    n += 1
            self._ajoute_a('vues', f'{pi}-{k}')
        return {'notes': n}

    def op_copie(self, ident, voix='1', vers=None, a=None, paroles=True):
        """Copie les notes d'une voix (mesures de ident à a) dans une autre voix, de la même portée ou d'une autre :
        pupitre oublié par la lecture, qui chante comme un autre. vers = [portée, voix] ; la voix d'arrivée est
        remplacée dans ces mesures (ses autres voix ne changent pas). Les hauteurs sont copiées telles quelles
        (une octave à corriger ensuite au besoin), les paroles aussi (paroles=False : sans paroles)."""
        import copy
        pi, mi, part, _ = self._mesure(ident)
        if not vers:
            raise ErreurEdition('Choisissez la voix qui reçoit la copie.')
        pj, w = int(vers[0]), str(vers[1])
        voix = str(voix)
        parts = self.root.findall('part')
        if not 0 <= pj < len(parts):
            raise ErreurEdition(f'Portée introuvable : {pj + 1}')
        if (pj, w) == (pi, voix):
            raise ErreurEdition('Choisissez une autre voix que celle copiée.')
        cible = parts[pj]
        ms, mc = part.findall('measure'), cible.findall('measure')
        fin = mi if a is None else max(mi, min(int(a), len(ms) - 1, len(mc) - 1))
        copiees = 0
        for k in range(mi, fin + 1):
            src, dst = ms[k], mc[k]
            # durées ramenées aux divisions de la portée d'arrivée (affinées au besoin)
            facteur = F(self._divisions(cible, dst), self._divisions(part, src))
            besoin = 1
            for e in self._voix_mesure(src)[0].get(voix, []):
                besoin = max(besoin, (e[0] * facteur).denominator, (e[1] * facteur).denominator)
            if besoin > 1:
                self._multiplie_divisions(cible, besoin)
            ds, dd = self._divisions(part, src), self._divisions(cible, dst)
            facteur = F(dd, ds)
            ev_src = self._voix_mesure(src)[0].get(voix, [])
            voix_d, autres = self._voix_mesure(dst)
            staff = next((e[2][0].findtext('staff') for e in voix_d.get(w, [])), None)
            if staff is None and voix_d:
                staff = next(iter(voix_d.values()))[0][2][0].findtext('staff')
            nouveaux = []
            for debut, d, notes in ev_src:
                copies = []
                for n in notes:
                    c = copy.deepcopy(n)
                    c.set('id', self._nouvel_id())
                    for tag in ('stem', 'beam', 'staff'):
                        for x in c.findall(tag):
                            c.remove(x)
                    if not paroles:
                        for x in c.findall('lyric'):
                            c.remove(x)
                    du = c.find('duration')
                    if du is not None:
                        du.text = str(int(F(int(du.text)) * facteur))
                    self._met_voix(c, w)
                    if staff:
                        st = ET.Element('staff')
                        st.text = staff
                        c.insert(self._place(c, 'staff'), st)
                    copies.append(c)
                    copiees += 1
                nouveaux.append([debut * facteur, d * facteur, copies])
            if not nouveaux:
                attendu = self._attendu(cible, dst)
                nouveaux = self._silences(0, attendu, dd, w, staff)
            voix_d[w] = nouveaux
            self._reecrit(dst, voix_d, autres)
            self._repare_poutres(dst)
            self._ajoute_a('vues', f'{pj}-{k}')
        return {'notes': copiees, 'mesures': fin - mi + 1}

    @staticmethod
    def _attributs(m):
        a = m.find('attributes')
        if a is None:
            a = ET.Element('attributes')
            i = 0
            while i < len(m) and m[i].tag == 'print':
                i += 1
            m.insert(i, a)
        return a
