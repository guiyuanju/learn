"""把 TAPL 的 PDF 按章转成可重排的 HTML 片段。

用法：uv run --no-project --with pymupdf python build/tapl.py <pdf> <输出目录> <章号>...
输出是有版权的正文，输出目录必须在仓库外；加密后（npm run seal）才能放进 content/tapl/。

原书由 TeX 排版，字符位置和字体都准确，所以结构全靠坐标还原：
字号小于 7 的是上下标，扁平的 1 像素图片是分数线，灰色矩形是「本章新增」的高亮。
"""
import collections
import html
import re
import sys
from pathlib import Path

import pymupdf

MONO = {'FX', 'FR', 'FH', 'Fo'}
ITALIC = {'F3', 'F2'}
SMALLCAPS = {'FU', 'FF', 'Fz'}
BOLD = {'Ga', 'F6', 'F4'}
# 符号字体里码位和字形不一致的字符。
FIX = {('FW', '«'): '★', ('FW', '3'): '↛', ('FW', ','): '↦', ('FW', '-'): '\ue000',
       ('FK', 'S'): '⋃', ('FK', '['): '⋃', ('FV', 'î'): '⊨',
       **{(f, c): u for f in ('FV', 'FL', 'FD') for c, u in zip('ABCDKLPSTUVX', '𝒜ℬ𝒞𝒟𝒦ℒ𝒫𝒮𝒯𝒰𝒱𝒳')},  # 花体字母，和同名的类型变量不是一回事
       ('FW', 'B'): '𝔹', ('FW', 'N'): 'ℕ'}
NEG = {'<': '≮', '⊆': '⊈', '∈': '∉', '→': '↛', '⊢': '⊬'}
LIG = {'ﬁ': 'fi', 'ﬂ': 'fl', 'ﬀ': 'ff', 'ﬃ': 'ffi', 'ﬄ': 'ffl', '∆': 'Δ'}
EM = 9.0  # 正文字号，缩进按它折算成 em

Ch = collections.namedtuple('Ch', 'x0 x1 y size font c hl')
Seg = collections.namedtuple('Seg', 'x0 x1 chars')


class Line:
    def __init__(self, y):
        self.y, self.chars = y, []

    def sort(self):
        self.chars.sort(key=lambda c: (c.x0, c.y))
        while self.chars and self.chars[0].c == ' ':
            self.chars.pop(0)
        while self.chars and self.chars[-1].c == ' ':
            self.chars.pop()

    x0 = property(lambda s: s.chars[0].x0)
    x1 = property(lambda s: max(c.x1 for c in s.chars))


def small(c):
    return c.size < 7 and not (c.font == 'FG' and c.c == '▶')  # 提示符 ▶ 也用小号字


def page_items(page):
    grey = [d['rect'] for d in page.get_drawings() if d['type'] == 'f' and d.get('fill') and 0.5 < d['fill'][0] < 0.95]
    chars = []
    for b in page.get_text('rawdict')['blocks']:
        for ln in b.get('lines', []):
            for s in ln['spans']:
                font = s['font'][-2:]
                for ch in s['chars']:
                    x0, y0, x1, _ = ch['bbox']
                    c = FIX.get((font, ch['c']), LIG.get(ch['c'], ch['c']))
                    y = ch['origin'][1] + (1.4 if font == 'FG' and c == '▶' else 0)  # 提示符 ▶ 排得略高
                    hl = any(r.x0 - .5 <= (x0 + x1) / 2 <= r.x1 + .5 and r.y0 <= y - 2 <= r.y1 for r in grey)
                    chars.append(Ch(x0, x1, y, s['size'], font, c, hl))
    for i, c in enumerate(chars):  # 大并集的基线在字的上端，挪到所在那一行
        if c.c == '⋃':
            near = [o for o in chars if 2 < o.y - c.y < 18 and not small(o) and o.c.strip() and min(abs(o.x0 - c.x1), abs(c.x0 - o.x1)) < 20]
            if near:
                chars[i] = c._replace(y=min(near, key=lambda o: min(abs(o.x0 - c.x1), abs(c.x0 - o.x1))).y)
    for i, c in enumerate(chars):  # 图 15-5 的几个下标用了正文字号
        if c.hl and c.font == 'F8' and c.c.isdigit():
            left = [o for o in chars if 4 < c.y - o.y < 5.5 and abs(c.x0 - o.x1) < 3]
            if left:
                chars[i] = c._replace(size=6, y=left[0].y + 1.3)
    hs, vs, bars = set(), set(), set()
    for m in page.get_image_info():
        x0, y0, x1, y1 = (round(v, 1) for v in m['bbox'])
        if y1 - y0 < 1.2 and x1 - x0 > 7:
            hs.add((y0, x0, x1))
        elif y1 - y0 < 1.2 and 5 < x1 - x0 < 6:
            bars.add((y0, x0, x1))
        elif x1 - x0 < 1.2 and y1 - y0 > 3:
            vs.add((x0, y0, y1))
    return vdots(negate(page, accents(chars, bars))), sorted(hs), sorted(vs)


def accents(chars, bars):
    """字母上的短横线（FJ 里表示一串）和尖帽是单独画的，并进字母里，后面跟组合字符。"""
    marks = [((x0 + x1) / 2, y, 14, '\u0305') for y, x0, x1 in bars]
    marks += [((c.x0 + c.x1) / 2, c.y, 6, '\u0302') for c in chars if c.c == 'ˆ']
    chars = [c for c in chars if c.c != 'ˆ']
    for x, y, far, mark in marks:
        near = [(abs((c.x0 + c.x1) / 2 - x), i) for i, c in enumerate(chars) if c.c.isalpha() and -.5 < c.y - y < far and abs((c.x0 + c.x1) / 2 - x) < 3.5]
        if near:
            i = min(near)[1]
            chars[i] = chars[i]._replace(c=chars[i].c + mark)
        else:
            print(f'  没找到 {mark!r} 下面的字母：{x:.0f},{y:.0f}')
    return chars


def negate(page, chars):
    """否定的斜杠是单独一个字符，压在后一个符号上；MuPDF 却记在前一个字上，换行时 rawdict 里干脆没有，所以按 xml 的顺序找。"""
    chars = [c for c in chars if c.c != '\u0338']
    seq = [(html.unescape(m[1]), float(m[2]), float(m[3])) for m in re.finditer(r'<char c="([^"]*)"[^>]*? x="([-\d.]+)" y="([-\d.]+)"', page.get_text('xml'))]
    for i, (c, _, _) in enumerate(seq):
        if c != '\u0338':
            continue
        c, x, y = next(t for t in seq[i + 1:] if t[0] in NEG)
        k = min(range(len(chars)), key=lambda k: abs(chars[k].x0 - x) + abs(chars[k].y - y) + 99 * (chars[k].c != c))
        chars[k] = chars[k]._replace(c=NEG[c])
    return chars


