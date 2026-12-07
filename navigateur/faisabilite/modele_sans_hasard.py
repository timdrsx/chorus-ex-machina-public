"""Copies des modèles DiffSinger où le hasard vient de l'extérieur, pour comparer Python et navigateur au bit près.

Les modèles acoustique et vocodeur tirent du bruit en interne (RandomNormalLike, RandomUniformLike,
RandomUniform) : deux rendus de la même phrase diffèrent. On fabrique deux variantes :
  - « temoin » : le modèle d'origine qui rend aussi, en sorties supplémentaires, le bruit qu'il a tiré ;
  - « sans_hasard » : chaque tirage remplacé par une entrée du même nom ; on lui donne le bruit du témoin.
Même entrées + même bruit : l'écart Python / navigateur ne vient plus que du calcul.

  navigateur/.outils/Scripts/python.exe -u navigateur/faisabilite/modele_sans_hasard.py [albus_acoustic ...]
Écrit livraisons/04/modeles/{albus_acoustic,llane_acoustic,vocoder}_{temoin,sans_hasard}.onnx (hors git, ~1 Go).
"""
import sys
from pathlib import Path

import onnx
from onnx import TensorProto, helper


# le vocodeur est le même fichier pour les deux voix
SOURCES = {f'{b}_acoustic': f'outil/voix/{b}/files/acoustic.onnx' for b in ('albus', 'llane')}
SOURCES['vocoder'] = 'outil/voix/albus/tgm_hifigan/tgm_hifigan_v110.onnx'
SORTIE = Path('livraisons/04/modeles')


def variantes(nom, chemin):
    m = onnx.load(chemin)
    hasard = [n for n in m.graph.node if n.op_type.startswith('Random')]
    temoin = onnx.ModelProto()
    temoin.CopyFrom(m)
    for n in hasard:
        temoin.graph.output.append(helper.make_tensor_value_info(n.output[0], TensorProto.FLOAT, None))
    onnx.save(temoin, str(SORTIE / f'{nom}_temoin.onnx'))
    for n in hasard:
        m.graph.input.append(helper.make_tensor_value_info(n.output[0], TensorProto.FLOAT, None))
        m.graph.node.remove(n)
    onnx.save(m, str(SORTIE / f'{nom}_sans_hasard.onnx'))
    return [n.output[0] for n in hasard]


if __name__ == '__main__':
    SORTIE.mkdir(parents=True, exist_ok=True)
    for nom in sys.argv[1:] or SOURCES:
        print(nom, variantes(nom, SOURCES[nom]))
