"""Affinage du transformeur de homr (modèle 465, qui lit deux voix par portée) sur nos faux scans de portées.

Code et poids de homr : dépôt liebharc/homr (AGPL-3.0), au commit 7d97c3c (celui du modèle 465), extrait dans
livraisons/01/homr-465 (`git -C livraisons/01/homr-src worktree add ../homr-465 7d97c3c`) ; poids
pytorch_model_465-*.pth (release « checkpoints » du dépôt) dans livraisons/01/poids. Le modèle dérivé reste AGPL.

Carte AMD sans CUDA : DirectML (torch-directml, environnement .venv-gpu), en float32, petits lots et accumulation de
gradient. Nos vérités ne connaissent ni les liaisons ni les articulations (sauf le point d'orgue) : ces deux
branches ne comptent pas dans la perte, pour ne pas apprendre au modèle à les ignorer.

Validation pendant l'entraînement : perte sur des portées des chants tenus à l'écart (index_validation.txt, jamais
du contrôle). Points de sauvegarde et journal des courbes dans livraisons/01/points.

Usage : .venv-gpu/Scripts/python.exe -X utf8 entrainement/affine.py [portees_vues] [--reprise] [--cpu]
            [--accolades] [--depart=poids.pth] [--lot=1]
  --accolades : ajoute les paires de portées lues ensemble (index_*_accolades.txt de donnees.py), moitié des
  portées de validation ; --depart : poids de départ (sinon le modèle 465 d'origine) ; --sans-armure : le jeton
  d'armure ne compte pas dans la perte (nos chants n'ont presque pas d'armures de 4 dièses ou plus).
  AFFINE_DONNEES, AFFINE_POINTS : autres dossiers de données et de points sous livraisons/01.
"""
import gc
import json
import os
import random
import sys
import time
from pathlib import Path

import torch

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
LIVRAISON = RACINE / 'livraisons' / '01'
HOMR = LIVRAISON / 'homr-465'
POIDS = next(iter(sorted((LIVRAISON / 'poids').glob('pytorch_model_465-*.pth'))), None)
# dossiers des données et des points : AFFINE_DONNEES, AFFINE_POINTS (noms sous livraisons/01) pour un autre jeu
DONNEES = LIVRAISON / os.environ.get('AFFINE_DONNEES', 'donnees')
POINTS = LIVRAISON / os.environ.get('AFFINE_POINTS', 'points')
sys.path.insert(0, str(HOMR))
# temporaires et caches à côté du dépôt
for _var, _dossier in (('TMP', 'tmp'), ('TEMP', 'tmp'), ('TORCH_HOME', 'cache/torch'), ('HF_HOME', 'cache/huggingface')):
    os.environ[_var] = str(RACINE.parent / _dossier)

