"""Chantier T : écoute d'une mesure dans l'éditeur de notes, la voix douteuse au premier plan et les autres en retrait
(appli/web/ecoute.js, fonctions pures jouées ici sous Deno ; le test est sauté sans Deno)."""
import json
import shutil
import subprocess

import pytest

from conftest import APPLI

DENO = shutil.which('deno')


def _js(code):
    """Évalue ecoute.js puis « code » (une expression) et renvoie sa valeur (JSON)."""
    src = (APPLI / 'web' / 'ecoute.js').read_text(encoding='utf-8')
    prog = src + f'\nconsole.log(JSON.stringify({code}));\n'
    r = subprocess.run([DENO, 'eval', '--quiet', prog], capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


pytestmark = pytest.mark.skipif(DENO is None, reason='Deno absent : ecoute.js non testé')

DOUTES = [{'rang': 2, 'part': 1, 'voix': []}, {'rang': 3, 'part': 0, 'voix': ['2']}, {'rang': 5, 'part': 2, 'voix': []}]


def test_voix_douteuse_au_premier_plan_les_autres_en_retrait():
    r = _js(f"""(() => {{
        const p = voixPremierPlan({json.dumps(DOUTES)}, 2, 0);
        return {{p, alto: volumeNote({{portee: 1, voix: '1'}}, p), soprano: volumeNote({{portee: 0, voix: '1'}}, p),
                 basse: volumeNote({{portee: 3, voix: '1'}}, p), retrait: VOLUME_RETRAIT}};
    }})()""")
    assert r['p'] == [{'part': 1, 'voix': None}]  # la portée douteuse, pas la partie choisie (0)
    assert r['alto'] == 1
    assert r['soprano'] == r['basse'] == r['retrait'] < 0.5


def test_seulement_la_voix_au_compte_faux_dans_une_portee_a_deux_voix():
    r = _js(f"""(() => {{
        const p = voixPremierPlan({json.dumps(DOUTES)}, 3, null);
        return [volumeNote({{portee: 0, voix: '2'}}, p), volumeNote({{portee: 0, voix: '1'}}, p),
                volumeNote({{portee: 1, voix: '1'}}, p)];
    }})()""")
    assert r[0] == 1 and r[1] < 1 and r[2] < 1


def test_mesure_sans_doute_la_voix_choisie_devant_sinon_tout_pareil():
    r = _js(f"""(() => {{
        const p = voixPremierPlan({json.dumps(DOUTES)}, 4, 2);
        const rien = voixPremierPlan({json.dumps(DOUTES)}, 4, null);
        return [volumeNote({{portee: 2, voix: '1'}}, p), volumeNote({{portee: 0, voix: '1'}}, p),
                volumeNote({{portee: 0, voix: '1'}}, rien), volumeNote(undefined, p)];
    }})()""")
    assert r == [1, _js('VOLUME_RETRAIT'), 1, 1]
