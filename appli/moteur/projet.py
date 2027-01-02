"""Un projet = une partition déposée, ses réglages, ses pistes. Enchaîne les étapes."""
import copy
import gc
import hashlib
import io
import json
import os
import pickle
import re
import shutil
import time
import traceback
import wave
import zipfile
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from fractions import Fraction as F
from pathlib import Path

import numpy as np

from . import (agogique, cession, chant, contrechants, couplets as mcouplets, edition, langue as mlangue, lecture, lignes as mlignes,
               metronome, mixage, paroles, parties as mparties, separation, synthese_externe)

# Lire et écrire une partition (music21 surtout) crée des millions de petits objets : le ramasse-miettes de Python, réglé
# d'origine pour passer tous les 700, prenait ~15 % du temps de lecture. Il passe moins souvent ; rien d'autre ne change.
gc.set_threshold(100_000, 10, 10)

RACINE = Path(__file__).resolve().parent.parent / 'projets'
RACINE.mkdir(exist_ok=True)
TRAVAUX = {}  # id -> état de la génération en cours
# lignes déjà chantées (P, fichier de stems/) : sur un iPhone, le site les laisse hors de la mémoire (site_web)
DEJA_CHANTEE = lambda P, f: f.exists()  # noqa: E731
LIT_LIGNE = lambda P, f: np.load(f)  # noqa: E731
# résumé des portées et des lignes (Projet.resume) : la page le redemande sans cesse, et sur le site (Pyodide) il coûte
# quelques secondes ; gardé tant que la partition lue, la structure et les réglages ne changent pas
_RESUMES = {}

FEMMES = ('sopran', 'soprane', 'alto', 'mezzo', 'contralto', 'femme', 'women', 'dessus', 'sop', 'girl', 'fille')
HOMMES = ('ténor', 'tenor', 'basse', 'bass', 'baryton', 'bariton', 'homme', 'men', 'contre', 'tén', 'ten')
# forme par défaut d'un passage à couplets superposés sans reprise (module couplets) : 'une' (une seule fois) ou
# 'passage' (chanté une fois par couplet). essais/banc_couplets.py (réglage, 2026-11-12) : les enregistrements de la
# chorale jouent la pièce une fois (11 chants contre 3 « passage » et 3 « toute la pièce » au tempo écrit ; tempo
# impliqué médian 70 contre 185 et 271). « Reprendre le passage » et « Enchaîner » restent des choix de l'étape 2.
FORME_COUPLETS = 'une'
MEDIANE_OK = {'albus': (43, 62), 'llane': (58, 79)}  # note médiane confortable de chaque voix
INSTRUMENTS_DB = -6  # instruments au piano : moins forts qu'une voix (réglage 'instruments_db')


def _json(x):
    if isinstance(x, F):
        return str(x)
    if isinstance(x, (set, frozenset)):
        return sorted(x)
    if isinstance(x, (np.floating, np.integer)):
        return x.item()
    raise TypeError(type(x))


def _copie_lignes(lignes):
    return {nom: dict(L, evts=[dict(e) for e in L['evts']]) for nom, L in lignes.items()}


def liste():
    out = []
    for d in sorted(RACINE.iterdir(), key=lambda d: -d.stat().st_mtime):
        f = d / 'etat.json'
        if f.exists():
            e = json.loads(f.read_text(encoding='utf-8'))
            out.append({k: e.get(k) for k in ('id', 'titre', 'fichier', 'cree', 'statut', 'parent')})
    return out


