"""Tests des garde-fous du serveur (courses entre la lecture de fond et les requêtes, archives abîmées, messages).

Complète essais/robustesse.py (fichiers déposés par HTTP) par des cas qu'on ne provoque pas de l'extérieur : une
lecture qui finit pile entre deux instructions, deux sondages simultanés. Les fonctions du serveur sont appelées
directement, sur des projets factices dans un dossier temporaire (rien n'est lu ni chanté).

  python -X utf8 essais/test_robustesse.py          tous les tests
  python -X utf8 essais/test_robustesse.py resume   seulement ceux dont le nom contient « resume »
"""
import json
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / 'appli'))

import serveur  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from moteur import projet  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix='b6_tests_', dir=str(RACINE.parent.parent / 'tmp')
                            if (RACINE.parent.parent / 'tmp').is_dir() else None))
projet.RACINE = TMP  # les projets factices ne touchent pas appli/projets


def ecrit_etat(ident, **etat):
    d = TMP / ident
    d.mkdir(exist_ok=True)
    e = {'id': ident, 'titre': ident, 'fichier': f'{ident}.musicxml', 'ext': '.musicxml', 'cree': '',
         'statut': 'pret', **etat}
    (d / 'etat.json').write_text(json.dumps(e, ensure_ascii=False), encoding='utf-8')
    return d


def lit_etat(ident):
    return json.loads((TMP / ident / 'etat.json').read_text(encoding='utf-8'))


def code_http(fn, *args, **kw):
    """Code HTTP levé par une route (200 si elle répond)."""
    try:
        fn(*args, **kw)
    except HTTPException as e:
        return e.status_code
    return 200


# --- 1. une lecture qui finit entre la lecture de l'état et le test « est-elle en cours ? » ---------------

def test_resume_ne_marque_pas_une_lecture_qui_vient_de_finir():
    ecrit_etat('course', statut='lecture', structure=[1], reglages={'x': 1})
    serveur.LECTURES['course'] = time.time()
    vrai = serveur.charge

    def charge_puis_fin(ident, *a, **kw):
        P = vrai(ident, *a, **kw)  # l'état lu dit encore « lecture »
        if ident == 'course' and 'course' in serveur.LECTURES:
            ecrit_etat('course', statut='pret', structure=[1], reglages={'x': 1})  # dernier sauve() de la lecture
            serveur.LECTURES.pop('course')                                          # puis fin du fil
        return P
    serveur.charge = charge_puis_fin
    try:
        serveur.resume('course')
    finally:
        serveur.charge = vrai
        serveur.LECTURES.pop('course', None)
    e = lit_etat('course')
    assert e['statut'] == 'pret' and e.get('structure') == [1], f'état écrasé : {e}'


def test_resume_signale_une_lecture_vraiment_interrompue():
    ecrit_etat('coupee', statut='lecture')
    serveur.resume('coupee')
    assert lit_etat('coupee')['statut'] == 'erreur'


# --- 4. l'identifiant disparaît de LECTURES entre « in » et « [ident] » -----------------------------------

class _Fuyant(dict):
    """Toute lecture par [] trouve la clé déjà retirée (la lecture vient de finir)."""

    def __getitem__(self, k):
        raise KeyError(k)


def test_resume_sans_keyerror_quand_la_lecture_finit():
    ecrit_etat('fuite', statut='lecture')
    ancien = serveur.LECTURES
    serveur.LECTURES = _Fuyant({'fuite': time.time()})
    try:
        serveur.resume('fuite')
    finally:
        serveur.LECTURES = ancien


# --- 2. deux lectures sur le même projet ---------------------------------------------------------------------

def _depot(nom, data):
    import io
    from starlette.datastructures import UploadFile
    return UploadFile(io.BytesIO(data), filename=nom)


def test_pas_de_seconde_lecture_pendant_une_lecture():
    import asyncio
    ecrit_etat('double', statut='lecture', enchainer=1)
    serveur.LECTURES['double'] = time.time()
    xml = (RACINE / 'livraisons' / 'b6' / 'fichiers' / 'chant_une_voix.musicxml').read_bytes()
    try:
        assert code_http(serveur.enchainer, 'double', {'n': 2}) == 409
        assert lit_etat('double')['enchainer'] == 1, "l'état a changé malgré le refus"
        try:
            asyncio.run(serveur.corrige('double', _depot('c.musicxml', xml)))
            code = 200
        except HTTPException as e:
            code = e.status_code
        assert code == 409, code
        assert not (TMP / 'double' / 'corrige.musicxml').exists(), 'fichier corrigé écrit malgré le refus'
    finally:
        serveur.LECTURES.pop('double', None)


