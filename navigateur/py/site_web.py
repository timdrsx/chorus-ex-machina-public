"""Le site (chantier 07a) : les routes de l'appli locale (appli/api.py) servies par le Worker du navigateur.

Le moteur tourne tel quel sous Pyodide (synthese_web.installe a déjà remplacé onnxruntime, espeak-ng et lameenc).
Ici, seulement ce qui change entre un serveur à fils et un Worker de navigateur :

  - les tâches longues (lecture, génération) sont des tâches coopératives de Pyodide : le Worker les lance par
    callPromising (globalThis.chorusSite.tache) ; elles rendent la main à chaque pas de la lecture (progression),
    à chaque calcul des modèles (onnxruntime-web, asynchrone), à chaque phrase chantée et, par moteur.cession, dans
    les longues boucles de la lecture (systèmes d'un PDF, images des pages, parties) ; les requêtes de la page
    (sondages de progression…) passent pendant ce temps ;
  - les projets sont dans l'OPFS, recopiés dans le système de fichiers de Pyodide quand une requête en a besoin
    (stockage.mjs) : api.charge demande d'abord la partition et ses parties (PREPARE) ;
  - la génération écrit chaque ligne chantée dès qu'elle est finie : un onglet fermé puis rouvert reprend sans
    refaire les lignes déjà chantées (api.REPRISE) ;
  - retraits : MuseScore (.mscz : le site demande un export MusicXML) ; relecture et lecture IA (elles appellent
    `claude -p`, absent ici : elles restent éteintes) ;
  - scans (chantier 07, « scans sur le site ») : lus par homr seul dans la page (lecture.omr avec homr_lecteur, sans
    Audiveris). La lecture des scans (paquets Python et modèles de homr, 158 Mo) n'est chargée qu'au premier scan
    (_installe_scans) : le Worker télécharge les modèles avec leur progression, puis homr_lecteur est branché.
"""
import hashlib
import json
import re
import time
from pathlib import Path

import numpy as np

import api
from moteur import cession, chant, lecture, projet

RACINE = Path('/travail/projets')
LECTEUR_SCANS = None  # f(chemin, travail, progres, langues) -> (MusicXML, pages illisibles), comme lecture.omr
_OMR = [None]  # lecture.omr d'origine (homr seul une fois homr_lecteur installé)
SANS_SCANS = ("Partition scannée : la lecture des scans n'a pas pu être chargée dans ce navigateur ({cause}). "
              "Rechargez la page et réessayez, ou déposez un PDF exporté par un logiciel de musique, ou un fichier "
              "MusicXML.")
SANS_MUSESCORE = ("Fichier MuseScore : le site ne sait pas l'ouvrir. Dans MuseScore, exportez la partition en "
                  "MusicXML (Fichier > Exporter), puis déposez le fichier exporté.")


def _js():
    import js
    return js.chorusSite


def _attend(promesse):
    from pyodide.ffi import run_sync
    return run_sync(promesse)


def dort(s):
    """Attente qui rend la main aux autres tâches (time.sleep bloquerait tout le Worker)."""
    _attend(_js().attends(int(s * 1000)))


def cede():
    """Rend la main un instant (requêtes en attente, progression)."""
    _attend(_js().attends(0))


_SCAN = [False]  # la lecture d'un scan est en cours : de longs calculs d'un seul bloc (homr)
_GENERE = [False]  # génération : un MP3 encodé d'un seul bloc prend une seconde ou plus, la page doit pouvoir demander où elle en est


def _cede_moteur():
    """cede() pour moteur.cession : seulement dans un appel suspendable (tâche, requête) ; ailleurs, rien."""
    from pyodide.ffi import can_run_sync
    if can_run_sync():
        if _SCAN[0] or _GENERE[0]:
            _attend(_js().laissePasser(150))
        else:
            cede()


def tache(f):
    from pyodide.ffi import create_proxy
    _js().tache(create_proxy(f))


def prepare(ident):
    """Le projet ident et sa famille (parties) dans le système de fichiers de Pyodide (api.PREPARE). Pendant la lecture
    du projet (ou de la partition entière dont il est une partie), ils y sont déjà : la lecture n'est lancée que sur un
    projet chargé ou tout juste créé, et elle y écrit ses fichiers. La requête (sondage de progression…) n'attend alors
    pas le stockage, qui recopie pendant ce temps dans l'OPFS ce que la lecture écrit (jusqu'à 3 s d'attente)."""
    racine = re.sub(r'-p\d+$', '', str(ident))
    if ident in api.LECTURES or racine in api.LECTURES:
        return
    _attend(_js().assure(ident))


