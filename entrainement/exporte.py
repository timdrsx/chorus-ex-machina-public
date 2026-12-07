"""Export ONNX d'un transformeur de homr (poids .pth du modèle 465 ou d'un affinage) et lecteur prêt à lancer.

Fait un dossier livraisons/01/lecteurs/<nom>/ : copie du paquet homr du commit du modèle 465 (livraisons/01/homr-465,
AGPL-3.0), encodeur et décodeur ONNX en float32 (ceux que homr prend sur processeur) sous les noms qu'il attend,
réseau de segmentation des portées repris de homr 0.7.0 (le même, segnet 308). À côté, <nom>.cmd lance ce homr
sur une image (même interface que homr.exe, pour banc_lecteur.py) avec l'environnement livraisons/01/venv_homr_main.

Contrôle : sur une portée de validation, l'encodeur ONNX doit redonner la sortie de PyTorch (écart affiché).

Usage : .venv-gpu/Scripts/python.exe -X utf8 entrainement/exporte.py poids.pth nom
"""
import os
import pickle
import shutil
import sys
from pathlib import Path

import numpy as np
import torch

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
LIVRAISON = RACINE / 'livraisons' / '01'
HOMR = LIVRAISON / 'homr-465'
SEGNET = RACINE / 'essais' / 'venv_homr' / 'Lib' / 'site-packages' / 'homr' / 'segmentation'
sys.path.insert(0, str(HOMR))
for _var, _dossier in (('TMP', 'tmp'), ('TEMP', 'tmp'), ('TORCH_HOME', 'cache/torch'), ('HF_HOME', 'cache/huggingface')):
    os.environ[_var] = str(next((p for p in RACINE.parents if p.name == 'Chorus ex machina'), RACINE.parent) / _dossier)

LANCEUR = r'''@echo off
rem homr (code du modele 465) avec les poids de {nom} : dossier livraisons\01\lecteurs\{nom}
set PYTHONUTF8=1
set "L=%~dp0.."
"%L%\venv_homr_main\Scripts\python.exe" -X utf8 -c "import sys; sys.path.insert(0, sys.argv.pop(1)); sys.argv = ['homr', '--no-title'] + sys.argv[1:]; from homr.main import main; main()" "%~dp0{nom}" %*
'''


def poids_separes(chemin):
    """Poids de l'encodeur et du décodeur (sans le préfixe net. du ScoreDecoder), comme split_weights de homr."""
    try:
        etat = torch.load(chemin, map_location='cpu', weights_only=True)
    except pickle.UnpicklingError:
        # points de sauvegarde d'affine.py écrits depuis la carte (tenseurs DirectML) : nos propres fichiers
        if (LIVRAISON / 'points').resolve() not in Path(chemin).resolve().parents:
            raise
        etat = torch.load(chemin, map_location='cpu', weights_only=False)
    enc = {k[len('encoder.'):]: v for k, v in etat.items() if k.startswith('encoder.')}
    dec = {k[len('decoder.net.'):]: v for k, v in etat.items() if k.startswith('decoder.net.')}
    if not enc or not dec:
        raise SystemExit(f'{chemin} : pas de poids encoder.* / decoder.net.*')
    return enc, dec


def exporte_encodeur(cfg, enc, sortie):
    from training.architecture.transformer.encoder import get_encoder
    m = get_encoder(cfg)
    m.load_state_dict(enc, strict=True)
    m.eval()
    x = torch.randn(1, 1, cfg.max_height, cfg.max_width).float()
    torch.onnx.export(m, x, str(sortie), export_params=True, opset_version=17, do_constant_folding=True,
                      input_names=['input'], output_names=['output'])
    return m


