"""Partition lue affichée et corrigée à la main (`lignes.musicxml_portees`) : elle montre ce que la page imprime, et
la relire donne les mêmes voix chantées."""
import xml.etree.ElementTree as ET
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N
from moteur import lecture, lignes


def _ecrit(lire, tmp_path, part):
    m = lire(part)
    xml = tmp_path / 'p.musicxml'
    lignes.musicxml_portees(m, xml)
    return m, xml, ET.parse(xml).getroot()


def _hauteurs(racine):
    return [(n.findtext('pitch/step'), int(n.findtext('pitch/alter') or 0)) for n in racine.iter('note')
            if n.find('pitch') is not None]


def _chante(m):
    return [[(F(e['t']), F(e['dur']), e['pitch'], e.get('texte'), e.get('syl')) for e in L['evts']]
            for L in lignes.toutes(m, lignes.structure_auto(m)).values()]


def _notes(m):
    return sorted((F(n['t']), F(n['dur']), n['pitch']) for p in m['portees'] for n in p['notes'])


def _serree():
    haut = [N(('E5',), F(1), paroles={1: ('Glo', 'begin')}), N(('D5',), F(1), paroles={1: ('ri', 'middle')}), N(('C5',), F(2), paroles={1: ('a', 'end')})]
    bas = [N(('C5',), F(1)), N(('B4',), F(1)), N(('A4',), F(2))]
    return G.Partition([G.Portee('S A')], [G.Systeme([0], [Mesure([[haut, bas]])])])


def test_syllabe_ecrite_une_fois_sur_une_portee_serree(tmp_path, lire):
    m, xml, r = _ecrit(lire, tmp_path, _serree())
    assert [t.text for t in r.iter('text')] == ['Glo', 'ri', 'a']
    relue = lecture.lire(xml, tmp_path / 'lu', reprises=False)
    assert _chante(relue) == _chante(m)  # l'alto chante toujours les paroles


def test_hampes_selon_la_voix(tmp_path, lire):
    _, _, r = _ecrit(lire, tmp_path, _serree())
    assert {(n.findtext('voice'), n.findtext('stem')) for n in r.iter('note') if n.find('pitch') is not None} == {
        ('1', 'up'), ('2', 'down')}


def test_tous_les_couplets_sont_ecrits(tmp_path, lire):
    notes = [N(('G4',), F(2), paroles={1: ('Glo', 'begin'), 2: ('Ky', 'begin')}),
             N(('A4',), F(2), paroles={1: ('ria', 'end'), 2: ('rie', 'end')})]
    m, xml, _ = _ecrit(lire, tmp_path, G.Partition([G.Portee('Soprano')], [G.Systeme([0], [Mesure([[notes]])])]))
    assert sorted(m['portees'][0]['notes'][0]['paroles']) == [1, 2]
    relue = lecture.lire(xml, tmp_path / 'lu', reprises=False)
    assert [{k: v['texte'] for k, v in n['paroles'].items()} for n in relue['portees'][0]['notes']] == [
        {1: 'Glo', 2: 'Ky'}, {1: 'ria', 2: 'rie'}]


def test_alteration_selon_l_armure():
    # la♯ en ré majeur, si♭ en fa majeur, fa♯ en sol mineur ; sans armure, l'usage : si♭, fa♯, mi♭
    assert [lignes.orthographe(p, a) for p, a in ((70, 2), (70, -1), (66, -2), (70, 0), (66, 0), (63, 0))] == [
        ('A', 1, 4), ('B', -1, 4), ('F', 1, 4), ('B', -1, 4), ('F', 1, 4), ('E', -1, 4)]
    assert lignes.orthographe(59, -7) == ('C', -1, 4)  # do♭4 : l'octave est celle de la lettre


def test_alteration_imprimee_gardee():
    # degré lu sur la portée (dia : do0 = 0, 7 par octave) : il prime sur l'armure ; incohérent (hauteur changée), non
    assert lignes.orthographe(70, -1, 4 * 7 + 5) == ('A', 1, 4)
    assert lignes.orthographe(75, 2, 4 * 7 + 5) == lignes.orthographe(75, 2)