def vdots(chars):
    """竖排省略号在 PDF 里是上下三个点，合成一个 ⋮，放在最下面那个点的位置。"""
    dots = sorted((c for c in chars if c.c == '.'), key=lambda c: (round(c.x0), c.y))
    for a, b, c in zip(dots, dots[1:], dots[2:]):
        if abs(a.x0 - b.x0) < .6 and abs(b.x0 - c.x0) < .6 and 3 < b.y - a.y < 5 and 3 < c.y - b.y < 5 and a in chars and b in chars:
            chars = [d for d in chars if d not in (a, b, c)] + [c._replace(c='⋮')]
    return chars


def to_lines(chars):
    lines = []
    for c in sorted((c for c in chars if not small(c) and c.c != ' '), key=lambda c: c.y):
        if lines and abs(lines[-1].y - c.y) < 1.3:
            lines[-1].chars.append(c)
        else:
            lines.append(Line(c.y))
            lines[-1].chars.append(c)
    # 上下标归到左边紧挨着它的那一行。
    for c in sorted((c for c in chars if small(c) and c.c != ' '), key=lambda c: c.x0):
        mid = (c.x0 + c.x1) / 2
        # 箭头正上方、大并集正下方的标记离基线更远。
        far = [l for l in lines if any((o.c in ('\ue000', '→') and -13 < c.y - l.y < -4 or o.c == '⋃' and 4 <= c.y - l.y < 16) and o.x0 - 9 < mid < o.x1 + 9 for o in l.chars)]
        if far and not any(-8 < c.y - l.y < 4 and any(abs(c.x0 - o.x1) < 2 for o in l.chars) for l in lines):
            l = min(far, key=lambda l: abs(l.y - c.y))
            for o in l.chars:
                if o.c == '⋃' and c.y > l.y and o.x0 - 9 < mid < o.x1 + 9:
                    x = o.x1 + .2 + (c.x0 - o.x0) / 100  # 排到并集号后面，当下标
                    c = c._replace(x0=x, x1=x + .01)
                    break
            l.chars.append(c)
            continue
        best = min((l for l in lines if -8 < c.y - l.y < 5.5),
                   key=lambda l: (min([abs(c.x0 - o.x1) for o in l.chars if o.x0 < c.x0 + 1] or [99]) > 5, abs(c.y - l.y + 1.5)), default=None)
        (best.chars if best else lines.append(Line(c.y)) or lines[-1].chars).append(c)
    for c in chars:
        if c.c == ' ':
            near = [l for l in lines if abs(l.y - c.y) < 2.5]
            if near:
                min(near, key=lambda l: abs(l.y - c.y)).chars.append(c)
    for l in lines:
        l.sort()
    return sorted((l for l in lines if l.chars), key=lambda l: l.y)


def segments(line, gap=11):
    out, cur, end = [], [], None
    for c in line.chars:
        if c.c == ' ':
            if cur:
                cur.append(c)
            continue
        if cur and c.x0 - end > gap:
            out.append(cur)
            cur = []
        cur.append(c)
        end = max(end or 0, c.x1) if len(cur) > 1 else c.x1
    if cur:
        out.append(cur)
    res = []
    for s in out:
        while s[-1].c == ' ':
            s.pop()
        res.append(Seg(s[0].x0, max(c.x1 for c in s), s))
    return res


def style(c, y):
    pos = ''
    if small(c) and not (c.c in '{}' and abs(c.y - y) < .3):  # 图头里的 {} 只是字小
        pos = 'sub' if c.y > y + .4 or c.c == '′' and c.y > y - 1 else 'sup'  # 下标里的撇号
    if c.font in MONO or c.c == 'λ':
        kind = 'code'
    elif c.font in ITALIC or (c.font == 'F1' and c.c.isalpha() and c.c.isascii()):
        kind = 'i'
    elif c.font in SMALLCAPS:
        kind = 'sc'
    elif c.font in BOLD:
        kind = 'b'
    else:
        kind = ''
    return pos, kind, c.hl


def render(chars, y, plain=False):
    """一行字符 → HTML。"""
    runs, end = [], None
    for i, c in enumerate(chars):
        t = c.c
        if t == ' ':
            if runs and not runs[-1][1].endswith(' '):
                runs[-1][1] += ' '
            continue
        st = style(c, y)
        if end is not None and c.x0 - end > 1.5 and (runs[-1][0][2] == st[2] or 'u' in (runs[-1][0][2], st[2]) or c.x0 - end > 3.2) and not runs[-1][1].endswith(' '):
            runs[-1][1] += ' '
        end = c.x1
        if runs and runs[-1][0] == st:
            runs[-1][1] += t
        else:
            runs.append([st, t])
    out = ''
    for (pos, kind, hl), t in runs:
        lead, body, trail = re.match(r'(\s*)(.*?)(\s*)$', t, re.S).groups()
        h = html.escape(body, quote=False)
        if not plain:
            if kind in ('code', 'i', 'b'):
                h = f'<{kind}>{h}</{kind}>'
            elif kind == 'sc':
                h = f'<span class="sc">{h}</span>'
            if pos:
                h = f'<{pos}>{h}</{pos}>'
            if hl:
                h = f'<u>{h}</u>' if hl == 'u' else f'<mark>{h}</mark>'
        out += lead + h + trail
    out = out.replace('⇚', '<span class="both">⇚<span>⇛</span></span>')  # 三线双向箭头，没有对应的字符
    out = re.sub('(.)\u0305', lambda m: f'<span class="ov{"" if m[1].isupper() or m[1] in "bdfhklt" else " low"}">{m[1]}</span>', out)
    out = re.sub('(.)\u0302', lambda m: f'<span class="hat{"" if m[1].isupper() or m[1] in "bdfhklt" else " low"}">{m[1]}</span>', out)
    out = re.sub('\ue000\\s*→', '⟶', out)
    out = re.sub('\ue000\\s*(<sup>[^<]*</sup>)\\s*→', r'⟶\1', out)  # 箭头上方的标记
    out = re.sub(r' : ', '\u00a0:\u00a0', out)  # 判断式不在冒号两边和 ⊢ 后面折行
    out = re.sub(r'(?<=⊢) ', '\u00a0', out)
    out = re.sub(r'⊢(?=[^\s<]|<code>|<i>)', '⊢\u00a0', out)
    out = out.replace('Γ ⊢', 'Γ\u00a0⊢')
    out = re.sub('\ue000\\s*↛', '↛', out)
    out = re.sub(r'^(<code>)?▶(</code>)?', '<span class="out">▶</span>', out)
    out = out.replace('<sup>▶</sup>', '<sup class="tri">▶</sup>')
    out = re.sub(r'\s*<sup>(′+)</sup>', r'\1', out)  # 这个字形本来就在上方
    return re.sub(r'</(mark|u)>(\s*)<\1>', r'\2', out)