class _Decodeur(torch.nn.Module):
    """Entrées et sorties du décodeur ONNX de homr (DecoderWrapper de training/onnx/convert.py, qu'on n'importe pas :
    ce module tire pytorch_lightning pour le réseau de segmentation)."""

    def __init__(self, net):
        super().__init__()
        self.model = net

    def forward(self, rhythms, pitchs, lifts, articulations, slurs, context, cache_len, *cache):
        sorties = self.model(
            rhythms=rhythms, pitchs=pitchs, lifts=lifts, articulations=articulations, slurs=slurs, context=context,
            cache_len=cache_len, mask=None, cache=cache, return_center_of_attention=True)
        # rythmes, hauteurs, altérations, positions, articulations, liaisons, (état caché, écarté), attention, cache
        return (*sorties[:6], sorties[7], *sorties[8:])


def exporte_decodeur(cfg, dec, sortie):
    """Comme training/onnx/convert.convert_decoder de homr, avec nos chemins."""
    from training.architecture.transformer.decoder import get_score_wrapper, init_cache
    m = get_score_wrapper(cfg, attn_flash=False)
    m.load_state_dict(dec, strict=True)
    m.eval()
    enveloppe = _Decodeur(m).eval()
    cache, noms_in, noms_out, axes, longueur = init_cache(0, torch.device('cpu'))
    jetons = [torch.randint(0, n, (1, 1)).long() for n in (cfg.num_rhythm_tokens, cfg.num_pitch_tokens,
                                                           cfg.num_lift_tokens, cfg.num_articulation_tokens,
                                                           cfg.num_slur_tokens)]
    contexte = torch.randn((1, 1280, cfg.encoder_dim)).float()
    axes['context'] = {1: 'cache_exists'}
    torch.onnx.export(
        enveloppe, (*jetons, contexte, torch.tensor([longueur]).long(), *cache), str(sortie),
        input_names=['rhythms', 'pitchs', 'lifts', 'articulations', 'slurs', 'context', 'cache_len', *noms_in],
        output_names=['out_rhythms', 'out_pitchs', 'out_lifts', 'out_positions', 'out_articulations', 'out_slurs',
                      'attention', *noms_out],
        dynamic_axes=axes, opset_version=18, do_constant_folding=True, export_params=True, dynamo=False)


def controle_encodeur(cfg, m, chemin):
    import onnxruntime as ort
    x = torch.rand(1, 1, cfg.max_height, cfg.max_width)
    with torch.no_grad():
        ref = m(x).numpy()
    lu = ort.InferenceSession(str(chemin)).run(None, {'input': x.numpy()})[0]
    return float(np.abs(ref - lu).max()), float(np.abs(ref).max())


def main():
    poids, nom = Path(sys.argv[1]), sys.argv[2]
    from homr.segmentation.config import model_name as segnet
    from homr.transformer.configs import Config
    cfg = Config()
    dossier = LIVRAISON / 'lecteurs' / nom
    shutil.rmtree(dossier, ignore_errors=True)
    shutil.copytree(HOMR / 'homr', dossier / 'homr', ignore=shutil.ignore_patterns('__pycache__', '*.onnx'))
    shutil.copy(SEGNET / f'{segnet}.onnx', dossier / 'homr' / 'segmentation')
    trans = dossier / 'homr' / 'transformer'
    enc, dec = poids_separes(poids)
    m = exporte_encodeur(cfg, enc, trans / Path(cfg.filepaths.encoder_path).name)
    ecart, echelle = controle_encodeur(cfg, m, trans / Path(cfg.filepaths.encoder_path).name)
    print(f'encodeur ONNX : écart max {ecart:.2e} (sorties jusqu\'à {echelle:.2f})', flush=True)
    exporte_decodeur(cfg, dec, trans / Path(cfg.filepaths.decoder_path).name)
    (LIVRAISON / 'lecteurs' / f'{nom}.cmd').write_text(LANCEUR.format(nom=nom), encoding='ascii')
    print(f'lecteur prêt : livraisons/01/lecteurs/{nom}.cmd', flush=True)


if __name__ == '__main__':
    main()
