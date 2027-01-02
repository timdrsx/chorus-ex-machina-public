"""Les routes de Chorus ex machina, sans serveur web : un seul code pour l'appli locale et pour le site.

L'appli locale (serveur.py, FastAPI) et le site (Worker du navigateur, Pyodide : navigateur/site/) appellent tous les
deux `appelle(methode, chemin, corps, fichier)`, qui trouve la route dans ROUTES et rend une `Reponse` neutre
(JSON, octets ou fichier du projet, avec son code HTTP). Chacun la traduit ensuite pour son monde : réponse FastAPI
d'un côté, message au Service Worker de la page de l'autre.

Ce qui diffère entre les deux mondes passe par quelques crochets, que le Worker remplace (navigateur/py/site_web.py) :
  - TACHE(f) : lance un calcul long (lecture, chant) en arrière-plan ; un fil ici, une tâche coopérative de Pyodide
    dans le Worker ;
  - DORT(s) : attente qui laisse tourner les autres tâches (time.sleep ici) ;
  - TAILLE(ident, *sous) : place prise par un projet, ou par ces seuls sous-dossiers (dossier sur le disque ici, OPFS
    dans le navigateur) ;
  - PREPARE(ident) : rend le projet (et sa famille : partition entière, parties) lisible sur le disque de Python
    (dans le navigateur, recopie depuis l'OPFS) ;
  - AVANT_GENERATION(P) : prépare ce que la génération relit (les lignes déjà chantées, gardées hors mémoire dans le
    navigateur) ;
  - REPRISE : dans le site, une lecture ou une génération coupée (onglet fermé) reprend à la réouverture au lieu
    d'être signalée « interrompue » ;
  - FORMATS : le site ne lit pas les fichiers MuseScore (.mscz : il demande un export MusicXML).
"""
import io
import json
import re
import shutil
import threading
import time
import traceback
import zipfile
from functools import lru_cache
from pathlib import Path

from moteur import cession, chant, edition, garde, lecture, mixage, projet
from moteur.projet import Projet, TRAVAUX

FORMATS = {'.pdf', '.mscz', '.mscx', '.musicxml', '.xml', '.mxl', '.png', '.jpg', '.jpeg', '.tif', '.tiff'}
FORMATS_TEXTE = ('PDF, MuseScore (.mscz), MusicXML (.musicxml, .mxl) ou image de la partition '
                 '(.png, .jpg, .tif)')
FORMATS_CORRIGE = ('.musicxml', '.xml', '.mxl', '.mscz')
CORRIGE_TEXTE = ('La version corrigée doit être un fichier MusicXML (.musicxml, .mxl) ou MuseScore (.mscz), pas un '
                 'fichier {ext}.')
EXTENSION_PROJET = '.chorus'

_verrou_apercu = threading.Lock()
_verrou_lecture = threading.Lock()  # une lecture à la fois : une reconnaissance optique prend plus d'un Go
LECTURES = {}  # id -> début de la lecture en cours dans ce processus
_LUES = {}  # id -> Projet que lit une tâche de lance_lecture (la suppression l'arrête)
_FILE_GENERATIONS = []  # ids, dans l'ordre des demandes : la première est chantée, les autres attendent leur tour
_verrou_suivi = threading.Lock()  # vérifier puis inscrire dans LECTURES d'un seul geste
EN_LECTURE = "La partition est déjà en cours de lecture : attendez qu'elle soit terminée."
IMPREVU = "un cas imprévu s'est produit. Réessayez ; si cela recommence, relancez l'appli."
INTERROMPUE = ("La lecture a été interrompue (l'appli a été fermée ou relancée pendant la lecture). "
               "Déposez à nouveau la partition.")
INSTRUMENTS = ("S'il s'agit d'une partition pour piano ou orgue seul, il n'y a pas de voix à chanter : déposez "
               "plutôt la partition de chœur.")
INCOMPLETE = "La demande envoyée à l'appli est incomplète. Rechargez la page (F5) et réessayez."


def _fil(f):
    threading.Thread(target=f, daemon=True).start()


TACHE = _fil
DORT = time.sleep
REPRISE = False
REPREND_GENERATION = lambda P: True  # site : faux si la génération coupée a sans doute fait tomber la page (site_web)
COUPEE = ("La page s'est fermée pendant le chant, sans doute parce que cet appareil manquait de mémoire. Les voix déjà "
          "terminées sont gardées : relancez la génération pour continuer. Chanter une seule voix demande moins de mémoire.")


def _taille_dossier(ident, *sous):
    d = projet.RACINE / ident
    return sum(f.stat().st_size for x in ([d / s for s in sous] or [d]) if x.exists()
               for f in x.rglob('*') if f.is_file())


TAILLE = _taille_dossier
AVANT_GENERATION = lambda P: None  # noqa: E731
PREPARE = lambda ident: None  # noqa: E731 - site : recopie la partition et ses parties depuis l'OPFS


# --- réponses -----------------------------------------------------------------------------------------------------

class Erreur(Exception):
    """Refus d'une route : code HTTP et message pour le choriste (même interface que HTTPException de FastAPI)."""

    def __init__(self, status_code, detail=None):
        super().__init__(detail)
        self.status_code, self.detail = status_code, detail


class Reponse:
    """Réponse d'une route : json (objet), octets (bytes) ou chemin (fichier du projet), avec son type et, pour un
    fichier à télécharger, son nom."""

    def __init__(self, json=None, octets=None, chemin=None, type=None, nom=None, statut=200, entetes=None):
        self.json, self.octets, self.chemin, self.type, self.nom = json, octets, chemin, type, nom
        self.statut, self.entetes = statut, entetes or {}

    def entetes_http(self):
        """Type et nom de téléchargement comme les met Starlette (FileResponse, Response) : pour le Worker du site."""
        import mimetypes
        h = dict(self.entetes)
        if self.chemin is not None or self.octets is not None:
            t = self.type or (mimetypes.guess_type(self.nom or str(self.chemin))[0] if self.chemin is not None
                              else None) or ('text/plain' if self.chemin is not None else 'application/octet-stream')
            h['content-type'] = t + ('; charset=utf-8' if t.startswith('text/') else '')
        else:
            h['content-type'] = 'application/json'
        if self.nom:
            h['content-disposition'] = disposition(self.nom)
        return h

    def corps(self):
        """Le corps en octets (JSON compact, comme Starlette)."""
        if self.chemin is not None:
            return Path(self.chemin).read_bytes()
        if self.octets is not None:
            return self.octets
        return json.dumps(self.json, default=projet._json, ensure_ascii=False, allow_nan=False,
                          separators=(',', ':')).encode('utf-8')


def disposition(nom):
    """En-tête Content-Disposition d'un téléchargement, écrit comme Starlette."""
    from urllib.parse import quote
    q = quote(nom)
    return f"attachment; filename*=utf-8''{q}" if q != nom else f'attachment; filename="{nom}"'


