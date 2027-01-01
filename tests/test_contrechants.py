"""Contrechants numérotés au-dessus d'un refrain (contrechants.py) : chantés tour à tour, avec le refrain."""
from fractions import Fraction as F

import graveur as G
import pymupdf
from graveur import Mesure, Note as N
from moteur import contrechants, couplets, lecture, lignes, projet, texte_pdf
from test_fredonne_couplets import note, portee, syl


def _portee(nom, lettre, base, n_mesures=2, **k):
    return dict(portee([note(t, base + t % 4, {1: syl(f'{lettre}{t}')}) for t in range(4 * n_mesures)], **k), nom=nom)


def _part(*portees, n_mesures=2):
    return {'titre': 't', 'mesures': [{'n': i + 1, 'num': str(i + 1), 'orig': i, 'passage': 1, 'debut': F(4 * i),
                                       'duree': F(4), 'ts': [4, 4]} for i in range(n_mesures)],
            'portees': list(portees), 'tempos': [], 'indications': [], 'alertes': []}


def _refrain(noms=('Contrechant 1', 'Contrechant 2', 'Contrechant 3')):
    return _part(*(_portee(x, 'abc'[i], 70) for i, x in enumerate(noms)), _portee('Soprano', 's', 60))


def _textes(part, nom):
    return [e['texte'] for e in lignes.toutes(part, lignes.structure_auto(part))[nom]['evts'] if e.get('texte')]


def _mesures(part, nom):
    return sorted({e['mesure'] for e in lignes.toutes(part, lignes.structure_auto(part))[nom]['evts']
                   if e['pitch'] is not None})


def test_un_contrechant_par_refrain():
    d = contrechants.deroule(_refrain())
    assert [m['passage'] for m in d['mesures']] == [1, 1, 2, 2, 3, 3]
    assert [m['num'] for m in d['mesures']] == ['1', '2'] * 3
    assert [_mesures(d, f'Contrechant {k}') for k in (1, 2, 3)] == [[1, 2], [3, 4], [5, 6]]
    assert _textes(d, 'Contrechant 2') == [f'b{t}' for t in range(8)]
    assert _textes(d, 'Soprano') == [f's{t}' for t in range(8)] * 3


def test_deja_deroule_ne_l_est_pas_deux_fois():
    d = contrechants.deroule(_refrain())
    assert contrechants.trouve(d) is None


def test_numeros_seuls_proposes_sans_etre_imposes():
    t = contrechants.trouve(_refrain(('1', '2', '3')))
    assert t['portees'] == [0, 1, 2] and not t['sur']
    assert contrechants.trouve(_refrain())['sur']


def test_autres_portees_laissees_tranquilles():
    # un seul contrechant, des numéros qui ne se suivent pas, des pupitres divisés, un canon sans chœur
    for noms in (('Contrechant',), ('Contrechant 1',), ('Contrechant 1', 'Contrechant 3'), ('Soprano 1', 'Soprano 2')):
        assert contrechants.trouve(_refrain(noms)) is None, noms
    assert contrechants.trouve(_part(*(_portee(str(k), 'x', 60) for k in (1, 2, 3)))) is None


def test_contrechants_sur_une_partie_de_la_piece():
    """Couplet (mesures 1 à 4) sans contrechant, puis refrain (5 et 6) : seul le refrain est rechanté."""
    p = _part(_portee('Contrechant 1', 'a', 70, 6), _portee('Contrechant 2', 'b', 70, 6), _portee('Soprano', 's', 60, 6),
              n_mesures=6)
    for x in p['portees'][:2]:
        x['notes'] = [n for n in x['notes'] if n['mesure'] > 4]
    d = contrechants.deroule(p)
    assert [m['num'] for m in d['mesures']] == ['1', '2', '3', '4', '5', '6', '5', '6']
    assert (_mesures(d, 'Contrechant 1'), _mesures(d, 'Contrechant 2')) == ([5, 6], [7, 8])


def test_refrain_deja_repete():
    """Toute la pièce enchaînée deux fois : chaque fois prend son contrechant, et la dernière ceux qui restent."""
    d = contrechants.deroule(lecture.enchaine(_refrain(), 2))
    assert len(d['mesures']) == 6 and [_mesures(d, f'Contrechant {k}') for k in (1, 2, 3)] == [[1, 2], [3, 4], [5, 6]]
    d = contrechants.deroule(lecture.enchaine(_refrain(('Contrechant 1', 'Contrechant 2')), 2))
    assert [_mesures(d, f'Contrechant {k}') for k in (1, 2)] == [[1, 2], [3, 4]]


