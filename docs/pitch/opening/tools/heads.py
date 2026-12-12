"""Cut each head from its photo as a sticker. usage: python heads.py <seg_dir> <upright_png_dir> <out_dir>
seg_dir holds <photo>.png (foreground mask), <photo>_person.png and <photo>.json from seg.swift."""
import json, sys
import numpy as np
from PIL import Image, ImageFilter
SEG, UP, OUT = sys.argv[1:4]
# name -> (photo, face index sorted by x, extra settings)
JOBS = {
  "melike_sad":     ("IMG_2142", 0),
  "melike_sad2":    ("IMG_2143", 0),
  "melike_shock":   ("IMG_2144", 0),
  "atahan_despair": ("IMG_2148", 0),
  "atahan_happy":   ("IMG_2149", 0),
  "melike_happy":   ("IMG_2150", 0),
  "melike_pout":    ("IMG_2151", 0),
  "melike_happy2":  ("IMG_2152", 0),
  "atahan_happy2":  ("IMG_2152", 1),
  "melike_happy3":  ("IMG_2153", 0),
  "atahan_happy3":  ("IMG_2153", 1),
}
meta = {}
for name, (img, fi) in JOBS.items():
    d = json.load(open(f"{SEG}/{img}.json"))
    f = sorted(d["faces"], key=lambda f: f["x"])[fi]
    rgb = np.asarray(Image.open(f"{UP}/{img}.png").convert("RGB")).astype(np.float32)
    m1 = np.asarray(Image.open(f"{SEG}/{img}.png").convert("L")).astype(np.float32) / 255
    m2 = np.asarray(Image.open(f"{SEG}/{img}_person.png").convert("L")).astype(np.float32) / 255
    mask = np.maximum(m1, m2) if "2152" not in img and "2153" not in img else m2
    H, W = mask.shape
    s = f["w"]; cx = f["x"] + s / 2; top = f["y"]; chin = f["y"] + f["h"]
    # restrict to this person's side in group photos
    others = [o for o in d["faces"] if o is not f]
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    keep = np.ones_like(mask)
    for o in others:
        ocx = o["x"] + o["w"] / 2; mid = (cx + ocx) / 2
        keep *= (xx < mid) if ocx > cx else (xx > mid)
    # bottom cut: a soft U under the chin (lower in the middle, higher at the sides)
    u = (xx - cx) / (0.75 * s)
    cut = chin + 0.22 * s - 0.16 * s * np.clip(u, -1.6, 1.6) ** 2
    below = np.clip((cut - yy) / (0.02 * s), 0, 1)
    sidecut = np.clip(1 - (np.abs(xx - cx) - 1.45 * s) / (0.05 * s), 0, 1)
    topcut = (yy > top - 1.3 * s).astype(np.float32)
    a = mask * keep * below * sidecut * topcut
    a = (a > 0.5).astype(np.float32)
    from scipy import ndimage
    lab, n = ndimage.label(a)
    if n > 1:
        sizes = ndimage.sum(a, lab, range(1, n + 1)); a = (lab == (1 + int(np.argmax(sizes)))).astype(np.float32)
    a = ndimage.binary_fill_holes(a).astype(np.float32)
    a = ndimage.binary_erosion(a, iterations=max(2, int(0.012 * s))).astype(np.float32)
    # biggest blob only, via bbox of strong pixels around face
    ys, xs = np.nonzero(a > 0.5)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    pad = int(0.08 * s)
    x0, y0 = max(0, x0 - pad), max(0, y0 - pad); x1, y1 = min(W, x1 + pad), min(H, y1 + pad)
    A = Image.fromarray((a[y0:y1, x0:x1] * 255).astype(np.uint8))
    A = A.filter(ImageFilter.MedianFilter(9)).filter(ImageFilter.GaussianBlur(1.2))
    # white sticker rim
    k = max(3, int(0.035 * s) | 1)
    rim = A.point(lambda v: 255 if v > 100 else 0).filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.GaussianBlur(1.5))
    rgbc = rgb[y0:y1, x0:x1]
    al = np.asarray(A).astype(np.float32)[..., None] / 255
    out = rgbc * al + 255 * (1 - al)
    rgba = np.dstack([out, np.asarray(rim)]).clip(0, 255).astype(np.uint8)
    im = Image.fromarray(rgba)
    scale = 520 / s  # face width 520 px in the output
    im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
    im.save(f"{OUT}/{name}.png")
    meta[name] = {"w": im.width, "h": im.height, "cx": (cx - x0) * scale, "cy": (top + f["h"] / 2 - y0) * scale, "face": 520}
    print(name, im.size)
json.dump(meta, open(f"{OUT}/heads.json", "w"), indent=1)