def en_json(x):
    """x en types JSON (Fraction, ensembles, nombres NumPy convertis comme dans etat.json)."""
    return json.loads(json.dumps(x, default=projet._json, ensure_ascii=False))


def fichier(chemin, type=None, nom=None, entetes=None):
    return Reponse(chemin=Path(chemin), type=type, nom=nom, entetes=entetes)


# --- projets ------------------------------------------------------------------------------------------------------

def charge(ident, essais=20):
    # etat.json est réécrit à chaque étape de la lecture : une lecture tombée au milieu d'une écriture le trouve
    # vide ou coupé (JSONDecodeError) ; on relit un peu plus tard plutôt que de répondre par une erreur
    PREPARE(ident)
    for k in range(essais):
        try:
            P = Projet(ident)
            if _supprimee(P):
                break
            return P
        except KeyError:
            break
        except (ValueError, OSError):
            if k + 1 < essais:
                DORT(0.05)
    else:
        raise Erreur(500, "Le dossier de cette partition est abîmé : déposez la partition à nouveau.")
    raise Erreur(404, "Cette partition n'existe plus : elle a peut-être été supprimée. "
                      "Retournez à l'accueil pour la déposer à nouveau.")


def _supprimee(P):
    """Partition (ou partie d'une partition) supprimée pendant sa lecture. Si l'appli a été fermée avant la fin de
    l'arrêt, ses fichiers sont encore là : ils sont effacés maintenant, et la lecture ne repart pas."""
    racine = P.etat.get('parent') or P.id
    if racine in _LUES:
        return bool(_LUES[racine].etat.get('supprimee'))
    if not P.etat.get('supprimee'):
        return False
    _efface(P.id)
    return True


def _efface(ident):
    """Efface la partition et ses parties (<id>-p<k>) ; vrai s'il n'en reste rien."""
    dossiers = [d for d in projet.RACINE.glob('*-p*') if re.fullmatch(re.escape(ident) + r'-p\d+', d.name)]
    for d in [*dossiers, projet.RACINE / ident]:
        shutil.rmtree(d, ignore_errors=True)
    return not (projet.RACINE / ident).exists()


def charge_lu(ident):
    """Projet dont la partition est lue (les vues de l'étape 2 et la suite en ont besoin)."""
    P = charge(ident)
    statut = P.etat.get('statut')
    if statut == 'lecture':
        raise Erreur(409, "La partition est encore en cours de lecture : attendez qu'elle soit terminée.")
    if statut != 'pret':
        raise Erreur(409, "Cette partition n'a pas pu être lue : déposez-la à nouveau, ou déposez une autre "
                          "version (MusicXML, PDF).")
    return P


def _prend_verrou(verrou, verifie=lambda: None):
    # par petites attentes plutôt qu'en bloquant : dans le Worker du navigateur, une attente bloquante figerait la
    # seule tâche qui pourrait rendre le verrou
    while not verrou.acquire(blocking=False):
        verifie()
        DORT(0.2)


_LUE = [None]  # titre de la partition qui tient _verrou_lecture


def lance_lecture(P, preparation=None, **kw):
    """Lit la partition dans une tâche à part ; les lectures passent l'une après l'autre, et jamais deux à la fois
    sur le même projet (409). preparation : ce qu'il faut changer dans le projet avant, une fois la place réservée.
    kw : arguments de Projet.lire (corrige, parties_seules), notés dans l'état pour une reprise (REPRISE)."""
    def tache():
        try:
            if not _verrou_lecture.acquire(blocking=False):
                P.etat['progres'] = (f'En attente : la lecture de « {_LUE[0]} » doit finir d\'abord…' if _LUE[0] else
                                     'En attente : une autre partition est en cours de lecture…')
                P.sauve()
                _prend_verrou(_verrou_lecture, P.verifie_arret)
            _LUE[0], cession.ARRET[0] = P.etat.get('titre'), P.verifie_arret
            try:
                P.verifie_arret()
                if kw.get('ouvert'):
                    lit_ouvert(P, kw.get('corrige'))
                else:
                    P.lire(**kw)
                if REPRISE and P.etat.pop('lecture_demandee', None) is not None:
                    P.sauve()
            finally:
                _LUE[0] = cession.ARRET[0] = None
                _verrou_lecture.release()
        except cession.LectureArretee:
            pass
        finally:
            with _verrou_suivi:
                if P.etat.get('supprimee'):  # avant de quitter LECTURES : rien ne relance la lecture entre-temps
                    _efface(P.id)
                _LUES.pop(P.id, None)
                LECTURES.pop(P.id, None)
    with _verrou_suivi:
        if P.id in LECTURES:
            raise Erreur(409, EN_LECTURE)
        _LUES[P.id] = P
        LECTURES[P.id] = time.time()  # avant d'écrire « lecture » : le suivi ne la croit jamais interrompue
    try:
        if preparation:
            preparation()
        P.etat['statut'] = 'lecture'
        if REPRISE:
            P.etat['lecture_demandee'] = {k: (Path(v).name if k == 'corrige' and v else v) for k, v in kw.items()}
        P.sauve()
        TACHE(tache)
    except BaseException:
        _LUES.pop(P.id, None)
        LECTURES.pop(P.id, None)  # rien n'a démarré : sinon l'interface attendrait une lecture fantôme
        raise


def _ou_none(ident):
    try:
        return charge(ident)
    except Erreur:
        return None


def _reprend_lecture(P):
    """Site : relance la lecture coupée par la fermeture de l'onglet, avec ses arguments d'origine."""
    kw = dict(P.etat.get('lecture_demandee') or {})
    if kw.get('corrige'):
        kw['corrige'] = P.dir / kw['corrige']
    P.etat['progres'] = 'Reprise de la lecture…'  # pas l'étape d'avant la coupure : tout semblerait recommencer
    try:
        lance_lecture(P, **kw)
    except Erreur:
        pass  # une autre requête vient de la relancer


def relit_si_besoin(P):
    """Relecture après des corrections faites dans l'appli (Projet.relire_si_besoin, dans la requête).

    Elle compte comme une lecture : inscrite dans LECTURES, jamais en même temps qu'une autre lecture du même projet.
    Un second sondage arrivé pendant ce temps attend la fin au lieu de relire une deuxième fois. Elle ne prend pas le
    verrou global des lectures : elle ne relit qu'un MusicXML (léger), et attendre la fin d'une reconnaissance
    optique d'une autre partition figerait la page plusieurs minutes."""
    if not (P.etat.get('a_relire') and (P.dir / 'edition.musicxml').exists()):
        return P
    with _verrou_suivi:
        libre = P.id not in LECTURES
        if libre:
            LECTURES[P.id] = time.time()
    if libre:
        try:
            # relu une fois la place prise : une relecture finie entre-temps a déjà remis « à relire » à faux
            P = charge(P.id)
            P.relire_si_besoin()
        finally:
            LECTURES.pop(P.id, None)
        return P
    if P.etat.get('statut') != 'lecture':  # une autre relecture tourne : on attend son résultat
        t = time.time()
        while P.id in LECTURES and time.time() - t < 120:
            DORT(0.1)
        P = charge(P.id)
    P.etat['a_relire'] = False  # en mémoire seulement : P.resume() ne relance pas une seconde relecture
    return P


