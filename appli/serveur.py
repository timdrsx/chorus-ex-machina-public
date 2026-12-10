"""Serveur local de Chorus ex machina : python serveur.py, puis http://127.0.0.1:8642"""
import json
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI))


from reglages import reglages_locaux  # noqa: E402

REGLAGES = reglages_locaux(ICI / 'reglages_locaux.txt')

from fastapi import FastAPI, Request  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from starlette.concurrency import run_in_threadpool  # noqa: E402

import api  # noqa: E402
from moteur import garde  # noqa: E402

# Le corps des routes est dans api.py, partagé avec le site (Worker du navigateur) : ici, seulement la traduction
# entre HTTP et api.appelle. Les noms d'avant restent accessibles (serveur.resume, serveur.LECTURES…).
from api import (LECTURES, apercu, charge, charge_lu, controle, corrige, decoupe, depose, edition_annule,  # noqa: E402,F401
                 edition_index, edition_op, edition_places, edition_xml, enchainer, generer, lance_lecture, lignes,
                 original, page, piste, prononciation, projets, reglages, relire, relit_si_besoin, resume, structure,
                 supprime, travail, voix)

app = FastAPI(title='Chorus ex machina')
FORMATS, FORMATS_TEXTE, IMPREVU = api.FORMATS, api.FORMATS_TEXTE, api.IMPREVU


@app.exception_handler(Exception)
async def erreur_inattendue(request: Request, exc: Exception):
    traceback.print_exception(exc)
    message, detail = garde.pour_choriste(f'{type(exc).__name__}: {exc}', "L'opération", IMPREVU)
    return JSONResponse({'detail': message, 'detail_technique': detail}, status_code=500)


@app.exception_handler(RequestValidationError)
async def requete_invalide(request: Request, exc: RequestValidationError):
    return JSONResponse({'detail': api.INCOMPLETE, 'detail_technique': str(exc.errors())[:500]}, status_code=422)


def en_http(r):
    """api.Reponse -> réponse FastAPI."""
    if r.chemin is not None:
        return FileResponse(r.chemin, media_type=r.type, filename=r.nom, headers=r.entetes or None)
    if r.octets is not None:
        h = dict(r.entetes)
        if r.nom:
            h['content-disposition'] = api.disposition(r.nom)
        return Response(r.octets, status_code=r.statut, media_type=r.type, headers=h or None)
    return JSONResponse(r.json, status_code=r.statut, headers=r.entetes or None)


async def requete(request: Request):
    """(corps JSON, fichier envoyé) d'une requête : le JSON décodé (api.SANS_CORPS s'il est illisible), ou le champ
    « fichier » d'un envoi multipart, lu jusqu'à garde.TAILLE_MAX + 1 octets."""
    corps, fichier = None, None
    type_ = request.headers.get('content-type', '')
    if type_.startswith('multipart/form-data'):
        form = await request.form()
        f = form.get('fichier')
        if f is not None and hasattr(f, 'read'):
            fichier = (f.filename, await f.read(garde.TAILLE_MAX + 1))
    else:
        brut = await request.body()
        if brut:
            try:
                corps = json.loads(brut)
            except ValueError:
                corps = api.SANS_CORPS
    return corps, fichier


@app.api_route('/api/{chemin:path}', methods=['GET', 'POST', 'PUT', 'DELETE'])
async def route_api(chemin: str, request: Request):
    if api.trouve(request.method, '/api/' + chemin) is None:
        return JSONResponse({'detail': 'Not Found'}, status_code=404)
    corps, fichier = await requete(request)
    return en_http(await run_in_threadpool(api.appelle, request.method, '/api/' + chemin, corps, fichier))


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
