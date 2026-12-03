"""Gera os ícones PWA (moeda dourada com barras de crescimento). Uso: PYTHONPATH=<pillow> python scripts/make_icons.py"""
from pathlib import Path
from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "frontend" / "public" / "icons"
BG, GOLD, RING, INK = "#0b1d26", "#f5b82e", "#d99a12", "#0b1d26"


def draw(size: int, kind: str) -> Image.Image:
    k = 4 * size / 512                                   # supersample 4x; geometria na grade 512
    im = Image.new("RGBA", (int(512 * k), int(512 * k)), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    s = 0.8 if kind == "maskable" else 1.0               # maskable: conteúdo dentro da zona segura (80%)
    P = lambda v: (256 + (v - 256) * s) * k
    if kind == "maskable":
        d.rectangle([0, 0, im.width, im.height], fill=BG)
    elif kind == "any":
        d.rounded_rectangle([0, 0, im.width - 1, im.height - 1], radius=112 * k, fill=BG)
    else:                                                # apple: cantos retos (o iOS arredonda)
        d.rectangle([0, 0, im.width, im.height], fill=BG)
    d.ellipse([P(86), P(86), P(426), P(426)], fill=GOLD)
    d.ellipse([P(116), P(116), P(396), P(396)], outline=RING, width=int(10 * s * k))
    for x0, h in ((186, 60), (241, 100), (296, 140)):    # barras crescentes
        d.rounded_rectangle([P(x0), P(336 - h), P(x0 + 32), P(336)], radius=6 * s * k, fill=INK)
    return im.resize((size, size), Image.LANCZOS)


for name, size, kind in (("icon-192.png", 192, "any"), ("icon-512.png", 512, "any"), ("maskable-512.png", 512, "maskable"), ("apple-touch-icon.png", 180, "apple")):
    draw(size, kind).save(OUT / name)
print("ok")
