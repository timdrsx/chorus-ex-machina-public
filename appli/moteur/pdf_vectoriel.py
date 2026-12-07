"""Extrait notes + paroles d'un PDF exporté par MuseScore (police Leland / SMuFL).

Lit les glyphes vectoriels (têtes de notes, altérations, silences...) et les
traits (portées, barres de mesure, hampes, ligatures) pour reconstruire chaque
portée. Les temps d'attaque sont calés sur la grille commune du système
(MuseScore aligne verticalement les notes simultanées), ce qui rend la lecture
robuste aux divisions (accords, deux voix sur une portée).

Sortie JSON : {measures: [{ts, start}], parts: [{name, notes, lyrics}]}
  notes  : {on, dur, pitch, m}   (temps en noires, fractions en texte)
  lyrics : {on, text, hyph}      (hyph = la syllabe suivante est du même mot)

Usage : python pdf2score.py partition.pdf sortie.json [--staves Solo,S,A,T,B]
"""
import json
import sys
from collections import defaultdict
from fractions import Fraction as F

import pymupdf  # noqa: E402

# --- glyphes SMuFL ---------------------------------------------------------
NOTEHEADS = {0xE0A2: F(4), 0xE0A3: F(2), 0xE0A4: F(1)}
RESTS = {0xE4E3: F(4), 0xE4E4: F(2), 0xE4E5: F(1), 0xE4E6: F(1, 2),
         0xE4E7: F(1, 4), 0xE4E8: F(1, 8)}
FLAGS = {0xE240: 1, 0xE241: 1, 0xE242: 2, 0xE243: 2, 0xE244: 3, 0xE245: 3}
ACC = {0xE260: -1, 0xE261: 0, 0xE262: 1, 0xE263: 2, 0xE264: -2}
DOT = 0xE1E7
CLEFS = {0xE050: ('G', 0), 0xE052: ('G', -1), 0xE053: ('G', 1),
         0xE062: ('F', 0), 0xE05C: ('C', 0)}
TS_DIGITS = {0xE080 + i: i for i in range(10)}
TS_CUT, TS_COMMON = 0xE08B, 0xE08A
HEAD_W = {0xE0A2: 7.4, 0xE0A3: 6.4, 0xE0A4: 6.4}

STEP_SEMI = [0, 2, 4, 5, 7, 9, 11]


def clef_bottom_line(clef):
    """Index diatonique absolu (octave*7+degré) de la ligne du bas."""
    sign, octv = clef
    base = {'G': 4 * 7 + 2, 'F': 2 * 7 + 4, 'C': 3 * 7 + 3}[sign]  # E4, G2, F3
    return base + 7 * octv


def dia_to_midi(dia, alter):
    octv, step = divmod(dia, 7)
    return 12 * (octv + 1) + STEP_SEMI[step] + alter


class Staff:
    def __init__(self, lines, x0, x1):
        self.lines = lines
        self.top, self.bottom = lines[0], lines[-1]
        self.sp = (self.bottom - self.top) / 4
        self.x0, self.x1 = x0, x1
        self.mid = (self.top + self.bottom) / 2

    def dia(self, y, clef):
        return clef_bottom_line(clef) + round((self.bottom - y) / (self.sp / 2))


def load_page(page):
    glyphs, texts = [], []
    for t in page.get_texttrace():
        if t['font'] == 'Leland':
            for c in t['chars']:
                glyphs.append((c[0], c[2][0], c[2][1]))
    for b in page.get_text('rawdict')['blocks']:
        for l in b.get('lines', []):
            for s in l['spans']:
                if s['font'] != 'Edwin-Roman' or abs(s['size'] - 10) > 0.6:
                    continue
                # une syllabe par mot : PyMuPDF regroupe parfois deux syllabes serrées
                word = []
                for ch in s['chars'] + [{'c': ' ', 'bbox': None}]:
                    if ch['c'].isspace():
                        if word:
                            texts.append({'t': ''.join(c['c'] for c in word), 'x0': word[0]['bbox'][0],
                                          'x1': word[-1]['bbox'][2], 'y': s['origin'][1]})
                        word = []
                    else:
                        word.append(ch)
    hlines, vlines, polys, thin_h, curves = [], [], [], [], []
    for dr in page.get_drawings():
        it = dr['items']
        if dr['type'] == 's' and len(it) == 1 and it[0][0] == 'l':
            a, b = it[0][1], it[0][2]
            w = round(dr['width'], 2)
            if abs(a.y - b.y) < 0.05:
                (hlines if w == 0.55 else thin_h).append((min(a.x, b.x), max(a.x, b.x), a.y, w))
            elif abs(a.x - b.x) < 0.05:
                vlines.append((a.x, min(a.y, b.y), max(a.y, b.y), w))
        elif dr['type'] == 'fs' and all(i[0] == 'c' for i in it):
            r = dr['rect']
            if r.height < 10:  # liaisons de prolongation (plates)
                curves.append((r.x0, r.y0, r.x1, r.y1))
        elif dr['type'] == 'f' and len(it) == 4 and all(i[0] == 'l' for i in it):
            if dr['rect'].width < page.rect.width - 1:
                polys.append([it[0][1]] + [i[2] for i in it])
    return glyphs, texts, hlines, vlines, polys, thin_h, curves