def test_deux_lancements_simultanes_une_seule_lecture():
    ecrit_etat('simul', statut='pret')
    appels, depart, suite = [], threading.Barrier(2), threading.Event()
    vrai_lire = projet.Projet.lire

    def lire_lent(self, **kw):
        appels.append(self.id)
        suite.wait(10)  # la lecture dure tant que les deux lancements n'ont pas répondu (sans dépendre du temps)
        self.etat['statut'] = 'pret'
        self.sauve()
    projet.Projet.lire = lire_lent
    codes = []

    # projets chargés avant le départ : un Projet() construit pendant que l'autre fil écrit etat.json le lirait à
    # moitié écrit (JSONDecodeError ; dans le serveur, charge() relit dans ce cas)
    projets = [projet.Projet('simul'), projet.Projet('simul')]

    def lance(P):
        depart.wait()
        try:
            serveur.lance_lecture(P)
            codes.append(200)
        except HTTPException as e:
            codes.append(e.status_code)
        except Exception as e:  # noqa: BLE001 - visible dans le message d'échec
            codes.append(repr(e))
    try:
        fils = [threading.Thread(target=lance, args=(P,)) for P in projets]
        for f in fils:
            f.start()
        for f in fils:
            f.join(10)
        suite.set()
        t = time.time()
        while 'simul' in serveur.LECTURES and time.time() - t < 10:
            time.sleep(0.05)
    finally:
        suite.set()
        projet.Projet.lire = vrai_lire
    assert sorted(codes) == [200, 409] and appels == ['simul'], (codes, appels)


# --- 5. relecture après corrections : une seule fois, et comptée comme une lecture --------------------------

def test_relecture_apres_corrections_une_seule_fois():
    d = ecrit_etat('relu', statut='pret', a_relire=True)
    (d / 'edition.musicxml').write_text('<score-partwise/>', encoding='utf-8')
    appels, vus = [], []
    vrai_lire, vrai_resume = projet.Projet.lire, projet.Projet.resume

    def lire_lent(self, corrige=None, **kw):
        appels.append(corrige)
        vus.append(self.id in serveur.LECTURES)  # la relecture est visible comme lecture en cours
        time.sleep(0.5)
        self.etat['a_relire'] = False
        self.sauve()
    projet.Projet.lire = lire_lent
    projet.Projet.resume = lambda self: (self.relire_si_besoin(), dict(self.etat))[1]
    depart = threading.Barrier(3)
    erreurs = []

    def sonde(route):
        depart.wait()
        try:
            route('relu')
        except Exception as e:  # noqa: BLE001
            erreurs.append(repr(e))
    try:
        fils = [threading.Thread(target=sonde, args=(r,)) for r in (serveur.resume, serveur.relire, serveur.resume)]
        for f in fils:
            f.start()
        for f in fils:
            f.join(10)
    finally:
        projet.Projet.lire, projet.Projet.resume = vrai_lire, vrai_resume
    assert not erreurs, erreurs
    assert len(appels) == 1 and vus == [True], (appels, vus)
    assert 'relu' not in serveur.LECTURES


def test_pas_de_relecture_sur_un_etat_perime():
    # un sondage a chargé le projet (« à relire ») ; pendant ce temps une autre requête a fini la relecture
    d = ecrit_etat('perime', statut='pret', a_relire=True)
    (d / 'edition.musicxml').write_text('<score-partwise/>', encoding='utf-8')
    P = projet.Projet('perime')
    ecrit_etat('perime', statut='pret', a_relire=False)
    appels = []
    vrai_lire = projet.Projet.lire
    projet.Projet.lire = lambda self, **kw: appels.append(self.id)
    try:
        serveur.relit_si_besoin(P)
    finally:
        projet.Projet.lire = vrai_lire
    assert not appels, 'relecture refaite à partir d\'un état périmé'
    assert 'perime' not in serveur.LECTURES


# --- 3. archive dont le flux compressé est abîmé ---------------------------------------------------------------

def _archive_abimee(nom_interne, methode):
    import io
    import zipfile
    xml = (RACINE / 'livraisons' / 'b6' / 'fichiers' / 'chant_une_voix.musicxml').read_bytes()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', methode) as z:
        z.writestr(nom_interne, xml)
    data = bytearray(buf.getvalue())
    debut = 30 + len(nom_interne)  # en-tête local de 30 octets + nom : début des données compressées
    for i in range(debut + 2, debut + 60):
        data[i] ^= 0x5A
    return bytes(data)


def test_archive_au_flux_abime_refusee_clairement():
    import zipfile
    from moteur import garde
    for ext, interne in (('.mxl', 'partition.musicxml'), ('.mscz', 'partition.mscx')):
        for methode in (zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA):
            try:
                garde.examine(f'abime{ext}', _archive_abimee(interne, methode))
            except garde.FichierRefuse:
                continue
            raise AssertionError(f'{ext} ({methode}) accepté alors que son contenu est abîmé')