def examine(fichier, formats, refus):
    """(nom, contenu) d'un fichier envoyé, examiné par les garde-fous ; Erreur au message clair sinon.
    fichier : (nom donné par le navigateur, octets lus, au plus garde.TAILLE_MAX + 1)."""
    if not fichier:
        raise Erreur(422, INCOMPLETE)
    nom, data = fichier
    nom = re.split(r'[\\/]', nom or '')[-1]
    ext = Path(nom).suffix.lower()
    if ext not in formats:
        raise Erreur(400, refus.format(ext=f'« {ext} »' if ext else 'sans extension'))
    try:
        garde.examine(nom, data)
    except garde.FichierRefuse as e:
        raise Erreur(413 if len(data) > garde.TAILLE_MAX else 400, str(e))
    return nom, data


@lru_cache(maxsize=2)
def banque(ident, style):
    return chant.Banque(ident, style)


def touche_piano(hauteur):
    """Une touche du piano des pistes (note MIDI), pour les écoutes de l'éditeur."""
    if not 21 <= hauteur <= 108:
        raise Erreur(404, "Cette note n'existe pas sur un piano.")
    return Reponse(octets=mixage.touche_wav(hauteur), type='audio/wav', entetes={'cache-control': 'max-age=86400'})


def voix():
    return chant.banques()


def projets():
    out = []
    for d in sorted(projet.RACINE.iterdir(), key=lambda d: -d.stat().st_mtime):
        if (d / 'etat.json').exists():
            try:  # un dossier abîmé ne doit pas cacher les autres
                e = charge(d.name, essais=2).etat  # pas une seconde d'attente par dossier abîmé
            except Erreur:
                continue
            out.append({k: e.get(k) for k in ('id', 'titre', 'fichier', 'cree', 'statut', 'parent')})
    return out


def depose(fichier):
    nom, data = examine(fichier, FORMATS, "Ce type de fichier ({ext}) n'est pas une partition que l'appli sait "
                                          f'lire. Formats acceptés : {FORMATS_TEXTE}.')
    P = _deja_en_lecture(nom, data) if REPRISE else None
    if P is not None:
        return {'id': P.id}
    P = Projet.creer(nom, data)
    lance_lecture(P)
    return {'id': P.id}


def _deja_en_lecture(nom, data):
    """Site : le projet de ce même fichier, en cours de lecture. Une lecture coupée repart seule à l'ouverture du site ;
    redéposer le fichier rouvre cette lecture au lieu d'en mettre une seconde en attente derrière elle."""
    for ident in list(LECTURES):
        P = _ou_none(ident)
        if P is None or P.etat.get('parent') or P.etat.get('ext') != Path(nom).suffix.lower():
            continue
        try:
            if P.source.stat().st_size == len(data) and P.source.read_bytes() == bytes(data):
                return P
        except OSError:
            continue
    return None


def nature(fichier):
    """Ce que l'interface doit savoir d'un fichier avant de l'envoyer pour de bon (le site annonce un scan : qualité,
    durée, téléchargement) : {'scan': vrai si la partition passera par la reconnaissance optique, 'pages'}. Un PDF
    est un scan quand la moitié de ses pages au moins sont des images (garde.examine, même critère que
    nettoyage.est_scan) ; la lecture exacte est tout de même essayée d'abord. Mêmes refus que le dépôt."""
    nom, data = examine(fichier, FORMATS, "Ce type de fichier ({ext}) n'est pas une partition que l'appli sait "
                                          f'lire. Formats acceptés : {FORMATS_TEXTE}.')
    ext = Path(nom).suffix.lower()
    if ext in lecture.IMAGES:
        return {'scan': True, 'pages': 1}
    if ext == '.pdf':
        r = garde.examine(nom, data)
        return {'scan': 2 * r.get('scans', 0) >= r.get('pages', 1), 'pages': r.get('pages', 1)}
    return {'scan': False, 'pages': None}


def resume(ident):
    # relevé AVANT de lire l'état : une lecture qui finit entre les deux a déjà écrit son état final (son dernier
    # sauve() précède sa sortie de LECTURES), on ne le prend donc jamais pour une lecture interrompue
    en_cours = ident in LECTURES
    P = charge(ident)
    # une partie (Kyrie d'une messe…) est lue pendant la lecture de la partition entière, dans le même fil
    parent = P.etat.get('parent')
    en_cours = en_cours or (parent is not None and parent in LECTURES)
    if P.etat.get('statut') == 'lecture' and not en_cours and ident not in LECTURES \
            and not (parent is not None and parent in LECTURES):
        Q = P if not parent else _ou_none(parent)
        if REPRISE and Q is not None and Q.etat.get('statut') == 'lecture':
            _reprend_lecture(Q)  # une partie : c'est la lecture de la partition entière qui reprend
        else:
            P.etat.update(statut='erreur', erreur=INTERROMPUE)
            P.etat.pop('progres', None)
            P.sauve()
    e = relit_si_besoin(P).resume()
    debut = LECTURES.get(ident)  # get : la lecture peut finir à tout instant
    if e.get('statut') == 'lecture' and debut:
        e['lecture_depuis'] = round(time.time() - debut)
    if e.get('statut') == 'erreur':
        e['erreur'], e['erreur_detail'] = garde.pour_choriste(e.get('erreur'))
    if e.get('statut') == 'pret' and e.get('lignes') and not any(L['syllabes'] for L in e['lignes'].values()):
        # aucune parole : souvent une partition instrumentale déposée par erreur
        deja = any('parole' in a['texte'].lower() for a in e.get('alertes', []))
        texte = INSTRUMENTS if deja else f'Aucune parole dans cette partition : les pistes seront chantées sans ' \
                                         f'paroles. {INSTRUMENTS}'
        e['alertes'] = [{'mesure': None, 'portee': None, 'texte': texte}] + e.get('alertes', [])
    return en_json(e)


def _occupe(P):
    return any(x in LECTURES or TRAVAUX.get(x, {}).get('etat') == 'en cours'
               for x in [P.id, P.etat.get('parent')] + [E.id for E in P.enfants()])


