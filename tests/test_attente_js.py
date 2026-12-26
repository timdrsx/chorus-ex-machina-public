"""Attente d'un scan sur le site (appli/web/attente.js, joué sous Deno ; sauté sans Deno) : temps restant d'après la
vitesse de l'appareil, écran gardé allumé."""
import json
import shutil
import subprocess

import pytest

from conftest import APPLI

DENO = shutil.which('deno')
pytestmark = pytest.mark.skipif(DENO is None, reason='Deno absent : attente.js non testé')

OUTILS = """
const stock = { v: {}, getItem(k) { return this.v[k] ?? null; }, setItem(k, x) { this.v[k] = x; } };
const page = (k, quoi = 'du scan') => `Lecture ${quoi} : page ${k} sur 4`;
function faux(permis = true) {
  const f = { demandes: 0, rendus: 0, ecoutes: {} };
  f.doc = { visibilityState: 'visible', addEventListener: (quoi, g) => { f.ecoutes[quoi] = g; } };
  f.nav = { wakeLock: { request: async () => { f.demandes++; if (!permis) throw new Error('refusé');
    return f.verrou = { released: false, async release() { this.released = true; f.rendus++; } }; } } };
  return f;
}
"""


def _js(code):
    src = (APPLI / 'web' / 'attente.js').read_text(encoding='utf-8')
    prog = src + OUTILS + f'\nconsole.log(JSON.stringify(await (async () => {{ {code} }})()));\n'
    r = subprocess.run([DENO, 'eval', '--quiet', prog], capture_output=True, text=True, encoding='utf-8', timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_vitesse_mesuree_puis_gardee():
    r = _js("""const s = new SuiviScan(45, stock);
      s.suit('a', 'Préparation des pages : 1 sur 4', 0);
      const depart = s.suit('a', page(1), 10).reste;
      s.suit('a', page(1, 'des paroles'), 100);
      const deux = s.suit('a', page(2), 130).reste;
      return { depart, deux, garde: new SuiviScan(45, stock).parPage };""")
    assert r == {'depart': 180, 'deux': 360, 'garde': 120}


def test_page_plus_lente_que_prevu_allonge_l_estimation():
    assert _js("return resteScan({ page: 1, total: 4 }, 45, 100);") == 310


def test_page_coupee_ou_prise_en_route_pas_mesuree():
    assert _js("""const s = new SuiviScan(45, stock);
      s.suit('a', page(1), 0); s.suit('a', page(2), 5);      // vue ouverte au milieu de la page 1
      s.coupe(3000); s.suit('a', page(3), 3010);             // navigateur quitté pendant la page 2
      return s.mesures;""") == []


def test_derniere_etape_n_annonce_plus_de_page():
    assert _js("""const s = new SuiviScan(45, stock);
      s.suit('a', page(3), 0); s.suit('a', page(4), 50);
      return [s.suit('a', 'Dernière étape : assemblage des pages', 90), s.mesures];""") == [None, [40]]


def test_ecran_redemande_au_retour_puis_rendu():
    r = _js("""const f = faux(), e = new EcranAllume(f.nav, f.doc);
      await e.garde(true); await e.garde(true);
      const une = f.demandes;
      f.verrou.released = true; f.doc.visibilityState = 'hidden'; await f.ecoutes.visibilitychange();
      const cachee = f.demandes;
      f.doc.visibilityState = 'visible'; await e.accorde();
      const retour = f.demandes;
      await e.garde(false);
      return [une, cachee, retour, f.rendus, f.verrou.released];""")
    assert r == [1, 1, 2, 1, True]


def test_ecran_lecture_finie_pendant_la_demande():
    assert _js("""const f = faux(), e = new EcranAllume(f.nav, f.doc);
      const d = e.garde(true); e.garde(false); await d;
      return [f.verrou.released, e.verrou];""") == [True, None]


def test_ecran_redemande_pendant_qu_on_le_rend():
    assert _js("""const f = faux(), e = new EcranAllume(f.nav, f.doc);
      await e.garde(true, 'a'); e.garde(false, 'a'); await e.garde(true, 'b');   // une piste s'arrête, une autre part
      return [f.demandes, f.rendus, e.allume];""") == [2, 1, True]


def test_ecran_refuse_ou_absent_sans_erreur():
    assert _js("""const f = faux(false); await new EcranAllume(f.nav, f.doc).garde(true);
      await new EcranAllume({}, f.doc).garde(true); return 'ok';""") == 'ok'


def test_ecran_garde_tant_qu_une_raison_reste():
    assert _js("""const f = faux(), e = new EcranAllume(f.nav, f.doc);
      await e.garde(true, 'génération a'); await e.garde(true, 'génération b');
      await e.garde(false); await e.garde(false, 'génération a');   // la vue rend la lecture, une génération continue
      const pendant = e.allume;
      await e.garde(false, 'génération b');
      return [f.demandes, pendant, e.allume, f.rendus];""") == [1, True, False, 1]


def test_ecran_refuse_sans_geste_redemande_a_l_appui():
    assert _js("""const f = faux(false), e = new EcranAllume(f.nav, f.doc), ok = faux();
      await e.garde(true);
      const avant = e.allume;
      f.nav.wakeLock = ok.nav.wakeLock; await f.ecoutes.click();
      return [avant, e.allume];""") == [False, True]
