"""Mixages : ta ligne en avant (ou seule), le chœur entier, clics de décompte, piano guide."""
from fractions import Fraction as F
from pathlib import Path

import numpy as np

from . import cession

SR = 44100
INSTRUMENTS = 'Instruments (piano)'  # nom de l'accompagnement dans le lecteur de répétition
DEBIT_LECTEUR = 96    # kbit/s, en mono : voix séparées du lecteur de répétition
VERSION_REPERE = 1    # format de repere.json : à augmenter s'il change (la page demande alors de régénérer)

# Crédits écrits dans chaque MP3 (étiquette ID3v2.3 placée devant les trames : le son n'est pas touché).
# Format exigé par LUNAI : « <personnage> from LUNAI Project ».
CREDITS_VOIX = {'albus': 'Albus Korde from LUNAI Project', 'llane': 'Llane Crow from LUNAI Project'}
CREDITS_LOGICIELS = ('Chorus ex machina (AGPL-3.0). Voix : DiffSinger (OpenVPI, Apache-2.0). Logiciels : Pyodide '
                     '(MPL-2.0), ONNX Runtime (MIT), eSpeak NG (GPL-3.0), LAME (LGPL), PyMuPDF (AGPL-3.0), '
                     'music21 (BSD-3-Clause), Verovio (LGPL-3.0), homr (AGPL-3.0).')


def credit_voix(banque):
    b = str(banque or '').lower()
    return next((c for k, c in CREDITS_VOIX.items() if k in b), str(banque))


def etiquette_id3(titre, album, voix):
    """Étiquette ID3v2.3 (UTF-16) : titre, album, interprètes (voix LUNAI), crédits complets en commentaire."""
    def texte(ident, t):
        corps = b'\x01' + '\ufeff'.encode('utf-16-le') + t.encode('utf-16-le')
        return ident + len(corps).to_bytes(4, 'big') + b'\x00\x00' + corps
    interpretes = ' / '.join(dict.fromkeys(credit_voix(v) for v in voix)) or ' / '.join(CREDITS_VOIX.values())
    com = (b'\x01fra' + '\ufeff'.encode('utf-16-le') + b'\x00\x00' + '\ufeff'.encode('utf-16-le')
           + f'{interpretes}. {CREDITS_LOGICIELS}'.encode('utf-16-le'))
    cadres = (texte(b'TIT2', titre) + texte(b'TALB', album) + texte(b'TPE1', interpretes)
              + texte(b'TSSE', 'Chorus ex machina') + b'COMM' + len(com).to_bytes(4, 'big') + b'\x00\x00' + com)
    n = len(cadres)
    taille = bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])  # entier « synchsafe »
    return b'ID3\x03\x00\x00' + taille + cadres


def niveau(x, cible_db=-20):
    v = x[np.abs(x) > 1e-3]
    rms = np.sqrt((v ** 2).mean()) if len(v) else 1
    return x * (10 ** (cible_db / 20) / rms)


def db(x):
    return 10 ** (x / 20)


def clic(fort=False):
    t = np.arange(int(0.05 * SR)) / SR
    f = 2000 if fort else 1500
    return (np.sin(2 * np.pi * f * t) * np.exp(-t * 60) * 0.5).astype(np.float32)


def temps_battus(ts):
    """Pulsations par mesure et durée d'une pulsation (en noires) : 6/8 se bat en 2."""
    num, den = ts
    if den >= 8 and num % 3 == 0 and num > 3:
        return num // 3, F(12, den)
    return num, F(4, den)


def piste_clics(n, partition, tmap, mode, decompte):
    """Clics de décompte avant le début (et, en mode « continu », à chaque temps)."""
    out = np.zeros(n, np.float32)
    depart = getattr(tmap, 'depart', 0)
    mes = [m for m in partition['mesures'] if m['debut'] >= depart] or partition['mesures']
    pleine = next((m for m in mes if m['duree'] == F(4 * m['ts'][0], m['ts'][1])), mes[0])
    nb, pulse = temps_battus(pleine['ts'])
    spq0 = 60.0 / tmap.qpm_a(mes[0]['debut'])
    beat_s = float(pulse) * spq0
    # grille calée sur le premier temps fort (après une éventuelle anacrouse)
    t_fort = tmap(pleine['debut'])
    pos = []
    k = 1
    while len(pos) < (decompte or nb) and k < 64:
        t = t_fort - k * beat_s
        if t < tmap(mes[0]['debut']) - 0.02:
            pos.append((t, k % nb == 0))  # accent sur les premiers temps
        k += 1
    for t, fort in pos:
        s = int(t * SR)
        if s >= 0:
            c = clic(fort)
            out[s:s + len(c)] += c[:max(0, n - s)]
    if mode == 'continu':
        for m in mes:
            nbm, pul = temps_battus(m['ts'])
            for b in range(int(m['duree'] / pul) or 1):
                s = int(tmap(m['debut'] + b * pul) * SR)
                c = clic(b == 0) * 0.7
                if 0 <= s < n:
                    out[s:s + len(c)] += c[:n - s]
    return out


