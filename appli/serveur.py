"""Serveur local de Chorus ex machina : python serveur.py, puis http://127.0.0.1:8642"""
import json
import re
import shutil
import sys
import threading
import time
import traceback
import webbrowser
from functools import lru_cache
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))


from reglages import reglages_locaux  # noqa: E402

REGLAGES = reglages_locaux(ICI / 'reglages_locaux.txt')

from fastapi import FastAPI, File, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

from moteur import chant, edition, garde, projet  # noqa: E402
from moteur.projet import Projet, TRAVAUX  # noqa: E402

app = FastAPI(title='Chorus ex machina')
FORMATS = {'.pdf', '.mscz', '.mscx', '.musicxml', '.xml', '.mxl', '.png', '.jpg', '.jpeg', '.tif', '.tiff'}
FORMATS_TEXTE = ('PDF, MuseScore (.mscz), MusicXML (.musicxml, .mxl) ou image de la partition '
                 '(.png, .jpg, .tif)')
_verrou_apercu = threading.Lock()
_verrou_lecture = threading.Lock()  # une lecture à la fois : une reconnaissance optique prend plus d'un Go
LECTURES = {}  # id -> début de la lecture en cours dans ce processus
_verrou_suivi = threading.Lock()  # vérifier puis inscrire dans LECTURES d'un seul geste
EN_LECTURE = "La partition est déjà en cours de lecture : attends qu'elle soit terminée."
IMPREVU = "un cas imprévu s'est produit. Réessaie ; si cela recommence, relance l'appli."
INTERROMPUE = ("La lecture a été interrompue (l'appli a été fermée ou relancée pendant la lecture). "
               "Dépose à nouveau la partition.")


def charge(ident, essais=20):
    # etat.json est réécrit à chaque étape de la lecture : une lecture tombée au milieu d'une écriture le trouve
    # vide ou coupé (JSONDecodeError) ; on relit un peu plus tard plutôt que de répondre par une erreur
    for k in range(essais):
        try:
            return Projet(ident)
        except KeyError:
            break
        except (ValueError, OSError):
            if k + 1 < essais:
                time.sleep(0.05)
    else:
        raise HTTPException(500, "Le dossier de cette partition est abîmé : dépose la partition à nouveau.")
    raise HTTPException(404, "Cette partition n'existe plus : elle a peut-être été supprimée. "
                             "Retourne à l'accueil pour la déposer à nouveau.")


def charge_lu(ident):
    """Projet dont la partition est lue (les vues de l'étape 2 et la suite en ont besoin)."""
    P = charge(ident)
    statut = P.etat.get('statut')
    if statut == 'lecture':
        raise HTTPException(409, "La partition est encore en cours de lecture : attends qu'elle soit terminée.")
    if statut != 'pret':
        raise HTTPException(409, "Cette partition n'a pas pu être lue : dépose-la à nouveau, ou dépose une autre "
                                 "version (MusicXML, PDF).")
    return P


def lance_lecture(P, preparation=None, **kw):
    """Lit la partition dans un fil à part ; les lectures passent l'une après l'autre, et jamais deux à la fois sur
    le même projet (409). preparation : ce qu'il faut changer dans le projet avant, une fois la place réservée."""
    def fil():
        try:
            if not _verrou_lecture.acquire(blocking=False):
                P.etat['progres'] = 'En attente : une autre partition est en cours de lecture…'
                P.sauve()
                _verrou_lecture.acquire()
            try:
                P.lire(**kw)
            finally:
                _verrou_lecture.release()
        finally:
            LECTURES.pop(P.id, None)
    with _verrou_suivi:
        if P.id in LECTURES:
            raise HTTPException(409, EN_LECTURE)
        LECTURES[P.id] = time.time()  # avant d'écrire « lecture » : le suivi ne la croit jamais interrompue
    try:
        if preparation:
            preparation()
        P.etat['statut'] = 'lecture'
        P.sauve()
        threading.Thread(target=fil, daemon=True).start()
    except BaseException:
        LECTURES.pop(P.id, None)  # rien n'a démarré : sinon l'interface attendrait une lecture fantôme
        raise


