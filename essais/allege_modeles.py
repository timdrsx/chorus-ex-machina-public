"""Modèles allégés pour la synthèse (chantier 02), fabriqués à partir des modèles d'origine des voix.

Les voix LUNAI (licence non commerciale) ne sont jamais publiées : les fichiers produits restent dans
livraisons/02/modeles/ (hors git). Le modèle acoustique est le même pour Albus et Llane.

Variantes :
  vocodeur_2d.onnx         convolutions 1D réécrites en 2D (hauteur 1) : onnxruntime y applique ses noyaux de
                           convolution en blocs (NCHWc), plus rapides sur x64 ; calcul identique.
  vocodeur_2d_int8.onnx    idem, poids et activations des convolutions en int8 (quantification statique QDQ,
                           étalonnée sur des phrases du réglage seulement).
  vocodeur_int8.onnx       quantification statique sans réécriture 2D.
  vocodeur_2d_int8_e01.onnx, vocodeur_2d_int8_e012.onnx
                           int8 seulement dans les blocs résiduels des premiers étages de suréchantillonnage
                           (0-1 : 63 % du calcul de ces blocs, 0-2 : 84 %) ; les étages proches de la forme
                           d'onde, la source harmonique et les convolutions d'entrée / sortie restent en float32.
  vocodeur_fp16.onnx       poids stockés en float16 (fichier moitié moins lourd), calcul en float32.
  acoustique_fp16.onnx     idem pour le modèle acoustique.
  acoustique_int8.onnx     produits matriciels en int8 (quantification dynamique).
  NOM_morceaux.onnx        vocodeur NOM dont le hasard de la source (phases de départ, bruit) est donné en entrée,
                           pour le vocodeur par morceaux à phase reprise de chant.py (idée et première version :
                           chantier 03, essais/gpu_chant.py vocodeur_libre).

Usage (depuis la racine, avec un Python qui a « onnx », par exemple .venv-02) :
  python -X utf8 essais/allege_modeles.py etalonnage [n]   n phrases du réglage → livraisons/02/etalonnage.npz
                                                           (à lancer avec .venv : il faut le moteur)
  python -X utf8 essais/allege_modeles.py modeles          fabrique toutes les variantes
  python -X utf8 essais/allege_modeles.py partiels         seulement les vocodeurs int8 par étages
  python -X utf8 essais/allege_modeles.py origines         refait origines.json (modèle d'origine de chaque variante)
  python -X utf8 essais/allege_modeles.py fp16 NOM...      NOM_fp16.onnx : poids float restants en float16
  python -X utf8 essais/allege_modeles.py morceaux NOM...  NOM_morceaux.onnx (voir ci-dessus)
  python -X utf8 essais/allege_modeles.py livraison [dossier]
                                                           seulement les modèles utilisés par l'appli (défaut et
                                                           brouillon, chant.py) et origines.json, dans dossier
                                                           (par défaut livraisons/02/modeles) ; il faut l'étalonnage
"""
import sys
from pathlib import Path

import numpy as np

LIV = Path('livraisons/02')
MODELES = LIV / 'modeles'
VOIX = Path('outil/voix/albus')
ACOUSTIQUE = VOIX / 'files' / 'acoustic.onnx'
VOCODEUR = VOIX / 'tgm_hifigan' / 'tgm_hifigan_v110.onnx'
ETALONNAGE = LIV / 'etalonnage.npz'


def propre(m):
    """Un seul import par domaine d'opérateurs (le modèle acoustique en déclare deux, ce qui gêne les outils)."""
    import onnx
    ops = {}
    for o in m.opset_import:
        ops[o.domain] = max(ops.get(o.domain, 0), o.version)
    del m.opset_import[:]
    m.opset_import.extend(onnx.helper.make_opsetid(k, v) for k, v in ops.items())
    return m


