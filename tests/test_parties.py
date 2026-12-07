"""Parties d'une partition (messe : Kyrie, Gloria…) : titres trouvés, découpage, partition de chaque partie."""
from fractions import Fraction as F

import graveur as G
from graveur import Mesure, Note as N

from moteur import parties


def _mesures(*notes, paroles=None):
    out = []
    for i, h in enumerate(notes):
        p = {1: (paroles, 'single')} if paroles and i == 0 else {}
        out.append(Mesure([[[N((h,), F(4), paroles=p)]], [[N(('C3',), F(4))]]]))
    return out


def test_messe_gravee_coupee_aux_titres(lire, tmp_path):
    # quatre systèmes : Kyrie, suite du Kyrie (dont la parole « Sanctus » du système au-dessus n'est pas un titre :
    # texte courant, pas en gras), « Gloire à Dieu », Sanctus
    sy = [G.Systeme([0, 1], _mesures('C5', 'D5', paroles='Sanctus'), titre='Kyrie'),
          G.Systeme([0, 1], _mesures('E5', 'F5')),
          G.Systeme([0, 1], _mesures('G5', 'A5'), titre='Gloire à Dieu'),
          G.Systeme([0, 1], _mesures('B4', 'C5'), titre='Sanctus')]
    part = G.Partition([G.Portee('Soprano'), G.Portee('Basse', 'F')], sy)
    m = lire(part, 'messe.pdf')
    t = parties.titres_pdf(tmp_path / 'messe.pdf', m)
    trouve = parties.detecte(m, t)
    assert [(p['nom'], p['de'], p['a']) for p in trouve] == [('Kyrie', 0, 3), ('Gloria', 4, 5), ('Sanctus', 6, 7)], t
    gl = parties.decoupe(m, 4, 5, titre='Messe – Gloria')
    assert [x['n'] for x in gl['mesures']] == [1, 2] and gl['mesures'][0]['debut'] == 0
    assert [n['pitch'] for n in gl['portees'][0]['notes']] == [79, 81]
    assert gl['portees'][0]['notes'][0]['t'] == 0 and gl['titre'] == 'Messe – Gloria'


def test_titre_repete_et_piece_seule():
    part = _partition()
    # en-tête de page qui répète le nom de la partie en cours : pas de nouvelle partie
    assert [p['nom'] for p in parties.detecte(part, {0: 'Kyrie', 1: 'Kyrie', 2: 'Gloria'})] == ['Kyrie', 'Gloria']
    # un seul titre : la partition est d'un seul tenant
    assert parties.detecte(part, {0: 'Gloria'}) == []
    assert parties.detecte(part, {}) == []


def test_avant_le_premier_titre():
    part = _partition()
    # mesure 0 chantée, titres aux mesures 1 et 2 : une partie « Début » d'abord
    assert [(p['nom'], p['de']) for p in parties.detecte(part, {1: 'Kyrie', 2: 'Gloria'})] == \
        [('Début', 0), ('Kyrie', 1), ('Gloria', 2)]
    # deux parties de même nom séparées par une autre : noms distincts
    assert [p['nom'] for p in parties.detecte(part, {0: 'Alléluia', 1: 'Gloria', 2: 'Alléluia'})] == \
        ['Alléluia', 'Gloria', 'Alléluia (2)']


def test_noms_de_parties():
    assert parties.nom_partie('KYRIE') == 'Kyrie'
    assert parties.nom_partie('Agneau de Dieu') == 'Agnus Dei'
    assert parties.nom_partie('Gloire à Dieu') == 'Gloria'
    assert parties.nom_partie('Sanctus simple') == 'Sanctus'
    assert parties.nom_partie('AIIeIUIa', ocr=True) == 'Alléluia'   # lettres d'un scan (i, l, I confondus)
    assert parties.nom_partie('AIIeIUIa') is None
    assert parties.nom_partie('Gloria in excelsis Deo et in terra pax hominibus') is None  # une ligne de paroles
    assert parties.nom_partie('Refrain') is None
    assert parties.nom_partie('Glo - ri - a') is None


def _partition():
    """Trois mesures écrites de 4/4, reprise des deux premières (jouées 0 1 0 1 2), deux portées : la seconde ne
    chante qu'à la dernière mesure. Tempo 60, puis 90 à la dernière mesure."""
    ordre = [0, 1, 0, 1, 2]
    mesures, t = [], F(0)
    for k, o in enumerate(ordre):
        mesures.append({'n': k + 1, 'num': str(o + 1), 'orig': o, 'passage': 1 + (k >= 2 and o < 2), 'debut': t,
                        'duree': F(4), 'ts': [4, 4], 'page': 1, 'sys': o})
        t += 4
    haut = [{'t': m['debut'], 'dur': F(4), 'pitch': 72 + m['orig'], 'mesure': m['n'], 'passage': m['passage'],
             'paroles': {}} for m in mesures]
    bas = [{'t': F(16), 'dur': F(4), 'pitch': 48, 'mesure': 5, 'passage': 1, 'paroles': {}}]
    return {'titre': 'Messe', 'source': 'test', 'mesures': mesures, 'tempos': [{'t': F(0), 'qpm': 60.0},
                                                                              {'t': F(16), 'qpm': 90.0}],
            'portees': [{'nom': 'Haut', 'cle': 'G', 'armure': 0, 'notes': haut, 'silences': [], 'instrument': ''},
                        {'nom': 'Bas', 'cle': 'F', 'armure': 0, 'notes': bas, 'silences': [], 'instrument': ''}],
            'alertes': [{'mesure': '3', 'portee': 1, 'texte': 'x'}, {'mesure': '1', 'portee': 0, 'texte': 'y'}],
            'reprises': True, 'omr': 'omr/lu.musicxml'}