def relit_si_besoin(P):
    """Relecture après des corrections faites dans l'appli (Projet.relire_si_besoin, dans le fil de la requête).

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
            time.sleep(0.1)
        P = charge(P.id)
    P.etat['a_relire'] = False  # en mémoire seulement : P.resume() ne relance pas une seconde relecture
    return P


async def recoit(fichier, formats, refus):
    """(nom, contenu) d'un fichier envoyé, examiné par les garde-fous ; HTTPException au message clair sinon."""
    nom = re.split(r'[\\/]', fichier.filename or '')[-1]
    ext = Path(nom).suffix.lower()
    if ext not in formats:
        raise HTTPException(400, refus.format(ext=f'« {ext} »' if ext else 'sans extension'))
    data = await fichier.read(garde.TAILLE_MAX + 1)
    try:
        await run_in_threadpool(garde.examine, nom, data)
    except garde.FichierRefuse as e:
        raise HTTPException(413 if len(data) > garde.TAILLE_MAX else 400, str(e))
    return nom, data


@app.exception_handler(Exception)
async def erreur_inattendue(request: Request, exc: Exception):
    traceback.print_exception(exc)
    message, detail = garde.pour_choriste(f'{type(exc).__name__}: {exc}', "L'opération", IMPREVU)
    return JSONResponse({'detail': message, 'detail_technique': detail}, status_code=500)


@app.exception_handler(RequestValidationError)
async def requete_invalide(request: Request, exc: RequestValidationError):
    return JSONResponse({'detail': "La demande envoyée à l'appli est incomplète. Recharge la page (F5) et "
                                   "réessaie.", 'detail_technique': str(exc.errors())[:500]}, status_code=422)


def reponse(x):
    return JSONResponse(json.loads(json.dumps(x, default=projet._json, ensure_ascii=False)))


@lru_cache(maxsize=2)
def banque(ident, style):
    return chant.Banque(ident, style)


@app.get('/api/voix')
def voix():
    return chant.banques()


@app.get('/api/projets')
def projets():
    out = []
    for d in sorted(projet.RACINE.iterdir(), key=lambda d: -d.stat().st_mtime):
        if (d / 'etat.json').exists():
            try:  # un dossier abîmé ne doit pas cacher les autres
                e = charge(d.name, essais=2).etat  # pas une seconde d'attente par dossier abîmé
            except HTTPException:
                continue
            out.append({k: e.get(k) for k in ('id', 'titre', 'fichier', 'cree', 'statut', 'parent')})
    return out


@app.post('/api/projets')
async def depose(fichier: UploadFile = File(...)):
    nom, data = await recoit(fichier, FORMATS, "Ce type de fichier ({ext}) n'est pas une partition que l'appli "
                             f'sait lire. Formats acceptés : {FORMATS_TEXTE}.')
    P = Projet.creer(nom, data)
    lance_lecture(P)
    return {'id': P.id}


INSTRUMENTS = ("S'il s'agit d'une partition pour piano ou orgue seul, il n'y a pas de voix à chanter : dépose "
               "plutôt la partition de chœur.")


@app.get('/api/projets/{ident}')
def resume(ident: str):
    # relevé AVANT de lire l'état : une lecture qui finit entre les deux a déjà écrit son état final (son dernier
    # sauve() précède sa sortie de LECTURES), on ne le prend donc jamais pour une lecture interrompue
    en_cours = ident in LECTURES
    P = charge(ident)
    # une partie (Kyrie d'une messe…) est lue pendant la lecture de la partition entière, dans le même fil
    parent = P.etat.get('parent')
    en_cours = en_cours or (parent is not None and parent in LECTURES)
    if P.etat.get('statut') == 'lecture' and not en_cours and ident not in LECTURES \
            and not (parent is not None and parent in LECTURES):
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
    return reponse(e)


