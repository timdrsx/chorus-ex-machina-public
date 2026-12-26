"""Une portée par pupitre dans le MusicXML que l'éditeur corrige (scan, MuseScore, MusicXML déposé).

`lignes.separe` sépare la partition lue en mémoire ; ici, la même répartition est faite dans le fichier, pour garder ce que
la partition en mémoire n'a pas : reprises, nuances, ornements, figures. Les notes gardent leur écriture (n-olets,
liaisons, points d'orgue) ; chaque mesure écrite porte la portée lue dont elle vient (attribut « origine »), pour que le
repérage des mesures douteuses se fasse toujours sur les portées que les lecteurs du scan ont lues (doute.py).
"""
import copy
import math
import xml.etree.ElementTree as ET
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path

from . import cession, doute, edition, lignes

ORDRE_NOTE = ('grace', 'cue', 'chord', 'pitch', 'unpitched', 'rest', 'duration', 'tie', 'instrument', 'footnote', 'level',
              'voice', 'type', 'dot', 'accidental', 'time-modification', 'stem', 'notehead', 'notehead-text', 'staff',
              'beam', 'notations', 'lyric', 'play')
ORDRE_ATTRIBUTS = ('footnote', 'level', 'divisions', 'key', 'time', 'staves', 'part-symbol', 'instruments', 'clef',
                   'staff-details', 'transpose', 'directive', 'measure-style')


def _portees(root):
    """Portées du fichier, dans l'ordre de la lecture : [{'part', 'staff', 'nst'}] (rang de la partie, numéro de portée)."""
    out = []
    for pi, part in enumerate(root.findall('part')):
        nst = max([int(x.text) for x in part.iter('staves') if (x.text or '').strip().isdigit()] or [1])
        out += [{'part': pi, 'staff': s + 1, 'nst': nst} for s in range(nst)]
    return out


def _entier(texte, defaut=0):
    try:
        return int(float(texte))
    except (TypeError, ValueError):
        return defaut


def _evenements(part, nst):
    """Par mesure de la partie : (durée, {portée: [évènement]}, [(instant, élément hors notes)]) ; évènement : {'t', 'dur',
    'voix', 'els' (note et reste de son accord), 'ornements' (petites notes d'avant)}, temps en noires dans la mesure."""
    # une levée peut être écrite avant la première unité de durée (lecture._divisions_en_tete)
    out, div = [], max(1, _entier(part.findtext('.//divisions'), 1))
    for m in part.findall('measure'):
        pos, fin, der, ornements = F(0), F(0), None, []
        evs, autres = defaultdict(list), []
        for el in m:
            if el.tag == 'note':
                if el.find('grace') is not None:
                    ornements.append(el)
                    continue
                if el.find('chord') is not None and der is not None:
                    der['els'].append(el)
                    continue
                d = F(_entier(el.findtext('duration')), div)
                s = min(max(_entier(el.findtext('staff'), 1), 1), nst)
                der = {'t': pos, 'dur': d, 'voix': (el.findtext('voice') or '1').strip(), 'els': [el], 'ornements': ornements}
                ornements = []
                evs[s].append(der)
                pos += d
            elif el.tag in ('backup', 'forward'):
                d = F(_entier(el.findtext('duration')), div)
                pos = max(F(0), pos - d) if el.tag == 'backup' else pos + d
            else:
                if el.tag == 'attributes' and el.find('divisions') is not None:
                    div = max(1, _entier(el.findtext('divisions'), 1))
                autres.append((pos, el))
            fin = max(fin, pos)
        out.append((fin, evs, autres))
    return out


