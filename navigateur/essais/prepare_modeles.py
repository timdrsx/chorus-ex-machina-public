"""Modèles du prototype (hors git, livraisons/04/modeles/web/), tirés des voix de outil/voix/ :
  - <banque>_avant.onnx, <banque>_diffusion.onnx : modèle acoustique sans hasard, poids float16, coupé à
    « condition » (entrée en WASM, diffusion en WebGPU : note d'étude interne) ;
  - vocoder.onnx : vocodeur sans hasard, poids float16 (le même pour les deux voix). La phase de départ de ses
    harmoniques est l'entrée « RandomUniform » prise telle quelle : le modèle d'origine force à 0 celle de la
    fondamentale (ScatterND), c'est py/synthese_web.py qui le fait. Une phrase longue peut ainsi être vocodée par
    morceaux, chaque morceau partant de la phase où le précédent s'arrête (synthese.mjs) ;
  - <banque>_acoustic.onnx : modèle acoustique entier, mêmes poids, pour le rendu Python « même bruit » ;
  - linguistique.onnx, hauteur.onnx : modèle de hauteur de la voix (moteur/hauteur.py, par défaut depuis le
    chantier voix 1 : configs/dspitch, files/linguistic-pitch.onnx et files/pitch.onnx, mêmes fichiers pour les deux
    voix), poids float16 ; hauteur.onnx sans hasard (le tirage de « /pre » et le bruit du flot rectifié sont des
    entrées). Le timbre (spk_embed) est une entrée : un seul fichier pour les deux voix.
  - ppocr.onnx, ppocr.json : reconnaissance de lignes de texte PP-OCRv5 « latin » (appli/moteur/ocr_paroles.PPOCR),
    poids float16 (4,0 Mo, 3,7 Mo compressé, contre 7,9 / 7,3 Mo ; mêmes lettres lues sur les zones de tempo du
    réglage, écart des probabilités ≤ 0,0034), et son alphabet (métadonnée « character », que onnxruntime-web ne lit
    pas) ; chargés au premier besoin (py/ocr_web.py : tempo écrit des PDF en contours, chantier 07).
Le bruit des modèles est une entrée : py/synthese_web.py le tire (numpy, graine fixée).

  navigateur/.outils/Scripts/python.exe -u navigateur/essais/prepare_modeles.py [banque ...]
  ... prepare_modeles.py ppocr    (seulement PP-OCR)
"""
import sys
import tempfile
from pathlib import Path

import onnx

sys.path.insert(0, 'navigateur/faisabilite')
import coupe_acoustique  # noqa: E402
import modele_sans_hasard  # noqa: E402
import poids_fp16  # noqa: E402

WEB = Path('livraisons/04/modeles/web')


PHASES = '/generator/m_source/l_sin_gen/RandomUniform_output_0'


def phase_libre(chemin):
    """Retire le ScatterND qui force à 0 la phase de départ de la fondamentale."""
    m = onnx.load(str(chemin))
    sc = next(n for n in m.graph.node if n.op_type == 'ScatterND' and n.input[0] == PHASES)
    for n in m.graph.node:
        n.input[:] = [PHASES if x == sc.output[0] else x for x in n.input]
    m.graph.node.remove(sc)
    lus = {x for n in m.graph.node for x in n.input}
    for t in [t for t in m.graph.initializer if t.name not in lus]:
        m.graph.initializer.remove(t)
    onnx.save(m, str(chemin))


TIRAGE_PRE = '/RandomUniformLike_output_0'


def tirage_coupe(chemin):
    """Le tirage uniforme de « /pre » (RandomUniformLike, devenu une entrée) prend la forme d'un tenseur calculé
    dans le graphe, en fait toujours (1, 5) (constante arange(5)) : l'entrée reçoit un tirage par phonème, et au
    moins 5 (py/synthese_web.Bruit.hauteur), et le graphe n'en garde que le début, à la forme du tenseur dont
    RandomUniformLike copiait la forme. Un tirage plus court que 5 fait échouer le modèle."""
    m = onnx.load(str(chemin))
    noeuds = list(m.graph.node)
    forme_de = next(n.input[0] for n in onnx.load(MODELE_HAUTEUR).graph.node
                    if n.op_type == 'RandomUniformLike' and n.output[0] == TIRAGE_PRE)
    i = min(k for k, n in enumerate(noeuds) if TIRAGE_PRE in n.input)
    for n in noeuds[i:]:
        n.input[:] = ['/pre/tirage_coupe' if x == TIRAGE_PRE else x for x in n.input]
    zeros = onnx.helper.make_tensor('/pre/tirage_zeros', onnx.TensorProto.INT64, [2], [0, 0])
    m.graph.initializer.append(zeros)
    ajout = [onnx.helper.make_node('Shape', [forme_de], ['/pre/tirage_forme']),
             onnx.helper.make_node('Slice', [TIRAGE_PRE, '/pre/tirage_zeros', '/pre/tirage_forme'],
                                   ['/pre/tirage_coupe'])]
    del m.graph.node[:]
    m.graph.node.extend(noeuds[:i] + ajout + noeuds[i:])
    onnx.save(m, str(chemin))