def _projet(**etat):
    P = object.__new__(projet.Projet)
    P.etat = etat
    return P


def test_choix_du_projet():
    nomme, numero = _refrain(), _refrain(('1', '2', '3'))
    assert len(_projet()._forme(nomme)['mesures']) == 6
    assert len(_projet(contrechants='ensemble')._forme(nomme)['mesures']) == 2
    assert len(_projet()._forme(numero)['mesures']) == 2
    assert len(_projet(contrechants='tour')._forme(numero)['mesures']) == 6


def test_couplets_ailleurs_toujours_proposes():
    p = _part(_portee('Contrechant 1', 'a', 70, 6), _portee('Contrechant 2', 'b', 70, 6), _portee('Soprano', 's', 60, 6),
              n_mesures=6)
    for x in p['portees'][:2]:
        x['notes'] = [n for n in x['notes'] if n['mesure'] > 4]
    for n in p['portees'][2]['notes'][:8]:
        n['paroles'][2] = syl('deux')
    d = _projet()._forme(p)
    assert couplets.passages(d) == [] and projet.Projet._passages_couplets(d) == [{'de': '1', 'a': '2', 'n': 2}]


def _grave(noms, dessus=(), titre='Contrechants', etiquettes=True):
    def voix(hauteurs, mots):
        return [[N((h,), F(1), paroles={1: (m, 'single')}) for h, m in zip(hauteurs, mots)]]
    mesures = [Mesure([voix(('A4', 'B4', 'C5', 'A4'), 'un si bel air'.split()),
                       voix(('C5', 'D5', 'E5', 'C5'), 'deux ou trois mots'.split()),
                       voix(('F4', 'G4', 'A4', 'F4'), 'le re frain va'.split())]) for _ in range(2)]
    return G.Partition([G.Portee(n, 'G') for n in noms],
                       [G.Systeme([0, 1, 2], mesures, titre=titre, noms_dessus=dessus, etiquettes=etiquettes)])


def test_numeros_d_un_pdf_sous_le_titre_contrechants(lire):
    m = lire(_grave(('1', '2', 'Soprano')))
    assert [p['nom'] for p in m['portees']] == ['Contrechant 1', 'Contrechant 2', 'Soprano']
    assert len(contrechants.deroule(m)['mesures']) == 4


def test_numeros_au_dessus_des_portees(lire):
    m = lire(_grave(('', '', ''), dessus=('1', '2', ''), etiquettes=False))
    assert [p['nom'] for p in m['portees']][:2] == ['Contrechant 1', 'Contrechant 2']


def test_numeros_d_un_pdf_sans_titre(lire):
    m = lire(_grave(('1', '2', 'Soprano'), titre=''))
    assert [p['nom'] for p in m['portees']] == ['1', '2', 'Soprano']


def _syllabes(tmp_path, *textes):
    """Mots lus dans une page où ces textes sont écrits chacun dans son bloc : (blanc avant, en corps ; texte)."""
    doc = pymupdf.open()
    page = doc.new_page()
    f, x = pymupdf.Font('tiro'), 100.0
    for blanc, t in textes:
        x += blanc * 10
        tw = pymupdf.TextWriter(page.rect)
        tw.append((x, 200), t, font=f, fontsize=10)
        tw.write_text(page)
        x += f.text_length(t, 10)
    doc.save(tmp_path / 'mots.pdf')
    with pymupdf.open(tmp_path / 'mots.pdf') as d:
        return [s['t'] for s in texte_pdf.syllabes_page(d[0])]


def test_deux_syllabes_serrees_restent_deux(tmp_path):
    """« Que ma » sous deux croches serrées : deux textes séparés par moins d'une espace, pas le mot « Quema »."""
    assert _syllabes(tmp_path, (0, 'Que'), (0.13, 'ma'), (1, 'vie')) == ['Que', 'ma', 'vie']
    assert _syllabes(tmp_path, (0, 'Qu'), (0, 'e'), (1, 'vie')) == ['Que', 'vie']  # un mot écrit en deux morceaux
    # lettres posées une par une, au jeu irrégulier
    assert _syllabes(tmp_path, (0, 'd'), (0, 'r'), (0, 'e'), (0.13, 'z'), (1, 'vie')) == ['drez', 'vie']
    # un « d » seul n'est pas une syllabe
    assert _syllabes(tmp_path, (0, 'd'), (0.13, 'ans'), (1, 'vie')) == ['dans', 'vie']