def wide_gap(chars):
    row = sorted((c for c in chars if c.c.strip()), key=lambda c: c.x0)
    return any(b.x0 - a.x1 > 9 for a, b in zip(row, row[1:]))


def underline(chars, hs):
    """紧贴基线的横线是下划线（标出下一步要化简的项），不是分数线。"""
    rest = []
    for h in hs:
        y, x0, x1 = h
        hit = [c for c in chars if .8 < y - c.y < 3.6 and not small(c) and inside(c, x0, x1)]
        if hit and max(min(c.x0 for c in hit) - x0, x1 - max(c.x1 for c in hit)) > 2.5:
            hit = False  # 比上面的字宽，是分数线
        elif hit and '(' not in text_of(hit) and wide_gap(hit):
            hit = False  # 上面有几个分开的前提
        elif hit and min(y - c.y for c in hit) > 2.3 and (under := [q for l in to_lines([c for c in chars if y + 6 < c.y < y + 13.5]) for q in segments(l, 9) if q.x0 < x1 and q.x1 > x0]) \
                and all(abs((q.x0 + q.x1 - x0 - x1) / 2) > 4 for q in under):
            pass  # 下面的字没有跟横线居中对齐，是下一行，不是结论
        elif hit and min(y - c.y for c in hit) > 2.65:  # 稍远的可能是分数线：同一行的字紧挨着伸到线外的才是下划线
            base = hit[0].y
            hit = any(abs(c.y - base) < 1 and c.c.strip() and (0 < x0 - (c.x0 + c.x1) / 2 < 7 or 0 < (c.x0 + c.x1) / 2 - x1 < 7) for c in chars)
        if hit:
            for i, c in enumerate(chars):
                if inside(c, x0 + 1, x1 - 1) and -4 < y - c.y < 4:
                    chars[i] = c._replace(hl='u')
        else:
            rest.append(h)
    return rest


def text_of(chars):
    return ''.join(c.c for c in chars)


def inside(c, x0, x1):
    return x0 - 2 <= (c.x0 + c.x1) / 2 <= x1 + 2


class Rule:
    """推导规则或推导树的一层。"""

    def __init__(self, y, x0, x1):
        self.y, self.x0, self.x1, self.py = y, x0, x1, 0
        self.prem, self.above, self.conc, self.label, self.name, self.cy = [], [], '', '', '', y

    def html(self):
        prem = ''.join(f'<span class="p">{p.html() if isinstance(p, Rule) else p}</span>' for _, p in sorted(self.prem, key=lambda p: p[0]))
        label = f'<span class="by">{self.label}</span>' if self.label else ''
        above = ''.join(f'<span class="prem">{"".join(f"<span class=\"p\">{h}</span>" for h in row)}</span>' for row in self.above)
        return f'<span class="infer">{above}<span class="prem">{prem or "&nbsp;"}</span><span class="line">{label}</span><span class="conc">{self.conc}</span></span>'


def art_boxes(page, chars, hs, main):
    """无法重排、要按原样裁成矢量图的区域：线条画、特殊箭头，和带小号规则名的翻译表。"""
    spans = []
    for d in page.get_drawings():
        q = d['rect']
        if not (d['type'] == 'f' and d.get('fill') and 0.5 < d['fill'][0] < 0.95) and 50 < q.y0 < 600:
            spans.append((q.y0 - 2, q.y1 + 2))
    spans += [(c.y - 9, c.y + 3) for c in chars if c.font in ('Fd', 'FB', 'FA')]
    spans += [(c.y - 14, c.y + 13) for c in chars if c.font == 'Fl']
    spans += [(c.y - 9, c.y + 10) for c in chars if c.font == 'FK' and c.c == 'z']  # 横的花括号
    # 跨几行的大括号：小号的是一个字，大号的由几段拼成，都从基线往下画。
    spans += [(c.y, c.y + (23 if c.c in '("#' else 8 if c.c in '\uf8f4\uf8ef\uf8fa' else 16)) for c in chars if c.font == 'FK' and (c.c in '("#' or c.c >= '\uf8e6')]
    frames = [h for h in hs if h[2] - h[1] > 400]
    spans += [(t[0] - 13, b[0] + 1) for t, b in zip(frames[::2], frames[1::2]) if any(c.font == 'FK' and c.c >= '\uf8e6' and t[0] < c.y < b[0] for c in chars)]
    merged = []
    for a, b in sorted(spans):
        if merged and a < merged[-1][1] + 1:
            merged[-1][1] = max(b, merged[-1][1])
        else:
            merged.append([a, b])
    lines, prose = [], []
    for l in to_lines(chars):
        words = sum(c.font == 'F8' and c.c.isalpha() for c in l.chars)
        (prose if -3 < l.x0 - main < 13 and len(segments(l, 9)) == 1 and (l.x0 < main + 3 and l.chars[0].font == 'F8' and words > 3 or words > 14) else lines).append(l)
    boxes = []
    for a, b in merged:
        while True:  # 把碰到的文字行整行带上
            hit = [l for l in lines if l.y - 7 < b and l.y + 2 > a]
            na, nb = min([a] + [l.y - 9 for l in hit]), max([b] + [l.y + 4 for l in hit])
            if (na, nb) == (a, b):
                break
            a, b = na, nb
        for l in prose:  # 紧挨着的正文不算图的一部分
            if l.y - 7 < b and l.y + 3 > a:
                a, b = (max(a, l.y + 3.5), b) if l.y < (a + b) / 2 else (a, min(b, l.y - 8))
        if boxes and a < boxes[-1].y1:
            a, b = min(a, boxes[-1].y0), max(b, boxes.pop().y1)
        if boxes and a - boxes[-1].y1 < 40 and not any(boxes[-1].y1 < c.y < a for c in chars):
            a = boxes.pop().y0  # 中间没有字，是同一张图
        for y, x0, x1 in hs:  # 方框的上下边
            if (a - 8 < y < a or b < y < b + 8) and x1 - x0 < 80 and not any(inside(c, x0, x1) and y - 12 < c.y < y + 13 and not a < c.y < b for c in chars):
                a, b = min(a, y - 1), max(b, y + 1.5)
        boxes.append(pymupdf.Rect(main - 30, a, main + 342, b))
    return boxes


