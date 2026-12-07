"""Fabrique essais/test_rythmes.musicxml : une partition piège pour la lecture."""
from music21 import bar, chord, duration, expressions, key, metadata, meter, note, spanner, stream, tempo, tie


def N(p, ql, ly=None, syl='single', ly2=None, dots=0, tup=None, tie_=None, ferm=False):
    n = note.Note(p)
    n.duration = duration.Duration(ql)
    if tup:
        n.duration.appendTuplet(duration.Tuplet(*tup))
    if ly:
        n.addLyric(ly, 1)
        n.lyrics[0].syllabic = syl
    if ly2:
        n.addLyric(ly2, 2)
        n.lyrics[1].syllabic = syl
    if tie_:
        n.tie = tie.Tie(tie_)
    if ferm:
        n.expressions.append(expressions.Fermata())
    return n


def R(ql, hidden=False, ferm=False):
    r = note.Rest(quarterLength=ql)
    if hidden:
        r.style.hideObjectOnPrint = True
    if ferm:
        r.expressions.append(expressions.Fermata())
    return r


def C(ps, ql, ly=None, syl='single', ly2=None, ferm=False):
    c = chord.Chord(ps, quarterLength=ql)
    if ly:
        c.addLyric(ly, 1)
        c.lyrics[0].syllabic = syl
    if ly2:
        c.addLyric(ly2, 2)
        c.lyrics[1].syllabic = syl
    if ferm:
        c.expressions.append(expressions.Fermata())
    return c


def mesure(num, *voix, ts=None, ks=None, mm=None):
    m = stream.Measure(number=num)
    if ks is not None:
        m.insert(0, key.KeySignature(ks))
    if ts:
        m.insert(0, meter.TimeSignature(ts))
    if mm:
        m.insert(0, tempo.MetronomeMark(number=mm, referent='quarter'))
    if len(voix) == 1:
        for x in voix[0]:
            m.append(x)
    else:
        for i, v in enumerate(voix):
            vv = stream.Voice(id=str(i + 1))
            for x in v:
                vv.append(x)
            m.insert(0, vv)
    return m


sc = stream.Score()
sc.metadata = metadata.Metadata(title='Test rythmes')

# Femmes : deux voix (sopranos hampes en haut, altos en bas)
F = stream.Part(); F.partName = 'Femmes'
F.append(mesure(0, [N('E5', 1, 'Ah')], [N('C5', 1)], ts='3/4', ks=-1, mm=96))          # anacrouse
F.append(mesure(1, [N('D5', 1.5, 'glo', 'begin', 'lux', 'begin'), N('E5', 0.5), N('F5', 1, 'ri', 'middle', 'ae', 'end')],
                [N('B-4', 2, 'glo', 'begin', 'lux', 'begin'), R(1)]))                      # altos se taisent
F.append(mesure(2, [N('G5', 1/3, 'a', 'end', 'ter', 'single', tup=(3, 2)), N('A5', 1/3, tup=(3, 2)), N('G5', 1/3, tup=(3, 2)),
                    N('F5', 2, 'in', 'single', 'na', 'single', tie_='start')],
                [N('A4', 1, 'a', 'end', 'ter', 'single'), N('A4', 2, 'in', 'single', 'na', 'single', tie_='start')]))
F.append(mesure(3, [N('F5', 1, tie_='stop'), N('E5', 1, 'ex', 'begin'), N('D5', 1, 'cel', 'end')]))  # 1re fin, unisson écrit en 1 voix
F.append(mesure(4, [N('F5', 3.0, 'sis', 'single', ferm=True)], [N('C5', 3.0, 'sis')]))        # 2e fin, point d'orgue
F.append(mesure(5, [R(0.5), N('D5', 0.25, 'Al', 'begin'), N('E5', 0.25, 'le', 'middle'), N('F5', 0.75, 'lu', 'middle'),
                    R(0.25), N('G5', 0.5, 'ia', 'end'), N('A5', 0.5, 'a', 'single')], ts='6/8'))
F.append(mesure(6, [N('B-5', 3.5, 'A', 'begin'), N('A5', 0.5, 'men', 'end')], ts='4/4'))      # double pointée
F.append(mesure(7, [R(4)]))                                                                    # pause entière
F.append(mesure(8, [N('F5', 0.4, 'Fi', 'begin', tup=(5, 4)), N('G5', 0.4, tup=(5, 4)), N('A5', 0.4, tup=(5, 4)),
                    N('G5', 0.4, tup=(5, 4)), N('F5', 0.4, tup=(5, 4)), N('F5', 1, 'ne', 'end'), R(0.75), R(0.25), R(1)], ts='5/4'))

