"""Scans de l'appli locale lus avec le code principal de homr (modèle 617), chantier 07r : le 617 passe devant
homr 0.7.0 quand il est installé dans WSL, il est lu par homr_lecteur (portées d'un système réduit rangées dans les
parties du haut) et il garde la page dans l'arbitre sauf écart net (arbitre.POIDS_617)."""
import copy

from moteur import arbitre, lecture, synthese_externe

XML = """<?xml version="1.0" encoding="utf-8"?>
<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>Ténor</part-name></score-part></part-list>
<part id="P1">
<measure number="1"><attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time>
<clef><sign>G</sign><line>2</line></clef></attributes>
<note><pitch><step>C</step><octave>5</octave></pitch><duration>4</duration><voice>1</voice><type>whole</type></note>
</measure>
</part></score-partwise>
"""


def _programmes(monkeypatch, installes):
    monkeypatch.setattr(synthese_externe, 'programme_wsl',
                        lambda nom: ['wsl', installes[nom]] if nom in installes else None)


def test_le_617_passe_devant_homr_070(monkeypatch):
    _programmes(monkeypatch, {'homr': '/opt/chorus/homr/bin/homr', 'homr617': '/opt/chorus/homrmain/bin/homr'})
    assert lecture._homr_wsl({}) == (['wsl', '/opt/chorus/homrmain/bin/homr'], True)
    # CHORUS_HOMR617=0 : l'appli d'avant (bancs « avant »)
    assert lecture._homr_wsl({'CHORUS_HOMR617': '0'}) == (['wsl', '/opt/chorus/homr/bin/homr'], False)


def test_sans_617_installe_homr_070(monkeypatch):
    _programmes(monkeypatch, {'homr': '/opt/chorus/homr/bin/homr'})
    assert lecture._homr_wsl({}) == (['wsl', '/opt/chorus/homr/bin/homr'], False)
    # un autre homr donné à la main n'est pas pris pour le 617
    _programmes(monkeypatch, {'homr': '/opt/chorus/homr/bin/homr', 'homr617': '/opt/chorus/homrmain/bin/homr'})
    assert lecture._homr_wsl({'CHORUS_HOMR_WSL': '/opt/x/bin/homr'}) == (['wsl', '/opt/x/bin/homr'], False)


def _commande_homr(monkeypatch, tmp_path, homr_617):
    vues = []
    monkeypatch.setattr(lecture, 'HOMR_WSL', ['wsl', '/opt/chorus/homrmain/bin/homr'])
    monkeypatch.setattr(lecture, 'HOMR_617', homr_617)
    monkeypatch.setattr(lecture, 'LECTEURS_SCANS', 'arbitre')
    monkeypatch.setattr(synthese_externe, 'chemin_wsl', lambda p: str(p))
    monkeypatch.setattr(lecture.subprocess, 'run', lambda cmd, **k: vues.append(cmd))
    lecture._homr(tmp_path / 'page001.png')
    return vues[0]


def test_le_617_est_lu_par_homr_lecteur_dans_l_arbitre(monkeypatch, tmp_path):
    cmd = _commande_homr(monkeypatch, tmp_path, True)
    assert cmd[1] == '/opt/chorus/homrmain/bin/python' and cmd[2].endswith('homr_lecteur.py')
    # homr 0.7.0 dans l'arbitre : son programme, comme avant
    assert _commande_homr(monkeypatch, tmp_path, False)[1] == '/opt/chorus/homrmain/bin/homr'


def test_le_617_garde_la_page_a_egalite(tmp_path):
    """Deux lectures aussi crédibles l'une que l'autre : Audiveris, nommé le premier, garde la page avec les poids
    ordinaires ; avec le 617, c'est homr."""
    x = tmp_path / 'lu.musicxml'
    x.write_text(XML, encoding='utf-8')
    m = lecture.lire_musicxml(x, 'omr', reprises=False)
    lus = {'audiveris': m, 'homr': copy.deepcopy(m)}
    assert arbitre.fusionne(lus, arbitre.POIDS)[1]['base'] == 'audiveris'
    assert arbitre.fusionne(lus, arbitre.POIDS_617)[1]['base'] == 'homr'


def test_seconde_lecture_prend_les_poids_du_617(tmp_path, monkeypatch):
    lu = tmp_path / 'lu.musicxml'
    lu.write_text(XML, encoding='utf-8')
    (tmp_path / 'homr').mkdir()
    monkeypatch.setattr(lecture, 'HOMR2', [])
    monkeypatch.setattr(lecture, 'HOMR_617', True)
    monkeypatch.setattr(lecture, '_homr', lambda png, programme=None: lu)
    vus = []
    monkeypatch.setattr(arbitre, 'fusionne', lambda lus, poids: (vus.append(poids), (None, {'base': None}))[1])
    lecture._seconde_lecture(lu, [1], tmp_path, None)
    assert vus == [arbitre.POIDS_617]