def conv2d(m):
    """Chaque convolution 1D devient une convolution 2D de hauteur 1, entourée d'Unsqueeze / Squeeze."""
    import onnx
    from onnx import helper, numpy_helper
    g = m.graph
    poids = {i.name: i for i in g.initializer}
    g.initializer.append(numpy_helper.from_array(np.array([2], np.int64), 'axe_hauteur'))
    noeuds = []
    for n in g.node:
        w = poids.get(n.input[1]) if n.op_type in ('Conv', 'ConvTranspose') and len(n.input) > 1 else None
        if w is None or len(w.dims) != 3:
            noeuds.append(n)
            continue
        w.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(w)[:, :, None, :].copy(), w.name))
        attrs = {}
        for at in n.attribute:
            v = helper.get_attribute_value(at)
            if at.name in ('kernel_shape', 'strides', 'dilations', 'output_padding'):
                v = [1] + list(v)
            elif at.name == 'pads':
                v = [0, v[0], 0, v[1]]
            attrs[at.name] = v
        x4, y4 = f'{n.output[0]}_4d_in', f'{n.output[0]}_4d'
        noeuds.append(helper.make_node('Unsqueeze', [n.input[0], 'axe_hauteur'], [x4]))
        noeuds.append(helper.make_node(n.op_type, [x4] + list(n.input[1:]), [y4], name=n.name, **attrs))
        noeuds.append(helper.make_node('Squeeze', [y4, 'axe_hauteur'], [n.output[0]]))
    del g.node[:]
    g.node.extend(noeuds)
    onnx.checker.check_model(m)
    return m


def poids_fp16(m, minimum=1024):
    """Poids float32 de plus de « minimum » valeurs stockés en float16, remis en float32 par un Cast (replié par
    onnxruntime au chargement) : même calcul, fichier deux fois plus léger. Sous-graphes compris."""
    import onnx
    from onnx import helper, numpy_helper

    def graphe(g):
        casts = []
        garde = []
        for i in g.initializer:
            if i.data_type == onnx.TensorProto.FLOAT and np.prod(i.dims) >= minimum:
                a = numpy_helper.to_array(i).astype(np.float16)
                garde.append(numpy_helper.from_array(a, i.name + '_fp16'))
                casts.append(helper.make_node('Cast', [i.name + '_fp16'], [i.name], to=onnx.TensorProto.FLOAT))
            else:
                garde.append(i)
        del g.initializer[:]
        g.initializer.extend(garde)
        noeuds = list(g.node)
        for n in noeuds:
            for at in n.attribute:
                if at.type == onnx.AttributeProto.GRAPH:
                    graphe(at.g)
        del g.node[:]
        g.node.extend(casts + noeuds)

    graphe(m.graph)
    return m


class Lecteur:
    """Données d'étalonnage (mel, f0) pour la quantification statique du vocodeur."""

    def __init__(self):
        d = np.load(ETALONNAGE)
        n = int(d['n'])
        self.it = iter([{'mel': d[f'mel{i}'], 'f0': d[f'f0{i}']} for i in range(n)])

    def get_next(self):
        return next(self.it, None)


def libre(m):
    """Vocodeur dont le hasard est donné en entrée (chant.PHASES [1, 1, 9], chant.BRUIT [1, trames × 512, 9]) ; le
    ScatterND qui met à 0 la phase de la fondamentale est retiré, c'est l'appelant qui la donne. Repris du chantier 03
    (essais/gpu_chant.py, vocodeur_libre), lui-même tiré du chantier 04."""
    from onnx import TensorProto, helper
    phases = '/generator/m_source/l_sin_gen/RandomUniform_output_0'
    for n in [n for n in m.graph.node if n.op_type.startswith('Random')]:
        m.graph.input.append(helper.make_tensor_value_info(n.output[0], TensorProto.FLOAT, None))
        m.graph.node.remove(n)
    sc = next(n for n in m.graph.node if n.op_type == 'ScatterND' and n.input[0] == phases)
    for n in m.graph.node:
        n.input[:] = [phases if x == sc.output[0] else x for x in n.input]
    m.graph.node.remove(sc)
    lus = {x for n in m.graph.node for x in n.input}
    for t in [t for t in m.graph.initializer if t.name not in lus]:
        m.graph.initializer.remove(t)
    return m