def _modele(mesures, staff, debuts):
    """Notes et silences d'une portée au format de lignes.py, chacun avec son évènement ; « mesure » : rang écrit."""
    notes, silences = [], []
    for mi, (_, evs, _) in enumerate(mesures):
        for e in evs.get(staff, []):
            tete = e['els'][0]
            base = {'t': debuts[mi] + e['t'], 'dur': e['dur'], 'voix': e['voix'], 'mesure': mi, 'ev': e,
                    'sens': {'up': 1, 'down': -1}.get((tete.findtext('stem') or '').strip(), 0)}
            if not e['dur']:
                continue
            if tete.find('rest') is not None:
                silences.append(dict(base, visible=tete.get('print-object') != 'no'))
                continue
            paroles = {}  # par couplet, comme lecture.lire_musicxml
            for el in e['els']:
                for i, ly in enumerate(el.findall('lyric')):
                    if (ly.findtext('text') or '').strip():
                        paroles[_entier(ly.get('number'), i + 1) or 1] = ly
            for el in e['els']:
                h = doute._midi(el.find('pitch')) if el.find('pitch') is not None else None
                if h is not None:
                    notes.append(dict(base, pitch=h, paroles=paroles, el=el,
                                      liee=any(t.get('type') == 'stop' for t in el.findall('tie'))))
    return {'notes': notes, 'silences': silences}


def _note(el, tete, accord, voix, duree, D, entiere, paroles):
    """Copie d'une note dans sa nouvelle portée. tete : la première note de son accord d'origine, qui porte seule le n-olet,
    le point d'orgue et la ligature. entiere : durée inchangée."""
    n = copy.deepcopy(el)
    n.attrib.pop('id', None)
    for tag in ('chord', 'voice', 'staff', 'stem', 'instrument', 'lyric', 'beam', 'duration', 'play'):
        for x in n.findall(tag):
            n.remove(x)
    if accord:
        ET.SubElement(n, 'chord')
    if n.find('grace') is None:
        ET.SubElement(n, 'duration').text = str(int(duree * D))
    ET.SubElement(n, 'voice').text = voix
    if el is not tete and not accord:
        notations = n.find('notations')
        for x in tete.findall('notations/*'):
            if x.tag in ('tuplet', 'fermata', 'articulations'):
                if notations is None:
                    notations = ET.SubElement(n, 'notations')
                notations.append(copy.deepcopy(x))
    if not entiere:
        for tag in ('type', 'dot', 'time-modification'):
            for x in n.findall(tag):
                n.remove(x)
        for x in n.findall('notations/tuplet'):
            n.find('notations').remove(x)
        _, typ, points = edition.Edition._figures(duree * D, D)[0]
        if typ:
            ET.SubElement(n, 'type').text = typ
            for _ in range(points):
                ET.SubElement(n, 'dot')
    elif not accord:
        for b in tete.findall('beam'):
            n.append(copy.deepcopy(b))
    if not accord:
        for ly in paroles:
            n.append(copy.deepcopy(ly))
    n[:] = sorted(n, key=lambda x: ORDRE_NOTE.index(x.tag) if x.tag in ORDRE_NOTE else len(ORDRE_NOTE))
    return n


def _voix_mesure(notes, silences, debut, D):
    """{voix: [[instant, durée, éléments]]} (en divisions) d'une mesure de la nouvelle portée. Deux évènements d'une même voix
    qui se chevauchent vont dans deux voix."""
    groupes = defaultdict(list)
    for x in notes:
        groupes[x['t'], x['dur'], x['voix']].append(x)
    evs = [(t, d, v, sorted(xs, key=lambda x: -x['pitch'])) for (t, d, v), xs in groupes.items()]
    evs += [(x['t'], x['dur'], x['voix'], [x]) for x in silences]
    evs.sort(key=lambda e: (e[0], lignes._vid(e[2]), 'pitch' not in e[3][0]))
    fins, out = {}, {}
    prises = {v for _, _, v, _ in evs}
    for t, d, v, xs in evs:
        while fins.get(v, t) > t:
            v = next((w for w in fins if w not in prises and fins[w] <= t), None) or str(
                1 + max(_entier(w) for w in prises | set(fins)))
        fins[v] = t + d
        ici = out.setdefault(v, [])
        a = (t - debut) * D
        if 'pitch' not in xs[0]:
            ici.append([a, d * D, [_note(xs[0]['ev']['els'][0], xs[0]['ev']['els'][0], False, v, d, D, d == xs[0]['ev']['dur'],
                                         ())]])
            continue
        tete = xs[0]['ev']['els'][0]
        for g in xs[0]['ev']['ornements']:
            ici.append([a, F(0), [_note(g, g, g.find('chord') is not None, v, F(0), D, True, ())]])
        paroles = next((list(x['paroles'].values()) for x in xs if x['paroles']), ())
        ici.append([a, d * D, [_note(x['el'], x['ev']['els'][0] if x['ev']['els'][0] is not tete else tete, k > 0, v, d, D,
                                     d == x['ev']['dur'], paroles) for k, x in enumerate(xs)]])
    return out