MODELE_HAUTEUR = 'outil/voix/llane/files/pitch.onnx'


def hauteur(tmp):
    """Modèle de hauteur (identique pour Albus et Llane) : linguistique.onnx tel quel, hauteur.onnx sans hasard ;
    poids float16."""
    modele_sans_hasard.SORTIE = tmp
    modele_sans_hasard.variantes('hauteur', 'outil/voix/llane/files/pitch.onnx')
    tirage_coupe(tmp / 'hauteur_sans_hasard.onnx')
    poids_fp16.en_fp16(tmp / 'hauteur_sans_hasard.onnx', WEB / 'hauteur.onnx')
    poids_fp16.en_fp16(Path('outil/voix/llane/files/linguistic-pitch.onnx'), WEB / 'linguistique.onnx')


def partage():
    """voix.json : pour chaque voix, la voix dont elle prend les fichiers acoustiques (_avant, _diffusion) quand ils
    sont identiques (Albus et Llane : même acoustic.onnx) ; synthese.mjs ne les télécharge alors qu'une fois."""
    import hashlib
    import json
    vus, out = {}, {}
    for f in sorted(WEB.glob('*_avant.onnx')):
        b = f.name[:-len('_avant.onnx')]
        cle = hashlib.sha1(f.read_bytes() + (WEB / f'{b}_diffusion.onnx').read_bytes()).hexdigest()
        out[b] = vus.setdefault(cle, b)
    (WEB / 'voix.json').write_text(json.dumps(out), encoding='utf-8')
    return out


def ppocr():
    """PP-OCR du moteur natif, poids float16, et son alphabet."""
    import json
    sys.path.insert(0, 'appli')
    from moteur import ocr_paroles
    if ocr_paroles.PPOCR is None:
        raise SystemExit('PP-OCR absent (appli/outils/ppocr ou livraisons/05b/ppocr)')
    m = onnx.load(str(ocr_paroles.PPOCR), load_external_data=False)
    meta = {p.key: p.value for p in m.metadata_props}
    poids_fp16.en_fp16(ocr_paroles.PPOCR, WEB / 'ppocr.onnx')
    (WEB / 'ppocr.json').write_text(json.dumps({'character': meta['character'], 'source': ocr_paroles.PPOCR.name},
                                               ensure_ascii=False), encoding='utf-8')


def prepare(banque, tmp):
    modele_sans_hasard.SORTIE = tmp
    modele_sans_hasard.variantes(f'{banque}_acoustic', modele_sans_hasard.SOURCES[f'{banque}_acoustic'])
    poids_fp16.en_fp16(tmp / f'{banque}_acoustic_sans_hasard.onnx', WEB / f'{banque}_acoustic.onnx')
    coupe_acoustique.coupe(WEB / f'{banque}_acoustic.onnx', WEB / f'{banque}_avant.onnx',
                           WEB / f'{banque}_diffusion.onnx')


if __name__ == '__main__':
    if sys.argv[1:] == ['partage']:  # seulement voix.json
        print(partage())
        sys.exit()
    if sys.argv[1:] == ['hauteur']:  # seulement le modèle de hauteur (chantier 04b)
        with tempfile.TemporaryDirectory(dir='livraisons/04/modeles') as d:
            hauteur(Path(d))
        sys.exit()
    if sys.argv[1:] == ['ppocr']:  # seulement PP-OCR (chantier 07)
        ppocr()
        sys.exit()
    if sys.argv[1:] == ['vocodeur']:  # seulement la retouche du vocodeur déjà préparé (sans ScatterND)
        phase_libre(WEB / 'vocoder.onnx')
        sys.exit()
    WEB.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir='livraisons/04/modeles') as d:
        tmp = Path(d)
        for b in sys.argv[1:] or ('llane', 'albus'):
            prepare(b, tmp)
            print(b, 'prêt', flush=True)
        modele_sans_hasard.SORTIE = tmp
        modele_sans_hasard.variantes('vocoder', modele_sans_hasard.SOURCES['vocoder'])
        poids_fp16.en_fp16(tmp / 'vocoder_sans_hasard.onnx', WEB / 'vocoder.onnx')
        phase_libre(WEB / 'vocoder.onnx')
        hauteur(tmp)
    ppocr()
    partage()
    for f in sorted(WEB.iterdir()):
        print(f'{f.name}: {f.stat().st_size / 1e6:.1f} Mo')