def find_staves(hlines):
    ys = defaultdict(list)
    for x0, x1, y, w in hlines:
        ys[round(y, 1)].append((x0, x1))
    keys = sorted(ys)
    staves, i = [], 0
    while i + 4 < len(keys):
        grp = keys[i:i + 5]
        d = [grp[j + 1] - grp[j] for j in range(4)]
        if max(d) - min(d) < 0.3 and 3 < d[0] < 8:
            segs = sum((ys[k] for k in grp), [])
            staves.append(Staff(grp, min(s[0] for s in segs), max(s[1] for s in segs)))
            i += 5
        else:
            i += 1
    return staves


def beam_count(stem, polys):
    x, y0, y1, _ = stem
    n = 0
    for pts in polys:
        xs = [p.x for p in pts]
        if not (min(xs) - 0.6 <= x <= max(xs) + 0.6):
            continue
        ys = []
        for a, b in zip(pts, pts[1:]):
            if abs(b.x - a.x) > 0.01 and min(a.x, b.x) - 0.6 <= x <= max(a.x, b.x) + 0.6:
                t = min(max((x - a.x) / (b.x - a.x), 0), 1)
                ys.append(a.y + t * (b.y - a.y))
        if ys and min(ys) <= y1 + 1.5 and max(ys) >= y0 - 1.5:
            n += 1
    return n


def build_objects(st, mine, stems, polys, warn):
    """Accords (têtes regroupées par hampe) et silences d'une portée."""
    heads = [g for g in mine if g[0] in NOTEHEADS]
    flags = [g for g in mine if g[0] in FLAGS]
    sstems = [s for s in stems if s[2] >= st.top - 7 * st.sp and s[1] <= st.bottom + 7 * st.sp]
    groups = []
    for h in heads:
        w = HEAD_W[h[0]]
        if h[0] == 0xE0A2:
            for g in groups:
                if g['stem'] is None and abs(g['heads'][0][1] - h[1]) < 9:
                    g['heads'].append(h)
                    break
            else:
                groups.append({'heads': [h], 'stem': None, 'type': h[0]})
            continue
        cands = [s for s in sstems if h[1] - 1 <= s[0] <= h[1] + w + 1 and s[1] - 2 <= h[2] <= s[2] + 2]
        if not cands:
            warn(f'tête sans hampe x={h[1]:.0f}')
            continue
        stem = min(cands, key=lambda s: min(abs(s[0] - h[1]), abs(s[0] - h[1] - w)))
        for g in groups:
            if g['stem'] is stem and g['type'] == h[0]:
                g['heads'].append(h)
                break
        else:
            groups.append({'heads': [h], 'stem': stem, 'type': h[0]})
    objs = []
    for g in groups:
        hs, s = g['heads'], g['stem']
        if s is None:
            dur, up = F(4), None
            segx = min(h[1] for h in hs)
        else:
            ymid = sum(h[2] for h in hs) / len(hs)
            up = s[1] < ymid - st.sp
            segx = s[0] - HEAD_W[g['type']] if up else s[0]
            dur = NOTEHEADS[g['type']]
            if g['type'] == 0xE0A4:
                end_y = s[1] if up else s[2]
                nf = sum(FLAGS[f[0]] for f in flags if abs(f[1] - s[0]) < 1.5 and abs(f[2] - end_y) < 3 * st.sp)
                dur = dur / (2 ** max(nf, beam_count(s, polys)))
        objs.append({'kind': 'n', 'segx': segx, 'heads': hs, 'dur': dur, 'up': up,
                     'ys': [h[2] for h in hs], 'xr': max(h[1] for h in hs) + HEAD_W[g['type']]})
    for r in (g for g in mine if g[0] in RESTS):
        objs.append({'kind': 'r', 'segx': r[1], 'xr': r[1] + 6, 'dur': RESTS[r[0]],
                     'ys': [r[2]], 'glyph': r[0], 'up': None})
    for dt in (g for g in mine if g[0] == DOT):
        cands = [o for o in objs if o['segx'] < dt[1] and 0 < dt[1] - o['xr'] < 22]
        cands = [(min(abs(dt[2] - y) for y in o['ys']), dt[1] - o['xr'], i) for i, o in enumerate(cands)
                 if min(abs(dt[2] - y) for y in o['ys']) < st.sp * 0.8]
        if cands:
            o = [o for o in objs if o['segx'] < dt[1] and 0 < dt[1] - o['xr'] < 22][min(cands)[2]]
            o.setdefault('dots', defaultdict(int))[round(dt[2])] += 1
    for o in objs:
        if 'dots' in o:
            o['dur'] = o['dur'] * (2 - F(1, 2 ** max(o['dots'].values())))
    return objs


