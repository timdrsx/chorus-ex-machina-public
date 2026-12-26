"""Voix qui se croisent sur une portée serrée : la hampe dit le pupitre, pas la hauteur (PDF de LilyPond :
le soprano passe sous l'alto, et chacun prenait les notes de l'autre)."""
from fractions import Fraction as F

import graveur as G
import pytest
from graveur import Mesure, Note as N
from moteur import lecture, lignes

SATB = ['Soprano', 'Alto', 'Ténor', 'Basse']
CROCHE = F(1, 2)
# mesure 24 : départ à l'unisson, le soprano descend sous la noire de l'alto ; mesure 19 : unisson puis soprano en dessous
S24 = [('Eb4', CROCHE), ('D4', CROCHE), ('Eb4', CROCHE), ('F4', CROCHE), ('G4', F(1)), ('F4', F(1))]
A24 = [('Eb4', F(1)), ('C4', F(1)), ('D4', F(2))]
S19 = [('A4', F(1)), ('F4', CROCHE), ('G4', CROCHE), ('G4', CROCHE), ('E4', CROCHE), ('C4', F(1))]
A19 = [('F4', F(2)), ('G4', F(2))]


def _voix(notes):
    return [N((h.replace('Eb', 'E'),), d, paroles={1: ('la', 'single')}) for h, d in notes]


def _piece():
    haut = [('D5', F(1))] * 4, [('F4', F(1))] * 4
    bas = [_voix([('B3', F(1))] * 4), _voix([('D3', F(1))] * 4)]
    ms = [Mesure([[_voix(s), _voix(a)], bas]) for s, a in (haut, (S24, A24), (S19, A19), haut)]
    for m in ms[1:3]:  # blanche ou noire à l'unisson d'une croche : sa tête est gravée à côté
        for i in (0, -1):
            m.portees[0][1][i].decale = 1.3
    return G.Partition([G.Portee('S A', 'G'), G.Portee('T B', 'F')], [G.Systeme([0, 1], ms)])


def _chante(m, structure, nom, n):
    """(instant dans la mesure n, hauteur, durée) des notes d'une piste."""
    d = next(x['debut'] for x in m['mesures'] if x['n'] == n)
    return [(e['t'] - d, e['pitch'], e['dur']) for e in lignes.toutes(m, structure)[nom]['evts']
            if e['pitch'] is not None and e['mesure'] == n]


def _voulu(notes):
    t, out = F(0), []
    for h, d in notes:
        out.append((t, G.midi(h.replace('Eb', 'E')), d))
        t += d
    return out


@pytest.mark.parametrize('separee', [False, True])
def test_le_soprano_garde_ses_notes_sous_l_alto(lire, separee):
    part = _piece()
    m = lire(part)
    assert not G.ecarts(m, part), '\n'.join(G.ecarts(m, part))
    m, s = lignes.separe(m) if separee else (m, lignes.structure_auto(m))
    assert list(lignes.toutes(m, s)) == SATB
    for n, sop, alto in ((2, S24, A24), (3, S19, A19)):
        assert _chante(m, s, 'Soprano', n) == _voulu(sop)
        assert _chante(m, s, 'Alto', n) == _voulu(alto)


def test_croisement_garde_dans_un_musicxml(lire, tmp_path):
    """Même partition lue d'un MusicXML : les hampes y sont écrites."""
    lignes.musicxml_portees(lire(_piece()), tmp_path / 'p.musicxml')
    m = lecture.lire_musicxml(tmp_path / 'p.musicxml', 'essai')
    s = lignes.structure_auto(m)
    assert _chante(m, s, 'Soprano', 3) == _voulu(S19) and _chante(m, s, 'Alto', 3) == _voulu(A19)


def test_hampes_qui_suivent_la_hauteur():
    """Notes du haut toutes hampe en bas (chant grégorien) : les hampes ne désignent pas les voix, la hauteur départage."""
    def note(t, h, v):
        return {'t': F(t), 'dur': F(1), 'pitch': h, 'voix': v, 'sens': 1 if v == '1' else -1, 'mesure': 1}
    notes = [x for t in range(4) for x in (note(t, 70, '2'), note(t, 63, '1'))]
    for _, _, voix, _, _ in lignes._tranches({'notes': notes, 'silences': []}):
        assert voix == ['2', '1']
    # un seul croisement parmi des hampes bien rangées : la voix du haut le reste
    notes = [x for t in range(8) for x in (note(t, 60 if t == 5 else 70, '1'), note(t, 63, '2'))]
    assert all(voix == ['1', '2'] for _, _, voix, _, _ in lignes._tranches({'notes': notes, 'silences': []}))


def test_une_voix_sans_hampe_connue_se_classe_a_la_hauteur():
    """Scan lu par homr : seules les croches de la voix du bas ont une hampe écrite, et vers le haut."""
    def note(t, h, v, sens):
        return {'t': F(t), 'dur': F(1), 'pitch': h, 'voix': v, 'sens': sens, 'mesure': 1}
    notes = [x for t in range(4) for x in (note(t, 70, '1', 0), note(t, 63, '2', 1))]
    assert all(voix == ['1', '2'] for _, _, voix, _, _ in lignes._tranches({'notes': notes, 'silences': []}))