def supprime(ident):
    """Efface la partition, ses parties, ses corrections et ses pistes. Pendant sa lecture (ou en attente de lecture),
    elle disparaît tout de suite ; la lecture s'arrête à son prochain pas et efface alors les fichiers."""
    P = charge(ident)
    with _verrou_suivi:
        lue = _LUES.get(P.id)
        if lue is not None:
            lue.etat['supprimee'] = True
            try:
                lue.sauve()  # gardé : appli fermée avant la fin de l'arrêt, la lecture ne repart pas
            except (OSError, RuntimeError):
                pass  # la lecture écrit au même instant : son prochain pas l'arrête
            return {'ok': True}
    enfants = P.enfants()  # les parties (messe…) partent avec la partition entière
    if _occupe(P):
        raise Erreur(409, 'Un calcul est en cours sur cette partition : attendez la fin avant de la supprimer.')
    try:
        for E in enfants:
            shutil.rmtree(E.dir)
        shutil.rmtree(P.dir)
    except OSError:
        raise Erreur(409, "Cette partition n'a pas pu être supprimée entièrement (un fichier est encore "
                          "ouvert ailleurs, par exemple une piste en lecture). Réessayez dans un instant.")
    return {'ok': True}


def corrige(ident, fichier):
    P = charge(ident)
    nom, data = examine(fichier, FORMATS_CORRIGE, CORRIGE_TEXTE)
    f = P.dir / f'corrige{Path(nom).suffix.lower()}'

    def remplace():
        f.write_bytes(data)
        (P.dir / 'edition.musicxml').unlink(missing_ok=True)  # la version envoyée remplace les corrections d'ici
    lance_lecture(P, remplace, corrige=f)
    return {'ok': True}


def structure(ident, structure):
    P = charge_lu(ident)
    if not any(s.get('chante') for s in structure):
        raise Erreur(400, 'Choisissez « Chantée » pour au moins une portée : sinon il n\'y a aucune piste à faire.')
    P = relit_si_besoin(P)
    try:
        P.maj_structure(structure)
    except ValueError as e:
        raise Erreur(400, str(e))
    return en_json(P.resume())


def decoupe(ident, liste):
    """Découpage en parties choisi à la main : [{'nom', 'debut' (numéro de mesure)}] ; une seule partie ou aucune =
    partition d'un seul tenant. Les projets des parties sont refaits dans une tâche à part (comme une lecture)."""
    P = charge_lu(ident)
    if P.etat.get('parent'):
        raise Erreur(400, 'Le découpage se fait sur la partition entière, pas dans une de ses parties.')
    if any(TRAVAUX.get(E.id, {}).get('etat') == 'en cours' for E in P.enfants()):
        raise Erreur(409, 'Des pistes sont en cours de calcul pour une partie : attendez la fin.')
    try:
        P.decoupe_main(liste)
    except ValueError as e:
        raise Erreur(400, str(e))
    lance_lecture(P, parties_seules=True)
    return {'ok': True}


def enchainer(ident, req):
    """Forme des couplets superposés (relecture de la partition) : {'n': k} enchaîne toute la pièce k fois (1 : une
    seule fois) ; {'forme': 'passage'} chante le passage à couplets une fois par couplet (module couplets).
    {'contrechants': 'tour' ou 'ensemble'} : contrechants numérotés chantés tour à tour ou tous à la fois."""
    P = charge(ident)
    if req.get('contrechants') in ('tour', 'ensemble'):
        lance_lecture(P, lambda: P.etat.update(contrechants=req['contrechants']))
        return {'ok': True}
    if req.get('forme') == 'passage':
        lance_lecture(P, lambda: P.etat.update(enchainer=1, forme_couplets='passage'))
        return {'ok': True}
    n = max(1, min(int(req.get('n', 1)), 12))
    lance_lecture(P, lambda: P.etat.update(enchainer=n, **({'forme_couplets': 'une'} if n == 1 else {})))
    return {'ok': True}


# --- correction de la partition lue -------------------------------------------------

def edition_xml(ident):
    P = charge_lu(ident)
    E = P.edition()
    return fichier(E.fichier, 'application/vnd.recordare.musicxml+xml', f"{P.etat['titre']} - lu.musicxml",
                   {'Cache-Control': 'no-store'})


def edition_index(ident):
    return en_json(charge_lu(ident).edition().index())


def edition_places(ident):
    """Place de chaque mesure sur les pages du scan (extrait montré à côté d'une mesure douteuse)."""
    return en_json({str(k): v for k, v in charge_lu(ident).edition().places().items()})


def reperes_tempo(ident):
    """En-tête de l'original, place des mesures et indications écrites, montrés à côté du réglage du tempo."""
    return en_json(relit_si_besoin(charge_lu(ident)).reperes_tempo())


def edition_op(ident, req):
    P = charge_lu(ident)
    op, cible = req.pop('op', None), req.pop('id', None)
    if not isinstance(cible, str) or not cible:
        raise Erreur(400, "Choisissez d'abord une note ou une mesure dans la partition lue, puis la correction à faire.")
    if not isinstance(op, str) or not hasattr(edition.Edition, f'op_{op}'):
        raise Erreur(400, "Cette correction n'existe pas. Rechargez la page (F5) et choisissez-la dans la palette.")
    try:
        E, res = P.edite(op, cible, **req)
    except edition.ErreurEdition as e:
        raise Erreur(400, str(e))
    except (TypeError, ValueError, KeyError, IndexError, AttributeError) as e:
        # réglage inattendu ou élément introuvable : Edition.applique a déjà remis la partition comme avant
        traceback.print_exception(e)
        raise Erreur(400, "Cette correction n'a pas pu être appliquée à cet endroit : la partition n'a pas "
                          "changé. Sélectionnez à nouveau la note ou la mesure, puis réessayez.")
    return en_json({'resultat': res, **E.index()})


def edition_annule(ident):
    P = charge(ident)
    try:
        return en_json(P.annule_edition().index())
    except edition.ErreurEdition as e:
        raise Erreur(400, str(e))


def edition_retablit(ident):
    P = charge(ident)
    try:
        return en_json(P.retablit_edition().index())
    except edition.ErreurEdition as e:
        raise Erreur(400, str(e))


def relire(ident):
    P = relit_si_besoin(charge_lu(ident))
    return en_json(P.resume())


def reglages(ident, r):
    P = charge_lu(ident)
    if 'titre' in r:
        P.etat['titre'] = str(r.pop('titre')).strip() or P.etat['titre']
    P.maj_reglages(r)
    return en_json(P.etat['reglages'])


def controle(ident):
    P = charge_lu(ident)
    return fichier(P.controle_a_jour(), 'application/vnd.recordare.musicxml+xml',
                   f"{P.etat['titre']} - controle.musicxml")


