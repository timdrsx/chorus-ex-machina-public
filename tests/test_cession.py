"""Chantier 07b : la lecture rend la main régulièrement sur le site (moteur/cession.py), sans rien changer à ce
qu'elle lit. Hors du site, cession.cede() ne fait rien et music21 reste intact."""
import re
from fractions import Fraction as F

import pytest

import graveur as G
from graveur import Mesure, Note as N
from moteur import cession

SATB2 = [G.Portee('Soprano', 'G'), G.Portee('Basse', 'F')]


@pytest.fixture
def compte(monkeypatch):
    """Cession installée (comme sur le site), à chaque appel (PAS nul) : nombre de cessions."""
    n = [0]
    monkeypatch.setattr(cession, 'PAS', 0)
    monkeypatch.setattr(cession, '_CEDE', [None])
    cession.installe(lambda: n.__setitem__(0, n[0] + 1))
    yield n
    cession.installe(None)


def _partition():
    m1 = Mesure([[[N(('C5',), F(1)), N(('D5',), F(1)), N(('E5',), F(2))]], [[N(('C3',), F(2)), N(('E3',), F(2))]]])
    m2 = Mesure([[[N(('E5',), F(2)), N(('D5',), F(2))]], [[N(('G3',), F(4))]]])
    return G.Partition(SATB2, [G.Systeme([0, 1], [m1, m2]), G.Systeme([0, 1], [m2, m1])])


def _sans_rangs(m):
    """repr du modèle, numéros d'accord (compteur global du lecteur, qui court d'une lecture à l'autre) renumérotés
    dans l'ordre d'apparition."""
    vus = {}
    return re.sub(r"'accord': (\d+)", lambda x: f"'accord': {vus.setdefault(x.group(1), len(vus))}", repr(m))


def test_sans_cession_installee_rien_ne_se_passe():
    assert not cession.actif()
    cession.cede()  # aucune erreur, aucun effet


def test_pas_de_cession_plus_souvent_que_le_pas(monkeypatch):
    n = [0]
    monkeypatch.setattr(cession, '_CEDE', [None])
    monkeypatch.setattr(cession, 'PAS', 3600)
    cession.installe(lambda: n.__setitem__(0, n[0] + 1))
    try:
        for _ in range(1000):
            cession.cede()
        assert n[0] == 0  # installée à l'instant : la première cession attend le pas
    finally:
        cession.installe(None)


def test_la_lecture_cede_et_lit_la_meme_chose(lire, compte):
    part = _partition()
    avec = lire(part, 'avec.pdf')
    assert compte[0] >= 4  # pages, systèmes, glyphes, syllabes…
    cession.installe(None)
    sans = lire(part, 'sans.pdf')
    assert _sans_rangs(avec) == _sans_rangs(sans)
    assert not G.ecarts(avec, part)


def test_enveloppe_cede_sans_changer_le_resultat(compte):
    class A:
        def f(self, x, k=1):
            return x * k
    cession.enveloppe(A, 'f')
    cession.enveloppe(A, 'f')  # une seule fois
    assert A().f(3, k=2) == 6
    assert compte[0] == 1
    assert A.f.__wrapped__(A(), 2) == 2


def test_enveloppe_hors_du_site_laisse_la_classe_intacte():
    class A:
        def f(self):
            return 1
    f = A.f
    cession.enveloppe(A, 'f')
    assert A.f is f


def test_resume_garde_ses_lignes_tant_que_rien_ne_change(tmp_path, monkeypatch):
    """Projet.resume : la partie coûteuse (portées, lignes, points d'orgue) est gardée en mémoire, et recalculée quand
    la structure ou les réglages changent ; elle vaut toujours le calcul direct."""
    from moteur import lignes as mlignes, projet
    monkeypatch.setattr(projet, 'RACINE', tmp_path / 'projets')
    monkeypatch.setattr(projet, '_RESUMES', {})
    projet.RACINE.mkdir()
    pdf = G.grave(_partition(), tmp_path / 'piece.pdf')
    P = projet.Projet.creer('piece.pdf', pdf.read_bytes())
    P.lire()

    def direct(Q):
        part = Q.partition
        lig = Q.lignes()
        return ([{'nom': p['nom'], 'notes': len(p['notes']), 'cle': p['cle'], 'jouable': bool(p['notes']),
                  'paroles': sum(1 for n in p['notes'] if n['paroles']), 'divisions_max': mlignes.divisions_max(p),
                  'divisions_max2': mlignes.divisions_max(p, 2)} for p in part['portees']],
                {k: {'portee': L['portee'], 'notes': sum(1 for x in L['evts'] if x['pitch'] is not None)}
                 for k, L in lig.items()})

    def vu(e):
        return e['portees'], {k: {'portee': v['portee'], 'notes': v['notes']} for k, v in e['lignes'].items()}

    Q = projet.Projet(P.id)
    e1 = Q.resume()
    assert vu(e1) == direct(Q)
    noms = set(e1['lignes'])
    assert len(noms) == 2
    e1['lignes'].clear()  # une copie : le résumé gardé ne bouge pas
    assert projet.Projet(P.id).resume()['lignes']
    # un pupitre de moins chanté : le résumé suit
    Q.etat['structure'][-1]['chante'] = False
    Q.sauve()
    Q2 = projet.Projet(P.id)
    e2 = Q2.resume()
    assert vu(e2) == direct(Q2)
    assert set(e2['lignes']) < noms