def piano(evts, tmap, transpose, n):
    """Doublure au piano (synthèse simple) de la ligne, pour repérer les hauteurs."""
    out = np.zeros(n, np.float32)
    touches = {}  # hauteur -> son de la touche tenue : un accompagnement rejoue mille fois les mêmes
    for e in evts:
        if e['pitch'] is None:
            continue
        cession.cede()  # site : moteur.cession
        t0, t1 = tmap(e['t']), tmap(F(e['t']) + F(e['dur']))
        L = int((min(t1 - t0, 4) + 0.15) * SR)
        if len(touches.get(e['pitch'], ())) < L:
            t = np.arange(L) / SR
            f0 = 440 * 2 ** ((e['pitch'] + transpose - 69) / 12)
            sig = sum(a * np.sin(2 * np.pi * f0 * h * t) * np.exp(-t * h * 0.7)
                      for h, a in ((1, 1), (2, 0.45), (3, 0.25), (4, 0.12), (5, 0.06)))
            touches[e['pitch']] = (sig * np.minimum(t / 0.004, 1) * np.exp(-t * 1.8) * 0.25).astype(np.float32)
        s = int(t0 * SR)
        if s < n:
            seg = touches[e['pitch']][:L] * np.clip(((t1 - t0) + 0.12 - np.arange(L) / SR) / 0.12, 0, 1)
            out[s:s + L] += seg[:n - s].astype(np.float32)
    return out


def accompagnement(evts, tmap, n, volume_db):
    """Les instruments au piano, volume_db sous le niveau d'une voix."""
    return niveau(piano(evts, tmap, 0, n), -20 + volume_db)


def mp3(chemin, gauche, droite=None, debit=160, etiquette=b''):
    droite = gauche if droite is None else droite
    st = np.stack([gauche, droite], 1)
    pic = np.abs(st).max()
    if pic > 0.95:
        st *= 0.95 / pic
    Path(chemin).write_bytes(etiquette + _encode(st, debit))


def _encode(son, debit):
    """Trames MP3 d'un son (échantillons, canaux) déjà à son niveau."""
    # importé ici : la synthèse en Python ARM64 (synthese_externe) charge ce module sans encoder de MP3, et Windows
    # peut y refuser l'extension non signée de lameenc (Smart App Control, rapport interne)
    import lameenc
    enc = lameenc.Encoder()
    enc.set_bit_rate(debit)
    enc.set_in_sample_rate(SR)
    enc.set_channels(son.shape[1])
    enc.set_quality(2)
    return enc.encode((son * 32767).astype(np.int16).tobytes()) + enc.flush()


def _places(stems, r):
    """Lignes à leur niveau et de même longueur, et place de chacune dans la stéréo du chœur (-0,6 à 0,6)."""
    n = max(len(x) for x in stems.values())
    vol = {k: db(r['voix'].get(k, {}).get('volume', 0)) for k in stems}
    stems = {k: np.pad(niveau(v), (0, n - len(v))) * vol[k] for k, v in stems.items()}
    return n, stems, {k: -0.6 + 1.2 * i / max(len(stems) - 1, 1) for i, k in enumerate(stems)}