# types des partitions rendues telles quelles : fixés ici, car la table des types du système varie (sous Windows,
# .musicxml est « application/octet-stream » ou « text/xml » selon les logiciels installés ; Pyodide ne le connaît pas)
TYPES_PARTITION = {'.musicxml': 'application/vnd.recordare.musicxml+xml', '.xml': 'application/vnd.recordare.musicxml+xml',
                   '.mxl': 'application/vnd.recordare.musicxml', '.pdf': 'application/pdf',
                   '.mscz': 'application/octet-stream', '.png': 'image/png', '.jpg': 'image/jpeg',
                   '.jpeg': 'image/jpeg', '.tif': 'image/tiff', '.tiff': 'image/tiff'}


TYPES_PISTE = {'.mp3': 'audio/mpeg', '.zip': 'application/zip', '.wav': 'audio/wav'}


def original(ident):
    P = charge(ident)
    for f in (P.dir / 'corrige.musicxml', P.dir / 'corrige.mxl', P.dir / 'export_musescore.musicxml', P.source):
        if f.exists():
            nom = P.etat['fichier'] if f == P.source else f.name
            return fichier(f, TYPES_PARTITION.get(Path(nom).suffix.lower()), nom=nom)
    raise Erreur(404, 'Not Found')


def page(ident, n):
    f = charge(ident).dir / 'pages' / f'{n}.png'
    if not f.exists():
        raise Erreur(404, 'Not Found')
    return fichier(f, 'image/png')


def lignes(ident):
    """Lignes en secondes (tempo réglé), pour l'écoute de contrôle dans le navigateur."""
    P = charge_lu(ident)
    tm = P.carte(1.0, 0)
    out = {}
    for nom, L in P.lignes().items():
        out[nom] = [[round(tm(e['t']), 3), round(tm(e['t'] + e['dur']), 3), e['pitch'], e.get('texte', '')]
                    for e in L['evts'] if e['pitch'] is not None]
    mes = [round(tm(m['debut']), 3) for m in P.partition['mesures']]
    return en_json({'lignes': out, 'mesures': mes, 'duree': round(tm.total, 3)})


def prononciation(ident):
    return en_json(charge_lu(ident).prononciation())


def apercu(ident, req):
    P = charge_lu(ident)
    if req.get('ligne') not in P.lignes():
        raise Erreur(404, f"Piste inconnue : {req.get('ligne')}")
    _prend_verrou(_verrou_apercu)
    try:
        wav = P.apercu(req['ligne'], int(req.get('m1', 1)), int(req.get('m2', 8)), banque)
    finally:
        _verrou_apercu.release()
    return Reponse(octets=wav, type='audio/wav')


def generer(ident):
    P = charge_lu(ident)
    if TRAVAUX.get(ident, {}).get('etat') == 'en cours':
        raise Erreur(409, 'Les pistes sont déjà en cours de génération : attendez la fin.')
    if not P.lignes():
        raise Erreur(400, "Aucune piste à générer : à l'étape 2, cochez au moins une portée à chanter.")
    _lance_generation(P)
    return {'ok': True}


def _lance_generation(P, debut=None):
    # inscrite tout de suite, avant toute attente : un sondage arrivé avant le début de la tâche la voit, et une
    # seconde demande (ou la reprise d'une génération coupée) est refusée au lieu d'en lancer une autre
    debut = debut or time.time()  # reprise de suite (site) : l'heure de la demande
    TRAVAUX[P.id] = {'etat': 'en cours', 'debut': debut, 'message': 'Préparation…', 'lignes': {},
                     'fichiers': []}
    try:
        AVANT_GENERATION(P)
        if REPRISE:
            P.etat['generation_demandee'] = debut
            P.sauve()
    except BaseException:
        TRAVAUX.pop(P.id, None)
        raise

    def tache():
        try:
            if _attend_son_tour(P.id):
                # relue : partition ou réglages ont pu changer pendant l'attente
                (relit_si_besoin(charge_lu(P.id)) if TRAVAUX[P.id].get('attendu') else P).generer()
        except Erreur as e:
            TRAVAUX[P.id].update(etat='erreur', message=str(e.detail))
        finally:
            _FILE_GENERATIONS.remove(P.id)
        if REPRISE:
            Q = Projet(P.id)  # generer() a pu réécrire l'état (dernière génération)
            Q.etat.pop('generation_demandee', None)
            Q.sauve()
    _FILE_GENERATIONS.append(P.id)
    try:
        TACHE(tache)
    except BaseException:
        _FILE_GENERATIONS.remove(P.id)
        TRAVAUX.pop(P.id, None)
        raise


def _attend_son_tour(ident):
    """Une génération à la fois : sur le site, deux chants ensemble échouaient tous les deux (un seul moteur de calcul
    dans la page) ; dans l'appli, chacun demande plusieurs Go. Faux si elle est annulée pendant l'attente."""
    job = TRAVAUX[ident]
    while _FILE_GENERATIONS[0] != ident:
        P = _ou_none(_FILE_GENERATIONS[0])
        job.update(attente=True, attendu=True, message='En attente : la génération de '
                   + (f"« {P.etat.get('titre')} »" if P else "l'autre partition") + " doit finir d'abord.")
        if job.get('annule'):
            job.update(etat='annule', attente=False)
            return False
        DORT(0.5)
    job['attente'] = False
    return True


def annule_generation(ident):
    """Arrête la génération en cours : tout de suite dans l'appli, à la fin de la phrase en cours sur le site. Elle ne
    repart pas à l'ouverture suivante du site."""
    P = charge(ident)
    j = TRAVAUX.get(ident)
    if j is None or j.get('etat') != 'en cours':
        raise Erreur(409, "Aucune génération n'est en cours : elle vient peut-être de finir.")
    j['annule'] = True
    if P.etat.pop('generation_demandee', None) is not None:
        P.sauve()
    return {'ok': True}


def travail(ident):
    P = charge(ident)
    j = TRAVAUX.get(ident)
    if j is not None and j.get('etat') == 'annule':  # comme si elle n'avait pas été lancée
        g = P.etat.get('derniere_generation')
        return {'etat': 'fini' if g else 'aucun', **(g or {})}
    if j is None and REPRISE and P.etat.get('generation_demandee') and P.etat.get('statut') == 'pret':
        debut = REPREND_GENERATION(P)
        if debut:
            # génération coupée (onglet fermé) : les lignes déjà chantées ne sont pas refaites
            _lance_generation(P, None if debut is True else debut)
        else:  # relancée d'elle-même, elle ferait retomber la page à chaque ouverture, sans qu'on puisse l'arrêter
            P.etat.pop('generation_demandee', None)
            P.sauve()
            TRAVAUX[ident] = {'etat': 'erreur', 'coupee': True, 'debut': time.time(), 'message': COUPEE, 'lignes': {},
                              'fichiers': []}
        j = TRAVAUX.get(ident)
    if j is None:
        g = P.etat.get('derniere_generation')
        return {'etat': 'fini' if g else 'aucun', **(g or {})}
    if j.get('etat') == 'erreur' and not j.get('coupee'):
        message, detail = garde.pour_choriste(j.get('message'), 'La génération', garde.GENERATION)
        return en_json({**j, 'message': message, 'detail': detail})
    return en_json(j)