def _complete(voix, evs, D):
    """Silence à la fin d'une mesure que sa portée d'origine remplissait, mais pas la voix de ce pupitre : la mesure serait
    plus courte que celle des autres parties, et la suite se décalerait."""
    if not voix:
        return
    fin = max((e['t'] + e['dur'] for e in evs), default=F(0)) * D
    v, ici = max(voix.items(), key=lambda x: max(a + d for a, d, _ in x[1]))
    a = max(a + d for a, d, _ in ici)
    if a >= fin:
        return
    for d, typ, points in edition.Edition._figures(fin - a, D):
        n = ET.Element('note')
        ET.SubElement(n, 'rest')
        ET.SubElement(n, 'duration').text = str(d)
        ET.SubElement(n, 'voice').text = v
        if typ:
            ET.SubElement(n, 'type').text = typ
            for _ in range(points):
                ET.SubElement(n, 'dot')
        ici.append([a, F(d), [n]])
        a += d


def _alterations(part):
    """Altération écrite devant chaque note qui en a besoin : dans l'ancienne portée, celle de l'autre pupitre suffisait."""
    fifths = 0
    noms = {-2: 'flat-flat', -1: 'flat', 0: 'natural', 1: 'sharp', 2: 'double-sharp'}
    for m in part.findall('measure'):
        for k in m.findall('attributes/key'):
            fifths = _entier(k.findtext('fifths'))
        armure = dict.fromkeys(('FCGDAEB' if fifths > 0 else 'BEADGCF')[:abs(fifths)], 1 if fifths > 0 else -1)
        etat, voix = {}, []
        pos, der = F(0), F(0)
        for el in m:
            if el.tag == 'backup':
                pos -= _entier(el.findtext('duration'))
            elif el.tag == 'forward':
                pos += _entier(el.findtext('duration'))
            elif el.tag == 'note':
                a = der if el.find('chord') is not None else pos
                if el.find('pitch') is not None:
                    voix.append((a, len(voix), el))
                if el.find('chord') is None:
                    der, pos = pos, pos + _entier(el.findtext('duration'))
        for _, _, el in sorted(voix, key=lambda x: x[:2]):
            cle = el.findtext('pitch/step'), el.findtext('pitch/octave')
            alt = _entier(el.findtext('pitch/alter'))
            acc = el.find('accidental')
            if acc is None and alt != etat.get(cle, armure.get(cle[0], 0)) and alt in noms \
                    and not any(t.get('type') == 'stop' for t in el.findall('tie')):
                ET.SubElement(el, 'accidental').text = noms[alt]
                el[:] = sorted(el, key=lambda x: ORDRE_NOTE.index(x.tag) if x.tag in ORDRE_NOTE else len(ORDRE_NOTE))
            etat[cle] = alt


def _courbes_orphelines(part):
    """Retire les liaisons d'expression et les crochets de n-olet dont l'autre bout est resté à l'autre pupitre."""
    for tag in ('slur', 'tuplet'):
        ouverts = {}
        for n in part.iter('note'):
            for nt in n.findall('notations'):
                for x in nt.findall(tag):
                    cle = x.get('number', '1')
                    if x.get('type') == 'start':
                        if cle in ouverts:
                            ouverts[cle][0].remove(ouverts[cle][1])
                        ouverts[cle] = nt, x
                    elif x.get('type') == 'stop' and ouverts.pop(cle, None) is None:
                        nt.remove(x)
        for nt, x in ouverts.values():
            nt.remove(x)


