"""Scan, MuseScore, MusicXML : le fichier que l'éditeur corrige a lui aussi une portée par pupitre (moteur/separation.py),
sans rien perdre de l'écriture, et le repérage des mesures douteuses reste celui des portées que les lecteurs ont lues."""
import collections

import pytest
from moteur import doute, lignes, projet


def note(pas, dur, voix=1, type_='quarter', oct_=4, plus='', accord=False, texte=None):
    ly = f'<lyric number="1"><syllabic>single</syllabic><text>{texte}</text></lyric>' if texte else ''
    avant, _, apres = plus.partition('|')
    alter = f'<alter>{pas[1:]}</alter>' if len(pas) > 1 else ''
    return (f"<note>{'<chord/>' if accord else ''}<pitch><step>{pas[0]}</step>{alter}<octave>{oct_}</octave></pitch>"
            f'<duration>{dur}</duration>{avant}<voice>{voix}</voice><type>{type_}</type>{apres}{ly}</note>')


def silence(dur, voix):
    return f'<note><rest/><duration>{dur}</duration><voice>{voix}</voice></note>'


RETOUR = '<backup><duration>24</duration></backup>'
SLUR = '|<notations><slur number="1" type="{}"/></notations>'
TRIOLET = '|<time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>'


def tete(cle, ligne, plus=''):
    return ('<attributes><divisions>6</divisions><key><fifths>0</fifths></key><time><beats>4</beats><beat-type>4</beat-type>'
            f'</time><clef><sign>{cle}</sign><line>{ligne}</line></clef></attributes>{plus}')


def femmes():
    # mesure 1 : deux voix ; 2 : accords, triolet, bout de liaison chez l'alto ; 3 : dièse chez la soprane, repris par l'alto,
    # et une syllabe écrite pour l'alto seul, que les hommes chantent aussi ; 4 : l'alto se tait avant la fin
    m1 = ''.join(note('C', 6, 1, oct_=5, texte=t, plus=SLUR.format(s) if s else '')
                 for t, s in (('Glo', 'start'), ('ri', 'stop'), ('a', ''), ('in', ''))) + RETOUR \
        + note('E', 12, 2, 'half') + note('F', 12, 2, 'half')
    m2 = ''.join(note(p, 4, 1, oct_=5, texte='la', plus=TRIOLET) + note('E', 4, 1, plus=TRIOLET, accord=True)
                 for p in 'CDE') + note('C', 12, 1, 'half', 5, texte='pax') + note('E', 12, 1, 'half',
                                                                                    accord=True, plus=SLUR.format('stop'))
    m3 = note('F1', 24, 1, 'whole', 5, '|<accidental>sharp</accidental>', texte='sol') + RETOUR \
        + note('F1', 12, 2, 'half', 5) + note('F1', 12, 2, 'half', 5, texte='mi')
    m4 = note('C', 24, 1, 'whole', 5, texte='men') + RETOUR + note('E', 12, 2, 'half') \
        + '<forward><duration>12</duration></forward>'
    return m1, m2, m3, m4


def hommes():
    m = note('E', 12, 1, 'half', 4) + note('F', 12, 1, 'half', 4) + RETOUR + note('C', 12, 2, 'half', 3) + note('F', 12, 2,
                                                                                                             'half', 3)
    # le ténor suit le soprano à la mesure 1 et l'alto à la mesure 3 : ses paroles viennent des deux
    return note('E', 6) + note('D', 6) + m[m.index('</note>') + 7:], m, m, m


def fichier():
    rit = '<direction><direction-type><words>rit.</words></direction-type></direction>'
    nuance = '<direction><direction-type><dynamics><p/></dynamics></direction-type></direction>'
    tempo = rit + nuance + ('<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>72</per-minute>'
             '</metronome></direction-type><sound tempo="72"/></direction>')
    parts = []
    for i, (ms, t) in enumerate(((femmes(), tete('G', 2, tempo)), (hommes(), tete('F', 4)))):
        reprise = '<barline location="right"><repeat direction="backward"/></barline>'
        parts.append(f'<part id="P{i + 1}">' + ''.join(
            f'<measure number="{k + 1}">{t if k == 0 else ""}{m}{reprise if k == 1 else ""}</measure>'
            for k, m in enumerate(ms)) + '</part>')
    return ('<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list><score-part id="P1"><part-name>S/A'
            '</part-name></score-part><score-part id="P2"><part-name>T/B</part-name></score-part></part-list>'
            + ''.join(parts) + '</score-partwise>').encode()


@pytest.fixture
def P(tmp_path, monkeypatch):
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    p = projet.Projet.creer('essai.musicxml', fichier())
    p.lire()
    assert p.etat['statut'] == 'pret', p.etat.get('erreur')
    return p


def chante(L):
    return {k: [(e['t'], e['dur'], e['pitch'], e.get('texte')) for e in x['evts'] if e['pitch']] for k, x in L.items()}


NOMS = ['Soprano', 'Alto', 'Ténor', 'Basse']


def test_une_portee_par_pupitre_partout(P):
    E = P.edition()
    assert [s['nom'] for s in P.etat['structure']] == NOMS
    assert [x.findtext('part-name') for x in E.root.findall('part-list/score-part')] == NOMS
    assert [p['nom'] for p in P.partition['portees']] == NOMS
    assert E.index()['portees_par_partie'] == [1, 1, 1, 1]