# Hommes : accords à 3 sons (ténors / barytons / basses), une seule voix
H = stream.Part(); H.partName = 'Hommes'
H.append(mesure(0, [C(['C3', 'E3', 'G3'], 1, 'Ah')], ts='3/4', ks=-1))
H.append(mesure(1, [C(['B-2', 'D3', 'F3'], 3, 'glo', 'begin', ly2='lux')]))
H.append(mesure(2, [C(['C3', 'F3', 'A3'], 1, 'ri', 'middle', ly2='ae'), N('F3', 2, 'a', 'end', 'ter', 'single')]))
H.append(mesure(3, [C(['C3', 'E3', 'G3'], 3, 'ex', 'single')]))
H.append(mesure(4, [C(['F2', 'C3', 'A3'], 3, 'sis', 'single', ferm=True)]))
H.append(mesure(5, [R(3)], ts='6/8'))
H.append(mesure(6, [C(['B-2', 'F3', 'D4'], 4, 'A', 'begin')], ts='4/4'))
H.append(mesure(7, [R(4)]))
H.append(mesure(8, [C(['F2', 'C3', 'A3'], 5, 'Fi', 'single')], ts='5/4'))

# Piano : doit être exclu d'office
P = stream.Part(); P.partName = 'Piano'
for i, ts in enumerate(['3/4', None, None, None, None, '6/8', '4/4', None, '5/4']):
    ql = {0: 1, 5: 3, 6: 4, 7: 4, 8: 5}.get(i, 3)
    P.append(mesure(i, [C(['F3', 'A3', 'C4'], ql)], ts=ts, ks=-1 if i == 0 else None))

for p in (F, H, P):
    ms = p.getElementsByClass(stream.Measure)
    ms[1].leftBarline = bar.Repeat(direction='start')
    ms[3].rightBarline = bar.Repeat(direction='end')
    p.insert(0, spanner.RepeatBracket(ms[3], number=1))
    p.insert(0, spanner.RepeatBracket(ms[4], number=2))
    ms[0].paddingLeft = 2
    sc.insert(0, p)

sc.write('musicxml', fp='essais/test_rythmes.musicxml')
print('ok')


# --- partition serrée : S/A sur la portée du haut, T/B sur celle du bas, paroles au milieu ------
def V(ps, ql, ly=None, syl='single', ly2=None, syl2=None, hampe=None):
    x = C(ps, ql, ly, syl, ly2) if isinstance(ps, list) else N(ps, ql, ly, syl, ly2)
    if hampe:
        x.stemDirection = hampe
    return x


sc2 = stream.Score()
sc2.metadata = metadata.Metadata(title='Test SATB serre')
H2 = stream.Part(); H2.partName = 'Choeur'
B2 = stream.Part(); B2.partName = ''
# m1 : S et A à deux voix ; m2 : sopranes divisées (2 notes hampe en haut) ; m3 : altis divisées ;
# m4 : unisson (une seule voix) ; m5 : altis se taisent (silence visible), sopranes seules
H2.append(mesure(1, [V('E5', 2, 'Seig', 'begin', 'Tu', 'single', 'up'), V('D5', 2, 'neur', 'end', 'es', 'single', 'up')],
                 [V('C5', 2, hampe='down'), V('B4', 2, hampe='down')], ts='4/4', ks=0, mm=80))
H2.append(mesure(2, [V(['G5', 'E5'], 4, 'Dieu', 'single', 'saint', 'single', 'up')], [V('C5', 4, hampe='down')]))
H2.append(mesure(3, [V('F5', 4, 'tou', 'begin', 'à', 'single', 'up')], [V(['D5', 'A4'], 4, hampe='down')]))
H2.append(mesure(4, [V('E5', 2, 'jours', 'end', 'ja', 'begin'), V('E5', 2, 'loué', 'single', 'mais', 'end')]))
H2.append(mesure(5, [V('C5', 4, 'Oui', 'single', 'Oui', 'single', 'up')], [R(4)]))
B2.append(mesure(1, [V('G4', 2, hampe='up'), V('G4', 2, hampe='up')], [V('C3', 2, hampe='down'), V('G3', 2, hampe='down')],
                 ts='4/4', ks=0))
B2.append(mesure(2, [V('G4', 4, hampe='up')], [V('C3', 4, hampe='down')]))
B2.append(mesure(3, [V('A4', 4, hampe='up')], [V('D3', 4, hampe='down')]))
B2.append(mesure(4, [V(['G4', 'C4'], 2), V(['G4', 'C4'], 2)]))
B2.append(mesure(5, [V('E4', 4, hampe='up')], [V('C3', 4, hampe='down')]))
B2.getElementsByClass(stream.Measure)[0].insert(0, __import__('music21').clef.BassClef())
sc2.insert(0, H2)
sc2.insert(0, B2)
sc2.write('musicxml', fp='essais/test_satb_serre.musicxml')
print('ok serre')
