#!/usr/bin/env python3
"""Render the World Tour master portraits (static/masters/<key>.png) from source photos.

    python3 scripts/make_master_avatars.py <photos-dir> [chrome-binary]

Each portrait is a square crop of a Wikimedia Commons photo, posterized to a few flat tones and
color-toned in headless Chrome (SVG filters), then sliced out with `sips` (macOS). The photos are
not committed: static/masters/CREDITS.json records each file's license and author. Re-run this
only to change a crop or tone.

CROP is (photo file, photo width, face centre x, face centre y, square size) in photo pixels.
"""

import json
import os
import subprocess
import sys
import tempfile

SIZE = 256
COLS = 5
# key: (file, width, cx, cy, R, palette, slope, intercept)
CROP = {
    "fischer": ("fischer.jpg", 960, 510, 420, 640, "blue", 1.5, -.18),
    "tal": ("tal.jpg", 960, 520, 360, 520, "wine", 1.5, -.18),
    "capablanca": ("capa.jpg", 960, 520, 520, 620, "gold", 1.5, -.18),
    "anand": ("anand.jpg", 910, 340, 380, 640, "teal", 1.3, .2),
    "hou": ("hou17.jpg", 960, 520, 400, 560, "teal", 1.5, -.18),
    "cleopatra": ("m_cleopatra.jpg", 960, 505, 330, 480, "gold", 1.5, -.1),
    "mandela": ("m_mandela.jpg", 960, 460, 170, 360, "wine", 1.5, -.18),
    "ramanujan": ("m_ramanujan.jpg", 960, 480, 440, 520, "blue", 1.5, -.1),
    "hokusai": ("m_hokusai.jpg", 960, 590, 430, 420, "gold", 2.8, -1.25),
    "leonardo": ("m_leonardo.jpg", 960, 360, 360, 700, "wine", 3.6, -1.85),
    "curie": ("m_curie.jpg", 960, 470, 400, 640, "teal", 1.5, -.2),
    "kjohnson": ("m_kjohnson.jpg", 960, 430, 330, 380, "blue", 1.5, -.18),
    "kahlo": ("m_kahlo.jpg", 960, 520, 330, 620, "wine", 1.5, -.18),
    "santos": ("m_santos.jpg", 960, 470, 380, 520, "gold", 1.5, -.18),
    "hillary": ("m_hillary.jpg", 960, 500, 330, 560, "blue", 1.5, -.18),
    "carlsen": ("carlsen.jpg", 960, 470, 540, 780, "blue", 1.5, -.18),
    "kasparov": ("kasparov.jpg", 960, 470, 400, 640, "teal", 1.5, -.18),
    "nakamura": ("nakamura.jpg", 960, 375, 300, 520, "blue", 1.5, -.18),
    "ding": ("ding.jpg", 960, 500, 560, 780, "teal", 1.5, .12),
    "einstein": ("einstein.jpg", 960, 535, 271, 300, "wine", 1.5, -.18),
    "gandhi": ("gandhi.jpg", 960, 453, 178, 340, "gold", 1.5, -.18),
    "mozart": ("mozart.jpg", 960, 548, 432, 480, "teal", 1.5, -.18),
    "earhart": ("earhart.jpg", 560, 265, 290, 300, "blue", 1.5, -.18),
    "lovelace": ("lovelace.jpg", 960, 500, 290, 300, "wine", 1.5, -.1),
    "morphy": ("morphy.jpg", 804, 406, 252, 220, "gold", 1.5, -.1),
    "euwe": ("euwe.jpg", 960, 430, 520, 800, "teal", 1.5, -.18),
    "polgar": ("polgar.jpg", 960, 440, 200, 330, "blue", 1.5, -.18),
    "lasker": ("lasker.jpg", 960, 450, 260, 560, "gold", 1.5, -.18),
    "alekhine": ("alekhine.jpg", 960, 480, 420, 600, "teal", 1.5, -.18),
    "giza": ("giza.jpg", 960, 480, 300, 590, "gold", 1.2, -.1),
    "tajmahal": ("tajmahal.jpg", 960, 490, 230, 520, "teal", 1.2, -.1),
    "machupicchu": ("machupicchu.jpg", 960, 520, 300, 620, "teal", 1.2, -.1),
    "greatwall": ("greatwall.jpg", 960, 600, 320, 630, "blue", 1.2, -.1),
    "sydney": ("sydney.jpg", 960, 440, 260, 520, "blue", 1.2, -.1),
    "eiffel": ("eiffel.jpg", 960, 480, 640, 960, "blue", 1.2, -.1),
    "colosseum": ("colosseum.jpg", 960, 450, 330, 660, "wine", 1.2, -.1),
    "christ": ("christ.jpg", 960, 420, 330, 700, "teal", 1.2, -.1),
    "rozman": ("rozman.jpg", 704, 370, 400, 700, "wine", 1.5, -.18),
}
# Photo-pixel rectangles painted over the background before toning (key: [(x0, y0, x1, y1)]).
MASK = {"tal": [(300, 505, 447, 542), (270, 280, 410, 505), (310, 535, 400, 640)]}  # cigarette, smoke, flag tip
PALETTE = {"blue": ((.09, .12, .30), (.86, .60, .44), (1, .90, .78)),
           "wine": ((.18, .07, .10), (.80, .48, .40), (1, .88, .76)),
           "gold": ((.10, .08, .06), (.84, .62, .38), (1, .92, .74)),
           "teal": ((.06, .14, .20), (.84, .58, .42), (1, .91, .78))}