# --- 6. et 7. garde.py : mémoire de l'examen XML, messages techniques sur plusieurs lignes --------------------

def test_examen_xml_en_memoire_bornee():
    import tracemalloc
    from moteur import garde
    note = (b'<note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><type>quarter</type>'
            b'<lyric><text>la</text></lyric></note>')
    mesure = b'<measure number="1">' + note * 4 + b'</measure>'
    data = (b'<?xml version="1.0"?><score-partwise version="3.1"><part-list><score-part id="P1"><part-name>S'
            b'</part-name></score-part></part-list><part id="P1">' + mesure * 120_000 + b'</part></score-partwise>')
    assert len(data) > 50 * 2**20
    tracemalloc.start()
    try:
        garde.examine('grande.musicxml', data)
        pic = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert pic < 40 * 2**20, f'pic {pic / 2**20:.0f} Mo pour {len(data) / 2**20:.0f} Mo de XML'


def test_xml_refus_et_acceptations():
    from moteur import garde
    rires = (b'<?xml version="1.0"?><!DOCTYPE s [<!ENTITY a "ha"><!ENTITY b "&a;&a;&a;&a;">]>'
             b'<score-partwise>&b;</score-partwise>')
    for nom, data, refuse in (('rires.musicxml', rires, True),
                              ('html.xml', b'<html><body/></html>', True),
                              ('coupe.musicxml', b'<score-partwise><part>', True),
                              ('ok.musicxml', (RACINE / 'livraisons' / 'b6' / 'fichiers' /
                                               'chant_une_voix.musicxml').read_bytes(), False)):
        try:
            garde.examine(nom, data)
            assert not refuse, f'{nom} accepté'
        except garde.FichierRefuse as e:
            assert refuse, f'{nom} refusé : {e}'


def test_message_technique_sur_plusieurs_lignes():
    from moteur import garde
    # « StopIteration: » : seul le motif « Nom: » en début de ligne le reconnaît comme technique
    message, detail = garde.pour_choriste('Lecture du PDF numérique.\nStopIteration: plus de page')
    assert detail and 'StopIteration' not in message, message


# --- 8. une lecture qui ne démarre pas ne reste pas inscrite --------------------------------------------------

def test_lancement_rate_ne_reste_pas_en_cours():
    ecrit_etat('rate', statut='pret')
    P = projet.Projet('rate')

    def disque_plein():
        raise OSError(28, 'No space left on device')
    for prep, sauve in ((disque_plein, None), (None, disque_plein)):
        if sauve:
            P.sauve = sauve
        try:
            serveur.lance_lecture(P, prep)
        except OSError:
            pass
        else:
            raise AssertionError('le lancement aurait dû échouer')
        assert 'rate' not in serveur.LECTURES, 'lecture restée inscrite : l\'interface sonderait sans fin'


# --- 10. accueil rapide malgré un dossier abîmé ---------------------------------------------------------------

def test_liste_rapide_avec_dossier_abime():
    ecrit_etat('sain', statut='pret')
    for i in range(3):
        (TMP / f'abime{i}').mkdir(exist_ok=True)
        (TMP / f'abime{i}' / 'etat.json').write_text('{"id": "abi', encoding='utf-8')
    essais = {}
    vrai = serveur.Projet

    def compte(ident):
        essais[ident] = essais.get(ident, 0) + 1
        return vrai(ident)
    serveur.Projet = compte
    t = time.time()
    try:
        ids = [p['id'] for p in serveur.projets()]
    finally:
        serveur.Projet = vrai
    duree = time.time() - t
    assert 'sain' in ids and not any(i.startswith('abime') for i in ids), ids
    # ce qui a été corrigé : au plus 2 lectures par dossier abîmé (20 avant) ; le temps n'est qu'un garde-fou large
    assert all(essais[f'abime{i}'] <= 2 for i in range(3)), essais
    assert duree < 2, f'liste en {duree:.2f} s avec 3 dossiers abîmés'
    assert code_http(serveur.resume, 'abime0') == 500  # ouvert directement : message « dossier abîmé »


# --- 9. interface : message d'un refus sans JSON, sondage qui reprend après une coupure -------------------------