def voix_separees(stems, r, dossier, titre, au_piano=(), instruments=None):
    """Un MP3 mono par ligne, sans clics, pour le lecteur de répétition (chantier 11) : la page les mélange. Un seul
    facteur pour toutes (celui de mp3() est propre à chaque fichier et fausserait l'équilibre). Renvoie le facteur et,
    par ligne, son nom, son fichier, sa place dans la stéréo du Tutti et si elle est jouée au piano. instruments : leur son
    (accompagnement), en dernier et au centre, marqué « instruments » (ce n'est la voix de personne)."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    n, stems, pan = _places(stems, r)
    if instruments is not None:
        stems[INSTRUMENTS], pan[INSTRUMENTS] = instruments[:n], 0.0
    facteur = float(min(1.0, 0.95 / max(max(float(np.abs(x).max()) for x in stems.values()), 1e-9)))
    voix = []
    for i, (k, x) in enumerate(stems.items()):
        joue = instruments is not None and k == INSTRUMENTS
        piano_seul = joue or k in au_piano
        f = dossier / f'voix-{i + 1}.mp3'
        credits = [] if piano_seul else [r['voix'].get(k, {}).get('banque')]
        f.write_bytes(etiquette_id3(k, titre, credits) + _encode((x * facteur)[:, None], DEBIT_LECTEUR))
        voix.append({'nom': k, 'fichier': f.name, 'place': round(float(pan[k]), 4), 'piano': piano_seul})
        if joue:
            voix[-1]['instruments'] = True
    return facteur, voix


def repere(lignes, partition, tmap, voix, facteur, duree):
    """Repère de temps du lecteur de répétition : où tombe chaque mesure, chaque temps et chaque note dans les pistes,
    en secondes, avec la carte du mixage (décompte, introduction sautée, « rit. », points d'orgue). Les mesures sont
    celles de controle.musicxml, reprises et couplets déroulés, dans le même ordre ; une mesure d'introduction qui n'est
    pas rendue n'a pas de temps (None)."""
    s = lambda q: round(float(tmap(q)), 4)
    depart = getattr(tmap, 'depart', 0)
    mesures = []
    for m in partition['mesures']:
        rendue = m['debut'] >= depart
        nb, pulse = temps_battus(m['ts'])
        mesures.append({'num': str(m['num']), 'passage': int(m['passage']),
                        'debut': s(m['debut']) if rendue else None,
                        'fin': s(m['debut'] + m['duree']) if rendue else None,
                        'temps': [s(m['debut'] + b * pulse) for b in range(int(m['duree'] / pulse) or 1)]
                        if rendue else []})
    return {'version': VERSION_REPERE, 'duree': round(float(duree), 4), 'facteur': facteur, 'mesures': mesures,
            'voix': [dict(v, notes=[[s(e['t']), s(F(e['t']) + F(e['dur'])), int(e['pitch'])]
                                    for e in lignes.get(v['nom'], {'evts': []})['evts'] if e['pitch'] is not None]) for v in voix]}


def debuts_mesures(partition, tmap):
    """Début de chaque mesure en secondes (None : introduction non rendue), puis la fin de la dernière."""
    mes = partition['mesures']
    s = [round(float(tmap(m['debut'])), 4) if m['debut'] >= getattr(tmap, 'depart', 0) else None for m in mes]
    return s + [round(float(tmap(mes[-1]['debut'] + mes[-1]['duree'])), 4)]


def mixe(stems, lignes, partition, tmap, transposes, r, dossier, titre, suffixe='', progres=None, au_piano=(),
          instruments=None):
    """Écrit les MP3 demandés. stems : {ligne: audio}. Renvoie la liste des fichiers. au_piano : lignes jouées au
    piano et non chantées (réglage 'seulement') : elles restent dans le chœur, sans fichiers à elles ni crédit de
    voix. instruments : leur son (accompagnement), au centre du tutti et de « ta ligne + le chœur », jamais dans « seule »."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    n, stems, pan = _places(stems, r)
    clics = piste_clics(n, partition, tmap, r.get('metronome', 'decompte'), r.get('decompte')) \
        * db(r.get('clics_db', -14))
    joue = 0 if instruments is None else np.pad(instruments[:n], (0, max(0, n - len(instruments))))
    noms = list(stems)
    fichiers = []
    sorties = r.get('sorties', ['avec_choeur', 'seule', 'tutti'])
    debit = r.get('debit', 160)
    banque = {k: r['voix'].get(k, {}).get('banque') for k in noms}
    tag = lambda f, ks: etiquette_id3(f.stem, titre, [banque[x] for x in ks if x not in au_piano])
    chantes = [k for k in noms if k not in au_piano]
    if 'tutti' in sorties:
        g = sum(stems[k] * (1 - pan[k]) / 2 * 0.6 for k in noms) + joue * 0.3 + clics
        d = sum(stems[k] * (1 + pan[k]) / 2 * 0.6 for k in noms) + joue * 0.3 + clics
        f = dossier / f'{titre} - Tutti{suffixe}.mp3'
        mp3(f, g, d, debit, tag(f, noms))
        fichiers.append(f)
    autres_db = db(r.get('autres_db', -10))
    piano_db = r.get('piano_db')
    for i, k in enumerate(chantes):
        moi = stems[k]
        if piano_db is not None:
            moi = moi + niveau(piano(lignes[k]['evts'], tmap, transposes.get(k, 0), n), -20) * db(piano_db)
        if 'avec_choeur' in sorties:
            autres = [o for o in noms if o != k]
            if r.get('stereo') == 'separe':
                fond = (sum(stems[o] for o in autres) + joue) * autres_db * 0.7
                g, d = moi + clics + fond * 0.15, moi * 0.25 + fond + clics
            else:
                g = moi + sum(stems[o] * (1 - pan[o]) / 2 for o in autres) * autres_db + joue * autres_db / 2 + clics
                d = moi + sum(stems[o] * (1 + pan[o]) / 2 for o in autres) * autres_db + joue * autres_db / 2 + clics
            f = dossier / f'{titre} - {k}{suffixe}.mp3'
            mp3(f, g, d, debit, tag(f, noms))
            fichiers.append(f)
        if 'seule' in sorties:
            f = dossier / f'{titre} - {k} (seule){suffixe}.mp3'
            mp3(f, moi + clics, None, debit, tag(f, [k]))
            fichiers.append(f)
        if progres:
            progres(i + 1, len(chantes))
    return fichiers