def taille(ident, *sous):
    return int(_attend(_js().taille(ident, *sous)))


def avant_generation(P):
    if _js().modeChant:
        return  # les lignes finies sont lues une à une au mixage (_lit_ligne)
    _attend(_js().chargeStems(P.id))


OPFS = 'chorus-projets'  # dossier des projets dans l'OPFS (navigateur/site/stockage.mjs, DOSSIER_OPFS)


def ligne_chantee(P, cle):
    """La ligne est-elle déjà chantée (api.estimation) ? stems/ reste dans l'OPFS hors d'une génération : on y regarde
    sans rien recopier (stockage.mjs garde tous les fichiers d'un projet dans OPFS/chorus-projets/<id>/)."""
    return (P.dir / 'stems' / f'{cle}.npy').exists() or _dans_stems(P.id, f'{cle}.npy')


def _dans_stems(ident, nom):
    import js

    async def cherche():
        try:
            h = await (await js.navigator.storage.getDirectory()).getDirectoryHandle(OPFS)
            h = await (await h.getDirectoryHandle(ident)).getDirectoryHandle('stems')
            await h.getFileHandle(nom)
            return True
        except Exception:  # noqa: BLE001 - absent (NotFoundError) : pas encore chantée
            return False
    return bool(_attend(cherche()))


# --- iPhone, iPad : un moteur neuf par étape -----------------------------------------------------------------------
# Une mémoire WebAssembly ne rétrécit jamais : la lecture des PDF, le calcul du chant puis le mixage s'y empilaient et
# iOS fermait la page (rapport 29). Là où la mémoire est comptée (peuDeMemoire), le chant se fait dans un Worker neuf
# sans la lecture des PDF (« mode chant »), et le mixage dans le même, une fois les modèles rendus. Tout passe par l'OPFS.
# Un seul Worker pour toutes les voix : Safari rend la mémoire d'un Worker arrêté avec retard, et la page est tombée 8 s
# après un remplacement entre deux voix, avec 460 Mo comptés dans le nouveau (iPhone 17, 2026-12-26).
SUITE = 'suite.txt'  # dans le projet : la génération continue dans le Worker suivant (page non tombée)


def _moteur_neuf():
    """Remplace ce Worker par un neuf en mode chant, qui reprendra les générations demandées. Ne revient pas."""
    while api.LECTURES:  # une lecture en cours finit d'abord : le mode chant ne sait pas lire
        dort(0.5)
    for ident in api._FILE_GENERATIONS:
        (projet.RACINE / ident / SUITE).write_text(str((projet.TRAVAUX.get(ident) or {}).get('debut') or time.time()))
    _attend(_js().renouvelle(True))


def _deja_chantee(P, f):
    return ligne_chantee(P, f.stem)


def _lit_ligne(P, f):
    """La ligne chantée, sans en garder une copie dans le système de fichiers de Pyodide (en mémoire lui aussi)."""
    _js().trace('mixage')
    return _lit_stem(P.id, f)


def _lit_stem(ident, f):
    _attend(_js().chargeStem(ident, f.name))
    x = np.load(f)
    _attend(_js().oublieStems(ident))
    return x


REPRISES = 'reprises.txt'  # dans le projet : générations relancées d'elles-mêmes depuis la dernière ligne finie


def reprend_generation(P):
    """Relancer de lui-même le chant coupé par la fermeture de la page (api.REPREND_GENERATION) ? Une fois au plus sans
    qu'une ligne de plus soit finie : si c'est le chant qui a fait tomber la page, elle retomberait à chaque ouverture et
    le site ne s'ouvrirait plus. Le compte part dans l'OPFS avant le premier calcul."""
    suite = P.dir / SUITE
    if suite.exists():
        debut = float(suite.read_text())  # celui de la demande : temps écoulé et restant de la page
        suite.unlink()
        return debut
    f = P.dir / REPRISES
    deja = int(f.read_text() or 0) if f.exists() else 0
    if deja >= 1:
        f.unlink(missing_ok=True)
        return False
    f.write_text(str(deja + 1))
    _js().synchronise()  # sans attendre : une autre requête passerait ici avant que la génération soit inscrite
    # page tombée et rouverte de suite : le temps écoulé compte depuis la demande, pas depuis la chute
    demande = P.etat.get('generation_demandee')
    return demande if _js().tombee and demande is not True else True


