"""Règle « accolade = instrument » : des portées réunies par une accolade « { » à côté d'autres portées qui ont des
paroles sont le piano ou l'orgue. Elles ne se chantent pas, et ne se mêlent pas aux voix quand une partie du chœur se
tait et n'est pas gravée (un chant du réglage, MuseScore)."""
from fractions import Fraction as F

import graveur as G
import pytest
from graveur import Mesure, Note as N
from moteur import lecture, lignes


def _mots(*hauteurs):
    return [[N((h,), F(1), paroles={1: ('la', 'single')}) for h in hauteurs]]


def _notes(*hauteurs):
    return [[N((h,), F(1)) for h in hauteurs]]


MAIN_DROITE = _notes('A4', 'C5', 'F5', 'C5')
MAIN_GAUCHE = _notes('F2', 'C3', 'A2', 'C3')


def piece(style, noms=('Soprano', 'Basse')):
    """Chœur et piano sans nom, puis la basse seule avec le piano, sans aucune étiquette, puis le piano seul."""
    portees = [G.Portee(noms[0], 'G'), G.Portee(noms[1], 'F'), G.Portee('', 'G'), G.Portee('', 'F')]
    tout = Mesure([_mots('C5', 'D5', 'E5', 'F5'), _mots('C3', 'B2', 'A2', 'G2'), MAIN_DROITE, MAIN_GAUCHE])
    basse = Mesure([_mots('D3', 'E3', 'F3', 'G3'), MAIN_DROITE, MAIN_GAUCHE])
    piano = Mesure([MAIN_DROITE, MAIN_GAUCHE])
    return G.Partition(portees, [
        G.Systeme([0, 1, 2, 3], [tout, tout], accolade=(2, 3), accolade_style=style),
        G.Systeme([1, 2, 3], [basse, basse], etiquettes=False, accolade=(1, 2), accolade_style=style),
        G.Systeme([2, 3], [piano, piano], etiquettes=False, accolade=(0, 1), accolade_style=style)])


@pytest.mark.parametrize('style', ['caractere', 'trace', 'moities', 'polygones'])
def test_le_piano_sous_son_accolade_ne_se_chante_pas(lire, style):
    part = piece(style)
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    assert [bool(p.get('accolade')) for p in m['portees']] == [False, False, True, True]
    assert [s['chante'] for s in lignes.structure_auto(m)] == [True, True, False, False]


def test_un_crochet_ne_fait_pas_un_instrument(lire):
    """Le crochet « [ » réunit les voix d'un chœur : ces portées restent chantées."""
    portees = [G.Portee('Solo', 'G'), G.Portee('', 'G'), G.Portee('', 'F')]
    m1 = Mesure([_mots('C5', 'D5', 'E5', 'F5'), _notes('A4', 'B4', 'C5', 'D5'), _notes('C3', 'B2', 'A2', 'G2')])
    m = lire(G.Partition(portees, [G.Systeme([0, 1, 2], [m1, m1], accolade=(1, 2), accolade_style='crochet')]))
    assert not any(p.get('accolade') for p in m['portees'])
    assert all(s['chante'] for s in lignes.structure_auto(m))


def test_choeur_sous_une_accolade_avec_un_soliste(lire):
    """Chœur sur deux portées sous une accolade, paroles sous la portée du haut seulement : c'est bien le chœur."""
    portees = [G.Portee('Solo', 'G'), G.Portee('', 'G'), G.Portee('', 'F')]
    m1 = Mesure([_mots('C5', 'D5', 'E5', 'F5'), _mots('A4', 'B4', 'C5', 'D5'), _notes('C3', 'B2', 'A2', 'G2')])
    m = lire(G.Partition(portees, [G.Systeme([0, 1, 2], [m1, m1], accolade=(1, 2))]))
    assert [bool(p.get('accolade')) for p in m['portees']] == [False, True, True]
    assert all(s['chante'] for s in lignes.structure_auto(m))