def travaux():
    """Générations lancées depuis l'ouverture de l'appli, pour la page d'accueil : {id: {etat, fait (0 à 1), annule, attente}}.
    Tout est en mémoire : aucun projet n'est chargé (sur le site, il faudrait les recopier depuis l'OPFS)."""
    out = {}
    for ident, j in list(TRAVAUX.items()):
        if j.get('etat') in ('en cours', 'fini', 'erreur'):
            faits = list(j.get('lignes', {}).values())
            out[ident] = {'etat': j['etat'], 'fait': round(sum(faits) / len(faits), 3) if faits else 0,
                          'annule': bool(j.get('annule')), 'attente': bool(j.get('attente'))}
    return en_json(out)


def _ligne_chantee(P, cle):
    return (P.dir / 'stems' / f'{cle}.npy').exists()


LIGNE_CHANTEE = _ligne_chantee  # site : la ligne est-elle déjà dans l'OPFS (stems/ n'est pas gardé en mémoire)


def estimation(ident):
    """Ce que coûtera la génération des pistes avec les réglages actuels (chantier 07b) : lignes et phrases à
    chanter (celles déjà chantées avec les mêmes réglages sont reprises et ne comptent pas), notes, secondes
    chantées, durée de la musique et fichiers à mixer. La page en tire une durée selon son moteur (site : WebGPU
    ou WASM, coefficients étalonnés dans navigateur/site/api.js) ; les mêmes phrases que projet.generer, une
    phrase commune à deux lignes de même voix comptée une fois.
    En plus (bêta du 2026-12-10, réglage 'seulement') : 'toutes', les mêmes comptes si toutes les lignes sont
    chantées, et 'par_ligne', ceux de chaque ligne chantée seule (les autres au piano), pour proposer à la page le
    choix « seulement ma voix » avec sa durée."""
    P = charge_lu(ident)
    r = P.etat['reglages']
    vitesses = r.get('vitesses') or [1.0]
    sorties = r.get('sorties', ['avec_choeur', 'seule', 'tutti'])
    seule = P.seulement()
    detail = []  # par vitesse : (durée de la musique, [(nom, reprise, {phrase: (notes, secondes)})])
    for vitesse in vitesses:
        tmap, taches = P.taches(vitesse, toutes=True)
        lignes = []
        for t in taches:
            if LIGNE_CHANTEE(P, t['cle']):
                lignes.append((t['nom'], True, {}))
                continue
            ph = {}
            for k, _, notes in chant.phrases_ligne(t['evts'], t['syl'], tmap, t['p']):
                ph[(t['banque'], t['style'], k)] = (len(notes), float(notes[-1]['t1'] - notes[0]['t0']))
            lignes.append((t['nom'], False, ph))
        detail.append((float(tmap.total), lignes))

    def compte(chantees):
        """Comptes si seules les lignes de chantees sont chantées (None : toutes)."""
        out = {'lignes': 0, 'lignes_reprises': 0, 'phrases': 0, 'notes': 0, 'secondes_chantees': 0.0,
               'duree_musique': 0.0, 'fichiers': 0, 'qualite': int(r.get('qualite', 20)), 'vitesses': len(vitesses)}
        for duree, lignes in detail:
            vues = set()
            n = 0
            for nom, reprise, ph in lignes:
                if chantees is not None and nom not in chantees:
                    continue
                n += 1
                if reprise:
                    out['lignes_reprises'] += 1
                    continue
                out['lignes'] += 1
                for c, (notes, sec) in ph.items():
                    if c in vues:
                        continue
                    vues.add(c)
                    out['phrases'] += 1
                    out['notes'] += notes
                    out['secondes_chantees'] += sec
            out['duree_musique'] += duree
            out['fichiers'] += n * len([s for s in sorties if s != 'tutti']) + ('tutti' in sorties)
        out['secondes_chantees'] = round(out['secondes_chantees'], 1)
        out['duree_musique'] = round(out['duree_musique'], 1)
        return out

    out = compte({seule} if seule else None)
    out['seulement'] = seule
    out['toutes'] = compte(None)
    out['par_ligne'] = {nom: compte({nom}) for nom, _, _ in (detail[0][1] if detail else [])}
    return out


def piste(ident, nom):
    P = charge(ident)
    f = (P.dir / 'pistes' / nom).resolve()
    if f.parent != (P.dir / 'pistes').resolve() or not f.exists():
        raise Erreur(404, 'Not Found')
    return fichier(f, TYPES_PISTE.get(f.suffix.lower()), nom=nom)


TYPES_LECTEUR = {'.mp3': 'audio/mpeg', '.json': 'application/json',
                 '.musicxml': 'application/vnd.recordare.musicxml+xml'}


def lecteur(ident, nom):
    """Fichiers du lecteur de répétition (projet._lecteur) : repere.json, partition.musicxml, voix-1.mp3…"""
    d = (charge(ident).dir / 'pistes' / 'lecteur').resolve()
    f = (d / nom).resolve()
    if f.parent != d or not f.is_file():
        raise Erreur(404, 'Not Found')
    return fichier(f, TYPES_LECTEUR.get(f.suffix.lower()), nom=nom)


# --- place prise, ménage --------------------------------------------------------------------------------------------

def _famille(P):
    racine = P.etat.get('parent') or P.id
    return [racine] + sorted(d.name for d in projet.RACINE.glob(f'{racine}-p*')
                             if re.fullmatch(re.escape(racine) + r'-p\d+', d.name))


_PISTES = ('pistes', 'stems')  # ce qui se recalcule en générant à nouveau


def place():
    """Place prise par les partitions : en tout, et par partition entière (ses parties comprises) ; `pistes` : la part
    des pistes et des lignes chantées, que purge_pistes efface."""
    par, pistes = {}, {}
    for d in projet.RACINE.iterdir():
        if not d.is_dir():
            continue
        try:
            racine = Projet(d.name).etat.get('parent') or d.name
        except (KeyError, ValueError, OSError):
            racine = d.name
        par[racine] = par.get(racine, 0) + TAILLE(d.name)
        pistes[racine] = pistes.get(racine, 0) + TAILLE(d.name, *_PISTES)
    return {'total': sum(par.values()), 'projets': par, 'pistes': pistes}