class Projet:
    def __init__(self, ident):
        if not re.fullmatch(r'[\w\-]+', ident):
            raise KeyError(ident)
        self.id = ident
        self.dir = RACINE / ident
        if not (self.dir / 'etat.json').exists():
            raise KeyError(ident)
        self.etat = json.loads((self.dir / 'etat.json').read_text(encoding='utf-8'))
        self._part = None
        self._lignes = {}  # lignes() déjà construites

    # --- stockage -----------------------------------------------------------------
    @classmethod
    def creer(cls, nom_fichier, data):
        base = re.sub(r'[^\w\-]+', '-', Path(nom_fichier).stem).strip('-')[:40] or 'partition'
        ident = f"{time.strftime('%Y%m%d-%H%M%S')}-{base}"
        k, seul = 1, ident
        while (RACINE / ident).exists():  # même fichier redéposé dans la même seconde
            k += 1
            ident = f'{seul}-{k}'
        d = RACINE / ident
        d.mkdir(parents=True)
        ext = Path(nom_fichier).suffix.lower()
        (d / f'source{ext}').write_bytes(data)
        etat = {'id': ident, 'titre': Path(nom_fichier).stem, 'fichier': nom_fichier, 'ext': ext,
                'cree': time.strftime('%Y-%m-%d %H:%M'), 'statut': 'lecture'}
        (d / 'etat.json').write_text(json.dumps(etat, ensure_ascii=False, indent=1), encoding='utf-8')
        return cls(ident)

    def sauve(self):
        (self.dir / 'etat.json').write_text(json.dumps(self.etat, ensure_ascii=False, indent=1, default=_json),
                                            encoding='utf-8')

    @property
    def source(self):
        if self.etat.get('parent'):  # une partie (messe…) : le fichier déposé est celui de la partition entière
            return RACINE / self.etat['parent'] / f"source{self.etat['ext']}"
        return self.dir / f"source{self.etat['ext']}"

    def enfants(self):
        """Projets des parties de cette partition (Kyrie, Gloria…), dans l'ordre."""
        out = []
        for p in self.etat.get('parties') or []:
            try:
                out.append(Projet(p['id']))
            except KeyError:
                pass
        return out

    @property
    def partition(self):
        if self._part is None:
            self._part = pickle.loads((self.dir / 'partition.pkl').read_bytes())
        return self._part

    # --- étape 1 : lecture ------------------------------------------------------------
    def _lit(self, corrige):
        """(partition lue sans enchaîner les couplets, partition à chanter). Une partie (Kyrie d'une messe…) vient de
        la partition entière de son projet parent, sauf après une correction faite dans la partie : ses mesures sont
        extraites du MusicXML du parent et relues (les reprises se développent dans la partie seule : une barre de
        reprise sans début renvoie au début de la partie, pas à une reprise d'une partie précédente), ou, pour un PDF
        lu exactement (reprises non développées), découpées dans la partition lue."""
        src = corrige or self.etat.get('lu_depuis') and self.dir / self.etat['lu_depuis'] or None
        if self.etat.get('parent') and src is None:
            p = self.etat['partie']
            entier = self._musicxml_parent()
            if entier is not None:
                x = mparties.extrait_musicxml(entier, self.dir / 'partie.musicxml', p['de'], p['a'])
                parent = Projet(self.etat['parent'])
                part = lecture.lire_musicxml(x, parent.etat.get('source') or 'MusicXML',
                                             self.etat.get('reprises_auto', True))
                if parent.etat.get('omr'):
                    lecture.nettoie_noms_omr(part)
                part['titre'] = self.etat['titre']
            else:
                base = pickle.loads((RACINE / self.etat['parent'] / 'partition_base.pkl').read_bytes())
                part = mparties.decoupe(base, p['de'], p['a'], titre=self.etat['titre'])
        else:
            # un scan corrigé dans l'éditeur reste une lecture d'image (mesures recalées sur le chiffrage), une partie de
            # messe scannée aussi : sans cela, ses mesures trop longues décalaient la suite après la première correction
            scan = lecture.est_scan(self.etat.get('source') or '')
            part = lecture.lire(src or self.source, self.dir, reprises=self.etat.get('reprises_auto', True),
                                enchainer=1, progres=self._progres_lecture,
                                source=self.etat.get('source') if src and (self.etat.get('omr') or scan) else None)
        return part, self._forme(part)

    def _separe(self, part, corrige=None):
        """(partition, structure) avec une portée par pupitre. Un PDF lu exactement est séparé en mémoire ; pour un scan, un
        MuseScore ou un MusicXML, le fichier que l'éditeur corrige l'est aussi (separe.musicxml), sinon rien ne l'est. Des
        corrections faites dans l'éditeur gardent leurs portées."""
        fait = Path(corrige or self.etat.get('lu_depuis') or '').name
        separe = self.dir / 'separe.musicxml'
        if fait == 'edition.musicxml' or not corrige and self.etat.get('a_relire') \
                and (self.dir / 'edition.musicxml').exists():
            return part, mlignes.structure_auto(part)
        separe.unlink(missing_ok=True)
        plan, auto = mlignes.plan_separation(part)
        if plan is None:
            return part, auto
        if part.get('omr'):
            self.etat['omr'] = part['omr']
        src = self._musicxml_lu(corrige)
        if src is not None:
            try:
                if not separation.separe_musicxml(src, separe, part, plan):
                    return part, auto
            except Exception:  # noqa: BLE001 - la partition reste lisible avec ses portées d'origine
                traceback.print_exc()
                separe.unlink(missing_ok=True)
                return part, auto
        return mlignes.separe(part, plan)

    def _musicxml_lu(self, corrige=None):
        """MusicXML d'où vient la partition lue, avant toute correction : la version corrigée envoyée d'abord. None : PDF lu
        exactement."""
        envoye = corrige or self.etat.get('lu_depuis') and self.dir / self.etat['lu_depuis']
        entier = self._musicxml_parent() if self.etat.get('parent') else None
        if envoye and Path(envoye).suffix.lower() in ('.musicxml', '.xml', '.mxl') and Path(envoye).exists():
            return Path(envoye)
        if entier is not None:  # une partie : ses mesures, extraites du MusicXML de la partition entière
            src = self.dir / 'lu.musicxml'
            mparties.extrait_musicxml(entier, src, self.etat['partie']['de'], self.etat['partie']['a'])
            return src
        if self.etat.get('omr'):
            return self.dir / self.etat['omr']
        if (self.dir / 'export_musescore.musicxml').exists():
            return self.dir / 'export_musescore.musicxml'
        if self.etat['ext'] in ('.musicxml', '.xml', '.mxl') and not self.etat.get('parent'):
            return self.source
        return None

    def _forme(self, part):
        """La partition à chanter : couplets enchaînés ou passage à couplets repris, selon le choix fait ; contrechants
        numérotés chantés tour à tour, sauf choix contraire."""
        n = self.etat.get('enchainer', 1)
        if n > 1:
            part = lecture.enchaine(part, n)
        elif self.etat.get('forme_couplets', FORME_COUPLETS) == 'passage':
            # couplets superposés sans reprise : le passage qui les porte est chanté une fois par couplet
            part = mcouplets.deroule(part)
        t = contrechants.trouve(part)
        if t and self.etat.get('contrechants', 'tour' if t['sur'] else 'ensemble') == 'tour':
            # (le choix de l'étape 2 pour les couplets reste possible : ses passages sont cherchés avant)
            part = dict(contrechants.deroule(part, t), passages_avant=self._passages_couplets(part))
        return part

    @staticmethod
    def _passages_couplets(part):
        """Passages à couplets superposés sans reprise : déroulés (forme « passage ») ou trouvables."""
        return part.get('couplets_passages') or part.get('passages_avant') or [
            {'de': part['mesures'][x['de']]['num'], 'a': part['mesures'][x['a']]['num'], 'n': x['n']}
            for x in mcouplets.passages(part)]

    # --- place des mesures sur les pages d'un PDF lu exactement -----------------------------------
    def _ecrit_boites(self, part):
        """places.json : la place de chaque mesure de la partition à chanter, sur les images de pages/ (celles d'une
        partie commencent à sa première page)."""
        pages = [m['page'] for m in part['mesures'] if m.get('page')] if part else []
        p0 = min(pages) if pages and self.etat.get('parent') else 1
        lues = [dict(m['boite'], page=m['boite']['page'] - p0 + 1) if m.get('boite') else None
                for m in (part['mesures'] if part else [])]
        (self.dir / 'places.json').write_text(json.dumps(lues), encoding='utf-8')
        return lues

    def boites(self):
        """Place des mesures lues, dans l'ordre de la partition d'avant toute correction. Un projet lu avant que
        places.json existe a son PDF relu une fois (quelques secondes)."""
        f = self.dir / 'places.json'
        if f.exists():
            return json.loads(f.read_text(encoding='utf-8'))
        part = None
        try:
            P = Projet(self.etat['parent']) if self.etat.get('parent') else self
            part = lecture._vectoriel_ou_rien(P.source)
            if part and P is not self:
                part = mparties.decoupe(part, self.etat['partie']['de'], self.etat['partie']['a'])
            part = part and self._forme(part)
        except Exception:  # noqa: BLE001 - sans place, l'éditeur montre les pages entières
            traceback.print_exc()
        return self._ecrit_boites(part)

    def lire(self, corrige=None, parties_seules=False):
        if parties_seules:  # découpage changé à la main : seules les parties sont refaites
            try:
                self._cree_parties()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            self.etat['statut'] = 'pret'
            self.etat.pop('progres', None)
            self.sauve()
            return
        try:
            ancien = self.etat.get('structure'), self.etat.get('reglages')
            base, part = self._lit(corrige)
            cession.cede()  # site : la page reçoit ses réponses pendant la lecture (moteur.cession)
            avant = part
            part, auto = self._separe(part, corrige)
            nouvelle_forme = part is not avant and not self.etat.get('separee')
            if part is not avant:
                self.etat['separee'] = True
            if nouvelle_forme and not corrige:
                # projet lu avant la séparation : copie jamais corrigée de l'ancienne lecture, aux anciennes portées
                (self.dir / 'edition.musicxml').unlink(missing_ok=True)
                shutil.rmtree(self.dir / 'historique', ignore_errors=True)
            (self.dir / 'partition.pkl').write_bytes(pickle.dumps(part))
            self._part = part
            if any(m.get('boite') for m in part['mesures']):
                self._ecrit_boites(part)
            if corrige:
                self.etat['lu_depuis'] = Path(corrige).name
            if not ancien[0] and part['titre'] and part['titre'] not in ('export_musescore', 'source', 'controle',
                                                                          'omr', 'corrige', 'fusion', 'lu',
                                                                          'edition', 'homr_seul', 'assemble',
                                                                          'separe'):
                self.etat['titre'] = part['titre']
            self.etat['source'] = part['source'] if not corrige else self.etat.get('source', part['source'])
            cession.cede()
            if ancien[0] and len(ancien[0]) == len(auto) and not nouvelle_forme:
                # relecture après correction : on garde les choix de l'utilisateur
                self.etat['structure'] = ancien[0]
                self.etat['reglages'] = ancien[1]
                defaut = self.voix_defaut()
                ancien[1]['voix'] = {k: ancien[1]['voix'].get(k, defaut[k]) for k in defaut}
            else:
                self.etat['structure'] = auto
                self.etat['reglages'] = self.reglages_defaut()
            self.etat['statut'] = 'pret'
            self.etat.pop('progres', None)
            self.etat.pop('erreur', None)
            cession.cede()
            if not corrige and (self.etat['ext'] == '.pdf' or self.etat['ext'] in lecture.IMAGES):
                self.pages()
            self.etat['a_relire'] = False
            if part.get('omr'):
                self.etat['omr'] = part['omr']
            cession.cede()
            self.controle()
            cession.cede()
            if cession.actif():
                # site : le résumé que la page demande dès la fin de la lecture est fait ici, en cédant la main,
                # plutôt que dans sa requête (quelques secondes sous Pyodide, sans réponse aux autres requêtes)
                try:
                    self._resume_lignes()
                except Exception:  # noqa: BLE001 - la requête le refera
                    traceback.print_exc()
            if not self.etat.get('parent'):
                try:
                    self._maj_parties(base, corrige)
                except Exception:  # noqa: BLE001 - une partie ratée ne rend pas la partition entière illisible
                    traceback.print_exc()
                    self.etat['statut'] = 'pret'
                    self.etat.pop('progres', None)
        except Exception as e:  # noqa: BLE001
            self.etat['statut'] = 'erreur'
            self.etat['erreur'] = str(e) if isinstance(e, lecture.ErreurLecture) else \
                f'{type(e).__name__}: {e}'
            traceback.print_exc()
        self.sauve()

    def pages(self):
        """Images des pages d'origine, affichées à côté de la partition lue."""
        out = self.dir / 'pages'
        out.mkdir(exist_ok=True)
        if self.etat.get('parent'):  # une partie : les pages du parent où elle se trouve
            base = pickle.loads((RACINE / self.etat['parent'] / 'partition_base.pkl').read_bytes())
            de, a = self.etat['partie']['de'], self.etat['partie']['a']
            pgs = sorted({m['page'] for m in base['mesures'] if m.get('page') and de <= m['orig'] <= a})
            pgs = list(range(pgs[0], pgs[-1] + 1)) if pgs else []
            for f in out.glob('*.png'):
                f.unlink()
            for i, pg in enumerate(pgs):
                f = RACINE / self.etat['parent'] / 'pages' / f'{pg}.png'
                if f.exists():
                    shutil.copyfile(f, out / f'{i + 1}.png')
            self.etat['nb_pages'] = len(pgs)
            return
        if self.etat['ext'] in lecture.IMAGES:
            import cv2
            im = cv2.imdecode(np.fromfile(str(self.source), np.uint8), cv2.IMREAD_COLOR)
            cv2.imencode('.png', im)[1].tofile(str(out / '1.png'))
            self.etat['nb_pages'] = 1
            return
        import pymupdf
        doc = pymupdf.open(str(self.source))
        for i, page in enumerate(doc):
            cession.cede()
            page.get_pixmap(dpi=150).save(str(out / f'{i + 1}.png'))
        self.etat['nb_pages'] = len(doc)

    # --- parties (messe : Kyrie, Gloria…) ---------------------------------------------------
    def _maj_parties(self, base, corrige=None):
        """Cherche les parties de la partition lue et refait leurs projets. Un découpage fait à la main, ou trouvé
        avant une correction (le MusicXML corrigé n'a plus les titres d'un scan), est gardé s'il tient encore."""
        (self.dir / 'partition_base.pkl').write_bytes(pickle.dumps(base))
        ecr = [o for o, _ in mparties.ecrites(base)]
        ancien = self.etat.get('parties') or []
        tient = bool(ancien) and ancien[0]['de'] >= ecr[0] and ancien[-1]['de'] <= ecr[-1]
        relu = corrige or self.etat.get('lu_depuis')
        if tient and (self.etat.get('parties_manuelles') or relu):
            trouvees = [dict(p) for p in ancien]
            for k, p in enumerate(trouvees):
                p['a'] = trouvees[k + 1]['de'] - 1 if k + 1 < len(trouvees) else ecr[-1]
        else:
            try:
                titres = mparties.titres(base, corrige or self.source, self.dir)
            except Exception:  # noqa: BLE001 - sans titres lisibles, la partition reste d'un seul tenant
                traceback.print_exc()
                titres = {}
            cession.cede()
            trouvees = mparties.detecte(base, titres)
            self.etat.pop('parties_manuelles', None)
        self.etat['parties'] = trouvees
        self._cree_parties()

    def decoupe_main(self, liste):
        """Découpage choisi dans l'interface : [{'nom', 'debut' (numéro de mesure écrit)}]. Moins de deux parties :
        la partition redevient d'un seul tenant. Les projets des parties sont refaits ensuite (lire(parties_seules))."""
        base = pickle.loads((self.dir / 'partition_base.pkl').read_bytes())
        ecr = mparties.ecrites(base)
        num_orig = {}
        for o, num in ecr:
            num_orig.setdefault(str(num).strip(), o)
        debuts = []
        for x in liste:
            nom = (x.get('nom') or '').strip()
            num = str(x.get('debut') or '').strip()
            if not nom:
                raise ValueError('Chaque partie doit avoir un nom.')
            if num not in num_orig:
                raise ValueError(f"La mesure {num} n'existe pas dans cette partition.")
            debuts.append((num_orig[num], nom))
        if len({o for o, _ in debuts}) != len(debuts):
            raise ValueError('Deux parties commencent à la même mesure.')
        debuts.sort()
        if len(debuts) >= 2:
            debuts[0] = (ecr[0][0], debuts[0][1])  # la première partie part du début
            self.etat['parties'] = [{'nom': n, 'de': d, 'a': a} for n, d, a in mparties.bornes(base, debuts)]
        else:
            self.etat['parties'] = []
        self.etat['parties_manuelles'] = True
        self.sauve()

    def _cree_parties(self):
        """Un projet par partie (identifiant <parent>-p<k>), lu par découpe de la partition entière. Une partie dont
        les bornes n'ont pas changé garde ses réglages ; les projets en trop sont supprimés."""
        voulues = self.etat.get('parties') or []
        statut = self.etat.get('statut')
        if voulues:
            self.etat['statut'] = 'lecture'  # la partition entière n'est prête qu'avec toutes ses parties
        for k, p in enumerate(voulues):
            p['id'] = f'{self.id}-p{k + 1}'
        for k, p in enumerate(voulues):
            cession.cede()
            self.verifie_arret()
            ident = p['id']
            d = RACINE / ident
            titre = f"{self.etat['titre']} – {p['nom']}"
            self.etat['progres'] = f"Préparation des parties : {p['nom']} ({k + 1} sur {len(voulues)})"
            self.sauve()
            if (d / 'etat.json').exists():
                E = Projet(ident)
                avant = E.etat.get('partie') or {}
                if (avant.get('de'), avant.get('a')) != (p['de'], p['a']):
                    # autres bornes : les corrections et réglages faits dans l'ancienne partie ne valent plus
                    for k2 in ('lu_depuis', 'structure', 'reglages', 'a_relire'):
                        E.etat.pop(k2, None)
                    for f in ('edition.musicxml', 'edition_origine.musicxml', 'separe.musicxml', 'partition.pkl'):
                        (d / f).unlink(missing_ok=True)
                    shutil.rmtree(d / 'historique', ignore_errors=True)
                E.etat['titre'] = titre
            else:
                d.mkdir(parents=True)
                (d / 'etat.json').write_text(json.dumps(
                    {'id': ident, 'titre': titre, 'fichier': self.etat['fichier'], 'ext': self.etat['ext'],
                     'cree': time.strftime('%Y-%m-%d %H:%M'), 'statut': 'lecture'}, ensure_ascii=False),
                    encoding='utf-8')
                E = Projet(ident)
            E.etat.update(parent=self.id, partie={'nom': p['nom'], 'de': p['de'], 'a': p['a']}, statut='lecture')
            E.sauve()
            E.lire()
        gardes = {p['id'] for p in voulues}
        for d in RACINE.glob(f'{self.id}-p*'):
            if d.name not in gardes and re.fullmatch(re.escape(self.id) + r'-p\d+', d.name):
                shutil.rmtree(d, ignore_errors=True)
        self.etat['statut'] = statut
        self.etat.pop('progres', None)

    # --- correction de la partition lue ---------------------------------------------------
    def edition(self):
        """Fichier d'édition (créé au premier besoin à partir de ce qui a été lu). Une version corrigée envoyée
        (MusicXML) passe avant la lecture : c'est elle que l'appli chante, c'est donc elle qu'on corrige."""
        E = edition.Edition(self.dir)
        if not E.existe:
            src, separe = self._musicxml_lu(), self.dir / 'separe.musicxml'
            if src is None:
                src = self.dir / 'lu.musicxml'
                mlignes.musicxml_portees(self.partition, src)
                E.cree(src)
            elif self.etat.get('separee') and separe.exists():
                E.cree(separe, origine=src)
            else:
                # partie tirée d'une partition entière corrigée, déjà séparée : le fichier d'origine est celui du parent
                parent = self.etat.get('parent') and RACINE / self.etat['parent'] / 'edition_origine.musicxml'
                E.cree(src, origine=parent if parent and parent.exists() else None, entier=True)
        self._contexte_doute(E)
        return E.charge()

    def _contexte_doute(self, E):
        """Où le repérage des mesures douteuses trouve les lectures du scan : le dossier omr du projet (ou de la
        partition entière pour une partie de messe, avec le décalage de ses mesures et sa première page). Un PDF lu
        exactement n'a que la place de ses mesures (boites). Rien pour une version corrigée envoyée."""
        P, dec, page0 = self, 0, 1

        def envoyee(Q):
            # version corrigée envoyée (autres mesures, autre pièce peut-être) ; une relecture des corrections faites
            # ici (edition.musicxml) garde, elle, les mesures du scan
            return Q.etat.get('lu_depuis') not in (None, 'edition.musicxml')
        if envoyee(self):
            return E
        if self.etat.get('parent'):
            try:
                P = Projet(self.etat['parent'])
            except KeyError:
                return E
            if envoyee(P):
                return E
            dec = int(self.etat['partie']['de'])
            try:
                base = pickle.loads((P.dir / 'partition_base.pkl').read_bytes())
                pgs = [m['page'] for m in base['mesures']
                       if m.get('page') and dec <= m['orig'] <= self.etat['partie']['a']]
                page0 = min(pgs) if pgs else 1
            except (OSError, KeyError, pickle.UnpicklingError, TypeError, ValueError):
                page0 = 1
        if P.etat.get('omr') and (P.dir / 'omr').exists():
            E.omr, E.decalage, E.premiere_page = P.dir / 'omr', dec, page0
        elif P.etat['ext'] == '.pdf' and 'lecture exacte' in (P.etat.get('source') or ''):
            E.boites = self.boites
        return E

    def reperes_tempo(self):
        """De quoi régler le tempo sans quitter les réglages : {'pages': nombre d'images de l'original, 'entete': {page,
        y0, y1, ratio} (le haut de la première page de musique, jusqu'à la première portée, en fractions de la hauteur)
        ou None, 'mesures': [place sur l'original ou None] dans l'ordre chanté (mesure jouée n : rang n - 1),
        'indications': [{mesure, texte}] (« rit. », « a tempo », « Andante » lus)}."""
        part = self.partition
        indications = []
        for x in sorted(part.get('indications') or [], key=lambda x: x['t']):
            texte = (x.get('texte') or '').strip()
            if not (agogique.classe(texte)[0] or metronome.tempo_mots(texte)):
                continue
            m = max((m for m in part['mesures'] if m['debut'] <= x['t']), key=lambda m: m['debut'])
            if {'mesure': m['n'], 'texte': texte} not in indications:  # écrit sur plusieurs portées
                indications.append({'mesure': m['n'], 'texte': texte})
        pages = self.etat.get('nb_pages') or 0
        out = {'pages': pages, 'entete': None, 'mesures': [], 'indications': indications}
        if not pages:
            return out
        places = {}
        try:
            places = self.edition().places()
        except Exception:  # noqa: BLE001 - sans place, il reste l'en-tête et les pages entières
            traceback.print_exc()
        out['mesures'] = [places.get(m['orig']) for m in part['mesures']]
        # première page de musique (après une couverture) et sa première portée
        pl = min((p for p in places.values() if p), key=lambda p: (p['page'], p['portees'][0][0]), default=None)
        page = pl['page'] if pl else 1
        y0, y1 = 0.0, 0.35
        if pl:
            haut, bas = pl['portees'][0]
            y1 = min(1.0, bas + (bas - haut) / 2)
            if self.etat.get('parent') and self.etat['partie']['de'] > 0:
                # une pièce de messe commence souvent au milieu de la page : son titre, pas la pièce d'avant
                y0 = max(0.0, haut - 4 * (bas - haut))
        f = self.dir / 'pages' / f'{page}.png'
        if f.exists():
            with f.open('rb') as g:
                tete = g.read(24)  # largeur et hauteur : dans l'en-tête du PNG
            L, H = int.from_bytes(tete[16:20], 'big'), int.from_bytes(tete[20:24], 'big')
            if L and H:
                out['entete'] = {'page': page, 'y0': y0, 'y1': y1, 'ratio': round(L / H, 5)}
        return out

    def _musicxml_parent(self):
        """MusicXML d'où vient la partition entière (corrections comprises), ou None (PDF lu exactement)."""
        try:
            P = Projet(self.etat['parent'])
        except KeyError:
            return None
        for f in ([P.dir / P.etat['lu_depuis']] if P.etat.get('lu_depuis') else []) +                  ([P.dir / P.etat['omr']] if P.etat.get('omr') else []) +                  [P.dir / 'export_musescore.musicxml'] +                  ([P.source] if P.etat['ext'] in ('.musicxml', '.xml', '.mxl') else []):
            if f.exists():
                return f
        return None

    def edite(self, op, ident, **kw):
        E = self.edition()
        r = E.applique(op, ident, **kw)
        self.etat['a_relire'] = True
        self.sauve()
        return E, r

    def annule_edition(self):
        E = self._contexte_doute(edition.Edition(self.dir)).annule()
        self.etat['a_relire'] = True
        self.sauve()
        return E

    def retablit_edition(self):
        E = self._contexte_doute(edition.Edition(self.dir)).retablit()
        self.etat['a_relire'] = True
        self.sauve()
        return E

    def relire_si_besoin(self):
        if self.etat.get('a_relire') and (self.dir / 'edition.musicxml').exists():
            self.lire(corrige=self.dir / 'edition.musicxml')

    # --- étape 2 : structure et contrôle ------------------------------------------------
    def lignes(self):
        """Lignes chantées. Une lecture les demande une dizaine de fois (réglages, contrôle, résumé, départ, tâches…) :
        elles sont gardées tant que la partition lue, la structure et ce que les réglages en changent (couplet, langues,
        accent) restent les mêmes. Chaque appel reçoit ses propres évènements."""
        r = self.etat.get('reglages', {})
        part, couplet = self.partition, r.get('couplet', 'auto')
        cle = pickle.dumps((self.etat['structure'], couplet))
        if self._lignes.get('part') is not part or self._lignes.get('cle') != cle:
            self._lignes = {'part': part, 'cle': cle, 'lues': mlignes.toutes(part, self.etat['structure'], couplet),
                            'annotees': {}}
        garde = self._lignes
        if not r.get('langues'):
            return _copie_lignes(garde['lues'])
        # langue de chaque mot décidée une fois pour toutes les voix (langue.py)
        cle = pickle.dumps((r['langues'], r.get('accent', 'natif')))
        if cle not in garde['annotees']:
            garde['annotees'] = {cle: mlangue.annote(_copie_lignes(garde['lues']), r)}
        return _copie_lignes(garde['annotees'][cle])

    def controle(self):
        mlignes.musicxml_controle(self.partition, self.lignes(), self.dir / 'controle.musicxml')

    def controle_perime(self):
        """La partition par pupitre ne vaut plus : elle est refaite quand on la demande (controle_a_jour). L'écrire tout
        de suite prenait presque tout le temps d'un changement de pupitres (3,5 s sur 3,7 ; bien plus sur téléphone)."""
        (self.dir / 'controle.musicxml').unlink(missing_ok=True)

    def controle_a_jour(self):
        f = self.dir / 'controle.musicxml'
        if not f.exists():
            self.controle()
        return f

    def verifie_arret(self):
        """Lève LectureArretee si la partition a été supprimée pendant sa lecture (api.supprime)."""
        if self.etat.get('supprimee'):
            raise cession.LectureArretee

    def _progres_lecture(self, texte):
        self.verifie_arret()
        self.etat['progres'] = texte
        self.sauve()

    def maj_structure(self, structure):
        for s in structure:
            pups = mlignes.pupitres_de(s)[:3]
            for pu in pups:
                pu['nom'] = pu['nom'].strip() or s['nom']
                pu['divisions'] = max(1, min(int(pu['divisions']), 4))
                noms = [n.strip() for n in pu.get('lignes', []) if n.strip()]
                if len(noms) != pu['divisions']:
                    noms = mlignes.noms_lignes(pu['nom'], pu['divisions'])
                pu['lignes'] = noms
            s['pupitres'] = pups
            for k in ('divisions', 'lignes'):
                s.pop(k, None)
            if s.get('paroles_de') is not None:
                s['paroles_de'] = int(s['paroles_de'])
        chantees = [s for s in structure if s['chante']]
        for k, s in enumerate(chantees):
            noms = mlignes.lignes_de(s)
            # le même nom sur deux portées qui ne chantent jamais ensemble : une seule piste (lignes.toutes)
            if len(set(noms)) != len(noms) or any(
                    set(noms) & set(mlignes.lignes_de(x)) and mlignes.en_meme_temps(self.partition, s, x)
                    for x in chantees[:k]):
                raise ValueError('Deux lignes portent le même nom.')
        self.etat['structure'] = structure
        r = self.etat['reglages']
        defaut = self.voix_defaut()
        r['voix'] = {k: r['voix'].get(k, defaut[k]) for k in defaut}
        self.sauve()
        self.controle_perime()

    # --- étape 3 : réglages ---------------------------------------------------------------
    def voix_defaut(self):
        out = {}
        lig = self.lignes()
        for s in self.etat['structure']:
            if not s['chante']:
                continue
            for pu, nom in ((pu, n) for pu in mlignes.pupitres_de(s) for n in pu['lignes']):
                ps = sorted(e['pitch'] for e in lig[nom]['evts'] if e['pitch'] is not None) or [60]
                med = ps[len(ps) // 2]
                # banque et octave décidées pour tout le pupitre (médiane de toutes ses lignes) : ses divisions
                # gardent leur ordre (la ligne « aigu » ne passe pas sous la « grave » en changeant seule d'octave)
                tous = sorted(e['pitch'] for n in pu['lignes'] for e in lig[n]['evts'] if e['pitch'] is not None) or [60]
                med_pu = tous[len(tous) // 2]
                low = contrechants.TITRE.sub('', (pu['nom'] + ' ' + nom).lower())  # (un contrechant n'est pas un contre-ténor)
                if any(k in low for k in FEMMES):
                    bank = 'llane'
                elif any(k in low for k in HOMMES):
                    bank = 'albus'
                else:
                    bank = 'llane' if med_pu >= 60 else 'albus'
                # octave seulement si le pupitre est écrit hors de la zone de la voix (S/A notées en clé de sol 8...)
                lo, hi = MEDIANE_OK[bank]
                tr = 0
                while med_pu + tr < lo and tr < 24:
                    tr += 12
                while med_pu + tr > hi and tr > -24:
                    tr -= 12
                if bank == 'llane':
                    style = 'graceful' if 'alto' in low or med + tr < 65 else 'lady'
                else:
                    style = 'flos' if 'solo' in low else 'standard'
                out[nom] = {'banque': bank, 'style': style, 'transpose': tr, 'gender': 0.0, 'tension': 0.0,
                            'volume': 0}
        return out

    def reglages_defaut(self):
        part = self._part
        phrases = []
        lig = self.lignes() if 'structure' in self.etat else {}
        for L in lig.values():
            cur, w = [], ''
            for e in L['evts']:
                if e['pitch'] is None:
                    if cur:
                        phrases.append(cur)
                        cur = []
                    continue
                if e.get('texte'):
                    w += paroles.nettoie_syllabe(e['texte'])
                    if e.get('syl') in ('end', 'single'):
                        cur.append(w)
                        w = ''
            if cur:
                phrases.append(cur)
        mes = part['mesures']
        tempos = []
        for t in part['tempos']:
            m = max((m for m in mes if m['debut'] <= t['t']), key=lambda m: m['debut'])
            tempos.append({'mesure': m['n'], 'pos': str(t['t'] - m['debut']), 'qpm': round(t['qpm'], 2)})
            if t.get('progressif'):  # rampe lue (« rit. », « accel. ») : module agogique
                tempos[-1]['progressif'] = True
                if t.get('qpm_fin'):
                    tempos[-1]['qpm_fin'] = round(float(t['qpm_fin']), 2)
        if not tempos or tempos[0]['mesure'] != 1:
            # rien d'écrit au début : le premier tempo écrit vaut dès le début (indication posée au-dessus de la
            # mesure qui suit une levée, ou entrée du chœur après une introduction sans indication), sinon le
            # tempo par défaut (metronome.depart)
            tempos.insert(0, {'mesure': 1, 'pos': '0', 'qpm': round(metronome.depart(part['tempos']), 2)})
        r = {
            # langues de la pièce devinées sur son texte entier, toutes voix confondues (langue.py)
            'langues': (mlangue.devine(lig) if mlangue.DEVINE_TEXTE else paroles.devine_langues(phrases))
            if phrases else ['la'],
            'latin': 'romain', 'anglais': 'us', 'r_roule': True, 'accent': 'natif', 'lexique': {},
            'couplet': 'auto', 'tempos': tempos, 'vitesses': [1.0],
            # tempo écrit en chiffres (pas déduit d'un « rit. » ni d'un mot comme « Andante »)
            'tempo_lu': any(not t.get('deduit') and not t.get('mot') for t in part['tempos']),
            'points_orgue': 1.8, 'pause_po': 0.25, 'qualite': 20, 'respirations': True, 'vibrato': 1.0, 'hauteur': 'modele',
            'souffle': 'phrase',
            'metronome': 'decompte', 'decompte': None, 'clics_db': -14, 'autres_db': -10, 'piano_db': None,
            'stereo': 'spatial', 'sorties': ['avec_choeur', 'seule', 'tutti'], 'debit': 160,
            # une seule ligne chantée (son nom), les autres jouées au piano dans le mixage : bien plus court à
            # calculer (site sans WebGPU, bêta du 2026-12-10) ; None : toutes les lignes chantées
            'seulement': None,
            # instruments (portées non chantées) joués au piano : dB par rapport à une voix ; None : pas joués
            'instruments_db': INSTRUMENTS_DB,
        }
        self.etat['reglages'] = r
        r['voix'] = self.voix_defaut()
        return r

    def maj_reglages(self, r):
        anc = self.etat['reglages']
        couplet_change = r.get('couplet', anc.get('couplet')) != anc.get('couplet')
        anc.update(r)
        self.sauve()
        if couplet_change:
            self.controle()

    # --- résumé pour l'interface ------------------------------------------------------------
    def resume(self):
        self.relire_si_besoin()
        e = dict(self.etat)
        if e.get('statut') != 'pret':
            return e
        part = self.partition
        e['mesures'] = len(part['mesures'])
        e['mesures_info'] = [{'n': m['n'], 'num': m['num'], 'ts': m['ts'], 'passage': m['passage']}
                             for m in part['mesures']]
        e['reprises'] = part.get('reprises', False)
        # une remarque sur une portée non chantée (piano, orgue) ne change aucune piste : rien à y vérifier
        muettes = {s['index'] for s in self.etat.get('structure') or [] if not s.get('chante', True)}
        e['alertes'] = [a for a in part['alertes'] if a.get('portee') not in muettes][:200]
        e['couplets'] = sorted({k for p in part['portees'] for n in p['notes'] for k in n['paroles']})
        e['passages_couplets'] = self._passages_couplets(part)
        e['forme_couplets'] = 'tout' if self.etat.get('enchainer', 1) > 1 else (
            'passage' if part.get('couplets_passages') else 'une')
        # contrechants numérotés : chantés tour à tour (part['contrechants']) ou ensemble
        t = part.get('contrechants') or contrechants.trouve(part)
        e['contrechants'] = t and {'noms': t['noms'], 'de': t['de'], 'a': t['a'],
                                   'forme': 'tour' if part.get('contrechants') else 'ensemble'}
        e.update(self._resume_lignes())
        histo = self.dir / 'historique'
        e['edition'] = histo.exists() and any(histo.glob('*.musicxml'))  # au moins une correction faite ici
        e['banques'] = chant.banques()
        num = dict(mparties.ecrites(part))
        e['parties'] = []
        for p in self.etat.get('parties') or []:
            try:
                statut = Projet(p['id']).etat.get('statut')
            except KeyError:
                statut = None
            e['parties'].append({'id': p.get('id'), 'nom': p['nom'], 'de': num.get(p['de']), 'a': num.get(p['a']),
                                 'statut': statut})
        if self.etat.get('parent'):
            try:
                e['parent_titre'] = Projet(self.etat['parent']).etat.get('titre')
            except KeyError:
                e['parent_titre'] = None
        return e

    def _resume_lignes(self):
        """Partie coûteuse du résumé (portées, lignes, points d'orgue), gardée en mémoire (_RESUMES) pour la même
        partition lue, la même structure et les mêmes réglages."""
        st = (self.dir / 'partition.pkl').stat()
        cle = (str(self.dir), st.st_mtime_ns, st.st_size,
               json.dumps([self.etat.get('structure'), self.etat.get('reglages')], sort_keys=True, default=str))
        if _RESUMES.get(self.id, (None,))[0] != cle:
            part = self.partition
            portees = []
            ecarts = mlignes.ecarts_instruments(part, self.etat['structure'])
            for i, p in enumerate(part['portees']):
                cession.cede()  # site : moteur.cession
                portees.append({'nom': p['nom'], 'notes': len(p['notes']), 'cle': p['cle'],
                                # non chantée : l'instrument peut-il être joué au piano ?
                                'jouable': bool(p['notes']) and ecarts.get(i, 0) is not None,
                                'paroles': sum(1 for n in p['notes'] if n['paroles']),
                                'divisions_max': mlignes.divisions_max(p),
                                'divisions_max2': mlignes.divisions_max(p, 2)})
            lignes = {}
            for k, L in self.lignes().items():
                ps = [x['pitch'] for x in L['evts'] if x['pitch'] is not None]
                lignes[k] = {'portee': L['portee'], 'min': min(ps, default=None), 'max': max(ps, default=None),
                             'notes': len(ps), 'syllabes': sum(1 for x in L['evts'] if x.get('texte'))}
            if len(_RESUMES) >= 50:
                _RESUMES.clear()
            _RESUMES[self.id] = (cle, {'portees': portees, 'lignes': lignes,
                                       'points_orgue': len(points_orgue(part))})
        return copy.deepcopy(_RESUMES[self.id][1])

    def prononciation(self):
        P = paroles.Prononciation(self.etat['reglages'])
        vus, out = {}, []
        for nom, L in self.lignes().items():
            _, rap = P.ligne(L['evts'])
            for x in rap:
                k = (x['cle'], x['langue'])
                if k not in vus:
                    vus[k] = dict(x, lignes=[nom], n=1)
                    out.append(vus[k])
                else:
                    vus[k]['n'] += 1
                    if nom not in vus[k]['lignes']:
                        vus[k]['lignes'].append(nom)
        return out

    # --- étape 4 : génération -------------------------------------------------------------
    def depart(self):
        """Début de la mesure où entre la première voix, ou l'instrument joué au piano : les mesures
        où tout se tait ne sont pas rendues."""
        t0 = min((F(e['t']) for evts in [L['evts'] for L in self.lignes().values()] + [self.instruments()]
                  for e in evts if e['pitch'] is not None), default=F(0))
        return max((m['debut'] for m in self.partition['mesures'] if m['debut'] <= t0), default=F(0))

    def carte(self, vitesse, avance, depart=0):
        part = self.partition
        r = self.etat['reglages']
        mes = part['mesures']
        tempos = []
        for t in r['tempos']:
            m = mes[min(max(int(t['mesure']), 1), len(mes)) - 1]
            tempos.append({'t': m['debut'] + F(t.get('pos', '0')), 'qpm': float(t['qpm'])})
            if t.get('progressif'):
                tempos[-1]['progressif'] = True
                if t.get('qpm_fin'):
                    tempos[-1]['qpm_fin'] = float(t['qpm_fin'])
        fin = mes[-1]['debut'] + mes[-1]['duree']
        return chant.CarteTemps(fin, tempos, vitesse, avance, 90.0, points_orgue(part),
                                float(r.get('points_orgue', 1.0)), float(r.get('pause_po', 0)), depart)

    def avance(self, vitesse, depart=0):
        part = self.partition
        tm = self.carte(vitesse, 0)
        mes = [m for m in part['mesures'] if m['debut'] >= depart] or part['mesures']
        m = next((m for m in mes if m['duree'] == F(4 * m['ts'][0], m['ts'][1])), mes[0])
        nb, pulse = mixage.temps_battus(m['ts'])
        n = self.etat['reglages'].get('decompte') or nb
        if self.etat['reglages'].get('metronome') == 'aucun':
            n = 0
        beat = float(pulse) * 60 / tm.qpm_a(depart)
        return n * beat + 0.6

    def seulement(self, lignes=None):
        """Nom de la seule ligne à chanter (réglage 'seulement'), ou None : toutes. Un nom qui n'est plus une ligne
        (pupitres refaits) ne compte pas."""
        nom = self.etat['reglages'].get('seulement')
        return nom if nom and nom in (lignes if lignes is not None else self.lignes()) else None

    def instruments(self):
        """Notes des instruments à jouer au piano (lignes.instruments) ; aucune si le réglage 'instruments_db' est None.
        Un projet d'avant ce réglage les joue aussi."""
        if self.etat['reglages'].get('instruments_db', INSTRUMENTS_DB) is None:
            return []
        return mlignes.instruments(self.partition, self.etat['structure'])

    def taches(self, vitesse, toutes=False):
        """Une tâche de synthèse par ligne, avec sa clé de cache ; seulement la ligne du réglage 'seulement' s'il y
        en a une, sauf avec toutes=True."""
        r = self.etat['reglages']
        d = self.depart()
        tmap = self.carte(vitesse, self.avance(vitesse, d), d)
        P = paroles.Prononciation(r)
        out = []
        lignes = self.lignes()
        seule = None if toutes else self.seulement(lignes)
        for nom, L in lignes.items():
            if seule and nom != seule:
                continue
            v = r['voix'][nom]
            syl, _ = P.ligne(L['evts'])
            syl = {i: (tuple(t), n, tuple(sorted(vv))) for i, (t, n, vv) in syl.items()}
            p = {'transpose': int(v.get('transpose', 0)), 'gender': float(v.get('gender', 0)),
                 'tension': float(v.get('tension', 0)), 'steps': chant.passes(int(r.get('qualite', 20))),
                 'vibrato': float(r.get('vibrato', 1.0)), 'respirations': bool(r.get('respirations', True))}
            # modèle de hauteur de la voix (hauteur.py, chantier voix 1) par défaut, aussi pour les projets d'avant ;
            # 'main' : l'ancienne courbe faite main (chant.f0_courbe)
            if r.get('hauteur', 'modele') == 'modele':
                p['hauteur'] = 'modele'
            # respiration à chaque début de phrase où elle a sa place (chant.duree_souffle, chantier voix 3) par
            # défaut, aussi pour les projets d'avant ; 'silence' : l'ancienne règle (silences de plus de 0,6 s)
            if p['respirations'] and r.get('souffle', 'phrase') == 'phrase':
                p['souffle'] = 'phrase'
            cle = hashlib.sha1(pickle.dumps((chant.VERSION_PLAN, v['banque'], v['style'], sorted(p.items()), *tmap.cle(),
                                             [(e['t'], e['dur'], e['pitch']) for e in L['evts']],
                                             sorted(syl.items())))).hexdigest()[:16]
            out.append({'nom': nom, 'banque': v['banque'], 'style': v['style'], 'evts': L['evts'], 'syl': syl,
                        'p': p, 'cle': cle})
        return tmap, out

    def generer(self):
        avant = TRAVAUX.get(self.id) or {}
        TRAVAUX[self.id] = job = {'etat': 'en cours', 'message': 'Préparation…',
                                  'debut': avant['debut'] if avant.get('etat') == 'en cours' and avant.get('debut') else time.time(),
                                  'lignes': {}, 'assemblage': 0.0, 'fichiers': []}
        if avant.get('etat') == 'en cours' and avant.get('annule'):  # annulée avant même d'avoir commencé
            job['annule'] = True

        def arret():
            if job.get('annule'):
                raise cession.GenerationArretee
        mixe = False  # les pistes d'avant ne sont effacées qu'au premier mixage : annuler pendant le chant les garde
        try:
            r = self.etat['reglages']
            stems_dir = self.dir / 'stems'
            stems_dir.mkdir(exist_ok=True)
            pistes = self.dir / 'pistes'
            titre = re.sub(r'[<>:"/\\|?*]', '', self.etat['titre']).strip() or 'Partition'
            vitesses = r.get('vitesses') or [1.0]
            for vi, vitesse in enumerate(vitesses):
                suffixe = '' if vitesse == 1 else f' (lent x{vitesse:g})'
                tmap, taches = self.taches(vitesse)
                stems, deja, a_faire = {}, [], []
                for t in taches:
                    f = stems_dir / f"{t['cle']}.npy"
                    if DEJA_CHANTEE(self, f):
                        deja.append((t['nom'], f))
                        job['lignes'][t['nom'] + suffixe] = 1.0
                    else:
                        a_faire.append(t)
                        job['lignes'][t['nom'] + suffixe] = 0.0
                for v in vitesses[vi + 1:]:  # versions lentes à venir : comptées dans l'avancement dès le début
                    for t in taches:
                        job['lignes'].setdefault(f"{t['nom']} (lent x{v:g})" if v != 1 else t['nom'], 0.0)
                job['message'] = f'Chant de synthèse{suffixe}…'
                if a_faire:
                    def prog(nom, x, suffixe=suffixe):
                        job['lignes'][nom + suffixe] = x
                        arret()
                    for nom, (cle, audio) in synthese(a_faire, tmap, prog, arret=arret).items():
                        np.save(stems_dir / f'{cle}.npy', audio)
                        stems[nom] = audio
                        job['lignes'][nom + suffixe] = 1.0
                for nom, f in deja:  # après le chant, qui a besoin de la place
                    stems[nom] = LIT_LIGNE(self, f)
                stems = {t['nom']: stems[t['nom']] for t in taches}
                arret()
                if not mixe:
                    shutil.rmtree(pistes, ignore_errors=True)
                    mixe = True
                job['message'] = f'Assemblage des pistes{suffixe}…'
                lig = self.lignes()
                tr = {t['nom']: t['p']['transpose'] for t in taches}
                au_piano = ()
                if self.seulement(lig):
                    # une seule ligne chantée : les autres jouées au piano, à leur place dans le chœur
                    n = max(len(x) for x in stems.values())
                    au_piano = [k for k in lig if k not in stems]
                    for k in au_piano:
                        tr[k] = int(r['voix'].get(k, {}).get('transpose', 0))
                        stems[k] = mixage.piano(lig[k]['evts'], tmap, tr[k], n)
                    stems = {k: stems[k] for k in lig if k in stems}  # ordre des lignes (place dans la stéréo)
                notes = self.instruments()
                joue = mixage.accompagnement(notes, tmap, max(len(x) for x in stems.values()),
                                             float(r.get('instruments_db', INSTRUMENTS_DB))) if notes else None
                # une fois pour les pistes et pour le lecteur ; les lignes brutes quittent la mémoire
                places = mixage._places(stems, r)
                stems = places[1]
                sorties = r.get('sorties', ['avec_choeur', 'seule', 'tutti'])
                nb = ('tutti' in sorties) + len([k for k in stems if k not in au_piano]) * len({'avec_choeur', 'seule'} & set(sorties))
                nb += (len(stems) + (joue is not None)) * (vitesse == 1)  # voix séparées du lecteur
                faits = []

                def ecrit(faits=faits, vi=vi, nb=nb):
                    faits.append(1)
                    arret()
                    job['assemblage'] = min(1.0, (vi + len(faits) / max(1, nb)) / len(vitesses))
                job['fichiers'] += [f.name for f in mixage.mixe(stems, lig, self.partition, tmap, tr, r, pistes,
                                                                titre, suffixe, au_piano=au_piano, instruments=joue,
                                                                progres=lambda *_: arret(), places=places, ecrit=ecrit)]
                if vitesse == 1:
                    self._lecteur(stems, lig, tmap, pistes / 'lecteur', titre, au_piano, joue, places, ecrit)
                    job['lecteur'] = True
            job.setdefault('lecteur', False)  # versions lentes seulement
            with zipfile.ZipFile(pistes / f'Pistes - {titre}.zip', 'w', zipfile.ZIP_STORED) as z:
                for f in job['fichiers']:
                    z.write(pistes / f, f)
                z.writestr('LISEZ-MOI.txt', CREDITS)
            job['zip'] = f'Pistes - {titre}.zip'
            job['etat'] = 'fini'
            job['message'] = f"Terminé en {time.time() - job['debut']:.0f} s"
            self.etat['derniere_generation'] = {'fichiers': job['fichiers'], 'zip': job['zip'],
                                                'lecteur': job['lecteur'],
                                                'quand': time.strftime('%Y-%m-%d %H:%M')}
            self.sauve()
        except cession.GenerationArretee:
            if mixe:  # pistes d'avant déjà effacées, celles-ci incomplètes : il n'y en a plus
                shutil.rmtree(self.dir / 'pistes', ignore_errors=True)
                P = Projet(self.id)
                if P.etat.pop('derniere_generation', None) is not None:
                    P.sauve()
            job['etat'] = 'annule'
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            job['etat'] = 'erreur'
            job['message'] = f'{type(e).__name__}: {e}'

    def _lecteur(self, stems, lignes, tmap, dossier, titre, au_piano, instruments=None, places=None, ecrit=None):
        """Ce que demande le lecteur de répétition (chantier 11), à la vitesse 1 : voix séparées, partition affichée
        (copie : controle.musicxml est réécrit à chaque relecture) et repère de temps, écrit en dernier. Hors du zip
        et de la liste des pistes."""
        facteur, voix = mixage.voix_separees(stems, self.etat['reglages'], dossier, titre, au_piano,
                                             instruments, places, ecrit)
        source = self.dir / 'controle.musicxml'
        if not source.exists():
            self.controle()
        shutil.copyfile(source, dossier / 'partition.musicxml')
        duree = max(len(x) for x in stems.values()) / mixage.SR
        rep = mixage.repere(lignes, self.partition, tmap, voix, facteur, duree)
        # versions lentes : la partition suit aussi leurs enregistrements
        d = self.depart()
        rep['lents'] = {f'{v:g}': mixage.debuts_mesures(self.partition, self.carte(v, self.avance(v, d), d))
                        for v in self.etat['reglages'].get('vitesses') or [] if v != 1}
        (dossier / 'repere.json').write_text(json.dumps(rep, ensure_ascii=False), encoding='utf-8')

    # --- aperçu rapide d'une ligne ------------------------------------------------------------
    def apercu(self, nom, m1, m2, banque_cache):
        r = self.etat['reglages']
        tmap, taches = self.taches(1.0)
        t = next(x for x in taches if x['nom'] == nom)
        mes = self.partition['mesures']
        m1, m2 = max(1, m1), min(len(mes), m2)
        q0, q1 = mes[m1 - 1]['debut'], mes[m2 - 1]['debut'] + mes[m2 - 1]['duree']
        keep = {i for i, e in enumerate(t['evts']) if q0 <= e['t'] < q1}
        evts = [e if i in keep else dict(e, pitch=None) for i, e in enumerate(t['evts'])]
        bank = banque_cache(t['banque'], t['style'])
        p = dict(t['p'], steps=min(t['p']['steps'], chant.PASSES_BROUILLON))
        audio = chant.rend_ligne(bank, evts, {i: s for i, s in t['syl'].items() if i in keep}, tmap, p)
        a, b = int(max(0, tmap(q0)) * chant.SR), int((tmap(q1) + 0.8) * chant.SR)
        x = audio[a:b]
        pic = np.abs(x).max()
        if pic > 0:
            x = x * (0.89 / pic)
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(chant.SR)
            w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())
        return buf.getvalue()


points_orgue = agogique.points_orgue


def organisation(coeurs=None):
    """(processus, fils par processus) pour la synthèse. Des processus d'un fil : mesuré sur 4 cœurs (chantier 02),
    2 processus de 2 fils sont 14 % plus lents que 3 processus d'un fil, 1 processus de 4 fils 32 %. Au plus
    processus_max() processus (chacun garde ~0,4 Go de modèles et monte à ~1,3 Go pendant une phrase de 40 s), les
    cœurs restants donnés en fils. coeurs : cœurs physiques (coeurs_physiques())."""
    coeurs = coeurs or coeurs_physiques()
    processus = max(1, min(coeurs, processus_max()))
    return processus, max(1, coeurs // processus)


PROCESSUS_MAX = 6
GO_PAR_PROCESSUS = 5  # au-delà de PROCESSUS_MAX, un processus de plus par tranche de 5 Go de mémoire


def coeurs_physiques():
    """Cœurs physiques. Windows : GetLogicalProcessorInformationEx (un Snapdragon X a 12 cœurs sans hyperthreading,
    qu'on prenait pour 6, chantier H) ; ailleurs, ou en cas d'échec, la moitié des processeurs logiques."""
    logiques = os.cpu_count() or 2
    if os.name == 'nt':
        try:
            import ctypes
            k32 = ctypes.windll.kernel32
            taille = ctypes.c_ulong(0)
            k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(taille))  # RelationProcessorCore
            tampon = ctypes.create_string_buffer(taille.value)
            if k32.GetLogicalProcessorInformationEx(0, tampon, ctypes.byref(taille)):
                n, i = 0, 0
                while i < taille.value:
                    pas = int.from_bytes(tampon.raw[i + 4:i + 8], 'little')  # champ Size de chaque entrée
                    if pas <= 0:
                        break
                    n, i = n + 1, i + pas
                if 0 < n <= logiques:
                    return n
        except (OSError, AttributeError, ValueError):
            pass
    return max(1, logiques // 2)


def processus_max():
    """PROCESSUS_MAX, ou plus si la mémoire le permet (GO_PAR_PROCESSUS Go par processus) : 6 avec 32 Go comme
    avant, 12 avec 64 Go (Snapdragon X : 196 s au lieu de 262 s pour une partie de messe, chantier H)."""
    go = 0
    if os.name == 'nt':
        try:
            import ctypes

            class Etat(ctypes.Structure):
                _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong),
                            ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                            ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                            ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                            ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]
            e = Etat()
            e.dwLength = ctypes.sizeof(Etat)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(e)):
                go = e.ullTotalPhys / 2 ** 30
        except (OSError, AttributeError):
            pass
    else:
        try:
            go = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES') / 2 ** 30
        except (ValueError, OSError, AttributeError):
            pass
    return max(PROCESSUS_MAX, int(go // GO_PAR_PROCESSUS))


def synthese(taches, tmap, progres=None, coeurs=None, arret=None):
    """Toutes les lignes : les phrases distinctes (une phrase commune à deux lignes de même voix n'est rendue
    qu'une fois) sont réparties entre les processus, les plus longues d'abord, puis chaque ligne est assemblée.
    Renvoie {ligne: (clé, audio)}. progres(ligne, part faite). arret() lève GenerationArretee si la génération est
    annulée : elle est appelée souvent, sans attendre la fin d'une phrase."""
    lignes = {}
    a_rendre = {}
    for t in taches:
        phs = chant.phrases_ligne(t['evts'], t['syl'], tmap, t['p'])
        lignes[t['nom']] = [((t['banque'], t['style'], k), k) for k, _, _ in phs]
        for k, gap, notes in phs:
            a_rendre.setdefault((t['banque'], t['style'], k), (t['banque'], t['style'], notes, gap, t['p']))
    ordre = sorted(a_rendre, key=lambda k: -(a_rendre[k][2][-1]['t1'] - a_rendre[k][2][0]['t0']))
    faits = set()

    def fait(k, r=None):
        faits.add(k)
        if progres:
            for nom, cles in lignes.items():
                progres(nom, sum(c in faits for c, _ in cles) / max(1, len(cles)))
    # Python ARM64 natif (et sa carte graphique) s'il est installé à côté d'une appli x64 émulée (chantier H)
    rendus = synthese_externe.rend(a_rendre, ordre, coeurs, fait, arret=arret)
    if rendus is None:
        faits.clear()
        rendus = {}

        def garde(k, r):
            rendus[k] = r
            fait(k)
        rend_phrases(a_rendre, ordre, coeurs, garde, arret)
    out = {}
    for t in taches:
        cles = lignes[t['nom']]
        out[t['nom']] = (t['cle'], chant.assemble({k: rendus[c] for c, k in cles}, [k for _, k in cles], tmap))
    return out


def rend_phrases(a_rendre, ordre, coeurs, fait, arret=None):
    """Rend les phrases de a_rendre (dans l'ordre donné) entre les processus de organisation(coeurs) ; fait(clé,
    (t0, son)) à chaque phrase rendue. arret() (ou fait) qui lève une exception : les processus sont arrêtés tout de
    suite, sans finir leur phrase."""
    processus, fils = organisation(coeurs)
    with ProcessPoolExecutor(min(processus, max(1, len(ordre))), initializer=_init_synthese,
                             initargs=(fils,)) as ex:
        futs = {ex.submit(_rend_phrase, a_rendre[k]): k for k in ordre}
        try:
            reste = set(futs)
            while reste:
                finies, reste = wait(reste, timeout=0.5 if arret else None, return_when=FIRST_COMPLETED)
                for f in finies:
                    fait(futs[f], f.result())
                if arret:
                    arret()
        except BaseException:
            en_marche = list((ex._processes or {}).values())
            ex.shutdown(wait=False, cancel_futures=True)
            for p in en_marche:
                p.terminate()
            raise


_FILS = 1
_BANQUES = {}


def _init_synthese(fils):
    global _FILS
    _FILS = fils
    # hasard neuf par processus : sous Linux (WSL), les processus naissent par fork avec le même état du hasard de
    # numpy, d'où le même bruit de vocodeur (chant.VocodeurParMorceaux) dans chacun ; sous Windows (spawn), rien
    # ne change
    np.random.seed()


def _rend_phrase(job):
    banque, style, notes, gap, p = job
    brouillon = p.get('steps', 20) <= chant.PASSES_BROUILLON
    if (banque, style, brouillon) not in _BANQUES:
        _BANQUES[banque, style, brouillon] = chant.Banque(banque, style, _FILS, brouillon=brouillon)
    return chant.rend_phrase(_BANQUES[banque, style, brouillon], notes, gap, p)


CREDITS = """Pistes de répétition générées par synthèse vocale.

Voix : Albus Korde from LUNAI Project et Llane Crow from LUNAI Project (https://lunaiproject.github.io).
Usage non commercial uniquement, avec mention de ces crédits si vous partagez les fichiers.

Piano : Salamander Grand Piano, Alexander Holm, licence CC BY 3.0 (https://creativecommons.org/licenses/by/3.0/),
sons raccourcis et accordés (https://github.com/sfzinstruments/SalamanderGrandPiano).
"""