ART = [0]


def art(page, chars, box):
    got = [c for c in chars if box.y0 <= c.y <= box.y1]
    xs = [c.x0 for c in got] + [c.x1 for c in got]
    for d in page.get_drawings():
        if d['rect'].y0 >= box.y0 - 1 and d['rect'].y1 <= box.y1 + 1:
            xs += [d['rect'].x0, d['rect'].x1]
    clip = pymupdf.Rect(min(xs) - 3, box.y0, max(xs) + 3, box.y1)
    ids = set(map(id, got))
    rest = [c for c in chars if id(c) not in ids]
    label = html.escape(' '.join(text_of(l.chars) for l in to_lines(got)).replace('\ue000', '-'))
    doc = pymupdf.open()
    new = doc.new_page(width=clip.width, height=clip.height)
    # 裁剪只是遮住，区域外的字还在文件里，先删掉。
    tmp = pymupdf.open()
    tmp.insert_pdf(page.parent, from_page=page.number, to_page=page.number)
    one = tmp[0]
    for y in {round(c.y, 1) for c in page_items(page)[0] if not box.y0 <= c.y <= box.y1}:  # 每行只划一条细线，免得碰到图里的字
        one.add_redact_annot(pymupdf.Rect(0, y - 2.6, 576, y - 2), fill=False)
    one.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED)
    if one.get_pixmap(dpi=100, clip=clip).samples != page.get_pixmap(dpi=100, clip=clip).samples:
        tmp = page.parent  # 有的箭头字体字框很大，会被一起删掉；那就不删
        new.show_pdf_page(new.rect, tmp, page.number, clip=clip)
    else:
        new.show_pdf_page(new.rect, tmp, 0, clip=clip)
    svg = new.get_svg_image(text_as_path=True)
    ART[0] += 1
    svg = svg[svg.index('<svg'):]
    svg = re.sub(r'(id="|href="#|url\(#)', rf'\g<1>a{ART[0]}-', svg)
    svg = re.sub(r'(fill|stroke)="(#000000|black)"', r'\1="currentColor"', svg)
    svg = re.sub(r'<svg[^>]*>', f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" role="img" aria-label="{label}" '
                 f'viewBox="0 0 {clip.width:.1f} {clip.height:.1f}" style="width:{clip.width / EM:.1f}em" fill="currentColor">', svg, count=1)
    return rest, f'<div class="art">{re.sub(chr(10), "", svg)}</div>'


def is_name(q):
    t = text_of(q.chars)
    return t.startswith('(') and t.endswith(')') and any(c.font in SMALLCAPS for c in q.chars)


def take_rules(lines, hs):
    rules = []
    for y, x0, x1 in hs:
        r = Rule(y, x0, x1)
        for l in lines:
            if y - 12 < l.y < y:
                got = [c for c in l.chars if inside(c, x0, x1)]
                if got:
                    l.chars = [c for c in l.chars if c not in got]
                    tmp = Line(l.y)
                    tmp.chars = got
                    tmp.sort()
                    if tmp.chars:
                        r.prem += [(s.x0, render(s.chars, l.y)) for s in segments(tmp, 9)]
                        r.py = min(r.py or l.y, l.y)
            elif y < l.y < y + 13.5:
                got = [c for c in l.chars if inside(c, x0, x1)]
                if got and not r.conc:
                    l.chars = [c for c in l.chars if c not in got]
                    tmp = Line(l.y)
                    tmp.chars = got
                    tmp.sort()
                    r.conc, r.cy = render(tmp.chars, l.y), l.y
        # 前提和结论都可能占几行：行距紧挨着的归到同一条规则。
        def barred(q, a, b):  # 中间隔着另一条横线
            return any(a < h[0] < b and h[1] - 5 < (q.x0 + q.x1) / 2 < h[2] + 45 for h in hs)
        for l in lines if r.conc else []:
            if 0 < l.y - r.cy < 13.2:
                got = [q for q in segments(l, 9) if not barred(q, r.cy, l.y) and x0 - 12 < (q.x0 + q.x1) / 2 < x1 + 12 and not is_name(q)] if l.chars else []
                if got:
                    r.conc += ''.join(f'<br>{render(q.chars, l.y)}' for q in got)
                    r.cy = l.y
                    l.chars = [c for c in l.chars if not any(c in q.chars for q in got)]
        py, more = r.py, []
        for l in reversed(lines) if py else []:
            if 0 < py - l.y < 12.8 and l.chars:
                got = [q for q in segments(l, 9) if not barred(q, l.y, py) and x0 - 12 < (q.x0 + q.x1) / 2 < x1 + 12 and not is_name(q)]
                if got:
                    more.insert(0, (l, got))
                    py = l.y
        if all(sum(c.font == 'F8' and c.c.isalpha() for q in got for c in q.chars) < 30 for _, got in more):  # 否则是上面的正文
            for l, got in more:
                r.above.append([render(q.chars, l.y) for q in got])
                l.chars = [c for c in l.chars if not any(c in q.chars for q in got)]
        for o in rules[:]:
            if y - 12 < o.cy < y and x0 - 2 <= (o.x0 + o.x1) / 2 <= x1 + 2:
                o.label = o.label or o.name  # 树里面的规则名跟着自己的横线
                r.prem.append((o.x0, o))
                rules.remove(o)
        for l in lines:
            if abs(l.y - y - 3) < 4.5 and l.chars:
                l.sort()
                for s in segments(l, 9) if l.chars else []:
                    t = text_of(s.chars)
                    if s.x0 > x1 - 1 and any(c.font in SMALLCAPS for c in s.chars):
                        if any(x1 < h[2] < s.x0 + 1 and abs(l.y - h[0] - 3) < 4.5 for h in hs):
                            continue  # 中间还有一条横线，规则名是那条的
                        if t.startswith('('):
                            r.name = render(s.chars, l.y)
                        elif s.x0 - x1 < 9:
                            r.label = render(s.chars, l.y)
                        else:
                            continue
                        l.chars = [c for c in l.chars if c not in s.chars]
                        break
        if not r.name and not r.label:  # 规则太宽时名字排在下面
            for l in lines:
                for q in segments(l, 9) if l.chars and r.cy < l.y < r.cy + 15.6 else []:
                    if is_name(q) and q.x0 > x0 and not r.name and not any(r.cy < h[0] < l.y + 1 and h[1] < q.x1 and h[2] > x0 for h in hs):
                        r.name = render(q.chars, l.y)
                        l.chars = [c for c in l.chars if c not in q.chars]
        if r.name and any(isinstance(p, Rule) for _, p in r.prem):
            r.label, r.name = r.name, ''
        rules.append(r)
    for l in lines:
        l.sort()
    return rules, [l for l in lines if l.chars]


