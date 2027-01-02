"""Tout ce qui s'affiche dit « vous » : écrans de l'appli, messages d'erreur du moteur, textes du site."""
import ast
import re
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
ECRANS = [*(RACINE / 'appli/web').glob('*.js'), RACINE / 'appli/web/index.html', *(RACINE / 'navigateur/site').glob('*.*js'),
          *(RACINE / 'site/web').glob('*.*js'), *(RACINE / 'site/functions').glob('*.js'), *(RACINE / 'site/pages/fr').glob('*.html'),
          RACINE / 'site/gabarit.html', RACINE / 'site/textes/fr.json']
MESSAGES = [RACINE / f for f in ('appli/api.py', 'appli/serveur.py', 'appli/moteur/garde.py', 'appli/moteur/edition.py',
                                 'appli/moteur/lecture.py', 'appli/moteur/projet.py', 'navigateur/py/site_web.py')]
VERBES = ('appuie|choisis|clique|vérifie|recharge|réessaie|ouvre|dépose|redépose|compare|corrige|garde|attends|relance|retourne|essaie|ajoute|supprime|'
          'télécharge|exporte|enregistre|touche|utilise|glisse|recopie|rescanne|scanne|libère|gardes|laisse|donne')
# un pronom entouré d'espaces ou de ponctuation, ou un ordre au singulier en début de phrase
TU = re.compile(r"(?<![\w’'\-.$#])(?:tu|ta|tes|toi)(?![\w’'\-(=])|(?<![\w’'\-.$#])ton (?=[a-zà-ÿ])(?!ton de)", re.I)
ORDRE = re.compile(rf"(?:^|[.!?:;] |puis |, |ou |et |[>}}] ?)(?:{VERBES})(?= (?:la|le|les|un|une|sur|d[’'e]|votre|à|ce|cette|dans|ici|plutôt)\b|-l[ae]s?\b|[.,;])", re.I)
ADMIS = re.compile(r'le ton de cet instrument')


def _fautes(texte):
    texte = ADMIS.sub('', texte)
    return [texte[max(0, m.start() - 30):m.end() + 30] for r in (TU, ORDRE) for m in r.finditer(texte)]


def _phrases_js(chemin):
    for ligne in chemin.read_text(encoding='utf-8').split('\n'):
        ligne = re.sub(r'(^|[\s;{}),])//\s.*', '', ligne)
        ligne = re.sub(r'/\*.*?\*/|<!--.*?-->', '', ligne)
        if re.search(r'[a-zà-ÿ]{2,} [a-zà-ÿ]{2,}', ligne) and re.search('[\'"`<>]|[à-ÿ]', ligne):
            yield ligne


def _phrases_py(chemin):
    arbre = ast.parse(chemin.read_text(encoding='utf-8'))
    notices = {id(n.body[0].value) for n in ast.walk(arbre) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef))
               and n.body and isinstance(n.body[0], ast.Expr)}
    for n in ast.walk(arbre):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in notices and n.value.count(' ') > 2:
            yield n.value


@pytest.mark.parametrize('chemin', ECRANS + MESSAGES, ids=lambda c: c.relative_to(RACINE).as_posix())
def test_vous(chemin):
    phrases = _phrases_py(chemin) if chemin.suffix == '.py' else _phrases_js(chemin)
    fautes = [f for p in phrases for f in _fautes(p)]
    assert not fautes, fautes


@pytest.mark.parametrize('phrase', ['Recharge la page (F5).', 'Si tu quittes, réessayez.', 'Garde ta partition.', 'Abîmé : exporte-le à nouveau.'])
def test_une_faute_se_voit(phrase):
    assert _fautes(phrase)