# --- génération : une ligne après l'autre, chacune écrite dès qu'elle est chantée ---------------------------------

_STEMS = [None]
PHRASE = 'phrase-'  # stems/phrase-<empreinte>.npy : phrases déjà chantées, le temps d'une génération sur iPhone


def _phrase(c, t):
    """La phrase c de la ligne t sur iPhone, (t0, son) : gardée dans l'OPFS dès qu'elle est chantée. Une voix suivante la
    reprend, et une page tombée ne perd que la phrase en cours."""
    f = _STEMS[0] / f'{PHRASE}{hashlib.sha1(repr(c).encode()).hexdigest()[:20]}.npy'
    ident = f.parent.parent.name
    if _dans_stems(ident, f.name):
        try:
            x = _lit_stem(ident, f)
            return (float(np.frombuffer(x[:2].tobytes(), np.float64)[0]), x[2:])
        except (ValueError, EOFError):  # page tombée pendant son écriture : rechantée
            pass
    t0, son = projet._rend_phrase((t['banque'], t['style'], t['notes'], t['gap'], t['p']))
    son = son.astype(np.float32)
    f.parent.mkdir(exist_ok=True)
    np.save(f, np.concatenate([np.frombuffer(np.float64(t0).tobytes(), np.float32), son]))  # t0 exact, puis le son
    _attend(_js().synchronise())
    _attend(_js().oublieStems(ident))
    return t0, son


class _Mp3Ensemble:
    """mixage.ENSEMBLE : MP3 encodés dans des Workers à part, plusieurs à la fois (mp3_lot.mjs), pendant que Python mélange le
    suivant ; même encodeur, mêmes octets. Pas sur iPhone (un Worker de plus par fichier en cours, mémoire comptée)."""
    def __init__(self, combien):
        self.combien, self.cours = combien, []

    def ajoute(self, chemin, etiquette, pcm, debit, ecrit):
        while len(self.cours) >= self.combien:
            self._recolte()
        import js
        # la promesse en échec rend None : le fichier est alors encodé ici
        self.cours.append((js.chorus.mp3Lot(np.ascontiguousarray(pcm), projet.mixage.SR, pcm.shape[1], debit), chemin, etiquette, pcm, debit, ecrit))

    def _recolte(self):
        promesse, chemin, etiquette, pcm, debit, ecrit = self.cours.pop(0)
        r = _attend(promesse)
        if r is None or not hasattr(r, 'to_bytes'):
            import js
            r = js.chorus.mp3(np.ascontiguousarray(pcm), projet.mixage.SR, pcm.shape[1], debit)
        chemin.write_bytes(etiquette + r.to_bytes())
        if ecrit:
            ecrit()

    def finit(self):
        while self.cours:
            self._recolte()

    def oublie(self):
        self.cours.clear()


class _AuMixage(BaseException):
    """iPhone : toutes les lignes sont chantées et gardées dans l'OPFS ; la génération repart de là, sans les modèles."""


def synthese_site(taches, tmap, progres=None, coeurs=None, arret=None):
    """projet.synthese sans processus : mêmes phrases (une phrase commune à deux lignes de même voix n'est rendue
    qu'une fois), mêmes banques (projet._rend_phrase), mais ligne par ligne, et chaque ligne finie est écrite dans
    stems/ (projet.generer ne les écrit qu'à la fin de toutes) pour la reprise après fermeture de l'onglet.
    Génération annulée : progres lève GenerationArretee à la fin de la phrase en cours ; les lignes finies restent."""
    rendus, out = {}, {}
    chant_seul = _js().modeChant
    # dernière ligne qui se sert de chaque phrase : ensuite, elle quitte la mémoire
    phrases = [chant.phrases_ligne(t['evts'], t['syl'], tmap, t['p']) for t in taches]
    derniere = {(t['banque'], t['style'], k): i for i, (t, phs) in enumerate(zip(taches, phrases)) for k, _, _ in phs}
    for i, (t, phs) in enumerate(zip(taches, phrases)):
        cles = [((t['banque'], t['style'], k), k) for k, _, _ in phs]
        if chant_seul:
            _js().chante(_STEMS[0].parent.name, t['nom'])
        for n, ((c, _), (k, gap, notes)) in enumerate(zip(cles, phs)):
            if c not in rendus and chant_seul:
                rendus[c] = _phrase(c, {**t, 'notes': notes, 'gap': gap})
            elif c not in rendus:
                t0, son = projet._rend_phrase((t['banque'], t['style'], notes, gap, t['p']))
                rendus[c] = t0, son.astype(np.float32)  # assemble le fait aussi ; en 64 bits, le double de place
            if progres:
                progres(t['nom'], (n + 1) / max(1, len(cles)))
            cede()
        if progres and not cles:
            progres(t['nom'], 1.0)
        audio = chant.assemble({k: rendus[c] for c, k in cles}, [k for _, k in cles], tmap)
        if _STEMS[0] is not None:
            _STEMS[0].mkdir(exist_ok=True)
            np.save(_STEMS[0] / f"{t['cle']}.npy", audio)
            (_STEMS[0].parent / REPRISES).unlink(missing_ok=True)
            _attend(_js().synchronise())
        for c in [c for c in rendus if derniere[c] <= i]:
            del rendus[c]
        if chant_seul:
            _attend(_js().oublieStems(_STEMS[0].parent.name))
            rendus.clear()  # les phrases communes se relisent dans l'OPFS
        else:
            out[t['nom']] = (t['cle'], audio)
        del audio
    if chant_seul:
        raise _AuMixage
    return out