def _portee(cle, nom='', accolade=False, paroles=False, pitch=60):
    notes = [{'t': F(t), 'dur': F(1), 'pitch': pitch + t, 'voix': '1', 'po': False, 'mesure': 1 + t // 4, 'passage': 1,
              'paroles': {1: {'texte': 'la', 'syl': 'single'}} if paroles else {}} for t in range(8)]
    return {'nom': nom, 'cle': cle, 'armure': 0, 'notes': notes, 'silences': [], 'instrument': '',
            **({'accolade': True} if accolade else {})}


def test_choeur_nomme_ou_seul_sous_une_accolade():
    solo = _portee('G', 'Solo', paroles=True, pitch=72)
    nomme = [solo, _portee('G', 'S/A', True, pitch=65), _portee('F', 'T/B', True, pitch=50)]
    assert [s['chante'] for s in lignes.structure_auto({'portees': nomme})] == [True] * 3
    # aucune paroles hors de l'accolade : rien ne dit que c'est un accompagnement
    seul = [_portee('G', accolade=True, pitch=65), _portee('F', accolade=True, pitch=50), _portee('G', pitch=72)]
    assert [s['chante'] for s in lignes.structure_auto({'portees': seul})] == [True] * 3


def test_tenors_et_basses_seuls_gardent_leurs_portees():
    """Système où il ne reste que les ténors et les basses : la clé octaviée ne va pas aux sopranes."""
    from types import SimpleNamespace as O

    from moteur import vectoriel
    parties = [{'nom': n, 'etiquettes': {n}, 'notes': [{'paroles': {1: 'la'}}], 'silences': [], 'cle': c, 'accolade': a}
               for n, c, a in (('Soprano', 'G', False), ('Alto', 'G', False), ('Tenor', 'G8b', False),
                               ('Bass', 'F', False), ('RH', 'G', True), ('LH', 'F', True))]
    sst = [O(top=100 * k, bottom=100 * k + 24, sp=6, x0=50, x1=500) for k in range(4)]
    cles = [(0xE052, 1), (0xE062, 3), (0xE050, 1), (0xE062, 3)]
    gl = [O(c=c, x=55, y=st.bottom - 6 * ligne, w=10) for st, (c, ligne) in zip(sst, cles)]
    assert vectoriel._associe_accolades(parties, sst, [None] * 4, gl, (False, False, True, True)) == [2, 3, 4, 5]


def test_partie_a_deux_portees_d_un_musicxml(tmp_path):
    """MusicXML, ou lecture d'un scan (le nom « Piano » que donne la reconnaissance ne vaut rien) : la partie à deux
    portées à côté des voix est le clavier."""
    def note_(staff, mot='', pas='E'):
        return (f'<note><pitch><step>{pas}</step><octave>{5 - staff}</octave></pitch><duration>4</duration><voice>{staff}'
                f'</voice><type>whole</type><staff>{staff}</staff>'
                + (f'<lyric><syllabic>single</syllabic><text>{mot}</text></lyric>' if mot else '') + '</note>')
    tete = '<divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>'
    sol, fa = '<sign>G</sign><line>2</line>', '<sign>F</sign><line>4</line>'
    x = tmp_path / 'p.musicxml'
    x.write_text(
        '<?xml version="1.0"?><score-partwise version="3.1"><part-list><score-part id="P1"><part-name>Voice</part-name>'
        '</score-part><score-part id="P2"><part-name>Piano</part-name></score-part></part-list>'
        f'<part id="P1"><measure number="1"><attributes>{tete}<clef>{sol}</clef></attributes>{note_(1, "la", "C")}</measure>'
        f'</part><part id="P2"><measure number="1"><attributes>{tete.replace("</time>", "</time><staves>2</staves>")}'
        f'<clef number="1">{sol}</clef><clef number="2">{fa}</clef></attributes>{note_(1)}<backup><duration>4</duration>'
        f'</backup>{note_(2)}</measure></part></score-partwise>', encoding='utf-8')
    m = lecture.nettoie_noms_omr(lecture.lire_musicxml(x, 'omr'))
    assert [s['chante'] for s in lignes.structure_auto(m)] == [True, False, False]