def rule_rows(rules, lines):
    """并排的规则放在同一行，中间的 and 之类也带上。"""
    rows = []
    for r in rules:
        row = next((w for w in rows if abs(w[0].y - r.y) < 1.5), None)
        row.append(r) if row else rows.append([r])
    out = []
    for row in rows:
        row = [r for r in row if r.prem or r.conc]
        if not row:
            continue  # 框线之类，不是规则
        row.sort(key=lambda r: r.x0)
        cells = [(r.x0, r.html()) for r in row]
        if len(row) > 1:
            for l in lines:
                if abs(l.y - row[0].y - 2) < 4 and l.chars:
                    segs = segments(l, 9)
                    if all(row[0].x1 < q.x0 and q.x1 < row[-1].x0 for q in segs):
                        cells += [(q.x0, f'<span>{render(q.chars, l.y)}</span>') for q in segs]
                        l.chars = []
        for r in row:
            if r.name:
                cells.append((r.x1 + 1, f'<span class="name">{r.name}</span>'))
        out.append((row[0].y, f'<div class="rule">{"".join(h for _, h in sorted(cells))}</div>'))
    lines[:] = [l for l in lines if l.chars]
    return out


class Book:
    def __init__(self, pdf):
        self.doc = pymupdf.open(pdf)
        self.vocab = collections.Counter()
        for p in self.doc:
            t = p.get_text()
            for a, b in LIG.items():
                t = t.replace(a, b)
            self.vocab.update(re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*(?!-?\n)", t))

    def join(self, a, b):
        """接上下一行；行末连字符按全书用词判断是断词还是本来就有。"""
        m = re.search(r'([A-Za-z]+(?:-[A-Za-z]+)*)-((?:</[a-z]+>)*)$', a)
        n = re.match(r'((?:<[a-z]+(?: class="sc")?>)*)([A-Za-z]+)', b)
        if not (m and n):
            return a + ('' if a.endswith(('—', '-')) else ' ') + b
        left, right = m[1].split('-')[-1], n[2]
        solid, hyph = self.vocab[left + right], self.vocab[f'{left}-{right}']
        keep = hyph > solid or (solid == 0 and (right[0].isupper() or '-' in m[1]))
        head = a[:m.start(2) - 1] + ('-' if keep else '') + m[2]
        joined = head + b
        return re.sub(r'</(i|code|b|span)><(?:\1)(?: class="sc")?>', '', joined) if m[2] and n[1] else joined

    def chapter(self, n):
        toc = [t for t in self.doc.get_toc() if t[0] <= 2]
        i = next(i for i, t in enumerate(toc) if t[0] == 2 and t[1].startswith(f'{n} -'))
        last = toc[i + 1][2] - 1
        out = Out(self)
        for no in range(toc[i][2] - 1, last):
            self.page(out, self.doc[no])
        return out.finish()

    def page(self, out, page):
        chars, hs, vs = page_items(page)
        chars = [c for c in chars if c.y > 50 and c.size < 40]  # 去掉页眉和大号章号
        if not chars:
            return
        out.new_page(page.number - 21)
        main = 167 if page.number % 2 == 0 else 163  # 正文左边界只取决于奇偶页
        right = main + 334

        def small_below(y):
            sizes = sorted(c.size for c in chars if c.y > y)
            return sizes and sizes[len(sizes) // 2] < 8

        foot = next((y for y, x0, x1 in hs if abs(x0 - main) < 2 and 28 < x1 - x0 < 40 and y > 300 and small_below(y)), None)
        notes = []
        if foot:
            notes = to_lines([c for c in chars if c.y > foot])
            chars = [c for c in chars if c.y < foot]
            hs = [h for h in hs if h[0] < foot - 1]

        blocks = []  # (y, 画法)
        for box in art_boxes(page, chars, hs, main):
            chars, svg = art(page, chars, box)
            hs = [h for h in hs if not box.y0 <= h[0] <= box.y1]
            blocks.append((box.y0 + 8, ('art', svg)))
        hs = underline(chars, hs)
        frames = [h for h in hs if h[2] - h[1] > 400]
        for top, bottom in zip(frames[::2], frames[1::2]):
            chars = self.figure(blocks, chars, hs, vs, top, bottom)
            hs = [h for h in hs if not top[0] - 1 <= h[0] <= bottom[0] + 1]
        for box in self.boxed_tables(chars, hs):
            chars = self.table(blocks, chars, box[0][0], box[-1][0], boxed=True)
            hs = [h for h in hs if h not in box]
        for h in hs[:]:
            end = self.table_end(chars, h)
            if end:
                chars = self.table(blocks, chars, h[0] - 12, end + 1)
                hs.remove(h)
        rules, lines = take_rules(to_lines(chars), hs)
        blocks += [(y, ('rule', h)) for y, h in rule_rows(rules, lines)] + [(l.y, ('line', l)) for l in lines]
        for _, (kind, b) in sorted(blocks, key=lambda b: b[0]):
            if kind == 'line':
                out.line(b, main, right)
            elif kind in ('rule', 'art'):
                out.block(b)
            else:
                out.block(b, floating=True)
        for l in notes:
            out.note(l)

    def figure(self, blocks, chars, hs, vs, top, bottom):
        x0, x1 = top[1] - 3, top[2] + 8
        cap = [c for c in chars if bottom[0] < c.y < bottom[0] + 16]
        head = [c for c in chars if top[0] - 12 < c.y < top[0]]
        body = [c for c in chars if top[0] < c.y < bottom[0]]
        div = [v for v in vs if top[0] < v[1] and v[2] < bottom[0] and v[2] - v[1] > 40]
        # 判断式外面的方框：上下两条横线两端都接着竖线。
        box = {h for h in hs if sum(abs(v[0] - e) < 1.5 and (abs(v[1] - h[0]) < 2 or abs(v[2] - h[0]) < 2) for v in vs for e in h[1:]) >= 2}
        hs = [h for h in hs if top[0] < h[0] < bottom[0] and h not in box]
        cols = [(x0, div[0][0]), (div[0][0], x1)] if div else [(x0, x1)]
        parts = []
        for a, b in cols:
            rules, lines = take_rules(to_lines([c for c in body if a <= c.x0 < b]), [h for h in hs if a <= h[1] < b])
            left = min([l.x0 for l in lines] or [a])
            deep = min([l.x0 for l in lines if l.x0 - left > 20] or [left])
            edge = max([l.x1 for l in lines] or [b])
            for _, k, it in sorted([(y, 0, h) for y, h in rule_rows(rules, lines)] + [(l.y, 1, l) for l in lines], key=lambda t: t[:2]):
                parts.append(it if k == 0 else fig_line(it, left, edge, deep))
        body_html = ''.join(parts)
        title = ''
        for l in to_lines(head):
            title = ''.join(f'<span>{render(s.chars, l.y)}</span>' for s in segments(l))
        caption = ' '.join(render(l.chars, l.y).replace('<b>', '').replace('</b>', '') for l in to_lines(cap))
        blocks.append((top[0], ('html', f'<figure class="calc"><div class="fig-head">{title}</div>{body_html}<figcaption>{caption}</figcaption></figure>')))
        used = set(map(id, cap + head + body))
        return [c for c in chars if id(c) not in used]

    def boxed_tables(self, chars, hs):
        """带框的表格：几条左右端都相同的长横线，中间没有小节标题。"""
        out = []
        for h in hs:
            if not 250 < h[2] - h[1] < 345:
                continue
            last = out[-1] if out else None
            if last and abs(last[-1][1] - h[1]) < 1.5 and abs(last[-1][2] - h[2]) < 1.5 and not any(c.font == 'Ga' and last[-1][0] < c.y < h[0] for c in chars):
                last.append(h)
            else:
                out.append([h])
        return [b for b in out if len(b) > 2]

    def table_end(self, chars, h):
        """表格是一行表头、一条横线、下面若干行都分成几栏；返回最后一行的 y。"""
        y, x0, x1 = h
        rows = [l for l in to_lines([c for c in chars if y - 12 < c.y < y + 300]) if x0 - 3 <= l.x0]
        if len(rows) < 3 or x1 - x0 < 150 or rows[1].y < y or any(len(segments(l, 7)) < 2 for l in rows[:3]):
            return None
        end = None
        for a, b in zip(rows, rows[1:]):
            if len(segments(b, 7)) < 2 or b.y - a.y > 16:
                break
            end = b.y
        return end

    def table(self, blocks, chars, top, bottom, boxed=False):
        body = [c for c in chars if top < c.y < bottom]
        rows = [(l.y, segments(l, 7)) for l in to_lines(body)]
        xs = []
        for _, segs in rows:
            for s in segs:
                if not any(abs(s.x0 - x) < 6 for x in xs):
                    xs.append(s.x0)
        xs.sort()
        if boxed:  # 表头居中，和下面的格子左端不齐，按左右范围有没有重叠分栏
            spans = []
            for a, b in sorted((q.x0, q.x1) for _, segs in rows for q in segs):
                if spans and a < spans[-1][1] + 3:
                    spans[-1][1] = max(b, spans[-1][1])
                else:
                    spans.append([a, b])
            xs = [a for a, _ in spans]
        trs = []
        for i, (y, segs) in enumerate(rows):
            cells = [''] * len(xs)
            for s in segs:
                cells[max(k for k in range(len(xs)) if xs[k] <= s.x0 + .1) if boxed else min(range(len(xs)), key=lambda k: abs(xs[k] - s.x0))] += render(s.chars, y)
            tag = 'th' if i == 0 else 'td'
            trs.append('<tr>' + ''.join(f'<{tag}>{c}</{tag}>' for c in cells) + '</tr>')
        blocks.append((top, ('html', f'<div class="table"><table><thead>{trs[0]}</thead><tbody>{"".join(trs[1:])}</tbody></table></div>')))
        return [c for c in chars if not top < c.y < bottom]


def fig_line(l, left, edge, deep):
    segs = segments(l, 9)
    # 没有横线的规则（公理）：行末带 (规则名)。
    t = text_of(l.chars)
    m = re.search(r'\([A-Z][A-Za-z]*(-[A-Za-z0-9]+)+\)$', t)
    if m and l.chars[-2].font in SMALLCAPS:
        k = len(l.chars)
        while len(text_of(l.chars[k:])) < len(m[0]):  # 连字 fi、fl 是一个字符两个字母
            k -= 1
        body = l.chars[:k]
        while body and body[-1].c == ' ':
            body.pop()
        return f'<div class="rule"><span class="axiom">{render(body, l.y)}</span><span class="name">{render(l.chars[k:], l.y)}</span></div>'
    if segs[0].x0 - left < 2 and len(segs) < 3 and segs[0].chars[0].font in ITALIC and '(' not in text_of(segs[0].chars):
        judge = f'<span class="judge">{render(segs[-1].chars, l.y)}</span>' if len(segs) > 1 else ''
        return f'<h4><span>{render(segs[0].chars, l.y, plain=True)}</span>{judge}</h4>'
    note = ''
    if segs[0].x0 - left > 20 and len(segs) == 1 and edge - segs[0].x1 < 12 and segs[0].x0 - left > 150 or len(segs) > 1 and (segs[-1].chars[0].font in ITALIC or edge - left > 300 and edge - segs[-1].x1 < 12):
        note = f'<span class="note">{render(segs[-1].chars, l.y, plain=True)}</span>'
        segs = segs[:-1]
    main = ' '.join(render(s.chars, l.y) for s in segs)
    if not segs:
        return f'<div class="g"><span class="lhs"></span>{note}</div>'
    depth = ' in' if segs[0].x0 - left > 20 else ''
    if not note and segs[0].x0 - deep > 4 and depth:  # 算法里更深的缩进
        depth += f'" style="padding-left:{2 + (segs[0].x0 - deep) / EM:.1f}em'
    return f'<div class="g"><span class="lhs{depth}">{main}</span>{note}</div>'


class Out:
    def __init__(self, book):
        self.book, self.html, self.para, self.title = book, [], None, ''
        self.marks = []
        self.after, self.disp, self.y, self.notes, self.fresh, self.list = [], None, 0, [], False, None

    def new_page(self, no):
        self.fresh = True
        self.marks.append(no)

    def mark(self):
        """原书页码：点它切到原书的那一页。号码放在属性里，不混进正文。"""
        h = ''.join(f'<button type="button" class="pg" id="p{n}" data-n="{n}"></button>' for n in self.marks)
        self.marks = []
        return h

    def place(self, put, *args, **kw):
        """排一行或一块；如果它是这一页的第一样东西，在它开始的地方放页码。"""
        para, disp, text = self.para, self.disp, self.para and self.para['text']
        put(*args, **kw)
        if not self.marks or self.after and self.para is para and para and para['text'] == text:
            return  # 先放到段落后面的浮动图，等段落接上再标
        if para and self.para is para:
            t = para['text']
            at = len(text) + (t[len(text):len(text) + 1] == ' ') if t.startswith(text) and not text.endswith('-') else re.search(r'[A-Za-z]+(?:-[A-Za-z]+)*-?(?:</[a-z]+>)*$', text).start()
            para['text'] = t[:at] + self.mark() + t[at:]
        elif disp and self.disp is disp:
            return  # 跨页的陈列块中间不插
        elif self.para or self.disp or not self.html:
            self.html.append(self.mark())
        else:
            self.html.insert(len(self.html) - 1, self.mark())

    def close(self):
        if self.para:
            p = self.para
            self.html.append(f'{p["open"]}{p["text"]}{p["close"]}')
            self.para = None
        if self.disp:
            self.html.append(self.display_html())
            self.disp = None
        self.html += self.after
        self.after = []

    def block(self, h, floating=False):
        self.place(self._block, h, floating)

    def _block(self, h, floating):
        if floating and self.para:
            self.after.append(h)  # 浮动图表不打断跨页的段落
        else:
            self.close()
            self.html.append(h)
            self.fresh = False

    def start(self, text, left, open_='<p>', close='</p>'):
        self.close()
        self.para = {'text': text, 'left': left, 'open': open_, 'close': close}

    def line(self, l, main, right):
        self.place(self._line, l, main, right)

    def _line(self, l, main, right):
        if not l.chars:
            return
        gap, fresh = l.y - self.y, self.fresh
        self.y, self.fresh = l.y, False
        f0 = l.chars[0]
        if f0.font == 'F6':
            self.title = f'{self.title} {render(l.chars, l.y, plain=True)}'.strip()
            return
        qed = ''
        if l.chars[-1].c == '□':
            l.chars.pop()
            l.sort()
            qed = '<span class="qed">□</span>'
            if not l.chars:
                if self.para:
                    self.para['text'] += qed
                elif self.html:
                    self.html.append(f'<p class="qed-line">{qed}</p>')
                return
        if f0.font == 'FY' and all(c.font == 'FY' or c.c == ' ' or not c.c.isalpha() for c in l.chars) and abs(l.x0 - main) < 3:
            self.close()
            self.list = None
            self.html.append(f'<h3>{render(l.chars, l.y, plain=True)}</h3>')
            return
        if re.match(r'Figure [0-9A-Z]+-\d+:', text_of(l.chars)):
            self.close()
            self.html.append(f'<p class="cap">{render(l.chars, l.y)}</p>')
            return
        segs = segments(l)
        num = ''
        if f0.c == '•':
            rest = l.chars[1:]
            while rest and rest[0].c == ' ':
                rest = rest[1:]
            if rest:
                left = rest[0].x0 - main
                self.start(render(rest, l.y) + qed, left, '<div class="item"><span>•</span><p>', '</p></div>')
                self.list = left
                return
        rest = [c for c in l.chars if c.x0 >= main - 2]
        label = text_of([c for c in l.chars if c.x0 < main - 2]).strip()
        if rest and re.fullmatch(r'[0-9A-Z]+(\.\d+)*\.?', label):  # 页边的编号
            num = label
            if f0.font == 'Ga':
                self.close()
                self.html.append(f'<h2>{num} {render(rest, l.y, plain=True)}</h2>')
                return
            l.chars = rest
            l.sort()
            segs = segments(l)
            f0 = l.chars[0]
        elif f0.font == 'Ga':
            self.close()
            self.html.append(f'<h3>{render(l.chars, l.y, plain=True)}</h3>')
            return
        text = render(l.chars, l.y) + qed
        x = l.x0
        small_print = f0.size < 7.5 and f0.font != 'FG'
        plain = text_of(l.chars)
        item = f0.font == 'F8' and (re.match(r'(\d+|[a-z]|[ivx]+)\.\s', plain) or not 0 < gap < 13.2 and re.match(r'\((\d|[a-z])\)\s', plain))
        code = f0.font in ('FR', 'FT', 'FG', 'FD')
        tall = any(small(c) and c.y - l.y < -7 for c in l.chars)  # 箭头上方有标记，行距被撑大
        tight = gap < (18.6 if tall else 14.6) or fresh
        words = any(c.font in ('F8', 'F3', 'FU', 'FQ') and c.c.isalpha() for c in l.chars)
        prose = sum(c.font == 'F8' and c.c.isalpha() for c in l.chars)
        if x - main < 3 and not item:
            self.list = None
        # 接在上一段后面
        if self.para and not self.para['text'].endswith('□</span>') and not num and not code and not item and tight and (words or tall or gap < 13.2) and abs(x - main - self.para['left']) < 2 and (len(segs) == 1 or prose > 20):
            self.para['text'] = self.book.join(self.para['text'], text)
            return
        if num:
            self.start(f'<span class="num">{num}</span> {text}', 0, '<p class="stmt">')
        elif item:
            body = [c for c in l.chars]
            k = item.end()
            while body[k].c == ' ':
                k += 1
            self.list = body[k].x0 - main
            self.start(render(body[k:], l.y) + qed, self.list, f'<div class="item"><span>{item[0].strip()}</span><p>', '</p></div>')
        elif small_print:
            self.start(text, 0, '<p class="small">')
        elif not code and len(segs) == 1 and words and self.list and abs(x - main - self.list) < 2.2:
            self.start(text, self.list, '<p class="in">')
        elif not code and len(segs) == 1 and (x - main < 2 and (words or tight) or 9 < x - main < 11.5 and words):
            self.start(text, 0)
        elif not code and len(segs) == 1 and x - main < 26 and self.para and self.para['open'].startswith('<div class="item"') and tight:
            self.para['text'] = self.book.join(self.para['text'], text)
        elif not code and len(segs) == 1 and (l.x1 > right - 30 and sum(c.font == 'F8' and c.c.isalpha() for c in l.chars) > 14 or l.x1 > right - 5 and sum(c.font == 'F8' and c.c.isalpha() for c in l.chars) > 7):
            left = x - main  # 证明里各种情况下面缩进的正文，一行排满的才算
            self.start(text, left, f'<p style="margin-left:{min(left / EM, 3):.1f}em">')
        else:
            self.display(l, segs, main, right, qed, gap)

    def display(self, l, segs, main, right, qed, gap):
        if re.match(r'(Subc|C)ase\b', text_of(l.chars)):
            self.close()  # 每种情况自成一组，不跟上一种对齐
        segs = segments(l, 8)
        if self.para:
            self.close()
        if self.disp is None:
            self.disp = []
        self.disp.append((l, segs, main, right, qed, gap))

    def display_html(self):
        # 同一组里任何一行的栏起点，对其他行也算分栏，这样等号等能对齐。
        tabs = []
        for x in sorted(q.x0 - main for _, segs, main, right, _, _ in self.disp for q in segs[1:] if abs(q.x1 - right) >= 4):
            if not tabs or x - tabs[-1] > 2.5:
                tabs.append(x)
        rows = []
        for l, segs, main, right, qed, gap in self.disp:
            parts = []
            for q in segs:
                cut = 0
                for k in range(1, len(q.chars)):
                    if q.chars[k - 1].c == ' ' and (q.chars[k].c in '=:|→⇒∈<≡\ue000' or small(q.chars[k])) and any(abs(q.chars[k].x0 - main - t) < 1 for t in tabs):
                        parts.append(q.chars[cut:k])
                        cut = k
                parts.append(q.chars[cut:])
            note = ''
            if len(parts) > 1 and abs(max(c.x1 for c in parts[-1]) - right) < 4 and (parts[-1][0].font in ITALIC | SMALLCAPS | {'F8'}):
                note = f'<span class="note">{render(parts.pop(), l.y)}</span>'
            rows.append((l, main, [(p[0].x0 - main, render(p, l.y).strip()) for p in parts], note + qed, gap))
        grid = tabs and len(rows) > 1
        out = ''
        for n, (l, main, cells, tail, gap) in enumerate(rows):
            if n and gap > 16:
                out += '<div class="gap"></div>'
            body = ''
            if grid:
                cols = []  # [栏号, 栏内缩进, 内容]
                for x, h in cells:
                    c = sum(t < x + 2.5 for t in tabs)
                    pad = max(0, x - (tabs[c - 1] if c else 0))
                    if cols and cols[-1][0] >= c:
                        cols[-1][2] += '\u2003' + h
                    else:
                        cols.append([c, pad if pad > 2.5 else 0, h])
                for k, (c, pad, h) in enumerate(cols):
                    end = cols[k + 1][0] + 1 if k + 1 < len(cols) else len(tabs) + 2
                    style = f'grid-column:{c + 1}/{end}' + (f';--in:{pad / EM:.1f}em' if pad else '')
                    body += f'<span class="cell" style="{style}">{h}</span>'
                out += f'<div class="ln" style="--at:{max(0, cells[0][0]) / EM:.1f}em">{body}{tail and f"""<span class="tail">{tail}</span>"""}</div>'
                continue
            for k, (x, h) in enumerate(cells):
                body += f'<span class="tab" style="--w:{(cells[k + 1][0] - x) / EM:.1f}em">{h}</span>' if k + 1 < len(cells) else f'<span>{h}</span>'
            out += f'<div class="ln" style="--in:{max(0, l.x0 - main) / EM:.1f}em">{body}{tail}</div>'
        if not grid:
            return f'<div class="disp">{out}</div>'
        # 最后一栏在手机上剩不下多少宽度时，窄屏退回逐行折行。
        wide = ' wide' if tabs[-1] / EM > 14 and max(l.x1 - m for l, m, *_ in rows) / EM > 24 else ''
        return f'<div class="disp grid{wide}" style="--n:{len(tabs)}">{out}</div>'

    def note(self, l):
        text = render(l.chars, l.y)
        m = re.match(r'(\d+)\.\s*(.*)', text)
        last = max([int(n) for n, _ in self.notes if n], default=0)
        if m and int(m[1]) == last + 1:  # 注文里换行后的「11.4」之类不是新的一条
            self.notes.append([m[1], m[2]])
        elif self.notes and self.notes[-1][0] is not None and not l.chars[0].font == '':
            self.notes[-1][1] = self.book.join(self.notes[-1][1], text)
        else:
            self.notes.append(['', text])

    def finish(self):
        self.close()
        if self.marks:
            self.html.append(self.mark())
        body = '\n'.join(self.html)
        rest = ''
        for n, t in self.notes:
            if not n:
                rest += f'<p class="small">{t}</p>\n'
                continue
            body, k = re.subn(rf'(?<=[^\d>])<sup>{n}</sup>', f'<sup><a id="r{n}" href="#n{n}">{n}</a></sup>', body, count=1)
            if not k:  # 紧跟在斜体、小型大写之类后面的引用；代码后面的数字是上标，不算
                body, k = re.subn(rf'(?:(?<=</i>)|(?<=</b>))<sup>{n}</sup>|(?<=</span>)<sup>{n}</sup>', f'<sup><a id="r{n}" href="#n{n}">{n}</a></sup>', body, count=1)
            if not k:
                print(f'  注 {n} 没找到引用处', file=sys.stderr)
            rest += f'<div class="item small" id="n{n}"><span><a href="#r{n}">{n}.</a></span><p>{t}</p></div>\n'
        return self.title, body + (f'\n<hr>\n{rest}' if rest else '')


def main():
    pdf, out, *nums = sys.argv[1:]
    out = Path(out).resolve()
    if Path(__file__).resolve().parent.parent in [out, *out.parents]:
        sys.exit('输出目录不能在仓库里：正文有版权。')
    out.mkdir(parents=True, exist_ok=True)
    book = Book(pdf)
    for n in nums:
        title, body = book.chapter(n)
        name = f'ch{int(n):02}' if n.isdigit() else f'app{n}'
        body = re.sub(r'<sup>([^<]*?) ?d</sup>=<sup>ef</sup>', lambda m: (f'<sup>{m[1]}</sup> ' if m[1] else '') + '<span class="def"><span>def</span>=</span>', body)
        (out / f'{name}.html').write_text(f'<h1>{n} {title}</h1>\n{body}')
        print(name, title, len(body), flush=True)


if __name__ == '__main__':
    main()