# lot de 8 effectif ; un lot de 8 ne tient pas dans les 8 Go de la carte, et quand l'écran et le navigateur en
# prennent 4, même le lot de 2 n'y tient plus : --lot=1 (accumulation sur 8)
LOT = int(next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--lot=')), 2))
ACCUMULATION = 8 // LOT
TAUX = 1e-5  # celui de l'affinage de homr (training/transformer/train.py, fine_tune)
# part des jetons précédents pris dans la vérité (scheduled sampling de homr : 1 -> 0,7). À 1, une seule passe
# avant : 0,28 portée/s sur la RX 6600 XT avec la seconde passe, trop lent pour un affinage de quelques heures
ECHANTILLONNAGE = 1.0
VALIDATION, TOUS_LES = 160, 2000  # portées de validation, et fréquence de la validation (en portées vues)
OUVRIERS = 2  # processus de préparation des images (mémoire vive comptée : 5 Go pour tout le chantier)


SANS_ARMURE = '--sans-armure' in sys.argv


def _vocabulaire():
    from homr.transformer.vocabulary import Vocabulary
    v = Vocabulary()
    if len(v.rhythm) in (len(v.pitch), len(v.lift), len(v.position), len(v.articulation), len(v.slur)):
        raise SystemExit('la branche des rythmes ne se reconnaît pas à sa taille')
    return v


VOCABULAIRE = _vocabulaire()
ARMURES = torch.tensor([i for nom, i in VOCABULAIRE.rhythm.items() if nom.startswith('keySignature')])


def appareil():
    if '--cpu' in sys.argv:
        return torch.device('cpu')
    import torch_directml
    return torch_directml.device()


def _corrige_directml(decodeur):
    """Deux défauts de DirectML dans les pertes de homr, contournés sans toucher à son code :
    - le produit d'un tenseur réel par un masque booléen y reste booléen : la perte de cohérence
      (calConsistencyLoss) échoue sur une soustraction de booléens ; le masque y passe en réels ;
    - F.cross_entropy avec lissage des étiquettes y donne une perte fausse (rythme : 7,6 au lieu de 1,1 sur
      processeur, mêmes poids, mêmes portées) et son gradient ne revient pas (« tensor does not have a device ») ;
      elle est refaite à la main, identique sur processeur."""
    if getattr(decodeur, '_corrige_directml', False):
        return
    origine = decodeur.calConsistencyLoss

    def coherence(self, *branches, gamma=10):
        *logits, mask = branches
        return origine(self, *logits, mask.float(), gamma=gamma)

    def entropie_croisee(self, logits, target, label_smoothing=0.0, weights=None):
        if weights is not None:
            raise NotImplementedError('poids par classe')
        # ni gather ni scatter (faux ou refusés par DirectML au retour du gradient) : produit par un « un parmi n »
        logp = torch.log_softmax(logits.float(), dim=-1)
        valide = target != self.ignore_index
        if SANS_ARMURE and logits.shape[-1] == len(VOCABULAIRE.rhythm):
            # --sans-armure : le jeton d'armure ne compte pas dans la perte de la branche des rythmes (il reste
            # dans le contexte) ; nos chants n'ont presque pas d'armures à 4 dièses ou plus, et l'affinage
            # apprenait à lire 2 dièses pour 4 (rangs 2 et 15 du banc de réglage)
            armure = (target.unsqueeze(-1) == ARMURES.to(target.device)).float().sum(dim=-1) > 0
            valide = valide & ~armure
        classes = torch.arange(logits.shape[-1], device=logits.device)
        nll = -(logp * (target.unsqueeze(-1) == classes).float()).sum(dim=-1)
        if label_smoothing:
            nll = (1 - label_smoothing) * nll - label_smoothing * logp.mean(dim=-1)
        v = valide.float()
        return (nll * v).sum() / v.sum().clamp(min=1.0)
    decodeur.calConsistencyLoss = coherence
    decodeur.cross_entropy = entropie_croisee
    decodeur._corrige_directml = True


class _NormeCouche(torch.nn.Module):
    """nn.LayerNorm écrit à la main : sous DirectML, le retour du gradient d'une LayerNorm sans poids ou sans biais
    (celles de x-transformers) échoue (« tensor does not have a device »). Mêmes paramètres, mêmes noms."""

    def __init__(self, ln):
        super().__init__()
        self.dims = tuple(range(-len(ln.normalized_shape), 0))
        self.eps = ln.eps
        self.register_parameter('weight', ln.weight)
        self.register_parameter('bias', ln.bias)

    def forward(self, x):
        mu = x.mean(dim=self.dims, keepdim=True)
        var = (x - mu).pow(2).mean(dim=self.dims, keepdim=True)
        y = (x - mu) / torch.sqrt(var + self.eps)
        if self.weight is not None:
            y = y * self.weight
        if self.bias is not None:
            y = y + self.bias
        return y


class _GLU(torch.nn.Module):
    """nn.GLU écrit à la main : aten::glu n'existe pas sous DirectML et repasse par le processeur (aller-retour de la
    carte à chaque attention, attn_on_attn de homr : 16 par passe) ; 10 fois plus rapide sur la RX 6600 XT."""

    def __init__(self, dim=-1):
        super().__init__()
        self.dim = dim

    def forward(self, x):
        a, b = x.chunk(2, dim=self.dim)
        return a * torch.sigmoid(b)


def _remplace_normes(modele):
    for nom, mod in list(modele.named_modules()):
        nouveau = None
        if isinstance(mod, torch.nn.LayerNorm) and (mod.weight is None or mod.bias is None):
            nouveau = _NormeCouche(mod)
        elif isinstance(mod, torch.nn.GLU):
            nouveau = _GLU(mod.dim)
        if nouveau is not None:
            parent, _, feuille = nom.rpartition('.')
            setattr(modele.get_submodule(parent) if parent else modele, feuille, nouveau)


def depart():
    return Path(next((a.split('=', 1)[1] for a in sys.argv if a.startswith('--depart=')), POIDS))


def charge(dev, poids=None):
    from homr.transformer.configs import Config
    from training.architecture.transformer.decoder import ScoreDecoder
    from training.architecture.transformer.tromr_arch import TrOMR
    _corrige_directml(ScoreDecoder)
    cfg = Config()
    m = TrOMR(cfg)
    _remplace_normes(m)
    etat = torch.load(poids or POIDS, map_location='cpu', weights_only=True)
    manque, trop = m.load_state_dict(etat, strict=False)
    if manque:
        raise SystemExit(f'poids manquants : {manque[:5]}')
    return m.to(dev), cfg


def jeu(index, cfg, validation):
    from training.transformer.data_loader import DataLoader, _filter_valid_samples
    noms = [index] + ([index.replace('.txt', '_accolades.txt')] if '--accolades' in sys.argv else [])
    lignes = []
    for nom in noms:
        # mêmes filtres que homr : séquences trop longues, trop de lignes supplémentaires
        li = _filter_valid_samples((DONNEES / nom).read_text(encoding='utf-8').splitlines())
        if validation:
            random.Random(0).shuffle(li)
            li = li[:VALIDATION // len(noms)]
        lignes += li
    return DataLoader(lignes, cfg, is_validation=validation)


def perte(m, lot, dev, sampling):
    entree = {k: v.to(dev) for k, v in lot.items()}
    out = m(**entree, sampling_prob=sampling)
    utile = out['loss'] - out['loss_slurs'] - out['loss_articulations']
    # une seule copie de la carte vers le processeur par pas (chacune attend la fin des calculs)
    noms = [k for k in out if k.startswith('loss')]
    valeurs = torch.stack([out[k].detach().float().reshape(()) for k in noms]).cpu().tolist()
    return utile, dict(zip(noms, valeurs))


@torch.no_grad()
def lots_fixes(val):
    """Les lots de validation, préparés une fois : les abîmages de homr ne sont pas tous tirés avec une graine,
    et une validation qui change d'une fois à l'autre brouille les courbes (environ 200 Mo)."""
    return list(torch.utils.data.DataLoader(val, batch_size=1, num_workers=0))  # lot de 1 : la carte est pleine


@torch.no_grad()
def valide(m, val, dev):
    """Pertes moyennes sur les portées de validation, sans graphe de gradient (sinon la carte déborde)."""
    m.eval()
    tot, n = {}, 0
    for lot in val:
        _, d = perte(m, lot, dev, 1.0)
        for k, v in d.items():
            tot[k] = tot.get(k, 0.0) + v
        n += 1
    m.train()
    return {k: v / max(1, n) for k, v in tot.items()}


def main():
    vues_max = int(next((a for a in sys.argv[1:] if a.isdigit()), 15000))
    dev = appareil()
    m, cfg = charge(dev, depart())
    POINTS.mkdir(parents=True, exist_ok=True)
    journal = POINTS / 'journal.jsonl'
    opt = torch.optim.AdamW([p for p in m.parameters() if p.requires_grad], lr=TAUX, weight_decay=0.05)
    vues = 0
    dernier = POINTS / 'dernier.pt'
    if '--reprise' in sys.argv and dernier.exists():
        etat = torch.load(dernier, map_location='cpu', weights_only=False)
        m.load_state_dict(etat['modele'])
        opt.load_state_dict(etat['opt'])
        vues = etat['vues']
        print(f'reprise à {vues} portées vues', flush=True)
    ent, val = jeu('index_entrainement.txt', cfg, False), lots_fixes(jeu('index_validation.txt', cfg, True))
    print(f'{len(ent)} portées d\'entraînement, {len(val) * LOT} de validation, appareil {dev}', flush=True)
    if vues == 0:
        v0 = valide(m, val, dev)
        print('validation au départ', v0, flush=True)
        with open(journal, 'a', encoding='utf-8') as fj:
            fj.write(json.dumps({'vues': 0, 'validation': v0}) + '\n')
    charge_lots = torch.utils.data.DataLoader(ent, batch_size=LOT, shuffle=True, num_workers=OUVRIERS, drop_last=True,
                                              persistent_workers=True, generator=torch.Generator().manual_seed(vues))
    m.train()
    t0, vues0, prochaine = time.time(), vues, (vues // TOUS_LES + 1) * TOUS_LES
    cumul, pas = {}, 0
    while vues < vues_max:
        for lot in charge_lots:
            # taux : montée sur les 500 premières portées, puis décroissance en cosinus
            frac = vues / vues_max
            taux = TAUX * min(1.0, (vues + 1) / 500) * 0.5 * (1 + torch.cos(torch.tensor(frac * 3.14159)).item())
            for g in opt.param_groups:
                g['lr'] = taux
            p, d = perte(m, lot, dev, ECHANTILLONNAGE)
            (p / ACCUMULATION).backward()
            pas += 1
            if pas % ACCUMULATION == 0:
                torch.nn.utils.clip_grad_norm_(m.parameters(), 1.0)
                opt.step()
                opt.zero_grad()
            vues += LOT
            for k, v in d.items():
                cumul[k] = cumul.get(k, 0.0) + v
            if pas % 50 == 0:
                moy = {k: round(v / 50, 4) for k, v in cumul.items()}
                cumul = {}
                print(f'{vues} portées, {(vues - vues0) / (time.time() - t0):.2f} portées/s depuis le départ, taux {taux:.2e}, {moy}', flush=True)
                with open(journal, 'a', encoding='utf-8') as fj:
                    fj.write(json.dumps({'vues': vues, 'entrainement': moy, 'taux': taux}) + '\n')
            if vues >= prochaine or vues >= vues_max:
                # le point d'abord : une validation qui échoue ne doit rien faire perdre
                torch.save({'modele': m.state_dict(), 'opt': opt.state_dict(), 'vues': vues}, dernier)
                torch.save({k: v.cpu() for k, v in m.state_dict().items()}, POINTS / f'modele_{vues:06d}.pth')
                prochaine += TOUS_LES
                del p, d
                gc.collect()
                try:
                    v = valide(m, val, dev)
                except RuntimeError as e:  # mémoire de la carte : on note et on continue l'entraînement
                    m.train()
                    gc.collect()
                    v = {'erreur': str(e)[:200]}
                print('validation', vues, v, flush=True)
                with open(journal, 'a', encoding='utf-8') as fj:
                    fj.write(json.dumps({'vues': vues, 'validation': v}) + '\n')
            if vues >= vues_max:
                break
    print('fini', flush=True)


if __name__ == '__main__':
    main()
