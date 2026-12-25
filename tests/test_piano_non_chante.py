"""Chœur et piano : le piano, jamais chanté, ne fait ni rejeter la lecture exacte des voix, ni chanter sa main gauche
(un chant du réglage, MuseScore 3, 2026-12-24 : triolets du piano sans chiffre, lu comme un scan)."""
from fractions import Fraction as F

import pytest
from moteur import lecture, lignes, vectoriel


def _portee(nom, cle, paroles, accolade=None):
    notes = [{'t': F(k), 'dur': F(1), 'pitch': 60 + k % 4, 'mesure': k // 4, 'voix': 1, 'staff': 1, 'accord': 0,
              'paroles': {1: ('la', 'single')} if paroles else {}} for k in range(40)]
    return {'nom': nom, 'cle': cle, 'notes': notes, 'silences': [], 'accolade': accolade}


def _partition(fausses, accolade=True):
    """Deux voix et un piano sur 10 mesures ; fausses : (mesure, portée) qui ne tombent pas juste."""
    return {'portees': [_portee('Soprano', 'G', True), _portee('Basse', 'F', True),
                        _portee('', 'G', False, accolade), _portee('', 'F', False, accolade)],
            'mesures': [{'n': k, 'num': str(k + 1), 't': F(4 * k), 'duree': F(4), 'ts': (4, 4), 'sys': k // 5}
                        for k in range(10)],
            'tempos': [], 'alertes': [{'mesure': str(m + 1), 'portee': p, 'texte': 'temps'} for m, p in fausses]}


def _lit(monkeypatch, part):
    monkeypatch.setattr(vectoriel, 'lire_modele', lambda f: part)
    return lecture._vectoriel_ou_rien('chant.pdf')


def test_piano_mal_compte_les_voix_justes_sont_gardees(monkeypatch):
    part = _partition([(m, p) for m in range(8) for p in (2, 3)])
    assert vectoriel.fiabilite(part) < lecture.FIABILITE_MIN
    assert _lit(monkeypatch, part) is part


def test_voix_mal_comptees_la_lecture_est_rejetee(monkeypatch):
    assert _lit(monkeypatch, _partition([(m, p) for m in range(8) for p in (0, 1)])) is None


def test_sans_accompagnement_le_seuil_reste_entier(monkeypatch):
    part = _partition([(m, p) for m in range(8) for p in (0, 1)])
    part['portees'] = part['portees'][:2]
    assert _lit(monkeypatch, part) is None


def test_fiabilite_des_portees_demandees():
    part = _partition([(0, 0), (1, 2), (2, 3)])
    assert vectoriel.fiabilite(part, {0, 1}) == pytest.approx(0.95)
    part['alertes'].append({'mesure': '5', 'portee': None, 'texte': 'temps'})  # sans portée : compte toujours
    assert vectoriel.fiabilite(part, {0, 1}) == pytest.approx(0.9)


@pytest.mark.parametrize('haut, bas, cle, chantee', [
    ('Orgue', 'Portée 4', 'F', False), ('Piano', '', 'F', False),
    ('Orgue', 'Basse solo', 'F', True), ('Orgue', 'Portée 4', 'G', True), ('Flûte à bec', 'Portée 4', 'F', True)])
def test_main_gauche_sans_nom_sous_un_clavier(haut, bas, cle, chantee):
    """Scan : l'accolade n'est pas vue et seule la main droite porte le nom."""
    part = _partition([], accolade=None)
    part['portees'][2]['nom'], part['portees'][3]['nom'], part['portees'][3]['cle'] = haut, bas, cle
    for n in part['portees'][2]['notes'] + part['portees'][3]['notes']:
        n['pitch'] += 5  # pas une doublure du chœur (_accompagnement)
    assert lignes.structure_auto(part)[3]['chante'] is chantee


def test_changer_les_pupitres_n_ecrit_pas_la_partition_de_controle(tmp_path, monkeypatch):
    import api
    from moteur import projet
    from test_edition_structure import TRIOLET
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    monkeypatch.setattr(projet, '_RESUMES', {})
    P = projet.Projet.creer('chant.musicxml', TRIOLET.encode('utf-8'))
    P.lire()
    avant = P.controle_a_jour().read_text(encoding='utf-8')
    nom = P.etat['structure'][0]['pupitres'][0]['nom']
    P.etat['structure'][0]['pupitres'][0].update(nom='Contralto', lignes=['Contralto'])
    with monkeypatch.context() as m:
        m.setattr(projet.Projet, 'controle', lambda self: pytest.fail('écrite trop tôt'))
        P.maj_structure(P.etat['structure'])
    r = api.controle(P.id)  # demandée : refaite avec les nouveaux pupitres
    texte = r.corps().decode('utf-8')
    assert 'Contralto' in texte and 'Contralto' not in avant and nom in avant


def test_remarques_du_piano_pas_a_verifier(tmp_path, monkeypatch):
    """« 134 points à vérifier », tous sur le piano : une portée non chantée ne donne rien à relire."""
    from moteur import projet
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    P = projet.Projet.creer('c.pdf', b'%PDF-')
    P._part = _partition([(0, 1), (1, 2), (2, 3)])
    P._part['alertes'].append({'mesure': None, 'portee': None, 'texte': 'générale'})
    P.etat.update(statut='pret', structure=[{'index': k, 'chante': k < 2} for k in range(4)])
    monkeypatch.setattr(projet.Projet, '_resume_lignes', lambda self: {})
    monkeypatch.setattr(projet.chant, 'banques', lambda: [])
    monkeypatch.setattr(projet.mcouplets, 'passages', lambda part: [])
    monkeypatch.setattr(projet.mparties, 'ecrites', lambda part: [])
    for m in P._part['mesures']:
        m['passage'] = 1
    assert [a['portee'] for a in P.resume()['alertes']] == [1, None]