def test_mesure_plus_courte_que_le_chiffrage_gardee(tmp_path, lire):
    # levée d'un temps, puis en cours de route une mesure de deux temps sous 4/4 : pas de silences ajoutés à la relecture
    noires = [N((h,), F(1)) for h in ('G4', 'A4', 'B4', 'C5')]
    part = G.Partition([G.Portee('Soprano')], [G.Systeme([0], [
        Mesure([[[N(('D4',), F(1))]]], chiffrage=(4, 4)), Mesure([[noires]]), Mesure([[noires]])])])
    m = lire(part)
    m['mesures'][1]['duree'] = F(2)  # mesure coupée (fin de système, reprise au milieu d'une mesure)
    m['mesures'][2]['debut'] -= 2
    p = m['portees'][0]
    p['notes'] = [n for n in p['notes'] if not (n['mesure'] == 2 and n['t'] >= F(3))]
    for n in p['notes']:
        n['t'] -= 2 if n['mesure'] == 3 else 0
    xml = tmp_path / 'p.musicxml'
    lignes.musicxml_portees(m, xml)
    relue = lecture.lire(xml, tmp_path / 'lu', reprises=False)
    assert [(F(x['debut']), F(x['duree'])) for x in relue['mesures']] == [(0, 1), (1, 2), (3, 4)]
    assert _chante(relue) == _chante(m)


def test_syllabe_d_une_arrivee_de_liaison_gardee_pour_l_autre_voix(tmp_path, lire):
    # la voix du haut tient sa note : une syllabe écrite sur l'arrivée de la liaison ne se relit pas, l'alto la garde
    haut = [N(('E5',), F(2), paroles={1: ('an', 'begin')}, liaison=True), N(('E5',), F(2), paroles={1: ('ges', 'end')})]
    bas = [N(('C5',), F(2), paroles={1: ('an', 'begin')}), N(('C5',), F(2), paroles={1: ('ges', 'end')})]
    m, xml, _ = _ecrit(lire, tmp_path, G.Partition([G.Portee('S A')], [G.Systeme([0], [Mesure([[haut, bas]])])]))
    assert [bool(n.get('liee')) for n in m['portees'][0]['notes'] if n['pitch'] == 76] == [False, True]
    relue = lecture.lire(xml, tmp_path / 'lu', reprises=False)
    assert _chante(relue)[1] == _chante(m)[1]


def test_mesure_plus_longue_que_le_chiffrage_ecrite(tmp_path, lire):
    # six temps à deux voix sous 4/4, puis une mesure à une voix : music21 coupait la mesure et plantait (KeyError '2')
    deux = [[N(('E5',), F(2), 1), N(('D5',), F(2), 1)], [N(('C5',), F(2), 1), N(('B4',), F(2), 1)]]
    une = [[N(('G4',), F(4))]]
    m = lire(G.Partition([G.Portee('S A')], [G.Systeme([0], [
        Mesure([une], chiffrage=(4, 4)), Mesure([deux], chiffrage=(6, 4)), Mesure([une], chiffrage=(4, 4))])]))
    assert [F(x['duree']) for x in m['mesures']] == [4, 6, 4]
    m['mesures'][1]['ts'] = [4, 4]  # chiffrage non imprimé : le lecteur garde le précédent
    xml = tmp_path / 'p.musicxml'
    lignes.musicxml_portees(m, xml)
    relue = lecture.lire(xml, tmp_path / 'lu', reprises=False)
    assert [(F(x['debut']), F(x['duree'])) for x in relue['mesures']] == [(0, 4), (4, 6), (10, 4)]
    assert _notes(relue) == _notes(m)


def test_notes_qui_se_chevauchent_dans_une_voix_gardees(tmp_path, lire):
    # une tête tenue et des notes plus courtes de la même voix : aucune ne disparaît
    m = lire(G.Partition([G.Portee('Soprano')], [G.Systeme([0], [
        Mesure([[[N(('E5',), F(1)), N(('D5',), F(1)), N(('C5',), F(2))]]])])]))
    m['portees'][0]['notes'][0]['dur'] = F(2)
    xml = tmp_path / 'p.musicxml'
    lignes.musicxml_portees(m, xml)
    relue = lecture.lire(xml, tmp_path / 'lu', reprises=False)
    assert _notes(relue) == [(0, 2, 76), (1, 1, 74), (2, 2, 72)]