def purge_pistes(ident):
    """Efface les pistes et les lignes chantées gardées (elles se recalculent) de la partition et de ses parties."""
    P = charge(ident)
    if _occupe(P):
        raise Erreur(409, 'Un calcul est en cours sur cette partition : attendez la fin.')
    avant = sum(TAILLE(x) for x in _famille(P))
    for x in _famille(P):
        Q = Projet(x)
        for sous in _PISTES:
            shutil.rmtree(Q.dir / sous, ignore_errors=True)
        if Q.etat.pop('derniere_generation', None) is not None:
            Q.sauve()
        TRAVAUX.pop(x, None)
    return {'ok': True, 'liberes': avant - sum(TAILLE(x) for x in _famille(P))}


# --- fichier projet : « Enregistrer le projet », « Ouvrir un projet » -----------------------------------------------
# Une archive zip (.chorus) : la partition d'origine, l'état (structure, réglages, découpage), les corrections
# (version envoyée, éditeur et son historique) de la partition et de ses parties. Ni les pistes ni ce qui se recalcule
# (lecture, pages, contrôle) : à l'ouverture, la partition est relue depuis sa dernière version corrigée. Jamais de
# fichier pickle : un fichier projet vient parfois de quelqu'un d'autre, et un pickle peut exécuter du code.

FORMAT_PROJET = 'chorus-projet'
VERSION_PROJET = 1
_GARDES = re.compile(r'(etat\.json|source\.[\w]+|corrige\.[\w]+|edition(_origine)?\.musicxml|export_musescore\.musicxml|'
                     r'historique/\d+\.musicxml|omr/.+\.(musicxml|mxl|xml|json|txt))$')
_RETIRES_ETAT = ('progres', 'erreur', 'derniere_generation', 'lecture_demandee', 'generation_demandee')
OUVERT_MAX = 200 * 2**20  # contenu d'un fichier projet une fois décompressé


def _nom_fichier(titre):
    return re.sub(r'[<>:"/\\|?*]', '', titre).strip() or 'Partition'


def exporte(ident):
    P = charge(ident)
    racine = Projet(P.etat.get('parent')) if P.etat.get('parent') else P
    if racine.id in LECTURES:
        raise Erreur(409, "La partition est encore en cours de lecture : attendez qu'elle soit terminée.")
    buf = io.BytesIO()
    membres = []
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for k, x in enumerate(_famille(racine)):
            d = projet.RACINE / x
            if not (d / 'etat.json').exists():
                continue
            prefixe = 'partition/' if k == 0 else f"parties/{x[len(racine.id) + 1:]}/"
            for f in sorted(d.rglob('*')):
                rel = f.relative_to(d).as_posix()
                if f.is_file() and _GARDES.fullmatch(rel) and not (k and rel.startswith('source.')):
                    z.write(f, prefixe + rel)
                    membres.append(prefixe + rel)
        z.writestr('chorus-projet.json', json.dumps(
            {'format': FORMAT_PROJET, 'version': VERSION_PROJET, 'id': racine.id, 'titre': racine.etat.get('titre'),
             'enregistre': time.strftime('%Y-%m-%d %H:%M'), 'fichiers': membres}, ensure_ascii=False, indent=1))
    return Reponse(octets=buf.getvalue(), type='application/zip',
                   nom=f"{_nom_fichier(racine.etat.get('titre', 'Partition'))}{EXTENSION_PROJET}")


def _lit_archive_projet(data):
    refus = Erreur(400, "Ce fichier n'est pas un projet Chorus ex machina (fichier .chorus créé par « Enregistrer le "
                        "projet »), ou il est abîmé.")
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
        if sum(i.file_size for i in infos) > OUVERT_MAX:
            raise refus
        man = json.loads(z.read('chorus-projet.json'))
        fichiers = {}
        for i in infos:
            n = i.filename
            if n == 'chorus-projet.json' or n.endswith('/'):
                continue
            m = re.fullmatch(r'(partition|parties/p\d+)/(.+)', n)
            if not m or '..' in n.split('/') or not _GARDES.fullmatch(m.group(2)):
                raise refus
            fichiers.setdefault(m.group(1), {})[m.group(2)] = z.read(i)
    except Erreur:
        raise
    except Exception:  # noqa: BLE001 - zip abîmé, JSON illisible… : toujours « pas un projet »
        raise refus from None
    if man.get('format') != FORMAT_PROJET or 'partition' not in fichiers or 'etat.json' not in fichiers['partition']:
        raise refus
    if int(man.get('version', 0)) > VERSION_PROJET:
        raise Erreur(400, "Ce projet vient d'une version plus récente de Chorus ex machina : mettez l'appli à jour "
                          "pour l'ouvrir.")
    return fichiers


def ouvre(fichier):
    """Ouvre un fichier projet : un nouveau projet (nouvel identifiant), relu depuis sa dernière version corrigée."""
    if not fichier:
        raise Erreur(422, INCOMPLETE)
    nom, data = fichier
    if Path(re.split(r'[\\/]', nom or '')[-1]).suffix.lower() not in (EXTENSION_PROJET, '.zip'):
        raise Erreur(400, f"Un projet enregistré est un fichier {EXTENSION_PROJET} (bouton « Enregistrer le "
                          "projet »).")
    if len(data) > garde.TAILLE_MAX:
        raise Erreur(413, f'Le fichier est trop lourd (plus de {garde.TAILLE_MAX // 2**20} Mo).')
    fichiers = _lit_archive_projet(data)
    try:
        e0 = json.loads(fichiers['partition']['etat.json'])
        ext = e0['ext']
        src = fichiers['partition'][f'source{ext}']
    except (KeyError, ValueError, TypeError):
        raise Erreur(400, "Ce projet est incomplet : la partition d'origine manque.") from None
    if ext in ('.mscz', '.mscx') and '.mscz' not in FORMATS and not e0.get('lu_depuis') \
            and 'export_musescore.musicxml' not in fichiers['partition']:
        raise Erreur(400, "Ce projet a été fait à partir d'un fichier MuseScore, que le site ne sait pas lire : "
                          "exportez la partition en MusicXML depuis MuseScore et déposez-la.")
    P = Projet.creer(e0.get('fichier') or f'partition{ext}', src)
    for role, fs in fichiers.items():
        if role == 'partition':
            d, ident = P.dir, P.id
        else:
            ident = f'{P.id}-{role.split("/")[1]}'
            d = projet.RACINE / ident
            d.mkdir(parents=True, exist_ok=True)
        for rel, octets in fs.items():
            if rel.startswith('source.') or rel == 'etat.json':
                continue
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_bytes(octets)
        e = json.loads(fs['etat.json']) if 'etat.json' in fs else {}
        for c in _RETIRES_ETAT:
            e.pop(c, None)
        e.update(id=ident, statut='lecture')
        if role == 'partition':
            e['cree'] = P.etat['cree']
            for k, p in enumerate(e.get('parties') or []):
                p['id'] = f'{P.id}-p{k + 1}'
        else:
            e['parent'] = P.id
        (d / 'etat.json').write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding='utf-8')
    P = Projet(P.id)
    corrige = None
    if P.etat.get('a_relire') and (P.dir / 'edition.musicxml').exists():
        corrige = P.dir / 'edition.musicxml'  # corrections pas encore relues
    elif P.etat.get('lu_depuis') and (P.dir / P.etat['lu_depuis']).exists():
        corrige = P.dir / P.etat['lu_depuis']
    lance_lecture(P, corrige=corrige, ouvert=True)
    return {'id': P.id}