@app.delete('/api/projets/{ident}')
def supprime(ident: str):
    P = charge(ident)
    enfants = P.enfants()  # les parties (messe…) partent avec la partition entière
    if any(x in LECTURES or TRAVAUX.get(x, {}).get('etat') == 'en cours'
           for x in [ident, P.etat.get('parent')] + [E.id for E in enfants]):
        raise HTTPException(409, 'Un calcul est en cours sur cette partition : attends la fin avant de la supprimer.')
    try:
        for E in enfants:
            shutil.rmtree(E.dir)
        shutil.rmtree(P.dir)
    except OSError:
        raise HTTPException(409, "Cette partition n'a pas pu être supprimée entièrement (un fichier est encore "
                                 "ouvert ailleurs, par exemple une piste en lecture). Réessaie dans un instant.")
    return {'ok': True}


@app.post('/api/projets/{ident}/corrige')
async def corrige(ident: str, fichier: UploadFile = File(...)):
    P = charge(ident)
    nom, data = await recoit(fichier, ('.musicxml', '.xml', '.mxl', '.mscz'),
                             'La version corrigée doit être un fichier MusicXML (.musicxml, .mxl) ou MuseScore '
                             '(.mscz), pas un fichier {ext}.')
    f = P.dir / f'corrige{Path(nom).suffix.lower()}'

    def remplace():
        f.write_bytes(data)
        (P.dir / 'edition.musicxml').unlink(missing_ok=True)  # la version envoyée remplace les corrections d'ici
    lance_lecture(P, remplace, corrige=f)
    return {'ok': True}


@app.put('/api/projets/{ident}/structure')
def structure(ident: str, structure: list[dict]):
    P = charge_lu(ident)
    if not any(s.get('chante') for s in structure):
        raise HTTPException(400, 'Coche au moins une portée à chanter : sinon il n\'y a aucune piste à faire.')
    P = relit_si_besoin(P)
    try:
        P.maj_structure(structure)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return reponse(P.resume())


@app.put('/api/projets/{ident}/parties')
def decoupe(ident: str, liste: list[dict]):
    """Découpage en parties choisi à la main : [{'nom', 'debut' (numéro de mesure)}] ; une seule partie ou aucune =
    partition d'un seul tenant. Les projets des parties sont refaits dans un fil à part (comme une lecture)."""
    P = charge_lu(ident)
    if P.etat.get('parent'):
        raise HTTPException(400, 'Le découpage se fait sur la partition entière, pas dans une de ses parties.')
    if any(TRAVAUX.get(E.id, {}).get('etat') == 'en cours' for E in P.enfants()):
        raise HTTPException(409, 'Des pistes sont en cours de calcul pour une partie : attends la fin.')
    try:
        P.decoupe_main(liste)
    except ValueError as e:
        raise HTTPException(400, str(e))
    lance_lecture(P, parties_seules=True)
    return {'ok': True}


@app.put('/api/projets/{ident}/enchainer')
def enchainer(ident: str, req: dict):
    """Forme des couplets superposés (relecture de la partition) : {'n': k} enchaîne toute la pièce k fois (1 : une
    seule fois) ; {'forme': 'passage'} chante le passage à couplets une fois par couplet (module couplets)."""
    P = charge(ident)
    if req.get('forme') == 'passage':
        lance_lecture(P, lambda: P.etat.update(enchainer=1, forme_couplets='passage'))
        return {'ok': True}
    n = max(1, min(int(req.get('n', 1)), 12))
    lance_lecture(P, lambda: P.etat.update(enchainer=n, **({'forme_couplets': 'une'} if n == 1 else {})))
    return {'ok': True}


# --- correction de la partition lue -------------------------------------------------

