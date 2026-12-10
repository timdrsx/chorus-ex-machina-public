"""File d'attente des calculs lourds : un seul à la fois sur la machine.

Le portable n'a pas la puissance de faire tourner plusieurs bancs, lectures de scans, rendus ou scénarios Chrome en
même temps : les temps mesurés deviennent faux et des défauts n'apparaissent qu'en charge. Toutes les sessions (et
leurs worktrees) passent donc leurs calculs lourds par ce script, qui attend son tour sur un verrou commun puis lance
la commande. Le verrou est un verrou de fichier du système : il est libéré même si le processus meurt.

Utilisation (chemin absolu du dossier principal, valable depuis un worktree) :
    python -X utf8 essais/file_calcul.py \
        --nom "banc_parties (session parties)" -- python -X utf8 essais/banc_parties.py
    ... file_calcul.py --nom X -- bash -c "commande | tail -5"
    ... file_calcul.py --etat          # qui tient le verrou, depuis quand
La commande tourne dans le dossier courant ; son code de retour est rendu tel quel.
"""
import datetime
import json
import os
import subprocess
import sys
import time

DOSSIER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'livraisons', 'file_calcul')
VERROU = os.path.join(DOSSIER, 'verrou')
ETAT = os.path.join(DOSSIER, 'etat.json')


def _prend(fd):
    if os.name == 'nt':
        import msvcrt
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    import fcntl
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def etat():
    try:
        with open(ETAT, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def main(argv):
    if argv[:1] == ['--etat']:
        e = etat()
        print(json.dumps(e, ensure_ascii=False, indent=1) if e else 'aucun calcul enregistré')
        return 0
    nom = None
    if argv[:1] == ['--nom']:
        nom, argv = argv[1], argv[2:]
    if argv[:1] == ['--']:
        argv = argv[1:]
    if not argv:
        print(__doc__)
        return 2
    os.makedirs(DOSSIER, exist_ok=True)
    fd = os.open(VERROU, os.O_RDWR | os.O_CREAT)
    debut = time.time()
    dit = 0
    while not _prend(fd):
        if time.time() - dit > 300:
            e = etat() or {}
            print(f"[file_calcul] en attente : « {e.get('nom', '?')} » tourne depuis {e.get('debut', '?')}",
                  file=sys.stderr, flush=True)
            dit = time.time()
        time.sleep(5)
    attente = time.time() - debut
    nom = nom or ' '.join(argv)[:120]
    with open(ETAT, 'w', encoding='utf-8') as f:
        json.dump({'nom': nom, 'commande': argv, 'dossier': os.getcwd(), 'pid': os.getpid(),
                   'debut': datetime.datetime.now().isoformat(timespec='seconds')}, f, ensure_ascii=False)
    if attente > 5:
        print(f'[file_calcul] mon tour après {attente / 60:.1f} min d\'attente', file=sys.stderr, flush=True)
    try:
        return subprocess.call(argv)
    finally:
        with open(ETAT, 'w', encoding='utf-8') as f:
            json.dump({'nom': None, 'dernier': nom, 'fin': datetime.datetime.now().isoformat(timespec='seconds')},
                      f, ensure_ascii=False)
        os.close(fd)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