def test_memes_pistes_apres_une_correction(P):
    avant = chante(P.lignes())
    assert avant['Alto'][0][2:] == (64, 'Glo') and avant['Basse'][0][3] == 'Glo'
    assert all((18, 'mi') in {(t, x) for t, _, _, x in avant[n]} for n in ('Alto', 'Ténor', 'Basse'))  # mesures 1 et 2 reprises
    x = next(n for n in P.edition().index()['portees'][3] if not n['silence'])
    P.edite('hauteur', x['id'], pas=1)
    P.edite('hauteur', x['id'], pas=-1)
    P.relire_si_besoin()
    assert [s['nom'] for s in P.etat['structure']] == NOMS
    assert chante(P.lignes()) == avant


def test_ecriture_gardee(P):
    s, a, t, b = P.edition().root.findall('part')
    assert len(s.findall('.//time-modification')) == len(a.findall('.//time-modification')) == 3
    assert not s.findall('.//chord') and not a.findall('.//chord')
    # la liaison d'expression reste au soprano, l'alto n'en garde pas un bout
    assert [x.get('type') for x in s.iter('slur')] == ['start', 'stop'] and not list(a.iter('slur'))
    assert all(len(p.findall('.//repeat')) == 1 for p in (s, a, t, b))
    assert len(P.edition().root.findall('.//metronome')) == 1  # le tempo n'est pas écrit au-dessus de chaque pupitre
    assert len(P.edition().root.findall('.//words')) == 1 and len(P.edition().root.findall('.//dynamics')) == 2
    # l'alto n'a plus le dièse du soprano sous les yeux : le sien est écrit
    assert [x.text for x in a.findall('measure')[2].iter('accidental')] == ['sharp']


def test_silence_d_une_autre_voix():
    """Une voix qui se tait pendant que l'autre chante ne tait pas une division du pupitre."""
    out = lignes._hors_notes([{'t': 0, 'dur': 4}], [{'t': 0, 'dur': 1}, {'t': 2, 'dur': 1}])
    assert [(x['t'], x['dur']) for x in out] == [(1, 1), (3, 1)]
    # trois voix, dont celle du haut se tait à la mesure 2 : le ténor, divisé, n'y a qu'une note et pas de silence
    notes = [{'t': t, 'dur': 4, 'pitch': p, 'voix': v, 'paroles': {}, 'mesure': 1 + t // 4}
             for t, p, v in ((0, 60, '1'), (0, 52, '3'), (0, 45, '4'), (4, 52, '3'), (4, 45, '4'))]
    sil = [{'t': 4, 'dur': 4, 'voix': '1', 'mesure': 2, 'visible': True}]
    ns, ss = lignes._part_du_pupitre({'notes': notes, 'silences': sil}, [2, 1], 0)
    assert [(x['t'], x['pitch']) for x in ns] == [(0, 60), (0, 52), (4, 52)] and ss == []


def test_mesure_completee(P):
    a = P.edition().root.findall('part')[1]
    d = sum(int(n.findtext('duration')) for n in a.findall('measure')[3].findall('note'))
    assert d == 24 and not P.edition().index()['suspectes']


def test_doutes_des_portees_lues(P):
    E = P.edition()
    ctx = E.contexte()
    assert ctx.origine and ctx.origine.exists()
    # un signal des lecteurs sur la portée lue « S/A », mesure 2, va au soprano et à l'alto, pas aux hommes
    doute._signaux_origine(ctx)[0][(0, 1)]['desaccord'] = 1.0
    us = doute.signaux_separes(E.root, doute.lit(E.root), ctx)
    assert {(u['part'], u['mesure']) for u in us if u['signaux'].get('desaccord')} == {(0, 1), (1, 1)}
    # la note choisie sur la portée « S/A » se retrouve au pupitre qui la chante, à la même place
    lu = doute.lit(E.root)
    alto = next(n for n in lu['portees'][1]['mesures'][1]['notes'] if n['pitch'] is not None)
    doute._signaux_origine(ctx)[1][(0, 1)] = [{'t': alto['t'], 'pitch': alto['pitch']}]
    ids = doute.notes_douteuses(E.root, lu, ctx)
    assert ids[(1, 1)] == [alto['id']] and not ids.get((0, 1))
    # une mesure ajoutée n'a pas de portée lue ; les suivantes gardent la leur
    E.applique('mesure', 'm0-0')
    us = doute.signaux_separes(E.root, doute.lit(E.root), E.contexte())
    assert {(u['part'], u['mesure']) for u in us if u['signaux'].get('desaccord')} == {(0, 2), (1, 2)}
    doute._ORIGINE.clear()


def test_projet_d_avant_la_separation(P):
    """Un projet lu avant ce changement, jamais corrigé : une relecture lui donne ses quatre portées ; corrigé, il garde
    les siennes (l'éditeur et les pistes doivent montrer les mêmes)."""
    P.etat.pop('separee')
    (P.dir / 'separe.musicxml').unlink()
    (P.dir / 'edition.musicxml').write_bytes(fichier())
    P.lire()
    assert len(P.edition().root.findall('part')) == 4 == len(P.etat['structure'])
    P.etat['separee'] = None
    (P.dir / 'edition.musicxml').write_bytes(fichier())
    P.lire(corrige=P.dir / 'edition.musicxml')
    assert len(P.edition().root.findall('part')) == 2 == len(P.etat['structure'])


def test_version_corrigee_envoyee(P):
    f = P.dir / 'corrige.musicxml'
    f.write_bytes(fichier())
    P.lire(corrige=f)
    assert len(P.edition().root.findall('part')) == 4 == len(P.etat['structure'])


def test_projet_enregistre_garde_l_origine(P):
    import api
    P.edition()
    gardes = collections.Counter(bool(api._GARDES.fullmatch(f.name)) for f in P.dir.glob('edition*.musicxml'))
    assert gardes == {True: 2}