@app.get('/api/projets/{ident}/edition.musicxml')
def edition_xml(ident: str):
    P = charge_lu(ident)
    E = P.edition()
    return FileResponse(E.fichier, media_type='application/vnd.recordare.musicxml+xml',
                        filename=f"{P.etat['titre']} - lu.musicxml", headers={'Cache-Control': 'no-store'})


@app.get('/api/projets/{ident}/edition/index')
def edition_index(ident: str):
    return charge_lu(ident).edition().index()


@app.get('/api/projets/{ident}/edition/places')
def edition_places(ident: str):
    """Place de chaque mesure sur les pages du scan (extrait montré à côté d'une mesure douteuse)."""
    return {str(k): v for k, v in charge_lu(ident).edition().places().items()}


@app.post('/api/projets/{ident}/edition')
def edition_op(ident: str, req: dict):
    P = charge_lu(ident)
    op, cible = req.pop('op', None), req.pop('id', None)
    if not isinstance(cible, str) or not cible:
        raise HTTPException(400, "Choisis d'abord une note ou une mesure dans la partition lue, puis la correction "
                                 "à faire.")
    if not isinstance(op, str) or not hasattr(edition.Edition, f'op_{op}'):
        raise HTTPException(400, "Cette correction n'existe pas. Recharge la page (F5) et choisis-la dans la palette.")
    try:
        E, res = P.edite(op, cible, **req)
    except edition.ErreurEdition as e:
        raise HTTPException(400, str(e))
    except (TypeError, ValueError, KeyError, IndexError, AttributeError) as e:
        # réglage inattendu ou élément introuvable : Edition.applique a déjà remis la partition comme avant
        traceback.print_exception(e)
        raise HTTPException(400, "Cette correction n'a pas pu être appliquée à cet endroit : la partition n'a pas "
                                 "changé. Sélectionne à nouveau la note ou la mesure, puis réessaie.")
    return {'resultat': res, **E.index()}


@app.post('/api/projets/{ident}/edition/annuler')
def edition_annule(ident: str):
    P = charge(ident)
    try:
        return P.annule_edition().index()
    except edition.ErreurEdition as e:
        raise HTTPException(400, str(e))


@app.post('/api/projets/{ident}/relire')
def relire(ident: str):
    P = relit_si_besoin(charge_lu(ident))
    return reponse(P.resume())


@app.put('/api/projets/{ident}/reglages')
def reglages(ident: str, r: dict):
    P = charge_lu(ident)
    if 'titre' in r:
        P.etat['titre'] = str(r.pop('titre')).strip() or P.etat['titre']
    P.maj_reglages(r)
    return reponse(P.etat['reglages'])


@app.get('/api/projets/{ident}/controle.musicxml')
def controle(ident: str):
    P = charge_lu(ident)
    return FileResponse(P.dir / 'controle.musicxml', media_type='application/vnd.recordare.musicxml+xml',
                        filename=f"{P.etat['titre']} - controle.musicxml")


@app.get('/api/projets/{ident}/original')
def original(ident: str):
    P = charge(ident)
    for f in (P.dir / 'corrige.musicxml', P.dir / 'corrige.mxl', P.dir / 'export_musescore.musicxml', P.source):
        if f.exists():
            return FileResponse(f, filename=P.etat['fichier'] if f == P.source else f.name)
    raise HTTPException(404)


@app.get('/api/projets/{ident}/pages/{n}.png')
def page(ident: str, n: int):
    f = charge(ident).dir / 'pages' / f'{n}.png'
    if not f.exists():
        raise HTTPException(404)
    return FileResponse(f, media_type='image/png')


