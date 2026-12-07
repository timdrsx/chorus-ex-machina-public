"""Fabrique un PDF « scanné » (images seulement) à partir d'un PDF vectoriel, pour tester la reconnaissance optique.

Usage : python essais/faux_scan.py source.pdf sortie.pdf [dpi]
"""
import io
import sys

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

src, out = sys.argv[1], sys.argv[2]
dpi = int(sys.argv[3]) if len(sys.argv) > 3 else 200
rng = np.random.default_rng(1)
doc = pymupdf.open(src)
res = pymupdf.open()
for i, page in enumerate(doc):
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    im = Image.frombytes('L', (pix.width, pix.height), pix.samples)
    im = im.rotate(rng.uniform(-0.6, 0.6), resample=Image.BICUBIC, fillcolor=255)
    im = im.filter(ImageFilter.GaussianBlur(0.7))
    a = np.asarray(im).astype(np.float32)
    a = a * 0.92 + 12 + rng.normal(0, 9, a.shape)           # papier grisé, bruit
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    im.save(buf, 'JPEG', quality=60)
    p = res.new_page(width=page.rect.width, height=page.rect.height)
    p.insert_image(p.rect, stream=buf.getvalue())
res.save(out)
print(out, len(res), 'pages')
