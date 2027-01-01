"""Boutons de téléchargement : sur le site, /api/… n'existe que dans le service worker. Chrome n'y fait pas passer un lien qui porte
l'attribut « download » : le clic recevait la page 404 du site, en .htm. Le nom du fichier vient de Content-Disposition."""
import re

from conftest import APPLI


def test_aucun_lien_api_ne_porte_download():
    liens = [x for f in (APPLI / 'web').glob('*.js') for x in re.findall(r'<a [^>]*>', f.read_text(encoding='utf-8'))]
    assert any('projet.chorus' in x for x in liens)
    assert [x for x in liens if re.search(r'\sdownload\b', x)] == []


def test_nom_du_fichier_donne_par_la_reponse():
    import api
    assert api.disposition('a.mp3') == 'attachment; filename="a.mp3"'
    assert api.disposition('été - Alto.mp3').startswith("attachment; filename*=utf-8''")