def _generer_site(generer):
    def g(self):
        if _js().peuDeMemoire() and not _js().modeChant:
            _moteur_neuf()
        _STEMS[0] = self.dir / 'stems'
        _GENERE[0] = True
        if _js().modeChant:
            _js().chante(self.id, None)
        try:
            while True:
                try:
                    r = generer(self)
                    break
                except _AuMixage:  # lignes finies : la passe suivante les lit une à une et mixe
                    _attend(_js().libereModeles())
            # pistes faites : la page lance « chorus:pistes » (compteur anonyme du site public, nombre de MP3 seul)
            job = projet.TRAVAUX.get(self.id) or {}
            if job.get('etat') == 'fini':
                _js().finChant()
                _js().pistesFaites(sum(str(f).lower().endswith('.mp3') for f in job.get('fichiers') or []))
            return r
        finally:
            _STEMS[0] = None
            _GENERE[0] = False
            (self.dir / REPRISES).unlink(missing_ok=True)
            if _js().modeChant:
                _js().effacePhrases(self.id)
            _js().stemsFinis(self.id)
            _js().fermeMp3()
    return g


# --- lecture ----------------------------------------------------------------------------------------------------

def _progres_site(progres):
    def p(self, texte):
        progres(self, texte)
        cede()
    return p


def _garde_page():
    """Attend l'écriture dans l'OPFS de la page de scan qui vient d'être lue : homr occupe ensuite le Worker, et le
    minuteur de travail_site.mjs ne passerait qu'après (page perdue si l'onglet se ferme pendant la suivante)."""
    try:
        _attend(_js().synchronise())
    except Exception as e:  # noqa: BLE001 - stockage plein ou refusé : la lecture continue sans cette garde
        print('page lue non gardée :', e)


def _installe_scans(progres=None):
    """Premier scan : le Worker prépare homr (paquets Python, trois modèles téléchargés ou lus du cache, sessions
    d'onnxruntime-web en WASM ; progression dans la page), puis homr_lecteur est branché sur lecture : lecture.omr
    lit alors par homr seul."""
    global LECTEUR_SCANS
    import sys
    if progres:
        progres('Préparation de la lecture des scans (une seule fois)…')
    try:
        _attend(_js().installeHomr())
        for p in ('/travail/homr_paquets', '/travail/appli'):
            if p not in sys.path:
                sys.path.insert(0, p)
        from moteur import homr_lecteur
        homr_lecteur.installe(homr_lecteur.moteur_navigateur())
    except Exception as e:  # noqa: BLE001 - modèles introuvables, réseau coupé au premier scan…
        raise lecture.ErreurLecture(SANS_SCANS.format(cause=str(e).splitlines()[0][:200] if str(e) else
                                                      type(e).__name__)) from e
    LECTEUR_SCANS = _OMR[0]


def _omr_site(chemin, travail, progres=None, langues='fra+lat+eng', seconde=True):
    if LECTEUR_SCANS is None:
        _installe_scans(progres)
    _SCAN[0] = True
    try:
        return LECTEUR_SCANS(chemin, travail, progres, langues)
    finally:
        _SCAN[0] = False


def _qualite_telephone(init, defaut):
    """Sur un téléphone, méthode rapide (chant.PASSES_RAPIDES) tant que la personne n'a pas choisi la qualité elle-même, aussi pour
    les projets d'avant ('qualite_choisie', posé par l'interface)."""
    def regle(r):
        if r and r.get('qualite', 20) == 20 and not r.get('qualite_choisie'):
            r['qualite'] = chant.PASSES_RAPIDES
        return r

    def __init__(self, ident):
        init(self, ident)
        regle(self.etat.get('reglages'))

    def reglages_defaut(self):
        return regle(defaut(self))
    return __init__, reglages_defaut


