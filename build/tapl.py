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
FIX = {('FW', '«'): '★', ('FW', '3'): '↛', ('FW', ','): '↦', ('FW', '-'): '\ue000'}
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
    return c.size < 7 and c.font != 'FG'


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
                    y = ch['origin'][1] + (1.4 if font == 'FG' else 0)  # 提示符 ▶ 排得略高
                    hl = any(r.x0 - .5 <= (x0 + x1) / 2 <= r.x1 + .5 and r.y0 <= y - 2 <= r.y1 for r in grey)
                    chars.append(Ch(x0, x1, y, s['size'], font, c, hl))
    hs, vs = set(), set()
    for m in page.get_image_info():
        x0, y0, x1, y1 = (round(v, 1) for v in m['bbox'])
        if y1 - y0 < 1.2 and x1 - x0 > 10:
            hs.add((y0, x0, x1))
        elif x1 - x0 < 1.2 and y1 - y0 > 3:
            vs.add((x0, y0, y1))
    return chars, sorted(hs), sorted(vs)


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
        best = min((l for l in lines if -8 < c.y - l.y < 4),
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
    if small(c):
        pos = 'sub' if c.y > y + .4 else 'sup'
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
        if end is not None and c.x0 - end > 1.5 and runs[-1][0][2] == st[2] and not runs[-1][1].endswith(' '):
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
                h = f'<mark>{h}</mark>'
        out += lead + h + trail
    out = re.sub('\ue000\\s*→', '⟶', out)
    out = re.sub(r'(?<= [:⊢]) (?=<)', '\u00a0', out)  # 不在判断式的 : 和 ⊢ 后面折行
    return re.sub(r'</mark>(\s*)<mark>', r'\1', out)


def text_of(chars):
    return ''.join(c.c for c in chars)


def inside(c, x0, x1):
    return x0 - 2 <= (c.x0 + c.x1) / 2 <= x1 + 2


class Rule:
    """推导规则或推导树的一层。"""

    def __init__(self, y, x0, x1):
        self.y, self.x0, self.x1 = y, x0, x1
        self.prem, self.conc, self.label, self.name, self.cy = [], '', '', '', y

    def html(self):
        prem = ''.join(f'<span class="p">{p.html() if isinstance(p, Rule) else p}</span>' for _, p in sorted(self.prem, key=lambda p: p[0]))
        label = f'<span class="by">{self.label}</span>' if self.label else ''
        return f'<span class="infer"><span class="prem">{prem or "&nbsp;"}</span><span class="line">{label}</span><span class="conc">{self.conc}</span></span>'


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
            elif y < l.y < y + 13.5:
                got = [c for c in l.chars if inside(c, x0, x1)]
                if got and not r.conc:
                    l.chars = [c for c in l.chars if c not in got]
                    tmp = Line(l.y)
                    tmp.chars = got
                    tmp.sort()
                    r.conc, r.cy = render(tmp.chars, l.y), l.y
        for o in rules[:]:
            if y - 12 < o.cy < y and x0 - 2 <= (o.x0 + o.x1) / 2 <= x1 + 2:
                r.prem.append((o.x0, o))
                rules.remove(o)
        for l in lines:
            if abs(l.y - y - 3) < 4.5 and l.chars:
                l.sort()
                for s in segments(l, 9) if l.chars else []:
                    t = text_of(s.chars)
                    if s.x0 > x1 - 1 and any(c.font in SMALLCAPS for c in s.chars):
                        if t.startswith('('):
                            r.name = render(s.chars, l.y)
                        elif s.x0 - x1 < 9:
                            r.label = render(s.chars, l.y)
                        else:
                            continue
                        l.chars = [c for c in l.chars if c not in s.chars]
                        break
        rules.append(r)
    for l in lines:
        l.sort()
    return rules, [l for l in lines if l.chars]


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
        i = next(i for i, t in enumerate(toc) if t[0] == 2 and t[1].startswith(f'{n} --'))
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
        out.new_page()
        # 正文左边界：奇偶页不同，取正文字体行首最常见的位置。
        starts = collections.Counter(round(l.x0) for l in to_lines(chars) if l.chars[0].font != 'Ga')
        main = next(x for x, _ in starts.most_common() if x > 150)
        right = main + 334

        foot = next((y for y, x0, x1 in hs if abs(x0 - main) < 2 and 34 < x1 - x0 < 38 and y > 300 and
                     all(c.size < 7.5 for c in chars if c.y > y)), None)
        notes = []
        if foot:
            notes = to_lines([c for c in chars if c.y > foot])
            chars = [c for c in chars if c.y < foot]
            hs = [h for h in hs if h[0] < foot - 1]

        blocks = []  # (y, 画法)
        frames = [h for h in hs if h[2] - h[1] > 400]
        for top, bottom in zip(frames[::2], frames[1::2]):
            chars = self.figure(blocks, chars, hs, vs, top, bottom)
            hs = [h for h in hs if not top[0] - 1 <= h[0] <= bottom[0] + 1]
        for h in hs[:]:
            end = self.table_end(chars, h)
            if end:
                chars = self.table(blocks, chars, h[0] - 12, end + 1)
                hs.remove(h)
        rules, lines = take_rules(to_lines(chars), hs)
        blocks += [(r.y, ('rule', r)) for r in rules] + [(l.y, ('line', l)) for l in lines]
        for _, (kind, b) in sorted(blocks, key=lambda b: b[0]):
            if kind == 'line':
                out.line(b, main, right)
            elif kind == 'rule':
                out.block(rule_html(b))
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
            edge = max([l.x1 for l in lines] or [b])
            for _, k, it in sorted([(r.y, 0, r) for r in rules] + [(l.y, 1, l) for l in lines], key=lambda t: t[:2]):
                parts.append(rule_html(it) if k == 0 else fig_line(it, left, edge))
        body_html = ''.join(parts)
        title = ''
        for l in to_lines(head):
            title = ''.join(f'<span>{render(s.chars, l.y)}</span>' for s in segments(l))
        caption = ' '.join(render(l.chars, l.y).replace('<b>', '').replace('</b>', '') for l in to_lines(cap))
        blocks.append((top[0], ('html', f'<figure class="calc"><div class="fig-head">{title}</div>{body_html}<figcaption>{caption}</figcaption></figure>')))
        used = set(map(id, cap + head + body))
        return [c for c in chars if id(c) not in used]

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

    def table(self, blocks, chars, top, bottom):
        body = [c for c in chars if top < c.y < bottom]
        rows = [(l.y, segments(l, 7)) for l in to_lines(body)]
        xs = []
        for _, segs in rows:
            for s in segs:
                if not any(abs(s.x0 - x) < 6 for x in xs):
                    xs.append(s.x0)
        xs.sort()
        trs = []
        for i, (y, segs) in enumerate(rows):
            cells = [''] * len(xs)
            for s in segs:
                cells[min(range(len(xs)), key=lambda k: abs(xs[k] - s.x0))] += render(s.chars, y)
            tag = 'th' if i == 0 else 'td'
            trs.append('<tr>' + ''.join(f'<{tag}>{c}</{tag}>' for c in cells) + '</tr>')
        blocks.append((top, ('html', f'<div class="table"><table><thead>{trs[0]}</thead><tbody>{"".join(trs[1:])}</tbody></table></div>')))
        return [c for c in chars if not top < c.y < bottom]


def rule_html(r):
    name = f'<span class="name">{r.name}</span>' if r.name else ''
    return f'<div class="rule">{r.html()}{name}</div>'


def fig_line(l, left, edge):
    segs = segments(l, 9)
    # 没有横线的规则（公理）：行末带 (规则名)。
    t = text_of(l.chars)
    m = re.search(r'\([A-Z][A-Za-z]*-[A-Za-z0-9]+\)$', t)
    if m and l.chars[-2].font in SMALLCAPS:
        k = len(l.chars) - len(m[0])
        body = l.chars[:k]
        while body and body[-1].c == ' ':
            body.pop()
        return f'<div class="rule"><span class="axiom">{render(body, l.y)}</span><span class="name">{render(l.chars[k:], l.y)}</span></div>'
    if segs[0].x0 - left < 2 and segs[0].chars[0].font in ITALIC:
        judge = f'<span class="judge">{render(segs[-1].chars, l.y)}</span>' if len(segs) > 1 else ''
        return f'<h4><span>{render(segs[0].chars, l.y, plain=True)}</span>{judge}</h4>'
    note = ''
    if len(segs) > 1 and segs[-1].chars[0].font in ITALIC:
        note = f'<span class="note">{render(segs[-1].chars, l.y, plain=True)}</span>'
        segs = segs[:-1]
    main = ' '.join(render(s.chars, l.y) for s in segs)
    depth = ' in' if segs[0].x0 - left > 20 else ''
    return f'<div class="g"><span class="lhs{depth}">{main}</span>{note}</div>'


class Out:
    def __init__(self, book):
        self.book, self.html, self.para, self.title = book, [], None, ''
        self.after, self.disp, self.y, self.notes, self.fresh = [], None, 0, [], False

    def new_page(self):
        self.fresh = True

    def close(self):
        if self.para:
            p = self.para
            self.html.append(f'{p["open"]}{p["text"]}{p["close"]}')
            self.para = None
        if self.disp:
            self.html.append('<div class="disp">' + ''.join(self.display_lines()) + '</div>')
            self.disp = None
        self.html += self.after
        self.after = []

    def block(self, h, floating=False):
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
        gap, fresh = l.y - self.y, self.fresh
        self.y, self.fresh = l.y, False
        f0 = l.chars[0]
        if f0.font == 'F6':
            self.title = render(l.chars, l.y, plain=True)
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
        segs = segments(l)
        num = ''
        if segs[0].x0 < main - 5:
            num = text_of(segs[0].chars)
            rest = [c for c in l.chars if c.x0 >= main - 2]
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
        item = re.match(r'(\d+|[a-z])\.\s', plain) and f0.font == 'F8'
        code = f0.font in ('FR', 'FT', 'FG', 'FD')
        tight = gap < 14.6 or fresh
        # 接在上一段后面
        if self.para and not self.para['text'].endswith('□</span>') and not num and not code and not item and tight and abs(x - main - self.para['left']) < 2 and len(segs) == 1:
            self.para['text'] = self.book.join(self.para['text'], text)
            return
        if num:
            self.start(f'<span class="num">{num}</span> {text}', 0, '<p class="stmt">')
        elif item:
            m = re.match(r'(\d+|[a-z])\.\s*', re.sub('<[^>]+>', '', text))
            body = [c for c in l.chars]
            k = plain.index('.') + 1
            while body[k].c == ' ':
                k += 1
            self.start(render(body[k:], l.y) + qed, body[k].x0 - main, f'<div class="item"><span>{m[1]}.</span><p>', '</p></div>')
        elif small_print:
            self.start(text, 0, '<p class="small">')
        elif not code and len(segs) == 1 and (x - main < 2 or 9 < x - main < 11.5):
            self.start(text, 0)
        elif not code and len(segs) == 1 and x - main < 26 and self.para and self.para['open'].startswith('<div class="item"') and tight:
            self.para['text'] = self.book.join(self.para['text'], text)
        else:
            self.display(l, segs, main, right, qed, gap)

    def display(self, l, segs, main, right, qed, gap):
        if self.para:
            self.close()
        if self.disp is None:
            self.disp = []
        self.disp.append((l, segs, main, right, qed, gap))

    def display_lines(self):
        # 同一组里任何一行的栏起点，对其他行也算分栏，这样等号等能对齐。
        tabs = {round(s.x0 - main) for _, segs, main, right, _, _ in self.disp for s in segs[1:] if abs(s.x1 - right) >= 4}
        for n, (l, segs, main, right, qed, gap) in enumerate(self.disp):
            parts = []
            for s in segs:
                cut = 0
                for k in range(1, len(s.chars)):
                    if s.chars[k - 1].c == ' ' and s.chars[k].c != ' ' and any(abs(s.chars[k].x0 - main - t) < 1 for t in tabs):
                        parts.append(s.chars[cut:k])
                        cut = k
                parts.append(s.chars[cut:])
            if n and gap > 16:
                yield '<div class="gap"></div>'
            last = parts[-1]
            note = len(parts) > 1 and abs(max(c.x1 for c in last) - right) < 4
            body = parts[:-1] if note else parts
            cells = ''
            for i, cs in enumerate(body):
                h = render(cs, l.y).strip()
                if i + 1 < len(body):
                    cells += f'<span class="tab" style="--w:{(body[i + 1][0].x0 - cs[0].x0) / EM:.1f}em">{h}</span>'
                else:
                    cells += f'<span>{h}</span>'
            if note:
                cells += f'<span class="note">{render(last, l.y)}</span>'
            yield f'<div class="ln" style="--in:{max(0, l.x0 - main) / EM:.1f}em">{cells}{qed}</div>'

    def note(self, l):
        text = render(l.chars, l.y)
        m = re.match(r'(\d+)\.\s*(.*)', text)
        if m:
            self.notes.append([m[1], m[2]])
        elif self.notes and self.notes[-1][0] is not None and not l.chars[0].font == '':
            self.notes[-1][1] = self.book.join(self.notes[-1][1], text)
        else:
            self.notes.append(['', text])

    def finish(self):
        self.close()
        body = '\n'.join(self.html)
        rest = ''
        for n, t in self.notes:
            if not n:
                rest += f'<p class="small">{t}</p>\n'
                continue
            body, k = re.subn(rf'(?<=[^\d>])<sup>{n}</sup>', f'<sup><a id="r{n}" href="#n{n}">{n}</a></sup>', body, count=1)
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
        title, body = book.chapter(int(n))
        (out / f'ch{int(n):02}.html').write_text(f'<h1>{n} {title}</h1>\n{body}')
        print(f'ch{int(n):02} {title} {len(body)} 字符')


if __name__ == '__main__':
    main()
