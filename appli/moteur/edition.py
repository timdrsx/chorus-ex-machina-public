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

from . import doute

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
OPS_NOTES = ('hauteur', 'duree', 'silence', 'supprime', 'ajoute', 'liaison')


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

    @property
    def existe(self):
        return self.fichier.exists()

    # --- création -----------------------------------------------------------------
    def cree(self, source):
        """Copie le MusicXML lu (décompressé) et numérote chaque élément."""
        source = Path(source)
        if source.suffix.lower() == '.mxl':
            with zipfile.ZipFile(source) as z:
                cont = ET.fromstring(z.read('META-INF/container.xml'))
                full = cont.find('.//{*}rootfile').get('full-path')
                data = z.read(full)
            root = ET.fromstring(data)
        else:
            root = ET.parse(source).getroot()
        if root.tag != 'score-partwise':
            raise ErreurEdition('Seul le MusicXML « partwise » peut être corrigé ici.')
        shutil.rmtree(self.histo, ignore_errors=True)
        self.root = root
        self._numerote()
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

    def annule(self):
        etapes = sorted(self.histo.glob('*.musicxml')) if self.histo.exists() else []
        if not etapes:
            raise ErreurEdition('Rien à annuler.')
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
            nom += ' (n-olet)'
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
        return {'portees': portees, 'suspectes': self.suspectes(), 'doutes': doutes, 'seuil': doute.SEUIL,
                'portees_par_partie': portees_par_partie,
                'comptes': comptes, 'justes': sorted(f'{a}-{b}' for a, b in ctx.justes),
                'annulable': self.histo.exists() and any(self.histo.glob('*.musicxml'))}

    def contexte(self):
        """Contexte du repérage des mesures douteuses (lectures des lecteurs d'un scan, s'il y en a)."""
        if self.omr is not None and Path(self.omr).exists():
            try:
                return doute.Contexte.depuis_omr(self.omr, self.root, self.decalage)
            except Exception:  # noqa: BLE001
                import traceback
                traceback.print_exc()
        return doute.Contexte(self.root)

    def places(self):
        """Place de chaque mesure sur les pages du scan (doute.places), {rang: boîte}."""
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
            self.annule()
            raise
        self._ecrit()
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
            raise ErreurEdition("Un silence n'a pas de hauteur : transforme-le d'abord en note.")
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
            raise ErreurEdition('Choisis d’abord une figure (noire, blanche…).')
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
            raise ErreurEdition('Choisis une note (pas un silence) pour commencer la ligne de paroles.')
        syl = decoupe_paroles(texte)
        notes = self._attaques(part, tete)
        if len(syl) > len(notes):
            raise ErreurEdition(f'{len(syl)} syllabes pour {len(notes)} notes jusqu\'à la fin de la voix : '
                                f'retire {len(syl) - len(notes)} syllabe(s) ou commence plus tôt.')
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

    def op_paroles_passage(self, ident, cibles=(), de=0, a=0, couplets=None):
        """Remplace les paroles d'un passage (mesures de à a, indices) sur une ou plusieurs voix d'un coup.
        cibles : [[portée, voix], ...] (la première est la voix corrigée, les autres reçoivent le même texte) ;
        couplets : {numéro: « Ky-ri-e e-lei-son »} (même écriture que paroles_ligne). Chaque note du passage
        reçoit la syllabe suivante ; les syllabes en trop sont laissées de côté, les notes en trop restent sans
        paroles pour ce couplet. Rien ne change hors du passage. Renvoie, par cible, notes et syllabes."""
        de, a = int(de), int(a)
        if a < de:
            de, a = a, de
        if not cibles:
            raise ErreurEdition('Choisis la voix dont tu corriges les paroles.')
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
                syl = decoupe_paroles(texte or '')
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