def test_decoupe_reprises_tempos_portees():
    part = _partition()
    a = parties.decoupe(part, 0, 1)
    # la reprise reste dans la partie ; la portée muette dans la partie disparaît
    assert [m['orig'] for m in a['mesures']] == [0, 1, 0, 1] and [m['debut'] for m in a['mesures']] == [0, 4, 8, 12]
    assert [p['nom'] for p in a['portees']] == ['Haut'] and a['reprises']
    assert a['tempos'] == [{'t': 0, 'qpm': 60.0}]
    assert [x['texte'] for x in a['alertes']] == ['y'] and 'omr' not in a
    b = parties.decoupe(part, 2, 2)
    # temps ramenés à 0, tempo en cours au début de la partie, alerte renvoyée à la bonne portée
    assert [m['n'] for m in b['mesures']] == [1] and b['mesures'][0]['num'] == '3'
    assert [(n['t'], n['mesure']) for p in b['portees'] for n in p['notes']] == [(0, 1), (0, 1)]
    assert b['tempos'] == [{'t': 0, 'qpm': 90.0}] and not b['reprises']
    assert b['alertes'] == [{'mesure': '3', 'portee': 1, 'texte': 'x'}]


def _livre(chemin, pages):
    """Livre d'Audiveris réduit à ce que lit titres_livre : pages = [[(mesures, texte à gauche ou '')]]."""
    import zipfile
    with zipfile.ZipFile(chemin, 'w') as z:
        for k, systemes in enumerate(pages, 1):
            x = ['<sheet>']
            for n, texte in systemes:
                x.append('<system><part><staff left="100" right="2000"><header start="100" stop="300"/></staff>')
                x += ['<measure/>'] * n
                x.append('</part>')
                if texte:
                    x.append('<sentence role="Direction"><bounds x="100" y="50" w="200" h="40"/></sentence>'
                             f'<word value="{texte}"><bounds x="102" y="52" w="150" h="30"/></word>')
                x.append('<sentence role="Lyrics"><bounds x="100" y="400" w="300" h="30"/></sentence>'
                         '<word value="Sanctus"><bounds x="102" y="402" w="100" h="25"/></word></system>')
            x.append('</sheet>')
            z.writestr(f'sheet#{k}/sheet#{k}.xml', ''.join(x))
    return chemin


def test_titres_d_un_scan_page_par_page(tmp_path):
    # page 1 : deux systèmes de 2 mesures (Kyrie, puis « AIIeIUIa » mal lu) ; page 2 : la lecture fusionnée a perdu
    # le saut de système et une mesure, seul le premier système de la page (Agnus) est placé
    livre = _livre(tmp_path / 'p.omr', [[(2, 'Kyrie'), (2, 'AIIeIUIa')], [(2, 'Agnus'), (2, 'Gloria')]])
    mesures = [{'n': o + 1, 'num': str(o + 1), 'orig': o, 'page': 1 + (o >= 4), 'sys': 0 if o < 2 else 1 if o < 4 else 2}
               for o in range(7)]
    t = parties.titres_livre(livre, {'mesures': mesures})
    assert t == {0: 'Kyrie', 2: 'Alléluia', 4: 'Agnus Dei'}, t


def _xml(chemin, mot):
    chemin.write_text('<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>'
                      '<score-part id="P1"><part-name>S</part-name></score-part></part-list><part id="P1">'
                      '<measure number="1"><attributes><divisions>1</divisions><time><beats>1</beats>'
                      '<beat-type>4</beat-type></time></attributes><note><pitch><step>C</step><octave>5</octave>'
                      f'</pitch><duration>1</duration><voice>1</voice><type>quarter</type><lyric number="1">'
                      f'<syllabic>single</syllabic><text>{mot}</text></lyric></note></measure></part>'
                      '</score-partwise>', encoding='utf-8')


def test_edition_d_une_partie_part_de_la_version_envoyee(tmp_path, monkeypatch):
    # une partie (Kyrie) dont l'utilisateur a envoyé une version corrigée : l'éditeur la reprend, pas la lecture
    # de la partition entière (sinon une retouche dans l'éditeur effacerait la version envoyée)
    import json
    from moteur import projet
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    (tmp_path / 'm').mkdir()
    (tmp_path / 'm-p1').mkdir()
    _xml(tmp_path / 'm' / 'lu.musicxml', 'lu')
    _xml(tmp_path / 'm-p1' / 'corrige.musicxml', 'envoye')
    (tmp_path / 'm' / 'etat.json').write_text(json.dumps({'id': 'm', 'ext': '.pdf', 'omr': 'lu.musicxml'}))
    (tmp_path / 'm-p1' / 'etat.json').write_text(json.dumps(
        {'id': 'm-p1', 'ext': '.pdf', 'parent': 'm', 'partie': {'nom': 'Kyrie', 'de': 0, 'a': 0},
         'lu_depuis': 'corrige.musicxml'}))
    projet.Projet('m-p1').edition()
    assert 'envoye' in (tmp_path / 'm-p1' / 'edition.musicxml').read_text(encoding='utf-8')
