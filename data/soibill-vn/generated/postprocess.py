
import io, random
import numpy as np
from PIL import Image, ImageFilter

def _jpeg(img, q):
    buf = io.BytesIO(); img.save(buf, "JPEG", quality=q); buf.seek(0)
    return Image.open(buf).convert("RGB")

def _scale(f, sx, sy):
    x0, y0, x1, y1 = f["bbox"]
    return dict(f, bbox=[x0 * sx, y0 * sy, x1 * sx, y1 * sy])

def _shift(f, dx, dy, W, H):
    x0, y0, x1, y1 = f["bbox"]
    b = [min(max(x0 + dx, 0), W), min(max(y0 + dy, 0), H), min(max(x1 + dx, 0), W), min(max(y1 + dy, 0), H)]
    return dict(f, bbox=b if (b[2] - b[0] > 1 and b[3] - b[1] > 1) else None)

def postprocess(img, mask, fields, seed):
    # img: PIL RGB; mask: PIL L hoac None; fields: {ten: {"bbox": [...], ...}}; seed: chuoi
    pr = random.Random(seed)
    p = {}
    W, H = img.size
    if pr.random() < 0.5:
        p["pre_jpeg_q"] = pr.randint(80, 95)
        img = _jpeg(img, p["pre_jpeg_q"])
    s = pr.uniform(0.6, 1.0) if pr.random() < 0.6 else 1.0
    s = min(s, 2000 / max(W, H))
    if s < 1.0:
        nw, nh = max(1, round(W * s)), max(1, round(H * s))
        sx, sy = nw / W, nh / H
        img = img.resize((nw, nh), Image.BICUBIC)
        mask = mask.resize((nw, nh), Image.NEAREST) if mask is not None else None
        fields = {k: _scale(v, sx, sy) for k, v in fields.items() if v.get("bbox")}
        p["resize"] = [nw, nh]
        W, H = nw, nh
    if pr.random() < 0.4:
        l, t, r, b = [int(pr.uniform(0, 0.03) * (W if i % 2 == 0 else H)) for i in range(4)]
        img = img.crop((l, t, W - r, H - b))
        mask = mask.crop((l, t, W - r, H - b)) if mask is not None else None
        W2, H2 = img.size
        fields = {k: _shift(v, -l, -t, W2, H2) for k, v in fields.items() if v.get("bbox")}
        p["crop"] = [l, t, r, b]
        W, H = W2, H2
    if pr.random() < 0.15:
        a = np.asarray(img.filter(ImageFilter.GaussianBlur(pr.uniform(0.3, 0.8))), np.float32) / 255
        g = pr.uniform(0.9, 1.1)
        a = a ** g * np.array([pr.uniform(0.97, 1.03) for _ in range(3)], np.float32)
        a = a + np.random.default_rng(pr.randint(0, 2 ** 31)).normal(0, pr.uniform(1, 3) / 255, a.shape)
        img = Image.fromarray(np.clip(a * 255 + 0.5, 0, 255).astype(np.uint8))
        p["recapture_gamma"] = round(g, 3)
    if pr.random() < 0.9:
        p["chat_jpeg_q"] = pr.randint(55, 90)
        fmt = "jpg"
    else:
        fmt = "png"
    return img, mask, {k: v for k, v in fields.items() if v.get("bbox")}, p, fmt

def save_final(img, path_no_ext, fmt, p):
    if fmt == "jpg":
        img.save(path_no_ext + ".jpg", "JPEG", quality=p["chat_jpeg_q"])
        return path_no_ext + ".jpg"
    img.save(path_no_ext + ".png")
    return path_no_ext + ".png"