def _attributs(el, staff, premiere, cles, armure, D):
    """Attributs d'une mesure pour une portée seule ; cles / armure : cette portée donne-t-elle la clé, l'armure et le
    chiffrage ?"""
    a = ET.Element('attributes')
    if premiere:
        ET.SubElement(a, 'divisions').text = str(D)
    for x in el:
        if x.tag in ('divisions', 'staves', 'part-symbol', 'instruments', 'measure-style', 'staff-details'):
            continue
        if x.get('number') not in (None, str(staff)) or not (cles if x.tag == 'clef' else armure):
            continue
        x = copy.deepcopy(x)
        x.attrib.pop('number', None)
        a.append(x)
    a[:] = sorted(a, key=lambda x: ORDRE_ATTRIBUTS.index(x.tag) if x.tag in ORDRE_ATTRIBUTS else len(ORDRE_ATTRIBUTS))
    return a if len(a) else None


def separe_musicxml(source, sortie, partition, plan):
    """Écrit dans sortie le MusicXML source avec une portée par pupitre, selon le plan de lignes.plan_separation(partition).
    Renvoie False, sans rien écrire, si les portées du fichier ne sont pas celles de la partition lue."""
    from .lecture import _xml_brut
    root = _xml_brut(Path(source))
    parts, portees = root.findall('part'), _portees(root)
    if root.tag != 'score-partwise' or len(portees) != len(partition['portees']):
        return False
    nm = max(len(p.findall('measure')) for p in parts)
    if any(len(p.findall('measure')) != nm for p in parts):
        return False
    lues = []
    for pi, part in enumerate(parts):
        cession.cede()  # site : moteur.cession
        lues.append(_evenements(part, next(x['nst'] for x in portees if x['part'] == pi)))
    D = 1
    for x in root.iter('divisions'):
        D = math.lcm(D, max(1, _entier(x.text, 1)))
    longueurs = [max(l[mi][0] for l in lues) for mi in range(nm)]
    debuts, t = [], F(0)
    for d in longueurs:
        debuts.append(t)
        t += d
    entetes = {x.get('id'): x for x in root.findall('part-list/score-part')}
    # mesure n de la partition lue (reprises déroulées) -> rang écrit
    ecrit = {m['n']: m['orig'] for m in partition['mesures']}
    neuves, faites = [], set()
    for n, (e, origines, pieces) in enumerate(zip(plan['sorties'], plan['origines'], plan['morceaux'])):
        cession.cede()
        i0 = origines[0][0]['index']
        q0 = portees[i0]
        freres = [i for i, q in enumerate(portees) if q['part'] == q0['part']]
        if pieces is None and all(plan['morceaux'][plan['place'][i, 0]] is None for i in freres):
            if q0['part'] in faites:
                continue
            faites.add(q0['part'])
            part = copy.deepcopy(parts[q0['part']])  # aucune de ses portées n'est séparée : la partie telle quelle
            for m in part.findall('measure'):
                m.set('origine', ' '.join(map(str, freres)))
            neuves.append((part, None))
            continue
        morceaux = []  # (portée lue, notes, silences)
        if pieces is None:
            p = _modele(lues[q0['part']], q0['staff'], debuts)
            morceaux.append((i0, p['notes'], p['silences']))
        for i, divs, k, borne in pieces or ():
            p = _modele(lues[portees[i]['part']], portees[i]['staff'], debuts)
            if borne:
                r0 = ecrit[borne[0]]
                p = {c: [x for x in xs if (x['mesure'] >= r0) == borne[1]] for c, xs in p.items()}
            morceaux.append((i, *lignes._part_du_pupitre(p, divs, k)))
        par_mesure = [defaultdict(lambda: ([], [])) for _ in morceaux]
        for d, (_, ns, ss) in zip(par_mesure, morceaux):
            for x in ns:
                d[x['mesure']][0].append(x)
            for x in ss:
                d[x['mesure']][1].append(x)
        seule = lignes.portee_seule(origines)
        part = ET.Element('part')
        for mi in range(nm):
            # le morceau qui chante dans cette mesure, sinon le premier qui y a un silence, sinon le premier
            a = next((k for k, d in enumerate(par_mesure) if d[mi][0]), None)
            if a is None:
                a = next((k for k, d in enumerate(par_mesure) if d[mi][1]), 0)
            i, (ns, ss) = morceaux[a][0], par_mesure[a][mi]
            for k, d in enumerate(par_mesure):
                if k != a:
                    ns = ns + d[mi][0]
            q = portees[i]
            modele = parts[q['part']].findall('measure')[mi]
            m = ET.SubElement(part, 'measure', {k: v for k, v in modele.attrib.items() if k != 'id'}, origine=str(i))
            if pieces is not None:
                lignes._une_voix(ns, ss)
            voix = _voix_mesure(ns, ss, debuts[mi], D)
            _complete(voix, lues[q['part']][mi][1].get(q['staff'], []), D)
            autres = []
            premiere_portee = n == 0 or not neuves
            for src, seulement in ((q, None), (q0, 'armure'), (portees[seule], 'clef'), (portees[0], 'premiere')):
                for t, el in lues[src['part']][mi][2]:
                    if el.tag == 'attributes':
                        if seulement in ('armure', 'clef'):
                            x = _attributs(el, src['staff'], False, seulement == 'clef', seulement == 'armure', D)
                            if x is not None:
                                autres.append((t * D, x))
                    elif seulement is None or seulement == 'premiere' and premiere_portee and el.tag == 'print' and not any(
                            y.tag == 'print' for _, y in autres):
                        st = el.findtext('staff')
                        if st is not None and _entier(st, 1) != src['staff']:
                            continue
                        # texte, tempo, accord : une seule fois, au-dessus du premier pupitre de la portée (les nuances, à tous)
                        k = next((k for s, k in origines if s['index'] == i), 0)
                        if k and (el.tag in ('harmony', 'sound') or el.tag == 'direction' and all(
                                y.tag in ('words', 'metronome', 'rehearsal', 'segno', 'coda')
                                for y in el.findall('direction-type/*'))):
                            continue
                        x = copy.deepcopy(el)
                        for y in x.findall('staff') + x.findall('voice'):
                            x.remove(y)
                        for y in x.findall('offset'):
                            y.text = str(int(F(_entier(y.text), _div(parts[src['part']], mi)) * D))
                        autres.append((t * D, x))
            if mi == 0:
                tete = ET.Element('attributes')
                ET.SubElement(tete, 'divisions').text = str(D)
                for x in [x for t, x in autres if t == 0 and x.tag == 'attributes']:
                    tete.extend(list(x))
                autres = [(t, x) for t, x in autres if t != 0 or x.tag != 'attributes']
                tete[:] = sorted(tete, key=lambda x: ORDRE_ATTRIBUTS.index(x.tag) if x.tag in ORDRE_ATTRIBUTS else 99)
                autres.insert(0, (F(0), tete))
            autres.sort(key=lambda x: (x[0], x[1].tag != 'print', x[1].tag != 'attributes'))
            if not voix:
                r = ET.Element('note')
                ET.SubElement(r, 'rest', measure='yes')
                ET.SubElement(r, 'duration').text = str(int(longueurs[mi] * D))
                ET.SubElement(r, 'voice').text = '1'
                voix = {'1': [[F(0), longueurs[mi] * D, [r]]]} if longueurs[mi] else {}
            edition.Edition._reecrit(edition.Edition, m, dict(sorted(voix.items(), key=lambda x: lignes._vid(x[0]))), autres)
        _courbes_orphelines(part)
        _alterations(part)
        for m in part.findall('measure'):
            edition.Edition._repare_poutres(edition.Edition, m)
        neuves.append((part, e['nom']))
    liste = root.find('part-list')
    for x in list(liste):
        liste.remove(x)
    for x in parts:
        root.remove(x)
    for k, (part, nom) in enumerate(neuves):
        ident = f'P{k + 1}'
        if nom is None:
            sp = copy.deepcopy(entetes[part.get('id')])
        else:
            sp = ET.Element('score-part')
            ET.SubElement(sp, 'part-name').text = nom
        sp.set('id', ident)
        part.set('id', ident)
        liste.append(sp)
        root.append(part)
    root.set('separee', '1')
    ET.ElementTree(root).write(str(sortie), encoding='utf-8', xml_declaration=True)
    return True


def _div(part, mi):
    """Divisions en vigueur à la mesure de rang mi."""
    div = max(1, _entier(part.findtext('.//divisions'), 1))
    for m in part.findall('measure')[:mi + 1]:
        for x in m.findall('attributes/divisions'):
            div = max(1, _entier(x.text, 1))
    return div