def filt(key, pal, slope, icpt):
    lo, mid, hi = PALETTE[pal]
    f = lambda ch, v: f'<feFunc{ch} type="table" tableValues="{v[0]} {v[1]} {v[2]}"/>'
    r, g, b = zip(lo, mid, hi)
    lin = "".join(f'<feFunc{c} type="linear" slope="{slope}" intercept="{icpt}"/>' for c in "RGB")
    disc = "".join(f'<feFunc{c} type="discrete" tableValues="0 .25 .55 .8 1"/>' for c in "RGB")
    return (f'<filter id="t{key}" color-interpolation-filters="sRGB" x="0" y="0" width="100%" height="100%">'
            f'<feColorMatrix type="saturate" values="0"/><feComponentTransfer>{lin}</feComponentTransfer>'
            f'<feComponentTransfer>{disc}</feComponentTransfer>'
            f'<feComponentTransfer>{f("R", r)}{f("G", g)}{f("B", b)}</feComponentTransfer></filter>')


def page(photos):
    # A blank first tile: sips reads a 0 0 crop offset as "centered", so no real tile may start there.
    filters, tiles = "", f'<div style="width:{SIZE}px;height:{SIZE}px;float:left"></div>'
    for key, (img, w, cx, cy, R, pal, sl, ic) in CROP.items():
        s = SIZE / R
        filters += filt(key, pal, sl, ic)
        x0, y0 = cx - R / 2, cy - R / 2
        boxes = "".join(f'<div style="position:absolute;background:#0b0b0b;left:{(a - x0) * s:.1f}px;top:{(b - y0) * s:.1f}px;'
                        f'width:{(c - a) * s:.1f}px;height:{(d - b) * s:.1f}px"></div>' for a, b, c, d in MASK.get(key, []))
        tiles += (f'<div style="position:relative;overflow:hidden;width:{SIZE}px;height:{SIZE}px;float:left;background-image:url(file://{photos}/{img});'
                  f'background-repeat:no-repeat;background-size:{w * s:.1f}px auto;'
                  f'background-position:{-(cx - R / 2) * s:.1f}px {-(cy - R / 2) * s:.1f}px;filter:url(#t{key})">{boxes}</div>')
    return (f'<!doctype html><meta charset=utf-8><svg width=0 height=0 style="position:absolute"><defs>{filters}</defs></svg>'
            f'<body style="margin:0;width:{SIZE * COLS}px">{tiles}</body>')


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    photos = os.path.abspath(sys.argv[1])
    chrome = sys.argv[2] if len(sys.argv) > 2 else "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "masters")
    os.makedirs(out, exist_ok=True)
    rows = (len(CROP) + 1 + COLS - 1) // COLS
    with tempfile.TemporaryDirectory() as tmp:
        html, shot = os.path.join(tmp, "a.html"), os.path.join(tmp, "a.png")
        open(html, "w").write(page(photos))
        subprocess.run([chrome, "--headless=old", "--no-sandbox", "--disable-gpu", "--force-device-scale-factor=1", "--hide-scrollbars", f"--user-data-dir={tmp}/prof",
                        f"--window-size={SIZE * COLS},{SIZE * rows + 200}", "--virtual-time-budget=4000",
                        f"--screenshot={shot}", f"file://{html}"], check=True, capture_output=True)
        for i, key in enumerate(CROP):
            x, y = ((i + 1) % COLS) * SIZE, ((i + 1) // COLS) * SIZE
            subprocess.run(["sips", "-c", str(SIZE), str(SIZE), "--cropOffset", str(y), str(x), shot,
                            "--out", os.path.join(out, f"{key}.png")], check=True, capture_output=True)
    print(f"wrote {len(CROP)} portraits to {out}")


if __name__ == "__main__":
    main()
