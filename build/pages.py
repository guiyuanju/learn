"""pages.py <pdf> <输出目录>：把原书每一页画成灰度 WebP，给「看原书」用。文件名是书上印的页码。输出只能放仓库外。"""
import io
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps

FIRST, LAST = 22, 587  # PDF 里第 1 章到附录 B 的页（从 0 数），页码 = 序号 - 21


def draw(job):
    pdf, out, no = job
    doc = pymupdf.open(pdf)
    im = Image.open(io.BytesIO(doc[no].get_pixmap(dpi=250, colorspace='gray').tobytes('png'))).convert('L')
    box = ImageOps.invert(im).point(lambda v: 255 if v > 40 else 0).getbbox()
    if box:  # 裁掉白边，小屏幕上字能大一些；内容很窄的页不裁太多
        x0, y0, x1, y1 = box
        grow = max(0, 1250 - (x1 - x0)) // 2
        im = im.crop((max(0, x0 - grow - 24), max(0, y0 - 24), min(im.width, x1 + grow + 24), min(im.height, y1 + 24)))
    im = im.point(lambda v: round(v / 17) * 17)  # 16 级灰，和墨水屏一样
    im.convert('RGB').save(Path(out) / f'{no - 21}.webp', lossless=True, method=4)


if __name__ == '__main__':
    pdf, out = sys.argv[1:3]
    assert Path(__file__).resolve().parent.parent not in Path(out).resolve().parents, '输出不能放在仓库里'
    Path(out).mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(5) as ex:
        list(ex.map(draw, [(pdf, out, n) for n in range(FIRST, LAST + 1)]))