def vocodeur_int8(src, dst):
    from onnxruntime.quantization import CalibrationMethod, QuantFormat, QuantType, quantize_static
    quantize_static(str(src), str(dst), Lecteur(), quant_format=QuantFormat.QDQ, per_channel=True,
                    activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8,
                    op_types_to_quantize=['Conv', 'ConvTranspose'], calibrate_method=CalibrationMethod.MinMax)


ETAGES = {'e01': (0, 1), 'e012': (0, 1, 2)}
NOYAUX = 3  # blocs résiduels par étage (resblocks.{3 * étage + j})


def vocodeur_int8_etages(src, dst, etages):
    """Quantification statique des seules convolutions des blocs résiduels des étages donnés."""
    import onnx
    from onnxruntime.quantization import CalibrationMethod, QuantFormat, QuantType, quantize_static
    noeuds = []
    for n in onnx.load(str(src)).graph.node:
        parties = n.name.split('/')
        if (n.op_type == 'Conv' and len(parties) > 2 and parties[2].startswith('resblocks.')
                and int(parties[2].split('.')[1]) // NOYAUX in etages):
            noeuds.append(n.name)
    quantize_static(str(src), str(dst), Lecteur(), quant_format=QuantFormat.QDQ, per_channel=True,
                    activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8, nodes_to_quantize=noeuds,
                    op_types_to_quantize=['Conv'], calibrate_method=CalibrationMethod.MinMax)
    print(dst.name, len(noeuds), 'convolutions en int8', flush=True)


def un_fil():
    """Sessions d'onnxruntime (dont celle de l'étalonnage) limitées à un fil : machine partagée."""
    import onnxruntime as ort
    base = ort.SessionOptions

    def options():
        so = base()
        so.intra_op_num_threads = 1
        return so

    ort.SessionOptions = options


def partiels():
    un_fil()
    for nom, etages in ETAGES.items():
        vocodeur_int8_etages(MODELES / 'vocodeur_2d.onnx', MODELES / f'vocodeur_2d_int8_{nom}.onnx', etages)
    origines()


def origines(dossier=MODELES):
    """origines.json : empreinte du modèle d'origine de chaque variante (chant.allege n'utilise une variante que
    pour une voix dont le modèle est ce fichier-là)."""
    import json
    sys.path.insert(0, 'appli')
    from moteur import chant
    out = {f.name: list(chant._empreinte(ACOUSTIQUE if f.name.startswith('acoustique') else VOCODEUR))
           for f in sorted(dossier.glob('*.onnx'))}
    (dossier / 'origines.json').write_text(json.dumps(out, indent=1), encoding='utf-8')
    print(len(out), 'variantes dans origines.json')


def modeles():
    import onnx
    from onnxruntime.quantization import QuantType, quantize_dynamic
    MODELES.mkdir(parents=True, exist_ok=True)
    tmp = MODELES / 'acoustique_propre.onnx'
    onnx.save(propre(onnx.load(str(ACOUSTIQUE))), str(tmp))
    onnx.save(poids_fp16(onnx.load(str(tmp))), str(MODELES / 'acoustique_fp16.onnx'))
    quantize_dynamic(str(tmp), str(MODELES / 'acoustique_int8.onnx'), weight_type=QuantType.QInt8,
                     op_types_to_quantize=['MatMul'])
    tmp.unlink()
    onnx.save(conv2d(onnx.load(str(VOCODEUR))), str(MODELES / 'vocodeur_2d.onnx'))
    onnx.save(poids_fp16(onnx.load(str(VOCODEUR))), str(MODELES / 'vocodeur_fp16.onnx'))
    onnx.save(poids_fp16(onnx.load(str(MODELES / 'vocodeur_2d.onnx'))), str(MODELES / 'vocodeur_2d_fp16.onnx'))
    if ETALONNAGE.exists():
        vocodeur_int8(VOCODEUR, MODELES / 'vocodeur_int8.onnx')
        vocodeur_int8(MODELES / 'vocodeur_2d.onnx', MODELES / 'vocodeur_2d_int8.onnx')
    else:
        print('pas de données d\'étalonnage : lancer d\'abord « etalonnage » (vocodeurs int8 non faits)')
    origines()
    for f in sorted(MODELES.glob('*.onnx')):
        print(f'{f.name:28s} {f.stat().st_size / 1e6:7.1f} Mo')


def livraison(dossier=MODELES):
    """Les trois modèles de l'appli (chant.py) : acoustique_fp16 et vocodeur_2d_fp16_morceaux (défaut),
    vocodeur_2d_int8_e012_fp16_morceaux (brouillon), mêmes étapes que modeles, partiels, fp16 et morceaux."""
    import onnx
    if not ETALONNAGE.exists():
        sys.exit("pas de données d'étalonnage : lancer d'abord « etalonnage » avec .venv")
    un_fil()
    dossier.mkdir(parents=True, exist_ok=True)
    onnx.save(poids_fp16(propre(onnx.load(str(ACOUSTIQUE)))), str(dossier / 'acoustique_fp16.onnx'))
    tmp_2d, tmp_e012 = dossier / 'vocodeur_2d_tmp.onnx', dossier / 'vocodeur_2d_int8_e012_tmp.onnx'
    onnx.save(conv2d(onnx.load(str(VOCODEUR))), str(tmp_2d))
    onnx.save(libre(poids_fp16(onnx.load(str(tmp_2d)))), str(dossier / 'vocodeur_2d_fp16_morceaux.onnx'))
    vocodeur_int8_etages(tmp_2d, tmp_e012, ETAGES['e012'])
    onnx.save(libre(poids_fp16(onnx.load(str(tmp_e012)))), str(dossier / 'vocodeur_2d_int8_e012_fp16_morceaux.onnx'))
    tmp_2d.unlink()
    tmp_e012.unlink()
    origines(dossier)
    for f in sorted(dossier.glob('*.onnx')):
        print(f'{f.name:40s} {f.stat().st_size / 1e6:7.1f} Mo')


def etalonnage(n):
    """Mel et f0 de n phrases du réglage (rendus de référence), coupées à 6 s pour tenir en mémoire."""
    sys.path.insert(0, 'appli')
    sys.path.insert(0, 'essais')
    import banc_synthese as B
    from moteur import chant
    vus = {}
    feeds = []
    for bq, st, notes, gap, p in B.phrases_banc(n, 'reglage'):
        b = B.banque(bq, st, {})
        orig = b.vocoder

        class Capture:
            def run(self, sorties, feed, *options):
                feeds.append({k: v[:, :520].copy() for k, v in feed.items()})
                return orig.run(sorties, feed, *options)

        b.vocoder = Capture()
        chant.rend_phrase(b, notes, gap, p)
        b.vocoder = orig
        vus[bq] = vus.get(bq, 0) + 1
    data = {'n': len(feeds)}
    for i, f in enumerate(feeds):
        data[f'mel{i}'] = f['mel']
        data[f'f0{i}'] = f['f0']
    np.savez(ETALONNAGE, **data)
    print(len(feeds), 'phrases', vus)


if __name__ == '__main__':
    if sys.argv[1] == 'etalonnage':
        etalonnage(int(sys.argv[2]) if len(sys.argv) > 2 else 24)
    elif sys.argv[1] == 'modeles':
        modeles()
    elif sys.argv[1] == 'partiels':
        partiels()
    elif sys.argv[1] == 'origines':
        origines()
    elif sys.argv[1] == 'morceaux':
        import onnx
        for nom in sys.argv[2:]:
            onnx.save(libre(onnx.load(str(MODELES / f'{nom}.onnx'))), str(MODELES / f'{nom}_morceaux.onnx'))
            print(f'{nom}_morceaux.onnx', [i.name for i in onnx.load(str(MODELES / f'{nom}_morceaux.onnx')).graph.input])
        origines()
    elif sys.argv[1] == 'livraison':
        livraison(Path(sys.argv[2]) if len(sys.argv) > 2 else MODELES)
    elif sys.argv[1] == 'fp16':
        import onnx
        for nom in sys.argv[2:]:
            onnx.save(poids_fp16(onnx.load(str(MODELES / f'{nom}.onnx'))), str(MODELES / f'{nom}_fp16.onnx'))
            print(f'{nom}_fp16.onnx {(MODELES / f"{nom}_fp16.onnx").stat().st_size / 1e6:.1f} Mo')
        origines()