def lit_ouvert(P, corrige):
    """Lecture d'un projet ouvert : comme Projet.lire, depuis la dernière version corrigée s'il y en a une ; les
    images des pages viennent alors avant (Projet.lire ne les fait pas pour une version corrigée, et les parties d'une
    messe recopient les leurs depuis la partition entière pendant la lecture)."""
    if corrige is not None and not P.etat.get('parent') and (P.etat['ext'] == '.pdf' or P.etat['ext'] in
                                                              lecture.IMAGES):
        try:
            P.pages()
            P.sauve()
        except Exception:  # noqa: BLE001 - sans images des pages, la partition reste chantable
            traceback.print_exc()
    P.lire(corrige=corrige)
    if corrige is not None and Path(corrige).name == 'edition.musicxml':
        P.etat['a_relire'] = False
        P.sauve()


# --- aiguillage -----------------------------------------------------------------------------------------------------
# (méthode, motif du chemin, fonction, corps attendu) ; corps : None, 'liste' ou 'objet' (JSON), 'fichier' (envoi
# multipart, champ « fichier »). Les paramètres du chemin sont passés dans l'ordre.

_ID = r'([^/]+)'
ROUTES = [
    ('GET', r'/api/voix', voix, None),
    ('GET', r'/api/place', place, None),
    ('GET', r'/api/piano/(\d{1,3})\.wav', lambda h: touche_piano(int(h)), None),
    ('GET', r'/api/travaux', travaux, None),
    ('GET', r'/api/projets', projets, None),
    ('POST', r'/api/projets', depose, 'fichier'),
    ('POST', r'/api/projets/ouvrir', ouvre, 'fichier'),
    ('POST', r'/api/examen', nature, 'fichier'),
    ('GET', rf'/api/projets/{_ID}', resume, None),
    ('DELETE', rf'/api/projets/{_ID}', supprime, None),
    ('POST', rf'/api/projets/{_ID}/corrige', corrige, 'fichier'),
    ('PUT', rf'/api/projets/{_ID}/structure', structure, 'liste'),
    ('PUT', rf'/api/projets/{_ID}/parties', decoupe, 'liste'),
    ('PUT', rf'/api/projets/{_ID}/enchainer', enchainer, 'objet'),
    ('GET', rf'/api/projets/{_ID}/edition\.musicxml', edition_xml, None),
    ('GET', rf'/api/projets/{_ID}/edition/index', edition_index, None),
    ('GET', rf'/api/projets/{_ID}/edition/places', edition_places, None),
    ('GET', rf'/api/projets/{_ID}/tempo/reperes', reperes_tempo, None),
    ('POST', rf'/api/projets/{_ID}/edition', edition_op, 'objet'),
    ('POST', rf'/api/projets/{_ID}/edition/annuler', edition_annule, None),
    ('POST', rf'/api/projets/{_ID}/edition/retablir', edition_retablit, None),
    ('POST', rf'/api/projets/{_ID}/relire', relire, None),
    ('PUT', rf'/api/projets/{_ID}/reglages', reglages, 'objet'),
    ('GET', rf'/api/projets/{_ID}/controle\.musicxml', controle, None),
    ('GET', rf'/api/projets/{_ID}/original', original, None),
    ('GET', rf'/api/projets/{_ID}/pages/(\d+)\.png', lambda i, n: page(i, int(n)), None),
    ('GET', rf'/api/projets/{_ID}/lignes', lignes, None),
    ('GET', rf'/api/projets/{_ID}/prononciation', prononciation, None),
    ('POST', rf'/api/projets/{_ID}/apercu', apercu, 'objet'),
    ('POST', rf'/api/projets/{_ID}/generer', generer, None),
    ('GET', rf'/api/projets/{_ID}/travail', travail, None),
    ('DELETE', rf'/api/projets/{_ID}/travail', annule_generation, None),
    ('GET', rf'/api/projets/{_ID}/estimation', estimation, None),
    ('GET', rf'/api/projets/{_ID}/pistes/([^/]+)', piste, None),
    ('GET', rf'/api/projets/{_ID}/lecteur/([^/]+)', lecteur, None),
    ('DELETE', rf'/api/projets/{_ID}/pistes', purge_pistes, None),
    ('GET', rf'/api/projets/{_ID}/projet{re.escape(EXTENSION_PROJET)}', exporte, None),
]
SANS_CORPS = object()  # corps JSON illisible


def trouve(methode, chemin):
    """(fonction, paramètres, corps attendu) de la route, ou None ; chemin déjà décodé (%xx), sans « ?… »."""
    for m, motif, f, corps in ROUTES:
        if m == methode:
            x = re.fullmatch(motif, chemin)
            if x:
                return f, x.groups(), corps
    return None


def appelle(methode, chemin, corps=None, fichier=None):
    """Sert une requête : Reponse, toujours (les refus et les erreurs imprévues deviennent des réponses JSON
    {'detail'[, 'detail_technique']}, comme dans l'appli locale). corps : le JSON envoyé, déjà décodé (SANS_CORPS
    s'il est illisible) ; fichier : (nom, octets) d'un envoi multipart."""
    r = trouve(methode, chemin)
    if r is None:
        return Reponse({'detail': 'Not Found'}, statut=404)
    f, args, attendu = r
    try:
        if attendu == 'fichier':
            res = f(*args, fichier)
        elif attendu in ('liste', 'objet'):
            bon = list if attendu == 'liste' else dict
            if corps is SANS_CORPS or not isinstance(corps, bon) or (bon is list and not all(
                    isinstance(x, dict) for x in corps)):
                return Reponse({'detail': INCOMPLETE, 'detail_technique': f'corps attendu : {attendu} JSON'},
                               statut=422)
            res = f(*args, corps)
        else:
            res = f(*args)
    except Erreur as e:
        return Reponse({'detail': e.detail}, statut=e.status_code)
    except Exception as exc:  # noqa: BLE001
        traceback.print_exception(exc)
        message, detail = garde.pour_choriste(f'{type(exc).__name__}: {exc}', "L'opération", IMPREVU)
        return Reponse({'detail': message, 'detail_technique': detail}, statut=500)
    return res if isinstance(res, Reponse) else Reponse(res)