@app.get('/api/projets/{ident}/lignes')
def lignes(ident: str):
    """Lignes en secondes (tempo réglé), pour l'écoute de contrôle dans le navigateur."""
    P = charge_lu(ident)
    tm = P.carte(1.0, 0)
    out = {}
    for nom, L in P.lignes().items():
        out[nom] = [[round(tm(e['t']), 3), round(tm(e['t'] + e['dur']), 3), e['pitch'], e.get('texte', '')]
                    for e in L['evts'] if e['pitch'] is not None]
    mes = [round(tm(m['debut']), 3) for m in P.partition['mesures']]
    return {'lignes': out, 'mesures': mes, 'duree': round(tm.total, 3)}


@app.get('/api/projets/{ident}/prononciation')
def prononciation(ident: str):
    return reponse(charge_lu(ident).prononciation())


@app.post('/api/projets/{ident}/apercu')
def apercu(ident: str, req: dict):
    P = charge_lu(ident)
    if req.get('ligne') not in P.lignes():
        raise HTTPException(404, f"Piste inconnue : {req.get('ligne')}")
    with _verrou_apercu:
        wav = P.apercu(req['ligne'], int(req.get('m1', 1)), int(req.get('m2', 8)), banque)
    return Response(wav, media_type='audio/wav')


@app.post('/api/projets/{ident}/generer')
def generer(ident: str):
    P = charge_lu(ident)
    if TRAVAUX.get(ident, {}).get('etat') == 'en cours':
        raise HTTPException(409, 'Les pistes sont déjà en cours de génération : attends la fin.')
    if not P.lignes():
        raise HTTPException(400, "Aucune piste à générer : à l'étape 2, coche au moins une portée à chanter.")
    threading.Thread(target=P.generer, daemon=True).start()
    return {'ok': True}


@app.get('/api/projets/{ident}/travail')
def travail(ident: str):
    P = charge(ident)
    j = TRAVAUX.get(ident)
    if j is None:
        g = P.etat.get('derniere_generation')
        return {'etat': 'fini' if g else 'aucun', **(g or {})}
    if j.get('etat') == 'erreur':
        message, detail = garde.pour_choriste(j.get('message'), 'La génération')
        return {**j, 'message': message, 'detail': detail}
    return j


@app.get('/api/projets/{ident}/pistes/{fichier}')
def piste(ident: str, fichier: str):
    P = charge(ident)
    f = (P.dir / 'pistes' / fichier).resolve()
    if f.parent != (P.dir / 'pistes').resolve() or not f.exists():
        raise HTTPException(404)
    return FileResponse(f, filename=fichier)


app.mount('/', StaticFiles(directory=ICI / 'web', html=True), name='web')


def _option(nom, defaut):
    """Valeur d'une option « --nom valeur » de la ligne de commande."""
    if nom in sys.argv and sys.argv.index(nom) + 1 < len(sys.argv):
        return type(defaut)(sys.argv[sys.argv.index(nom) + 1])
    return defaut


if __name__ == '__main__':
    # --port N : autre port que 8642 ; --duree-max S : le serveur s'arrête seul après S secondes ;
    # --essai : route POST /api/arret pour l'arrêter proprement (bancs d'essai, essais/robustesse.py)
    import uvicorn
    port = _option('--port', 8642)
    serveur = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning'))
    if '--essai' in sys.argv:
        @app.post('/api/arret')
        def arret():
            serveur.should_exit = True
            return {'ok': True}
        app.router.routes.insert(0, app.router.routes.pop())  # avant les fichiers statiques montés sur « / »
    duree = _option('--duree-max', 0.0)
    if duree > 0:
        minuterie = threading.Timer(duree, lambda: setattr(serveur, 'should_exit', True))
        minuterie.daemon = True  # ne retient pas le processus après un arrêt par /api/arret
        minuterie.start()
    if '--sans-navigateur' not in sys.argv:
        threading.Timer(1.5, lambda: webbrowser.open(f'http://127.0.0.1:{port}')).start()
    # première ligne du journal quand Lancer.vbs cache la fenêtre (--lanceur ne sert qu'à Arreter.vbs)
    print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} Chorus ex machina : http://127.0.0.1:{port}", flush=True)
    serveur.run()