def parse(pdf_path, names=None):
    doc = pymupdf.open(pdf_path)
    nstaves, parts = None, None
    measures = []
    clef, key = {}, {}
    last_alt = defaultdict(dict)  # portée -> degré absolu -> altération en cours
    ts = None
    warnings = []
    qstart = F(0)

    for pno, page in enumerate(doc):
        glyphs, texts, hlines, vlines, polys, thin_h, curves = load_page(page)
        staves = find_staves(hlines)
        if not staves:
            continue
        if nstaves is None:
            gaps = [staves[i + 1].top - staves[i].bottom for i in range(len(staves) - 1)]
            nstaves = len(staves)
            for i, g in enumerate(gaps):
                if g > max(gaps) * 0.8 and g > min(gaps) * 1.5:
                    nstaves = i + 1
                    break
            parts = [{'name': names[i] if names and i < len(names) else f'P{i+1}', 'notes': [], 'lyrics': []}
                     for i in range(nstaves)]
        assert len(staves) % nstaves == 0, f'page {pno+1}: {len(staves)} portées'
        systems = [staves[i:i + nstaves] for i in range(0, len(staves), nstaves)]
        stems = [v for v in vlines if v[3] == 0.5]
        bars = [v for v in vlines if 0.85 <= v[3] < 1.5]

        for si, sst in enumerate(systems):
            def staff_of(y):
                return min(range(len(sst)), key=lambda k: abs(y - sst[k].mid))

            def warn(msg, k=None):
                warnings.append(f'p{pno+1} sys{si+1}' + (f' {parts[k]["name"]}' if k is not None else '') + f': {msg}')
            sg = [g for g in glyphs if sst[0].top - 40 < g[2] < sst[-1].bottom + 40]
            # --- mesures -------------------------------------------------
            bx = sorted({round(b[0], 1) for b in bars if b[1] <= sst[0].bottom and b[2] >= sst[0].top})
            merged = []
            for x in bx:
                if merged and x - merged[-1][-1] < 5:
                    merged[-1].append(x)
                else:
                    merged.append([x])
            bounds = [sst[0].x0] + [m[-1] for m in merged if m[-1] > sst[0].x0 + 5]
            if bounds[-1] < sst[0].x1 - 5:
                bounds.append(sst[0].x1)
            ends = {m[-1]: m[0] for m in merged}
            meas_x = [(bounds[i], ends.get(bounds[i + 1], bounds[i + 1])) for i in range(len(bounds) - 1)
                      if bounds[i + 1] - bounds[i] > 8]
            content = [g for g in sg if g[0] in NOTEHEADS or g[0] in RESTS]
            meas_x = [(a, b) for a, b in meas_x if any(a < g[1] < b for g in content)]

            tsg = [g for g in sg if (g[0] in TS_DIGITS or g[0] in (TS_CUT, TS_COMMON)) and staff_of(g[2]) == 0]
            mrec = []
            for a, b in meas_x:
                inm = [g for g in tsg if a - 1 <= g[1] < b]
                if any(g[0] == TS_CUT for g in inm):
                    ts = (2, 2)
                elif any(g[0] == TS_COMMON for g in inm):
                    ts = (4, 4)
                elif inm:
                    inm.sort(key=lambda g: g[2])
                    ts = (TS_DIGITS[inm[0][0]], TS_DIGITS[inm[-1][0]])
                mlen = F(4 * ts[0], ts[1])
                mrec.append({'ts': list(ts), 'start': qstart, 'len': mlen, 'x': (a, b),
                             'page': pno + 1, 'n': len(measures) + len(mrec) + 1, 'ytop': sst[0].top})
                qstart += mlen
            measures.extend(mrec)

            # --- objets par portée ----------------------------------------
            sys_objs = []
            for k, st in enumerate(sst):
                mine = [g for g in sg if staff_of(g[2]) == k]
                for g in mine:
                    if g[0] in CLEFS and g[1] < meas_x[0][0] + 30:
                        clef[k] = CLEFS[g[0]]
                accs = [g for g in mine if g[0] in ACC]
                heads = [g for g in mine if g[0] in NOTEHEADS]
                clefx = min((g[1] for g in mine if g[0] in CLEFS), default=None)
                if clefx is not None:
                    run = []
                    for g in sorted(accs, key=lambda g: g[1]):
                        if g[1] < clefx + 8:
                            continue
                        if (not run and g[1] < clefx + 30) or (run and g[1] - run[-1][1] < 9):
                            run.append(g)
                        elif run:
                            break
                    first_head = min((h[1] for h in heads), default=1e9)
                    run = [g for g in run if g[1] < first_head - 4]
                    if run or k not in key:
                        key[k] = {st.dia(g[2], clef[k]) % 7: ACC[g[0]] for g in run if ACC[g[0]] != 0}
                    accs = [g for g in accs if g not in run]
                accs = [g for g in accs if g[1] < meas_x[-1][1]]
                objs = build_objects(st, mine, stems, polys, lambda m: warn(m, k))
                sys_objs.append((objs, accs, dict(key[k]), clef[k]))

            # --- temps d'attaque ------------------------------------------
            for mr in mrec:
                a, b = mr['x']
                grid = {}  # segx -> onset, venant des voix cohérentes
                per_staff = []
                for k, (objs, *_r) in enumerate(sys_objs):
                    mo = sorted([o for o in objs if a < o['segx'] < b], key=lambda o: o['segx'])
                    for o in mo:
                        if o['kind'] == 'r' and o['glyph'] == 0xE4E3 and len(mo) == 1:
                            o['dur'] = mr['len']
                    voices = [mo]
                    if sum(o['dur'] for o in mo) > mr['len']:
                        v1 = [o for o in mo if o['up'] is True or (o['up'] is None and o['ys'][0] <= sst[k].mid)]
                        voices = [v1, [o for o in mo if o not in v1]]
                    for v in voices:
                        t = F(0)
                        for o in v:
                            o['on'] = t
                            t += o['dur']
                        if t == mr['len']:
                            for o in v:
                                grid.setdefault(round(o['segx'], 0), o['on'])
                    per_staff.append((mo, voices))
                gx = sorted(grid)
                for k, (mo, voices) in enumerate(per_staff):
                    for v in voices:
                        prev_end = F(0)
                        for o in v:
                            near = min(gx, key=lambda x: abs(x - o['segx']), default=None)
                            if near is not None and abs(near - o['segx']) < 3:
                                o['on'] = grid[near]
                            else:
                                # note décalée (collision de voix) : suit la précédente
                                o['on'] = prev_end
                            prev_end = o['on'] + o['dur']
                        # contrôle strict : chaque élément finit où commence le suivant
                        t = F(0)
                        for o in sorted(v, key=lambda o: o['on']):
                            if o['on'] != t:
                                warn(f'mesure {mr["n"]}: {"trou" if o["on"] > t else "chevauchement"} '
                                     f'à {float(t)} (élément suivant à {float(o["on"])}, durée {o["dur"]})', k)
                            t = max(t, o['on'] + o['dur'])
                        if v and t != mr['len']:
                            warn(f'mesure {mr["n"]}: voix finit à {float(t)} au lieu de {float(mr["len"])}', k)
                    ends = [o['on'] + o['dur'] for o in mo]
                    if mo and max(ends) != mr['len']:
                        warn(f'mesure {mr["n"]}: fin à {float(max(ends))} au lieu de {float(mr["len"])}', k)
                    # hauteurs
                    objs, accs, kk, cl = sys_objs[k]
                    st = sst[k]
                    macc = {}
                    maccs = sorted([g for g in accs if a < g[1] < b], key=lambda g: g[1])
                    for o in sorted(mo, key=lambda o: o['segx']):
                        if o['kind'] != 'n':
                            continue
                        for h in o['heads']:
                            dia = st.dia(h[2], cl)
                            for g in maccs:
                                if g[1] < h[1] and h[1] - g[1] < 30 and abs(g[2] - h[2]) < 1:
                                    macc[dia] = ACC[g[0]]
                            alt = macc.get(dia)
                            if alt is None:
                                tied = any(abs(c[2] - h[1]) < 6 and min(abs(c[1] - h[2]), abs(c[3] - h[2])) < 1.5 * st.sp
                                           for c in curves)
                                alt = last_alt[k].get(dia) if tied and dia in last_alt[k] else kk.get(dia % 7, 0)
                            last_alt[k][dia] = alt
                            pitch = dia_to_midi(dia, alt)
                            parts[k]['notes'].append({'on': mr['start'] + o['on'], 'dur': o['dur'],
                                                      'pitch': pitch, 'm': mr['n'], 'segx': o['segx'],
                                                      'hx': h[1]})

            # --- paroles --------------------------------------------------
            sys_start, sys_end = mrec[0]['start'], mrec[-1]['start'] + mrec[-1]['len']
            for k, st in enumerate(sst):
                ylo = st.bottom + 2
                yhi = sst[k + 1].top - 2 if k + 1 < len(sst) else st.bottom + 45
                syl = sorted([t for t in texts if ylo < t['y'] < yhi and t['x0'] > meas_x[0][0] - 2],
                             key=lambda t: t['x0'])
                hy = [h for h in thin_h if ylo < h[2] < yhi and h[1] - h[0] < 15]
                nts = [n for n in parts[k]['notes'] if sys_start <= n['on'] < sys_end]
                for s in syl:
                    cx = (s['x0'] + s['x1']) / 2

                    def score(n):
                        return min(abs(cx - (n['hx'] + 3.2)), abs(s['x0'] - n['hx']))
                    n = min(nts, key=score, default=None)
                    if n is None or score(n) > 12:
                        warn(f'parole non placée: {s["t"]}', k)
                        continue
                    nxt = [t for t in syl if t['x0'] > s['x1'] and abs(t['y'] - s['y']) < 2]
                    hyph = False
                    if nxt:
                        ns = nxt[0]
                        hyph = any(h[0] >= s['x1'] - 1 and h[1] <= ns['x0'] + 1 for h in hy)
                    parts[k]['lyrics'].append({'on': n['on'], 'text': s['t'], 'hyph': hyph})

    for p in parts:
        for n in p['notes']:
            n.pop('segx'), n.pop('hx')
            n['on'], n['dur'] = str(n['on']), str(n['dur'])
        # une seule syllabe par instant (couplet unique) ; deux syllabes sur une note = élision
        seen = {}
        for l in p['lyrics']:
            if l['on'] in seen and seen[l['on']]['text'] != l['text']:
                seen[l['on']]['text'] += l['text']
                seen[l['on']]['hyph'] = l['hyph']
            else:
                seen.setdefault(l['on'], l)
        p['lyrics'] = sorted(seen.values(), key=lambda l: l['on'])
        for l in p['lyrics']:
            l['on'] = str(l['on'])
        p['notes'].sort(key=lambda n: (F(n['on']), n['pitch']))
    for m in measures:
        m['start'], m['len'] = str(m['start']), str(m['len'])
        m['x'] = list(m['x'])
    return {'measures': measures, 'parts': parts, 'warnings': warnings}


if __name__ == '__main__':
    names = sys.argv[sys.argv.index('--staves') + 1].split(',') if '--staves' in sys.argv else None
    res = parse(sys.argv[1], names)
    with open(sys.argv[2], 'w', encoding='utf-8') as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    sys.stdout.reconfigure(encoding='utf-8')
    print(f"{len(res['measures'])} mesures, {len(res['parts'])} portées")
    for w in res['warnings']:
        print('ATTENTION', w)
