"""Lecture d'un scan coupée (page fermée, téléphone qui gèle le navigateur) : elle reprend à la première page pas
encore lue (lecture._Pages)."""
import pytest

cv2 = pytest.importorskip('cv2')
pymupdf = pytest.importorskip('pymupdf')
import numpy as np  # noqa: E402

from moteur import lecture  # noqa: E402


class Coupure(BaseException):
    """Comme la fermeture de l'onglet : rien ne la rattrape."""


@pytest.fixture
def banc(tmp_path, monkeypatch):
    """Un scan de 3 pages lu par un homr factice, qui note les pages demandées et peut être coupé."""
    doc = pymupdf.open()
    for k in range(3):
        doc.new_page(width=200, height=200).insert_text((20, 50 + 10 * k), f'page {k}')
    pdf = tmp_path / 'scan.pdf'
    doc.save(str(pdf))

    class Banc:
        source, travail, out = pdf, tmp_path, tmp_path / 'omr'
        lues, preparees, assemblees, textes, coupe = [], [], [], [], None

        def lit(self):
            self.lues, self.preparees, self.assemblees, self.textes = [], [], [], []
            return lecture.omr(self.source, self.travail, self.textes.append)
    b = Banc()

    def homr(png, programme=None):
        pg = int(png.stem[4:])
        if pg == b.coupe:
            raise Coupure
        b.lues.append(pg)
        x = png.with_suffix('.musicxml')
        x.write_text(f'<page n="{pg}"/>', encoding='utf-8')
        return x

    def rend(page):
        b.preparees.append(page.number + 1)
        return np.full((60, 60), 255, np.uint8)

    def assemble(lus, f, noms=None):
        b.assemblees = [(pg, x.read_text(encoding='utf-8'), noms[pg]) for pg, x in lus]
        return f
    from moteur import nettoyage
    monkeypatch.setattr(nettoyage, 'rend_page', rend)
    monkeypatch.setattr(nettoyage, 'nettoie', lambda g: (g, None))
    monkeypatch.setattr(lecture, 'HOMR', ['homr'])
    monkeypatch.setattr(lecture, 'HOMR2', [])
    monkeypatch.setattr(lecture, 'LECTEURS_SCANS', 'homr')
    monkeypatch.setattr(lecture, 'REPREND_PAGES', True)
    monkeypatch.setattr(lecture, '_homr', homr)
    monkeypatch.setattr(lecture, '_lit_omr', lambda x: x.read_text(encoding='utf-8') or None)
    # les paroles sont écrites dans le MusicXML de la page : la page reprise doit les garder
    monkeypatch.setattr(lecture, '_paroles_page',
                        lambda x, *a, **k: x.write_text(x.read_text(encoding='utf-8') + 'paroles', encoding='utf-8'))
    monkeypatch.setattr(lecture, '_noms_page', lambda out, pg: {(0, 1): 'Alto'})
    monkeypatch.setattr(lecture, '_assemble', assemble)
    monkeypatch.setattr(lecture, 'regroupe_parties', lambda x, f: x)
    monkeypatch.setattr(lecture, '_seconde_lecture', lambda lu, *a, **k: lu)
    return b


TOUT = [(pg, f'<page n="{pg}"/>paroles', {(0, 1): 'Alto'}) for pg in (1, 2, 3)]


def _coupe(b, page):
    b.coupe = page
    with pytest.raises(Coupure):
        b.lit()
    b.coupe = None


def test_lecture_coupee_reprend_a_la_page_en_cours(banc):
    _coupe(banc, 3)
    banc.lit()
    assert banc.lues == [3] and banc.preparees == []
    assert banc.assemblees == TOUT  # pages, paroles et noms des pupitres comme sans coupure
    assert not [t for t in banc.textes if 'page 1 sur' in t or 'page 2 sur' in t]


def test_page_gardee_avant_de_lire_la_suivante(banc, monkeypatch):
    import json
    vus = []
    monkeypatch.setattr(lecture, 'PAGE_GARDEE', lambda: vus.append(
        (list(banc.lues), sorted(json.loads((banc.out / 'pages_lues.json').read_text(encoding='utf-8'))['lues']))))
    banc.lit()
    assert vus == [([1], ['1']), ([1, 2], ['1', '2']), ([1, 2, 3], ['1', '2', '3'])]


def test_lecture_finie_ne_sert_pas_a_la_suivante(banc):
    banc.lit()
    banc.lit()
    assert banc.lues == [1, 2, 3] and banc.preparees == [1, 2, 3]


def test_autre_partition_tout_est_relu(banc):
    _coupe(banc, 3)
    doc = pymupdf.open(str(banc.source))
    doc[0].insert_text((20, 150), 'autre')
    banc.source = banc.travail / 'autre.pdf'
    doc.save(str(banc.source))
    banc.lit()
    assert banc.lues == [1, 2, 3] and banc.preparees == [1, 2, 3]


def test_page_mal_enregistree_est_relue(banc):
    _coupe(banc, 3)
    (banc.out / 'homr' / 'page002.musicxml').write_text('<pa', encoding='utf-8')
    banc.lit()
    assert banc.lues == [2, 3] and banc.assemblees == TOUT


def test_journal_abime_tout_est_relu(banc):
    _coupe(banc, 3)
    (banc.out / 'pages_lues.json').write_text('{"source"', encoding='utf-8')
    banc.lit()
    assert banc.lues == [1, 2, 3]


def test_hors_du_site_rien_n_est_repris(banc, monkeypatch):
    monkeypatch.setattr(lecture, 'REPREND_PAGES', False)
    _coupe(banc, 3)
    assert not (banc.out / 'pages_lues.json').exists()
    banc.lit()
    assert banc.lues == [1, 2, 3]


def test_reprise_n_affiche_pas_l_etape_d_avant_la_coupure(tmp_path, monkeypatch):
    import api
    from moteur import projet
    monkeypatch.setattr(projet, 'RACINE', tmp_path)
    monkeypatch.setattr(api, 'REPRISE', True)
    monkeypatch.setattr(api, 'TACHE', lambda f: None)  # la lecture est relancée, pas encore commencée
    monkeypatch.setattr(api, 'LECTURES', {})
    P = projet.Projet.creer('scan.pdf', b'%PDF-')
    P.etat.update(statut='lecture', lecture_demandee={}, progres='Lecture des paroles : page 1 sur 3')
    P.sauve()
    assert api.resume(P.id)['progres'] == 'Reprise de la lecture…'
