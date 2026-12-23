"""Chantier 06f : règles tirées du jeu de réglage des autres logiciels (IMSLP), éditions de musique ancienne
(capella) : barres entre les portées, ¢ à la brève, notes qui enjambent la barre, incipit, musica ficta ; et le fil du
temps propre à chaque partie dans un MusicXML exporté de ces éditions."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N

from moteur import lecture


def _polyphonie():
    # deux voix, ¢ = 4/2 (une brève par mesure), barres entre les portées seulement ; le dessus enjambe deux barres :
    # au milieu du premier système (sa ligne a des hampes en haut et en bas) et à la fin du système, par une brève
    s1 = G.Systeme([0, 1], [
        Mesure([[[N(('C5',), F(4)), N(('D5',), F(2)), N(('E5',), F(2))]], [[N(('C3',), F(8), carree=True)]]]),
        Mesure([[[N(('A4',), F(1), hampe='haut'), N(('D5',), F(1), hampe='bas'), N(('E5',), F(4)),
                  N(('F5',), F(4))]],
                [[N(('F3',), F(4)), N(('G3',), F(4))]]]),
        Mesure([[[N(('F5',), F(2), trace=False), N(('E5',), F(2)), N(('D5',), F(8), carree=True)]],
                [[N(('E3',), F(4)), N(('D3',), F(4))]]]),
    ], mensurstrich=True)
    s2 = G.Systeme([0, 1], [
        # (la basse tient une brève : aucune attaque d'une autre portée ne situe le si du dessus, seul le report le fait)
        Mesure([[[N(('D5',), F(4), trace=False), N(('B4',), F(4))]], [[N(('E3',), F(8), carree=True)]]]),
        Mesure([[[N(('A4',), F(8), carree=True)]], [[N(('C3',), F(8), carree=True)]]]),
    ], mensurstrich=True)
    return G.Partition([G.Portee('Discantus'), G.Portee('Bassus', 'F')], [s1, s2], chiffrage=(4, 2),
                       chiffrage_signe='c_barre')


def test_barres_entre_les_portees_et_notes_qui_enjambent_la_barre(lire):
    part = _polyphonie()
    m = lire(part)
    assert [x['duree'] for x in m['mesures']] == [8] * 5, [x['duree'] for x in m['mesures']]
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_c_barre_vaut_une_breve_dans_la_polyphonie_ancienne(lire):
    m = lire(_polyphonie())
    assert [x['ts'] for x in m['mesures']] == [[4, 2]] * 5, [x['ts'] for x in m['mesures']]


def test_incipit_ne_se_chante_pas_et_la_cle_moderne_compte(lire):
    # incipit : clés et premières notes de la source originale (la basse en clé de sol), puis la partition moderne,
    # clé regravée sur toutes les portées juste après la barre (la basse en clé de fa)
    inc = Mesure([[[N(('E5',), F(4))]], [[N(('C5',), F(4))]]], incipit=True)
    m1 = Mesure([[[N(('C5',), F(2)), N(('D5',), F(2))]], [[N(('C3',), F(4))]]], cles=((0, 'G'), (1, 'F')))
    m2 = Mesure([[[N(('E5',), F(4))]], [[N(('G3',), F(4))]]])
    part = G.Partition([G.Portee('Cantus'), G.Portee('Bassus')], [G.Systeme([0, 1], [inc, m1, m2])])
    m = lire(part)
    assert len(m['mesures']) == 2, len(m['mesures'])
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_musica_ficta_au_dessus_de_la_portee(lire):
    # altération éditoriale au-dessus de la note : pour cette note seule (le fa suivant reste naturel)
    m1 = Mesure([[[N(('F#5',), F(1), ficta='diese'), N(('G5',), F(1)), N(('F5',), F(1)), N(('E5',), F(1))]],
                 [[N(('A3',), F(4))]]])
    m2 = Mesure([[[N(('Bn4',), F(2), ficta='becarre'), N(('C5',), F(2))]], [[N(('G3',), F(4))]]])
    # accord chiffré « B♭ » au-dessus de la note : la lettre touche le bémol, ce n'est pas une ficta (le si reste naturel)
    m3 = Mesure([[[N(('B4',), F(2), ficta='bemol', annotations=((-1.2, -1.0, 'B', 'helv', 10.0),)), N(('C5',), F(2))]],
                 [[N(('G3',), F(4))]]])
    part = G.Partition([G.Portee('Cantus'), G.Portee('Bassus', 'F')], [G.Systeme([0, 1], [m1, m2, m3])])
    m = lire(part)
    assert not G.ecarts(m, part, paroles=False), chr(10).join(G.ecarts(m, part, paroles=False))


def test_ficta_en_petit_pres_de_la_portee(lire):
    """Capella : petite altération dont le milieu est à 0,75 interligne de la ligne du haut."""
    m1 = Mesure([[[N(('C#5',), F(1), ficta='diese', ficta_haut=0.75), N(('D5',), F(1)), N(('C5',), F(1)),
                  N(('A4',), F(1))]], [[N(('A3',), F(4))]]])
    part = G.Partition([G.Portee('Cantus'), G.Portee('Bassus', 'F')], [G.Systeme([0, 1], [m1])])
    assert [n[2] for n in G.lu(lire(part), 0)['notes']] == [73, 74, 72, 69]


MUSICXML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="3.1">
  <part-list>
    <score-part id="P1"><part-name>Cantus</part-name></score-part>
    <score-part id="P2"><part-name>Bassus</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>1</divisions><time><beats>4</beats><beat-type>2</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef></attributes>
      <note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><type>whole</type></note>
      <note><pitch><step>D</step><octave>5</octave></pitch><duration>8</duration><type>breve</type></note>
    </measure>
    <measure number="2">
      <note><pitch><step>E</step><octave>5</octave></pitch><duration>4</duration><type>whole</type></note>
    </measure>
  </part>
  <part id="P2">
    <measure number="1">
      <attributes><divisions>1</divisions><time><beats>4</beats><beat-type>2</beat-type></time>
        <clef><sign>F</sign><line>4</line></clef></attributes>
      <note><pitch><step>C</step><octave>3</octave></pitch><duration>8</duration><type>breve</type></note>
    </measure>
    <measure number="2">
      <note><pitch><step>D</step><octave>3</octave></pitch><duration>8</duration><type>breve</type></note>
    </measure>
  </part>
</score-partwise>
"""


def test_musicxml_mesures_differentes_d_une_partie_a_l_autre(tmp_path):
    # export capella : la brève du dessus enjambe la barre, sa mesure 1 fait 12 temps et sa mesure 2 en fait 4 ; la
    # basse a deux mesures de 8. Chaque partie garde son propre fil du temps.
    f = tmp_path / 'enjambe.musicxml'
    f.write_text(MUSICXML, encoding='utf-8')
    m = lecture.lire_musicxml(f, 'musicxml', reprises=False)
    notes = {p['nom']: [(n['t'], n['dur'], n['pitch']) for n in p['notes']] for p in m['portees']}
    assert notes['Cantus'] == [(0, 4, 72), (4, 8, 74), (12, 4, 76)], notes['Cantus']
    assert notes['Bassus'] == [(0, 8, 48), (8, 8, 50)], notes['Bassus']
    assert [x['duree'] for x in m['mesures']] == [8, 8], [x['duree'] for x in m['mesures']]
