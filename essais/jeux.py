"""Partage fixe de la base en deux jeux : « reglage » (on y diagnostique et corrige) et « controle » (on n'y
regarde jamais pendant les corrections ; on n'y mesure que la fiabilité, pour savoir si les règles valent pour
des partitions nouvelles). Le partage se fait par chant (dossier), pour que deux versions d'un même chant
soient du même côté ; environ un quart des chants va au contrôle."""
import hashlib
from pathlib import PureWindowsPath


def jeu(f):
    parties = [x.lower() for x in PureWindowsPath(f).parts]
    # jeux externes : B1 (PDMX) est un contrôle pur, ext_reglage un réglage entier (chantier 06d)
    for a, b in zip(parties, parties[1:]):
        if a == 'livraisons' and b == 'b1':
            return 'controle'
        if a == 'livraisons' and b == 'ext_reglage':
            return 'reglage'
        # jeu des autres logiciels (chantier 06f) : partagé par éditeur en deux dossiers
        if a == 'livraisons' and b == 'ext_logiciels':
            return 'reglage'
        if a == 'livraisons' and b == 'ext_logiciels_ctrl':
            return 'controle'
    chant = str(PureWindowsPath(f).parent)
    h = int(hashlib.md5(chant.encode('utf-8')).hexdigest()[:8], 16)
    return 'controle' if h % 4 == 0 else 'reglage'


def controle(f):
    return jeu(f) == 'controle'