JS_HARNAIS = r"""
const fs = require('fs'), vm = require('vm');
const el = () => ({ innerHTML: '', textContent: '', hidden: false, value: '', dataset: {},
  classList: { add() {}, remove() {}, toggle() {} }, querySelectorAll() { return []; }, querySelector() { return null; } });
const elements = {}, minuteries = [];
const ctx = { console, URL, TypeError, Promise, JSON, Date, Math, encodeURIComponent, decodeURIComponent,
  setTimeout: (f, t) => { minuteries.push(t); return minuteries.length; }, clearTimeout() {}, clearInterval() {},
  window: { addEventListener() {} }, location: { hash: '' }, fetch: null,
  document: { addEventListener() {}, querySelector: s => (elements[s] ||= el()), querySelectorAll: () => [] } };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8') + '\n;globalThis.__t = { message, route, etat, PAR_CODE };', ctx);
const t = ctx.__t, out = {};
(async () => {
  const sansJson = s => ({ status: s, json: async () => { throw new Error('pas de JSON'); } });
  out.m403 = (await t.message(sansJson(403))).message;
  out.m400 = (await t.message(sansJson(400))).message;
  out.m500 = t.PAR_CODE[500];
  // sondage pendant une lecture : l'appli ne répond plus un instant
  ctx.location.hash = '#/p/abc/1';
  t.etat.id = 'abc'; t.etat.P = { id: 'abc', statut: 'lecture', ext: '.pdf' };
  ctx.fetch = async () => { throw new TypeError('Failed to fetch'); };
  await t.route();
  out.coupure_vue = elements['#vue'].innerHTML;
  out.coupure_minuteries = minuteries.slice();
  // projet supprimé (404) pendant la lecture : on arrête de sonder
  minuteries.length = 0;
  t.etat.P = { id: 'abc', statut: 'lecture', ext: '.pdf' };
  ctx.fetch = async () => ({ ok: false, status: 404, json: async () => ({ detail: "Cette partition n'existe plus." }) });
  await t.route();
  out.s404_minuteries = minuteries.slice();
  console.log(JSON.stringify(out));
})().catch(e => { console.log(JSON.stringify({ erreur: String(e && e.stack || e) })); });
"""


def _harnais_js():
    import subprocess
    f = TMP / 'harnais.js'
    f.write_text(JS_HARNAIS, encoding='utf-8')
    r = subprocess.run(['node', str(f), str(RACINE / 'appli' / 'web' / 'app.js')], capture_output=True, text=True,
                       encoding='utf-8', timeout=60)
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert 'erreur' not in out, out['erreur']
    return out


def test_interface_refus_sans_json_pas_pris_pour_une_panne():
    out = _harnais_js()
    assert out['m403'] != out['m500'] and out['m400'] != out['m500'], out


def test_interface_sondage_reprend_apres_une_coupure():
    out = _harnais_js()
    assert 'ne répond pas' in out['coupure_vue'], out['coupure_vue']
    assert out['coupure_minuteries'], 'le sondage de la lecture s\'est arrêté après une coupure'
    assert not out['s404_minuteries'], 'partition supprimée : le sondage aurait dû s\'arrêter'


# --- correction d'une note : demande incomplète ou impossible -------------------------------------------------

def test_correction_incomplete_ou_impossible_message_precis():
    d = ecrit_etat('edit', statut='pret')
    shutil.copy(RACINE / 'livraisons' / 'b6' / 'fichiers' / 'chant_une_voix.musicxml', d / 'source.musicxml')
    note = projet.Projet('edit').edition().index()['portees'][0][0]['id']
    for req in ({}, {'op': 'hauteur'}, {'id': note}, {'op': 'envole', 'id': note}, {'op': 'hauteur', 'id': note,
                'bizarre': 1}, {'op': 'hauteur', 'id': 'pas-une-note'}, {'op': ['liste'], 'id': note}):
        try:
            serveur.edition_op('edit', dict(req))
            raise AssertionError(f'{req} accepté')
        except HTTPException as e:
            assert e.status_code == 400, (req, e.status_code, e.detail)
            assert 'imprévu' not in e.detail and 'Error' not in e.detail, (req, e.detail)
    E, _ = projet.Projet('edit').edite('hauteur', note, pas=1)  # la partition n'a pas été abîmée par les refus
    assert E.index()['portees'][0][0]['id'] == note


# --- lanceur -------------------------------------------------------------------------------------------------

def main(filtre=''):
    tests = [(n, f) for n, f in globals().items() if n.startswith('test_') and filtre in n]
    echecs = 0
    for nom, fn in tests:
        try:
            fn()
            print(f'OK    {nom}')
        except Exception:  # noqa: BLE001 - on veut voir tous les échecs
            echecs += 1
            print(f'ÉCHEC {nom}')
            traceback.print_exc(limit=3)
    shutil.rmtree(TMP, ignore_errors=True)
    print(f'\n{len(tests) - echecs}/{len(tests)} tests réussis')
    return echecs


if __name__ == '__main__':
    sys.exit(1 if main(sys.argv[1] if len(sys.argv) > 1 else '') else 0)