# --- scans : l'accolade vue par homr, d'une page à l'autre ---

def _page_homr(chemin, formes, pas):
    """Page de homr : une mesure en ronde ; formes : 1 (une portée) ou 2 (accolade) par partie, chacune à son octave."""
    def ronde(octave, portee):
        return (f'<note><pitch><step>{pas}</step><octave>{octave}</octave></pitch><duration>4</duration>'
                f'<voice>{portee}</voice><type>whole</type><staff>{portee}</staff></note>')
    corps, liste = '', ''
    for k, n in enumerate(formes):
        nom = 'Piano' if n == 2 else 'Voice'
        liste += f'<score-part id="P{k + 1}"><part-name>{nom}</part-name></score-part>'
        cles = ''.join(f'<clef number="{c}"><sign>{"GF"[c - 1]}</sign><line>{(2, 4)[c - 1]}</line></clef>'
                       for c in range(1, n + 1))
        notes = '<backup><duration>4</duration></backup>'.join(
            ronde(5 - k if n == 1 else (7, 1)[c - 1], c) for c in range(1, n + 1))
        corps += (f'<part id="P{k + 1}"><measure number="1"><attributes><divisions>1</divisions>'
                  f'<time><beats>4</beats><beat-type>4</beat-type></time><staves>{n}</staves>{cles}</attributes>'
                  f'{notes}</measure></part>')
    chemin.write_text('<?xml version="1.0" encoding="utf-8"?><score-partwise version="4.0"><part-list>'
                      + liste + '</part-list>' + corps + '</score-partwise>', encoding='utf-8')


def _chant_homr(dossier, *pages):
    from moteur import lecture
    fichiers = []
    for n, (formes, pas) in enumerate(pages, 1):
        _page_homr(dossier / f'p{n}.musicxml', formes, pas)
        fichiers.append((n, dossier / f'p{n}.musicxml'))
    m = lecture.lire_musicxml(lecture._assemble(fichiers, dossier / 'a.musicxml'), 'omr', reprises=False)
    return m, [(bool(p.get('accolade')), [(n['mesure'], n['pitch']) for n in p['notes']]) for p in m['portees']]


def test_scan_voix_et_piano_puis_trois_voix_et_piano(tmp_path):
    """Page 1 « voix, piano », page 2 « trois voix, piano », sans aucun nom : les voix 2 et 3 ouvrent leurs lignes
    au-dessus du piano, qui reste d'un seul tenant."""
    _, lues = _chant_homr(tmp_path, ((1, 2), 'C'), ((1, 1, 1, 2), 'D'))
    assert lues == [(False, [(1, 72), (2, 74)]), (False, [(2, 62)]), (False, [(2, 50)]),
                    (True, [(1, 96), (2, 98)]), (True, [(1, 24), (2, 26)])]


def test_scan_trois_voix_et_piano_puis_une_voix_et_piano(tmp_path):
    _, lues = _chant_homr(tmp_path, ((1, 1, 1, 2), 'C'), ((1, 2), 'D'))
    assert lues == [(False, [(1, 72), (2, 74)]), (False, [(1, 60)]), (False, [(1, 48)]),
                    (True, [(1, 96), (2, 98)]), (True, [(1, 24), (2, 26)])]


def test_scan_second_piano_sans_nom_n_ouvre_pas_de_voix(tmp_path):
    _, lues = _chant_homr(tmp_path, ((1, 2), 'C'), ((1, 2, 2), 'D'))
    assert [a for a, _ in lues] == [False, True, True]


def test_scan_accolade_au_dessus_d_une_portee_seule_garde_le_rang(tmp_path):
    """Un chœur serré sous accolade au-dessus d'une portée seule n'est pas « des voix et leur piano » : par rang."""
    _, lues = _chant_homr(tmp_path, ((2, 1), 'C'), ((1, 1, 1), 'D'))
    assert [len(n) for _, n in lues] == [2, 2, 2]
    _, lues = _chant_homr(tmp_path, ((2, 1), 'C'), ((1, 2), 'D'))
    assert [len(n) for _, n in lues] == [2, 2, 2]