def _musescore_site(src, out):
    # un projet ouvert depuis un fichier fait par l'appli locale apporte l'export MusicXML de MuseScore : il sert
    if not Path(out).exists():
        raise lecture.ErreurLecture(SANS_MUSESCORE)


def installe():
    """Branche api et le moteur sur le Worker (après synthese_web.installe et l'import du moteur)."""
    projet.RACINE = RACINE
    RACINE.mkdir(parents=True, exist_ok=True)
    api.TACHE, api.DORT, api.TAILLE, api.REPRISE = tache, dort, taille, True
    api.PREPARE, api.AVANT_GENERATION = prepare, avant_generation
    api.LIGNE_CHANTEE = ligne_chantee
    api.REPREND_GENERATION = reprend_generation
    if _js().modeChant:
        projet.DEJA_CHANTEE, projet.LIT_LIGNE = _deja_chantee, _lit_ligne
    api.FORMATS = {'.pdf', '.musicxml', '.xml', '.mxl', '.png', '.jpg', '.jpeg', '.tif', '.tiff'}
    api.FORMATS_TEXTE = 'PDF, MusicXML (.musicxml, .mxl) ou image de la partition (.png, .jpg, .tif)'
    api.FORMATS_CORRIGE = ('.musicxml', '.xml', '.mxl')
    api.CORRIGE_TEXTE = 'La version corrigée doit être un fichier MusicXML (.musicxml, .mxl), pas un fichier {ext}.'
    chant.RAPIDE = True
    if _js().telephone:
        projet.Projet.__init__, projet.Projet.reglages_defaut = _qualite_telephone(projet.Projet.__init__, projet.Projet.reglages_defaut)
    projet.synthese = synthese_site
    if not _js().peuDeMemoire() and int(_js().mp3Ensemble):
        projet.mixage.ENSEMBLE[0] = _Mp3Ensemble(int(_js().mp3Ensemble))
    projet.Projet.generer = _generer_site(projet.Projet.generer)
    projet.Projet._progres_lecture = _progres_site(projet.Projet._progres_lecture)
    # longues boucles du moteur (systèmes du lecteur vectoriel, images des pages, parties) : la main est rendue au
    # plus toutes les cession.PAS secondes, et les requêtes de la page passent pendant la lecture
    cession.installe(_cede_moteur)
    if _OMR[0] is None:
        _OMR[0] = lecture.omr
    lecture.omr = _omr_site
    lecture.REPREND_PAGES = True  # une lecture coupée reprend à la première page pas encore lue
    lecture.PAGE_GARDEE = _garde_page
    lecture.exporter_musescore = _musescore_site
    lecture.MUSESCORE = []


def reprend():
    """Au démarrage : relance les lectures et les générations coupées par la fermeture de l'onglet."""
    for d in sorted(RACINE.iterdir()):
        f = d / 'etat.json'
        if not f.exists():
            continue
        try:
            e = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        if e.get('parent'):
            continue
        if e.get('statut') == 'lecture' and e.get('lecture_demandee') is not None:
            api.appelle('GET', f'/api/projets/{d.name}')
        elif e.get('generation_demandee'):
            api.appelle('GET', f'/api/projets/{d.name}/travail')


def _octets(x):
    return x.to_bytes() if hasattr(x, 'to_bytes') else bytes(x)  # Uint8Array du Worker, ou bytes


def sert(methode, chemin, brut=None, nom=None, octets=None):
    """Une requête de la page : {statut, entetes, corps (bytes)}. brut : corps JSON en octets ; nom, octets : le
    fichier d'un envoi multipart (champ « fichier »)."""
    corps = None
    if brut is not None:
        try:
            corps = json.loads(_octets(brut))
        except ValueError:
            corps = api.SANS_CORPS
    fichier = (str(nom), _octets(octets)) if nom is not None and octets is not None else None
    r = api.appelle(str(methode), str(chemin), corps, fichier)
    try:
        corps = r.corps()
    except OSError:  # fichier disparu entre-temps
        r, corps = api.Reponse({'detail': 'Not Found'}, statut=404), b'{"detail":"Not Found"}'
    return {'statut': r.statut, 'entetes': r.entetes_http(), 'corps': corps}
