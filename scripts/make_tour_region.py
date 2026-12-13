#!/usr/bin/env python3
"""Build a World Tour map region (static/tour/<name>.json) from Natural Earth land polygons.

    python3 scripts/make_tour_region.py ne_10m_land.geojson world

Natural Earth is public domain (https://www.naturalearthdata.com). Get the file from
https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_10m_land.geojson

The region is projected to Web Mercator pixels at the region's zoom, clipped to the region's box and
simplified, so the browser only loads a small SVG path. The page projects destination markers
with the same formula (see static/tour.js), so a destination only needs a latitude and longitude.
"""

import json
import math
import os
import sys

# name: (west, south, east, north, decor). decor: map art placed by latitude/longitude.
# kind "poke" is a Pokédex sprite id, "emoji" is a character. Habitat: water, forest, mountain, city.
REGIONS = {
    "world": {
        "zoom": 4, "tol": 1.6, "pad": 1.0,
        "box": (-180.0, -58.0, 180.0, 80.0),
        "decor": [
            {"poke": 131, "lon": -140, "lat": 22, "size": 120}, {"poke": 130, "lon": 82, "lat": -22, "size": 120},
            {"poke": 129, "lon": -32, "lat": 30, "size": 90}, {"poke": 7, "lon": -38, "lat": -12, "size": 90},
            {"poke": 90, "lon": 160, "lat": -48, "size": 80}, {"poke": 72, "lon": -125, "lat": -20, "size": 80},
            {"emoji": "⛵", "lon": -150, "lat": 42, "size": 60}, {"emoji": "⛵", "lon": -32, "lat": 48, "size": 60},
            {"emoji": "⛴️", "lon": 70, "lat": 8, "size": 60}, {"emoji": "🐋", "lon": -105, "lat": -42, "size": 80},
            {"emoji": "🐋", "lon": 45, "lat": -40, "size": 80}, {"emoji": "⛵", "lon": 165, "lat": 20, "size": 60},
            {"poke": 25, "lon": -102, "lat": 42, "size": 100}, {"emoji": "🏔️", "lon": -113, "lat": 48, "size": 70},
            {"emoji": "🌲", "lon": -95, "lat": 57, "size": 60}, {"emoji": "🌲", "lon": -120, "lat": 58, "size": 60},
            {"emoji": "🌵", "lon": -108, "lat": 33, "size": 60}, {"emoji": "🌴", "lon": -82, "lat": 27, "size": 60},
            {"poke": 46, "lon": -62, "lat": -10, "size": 90}, {"emoji": "🌴", "lon": -66, "lat": -2, "size": 60},
            {"emoji": "🏔️", "lon": -70, "lat": -25, "size": 70}, {"emoji": "🦙", "lon": -66, "lat": -17, "size": 60},
            {"emoji": "🏰", "lon": 2, "lat": 47, "size": 56}, {"emoji": "🌲", "lon": 28, "lat": 62, "size": 60},
            {"emoji": "🦁", "lon": 22, "lat": 2, "size": 70}, {"poke": 27, "lon": 15, "lat": 22, "size": 100},
            {"emoji": "🐘", "lon": 30, "lat": -12, "size": 64}, {"emoji": "🌴", "lon": -2, "lat": 8, "size": 56},
            {"emoji": "🐼", "lon": 106, "lat": 31, "size": 64}, {"emoji": "🏔️", "lon": 86, "lat": 32, "size": 70},
            {"poke": 37, "lon": 62, "lat": 50, "size": 90}, {"emoji": "🌲", "lon": 95, "lat": 60, "size": 60},
            {"emoji": "🐪", "lon": 50, "lat": 26, "size": 60}, {"emoji": "🦘", "lon": 134, "lat": -25, "size": 64},
            {"poke": 115, "lon": 144, "lat": -32, "size": 100}, {"emoji": "🏝️", "lon": 126, "lat": 8, "size": 56},
        ],
    },
}


def project(lon, lat, zoom):
    n = 256 * 2 ** zoom
    x = (lon + 180) / 360 * n
    y = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def clip(poly, x0, y0, x1, y1):
    """Sutherland-Hodgman clip of a closed ring to a rectangle."""
    def side(pts, inside, cross):
        out = []
        for i, cur in enumerate(pts):
            prev = pts[i - 1]
            if inside(cur):
                if not inside(prev):
                    out.append(cross(prev, cur))
                out.append(cur)
            elif inside(prev):
                out.append(cross(prev, cur))
        return out
    for inside, cross in (
        (lambda p: p[0] >= x0, lambda a, b: (x0, a[1] + (b[1] - a[1]) * (x0 - a[0]) / (b[0] - a[0]))),
        (lambda p: p[0] <= x1, lambda a, b: (x1, a[1] + (b[1] - a[1]) * (x1 - a[0]) / (b[0] - a[0]))),
        (lambda p: p[1] >= y0, lambda a, b: (a[0] + (b[0] - a[0]) * (y0 - a[1]) / (b[1] - a[1]), y0)),
        (lambda p: p[1] <= y1, lambda a, b: (a[0] + (b[0] - a[0]) * (y1 - a[1]) / (b[1] - a[1]), y1)),
    ):
        if not poly:
            break
        poly = side(poly, inside, cross)
    return poly


def simplify(pts, tol):
    """Douglas-Peucker on an open polyline (iterative)."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy) or 1e-9
        far, idx = 0.0, None
        for i in range(a + 1, b):
            d = abs(dy * (pts[i][0] - ax) - dx * (pts[i][1] - ay)) / norm
            if d > far:
                far, idx = d, i
        if idx is not None and far > tol:
            keep[idx] = True
            stack += [(a, idx), (idx, b)]
    return [p for p, k in zip(pts, keep) if k]


def build(land_path, name):
    spec = REGIONS[name]
    zoom = spec["zoom"]
    w, s, e, n = spec["box"]
    pad = spec["pad"]     # a little land beyond the box so panning never shows a hard edge
    x0, y1 = project(w - pad, s - pad, zoom)
    x1, y0 = project(e + pad, n + pad, zoom)
    with open(land_path) as f:
        data = json.load(f)
    path = []
    for feat in data["features"]:
        g = feat["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            for ring in poly:
                if (max(p[0] for p in ring) < w - pad or min(p[0] for p in ring) > e + pad
                        or max(p[1] for p in ring) < s - pad or min(p[1] for p in ring) > n + pad):
                    continue      # nowhere near the box (also keeps the poles out of the projection)
                pts = [project(lon, max(-85, min(85, lat)), zoom) for lon, lat in ring]
                if pts[0] == pts[-1]:
                    pts = pts[:-1]      # GeoJSON rings repeat the first point; a closed ring would simplify to nothing
                pts = clip(pts, x0, y0, x1, y1)
                if len(pts) < 3:
                    continue
                m = len(pts) // 2       # simplify each half of the ring, so the two ends are real points
                pts = simplify(pts[:m + 1], spec["tol"])[:-1] + simplify(pts[m:] + [pts[0]], spec["tol"])[:-1]
                if len(pts) < 3:
                    continue
                path.append("M" + "L".join(f"{x - x0:.1f} {y - y0:.1f}" for x, y in pts) + "Z")
    return {"name": name, "zoom": zoom, "origin": [round(x0, 2), round(y0, 2)],
            "size": [round(x1 - x0), round(y1 - y0)], "land": "".join(path), "decor": spec["decor"],
            "credit": "Land: Natural Earth (public domain)"}


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in REGIONS:
        sys.exit(__doc__)
    out = build(sys.argv[1], sys.argv[2])
    dest = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "tour", f"{sys.argv[2]}.json")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "w") as f:
        json.dump(out, f, separators=(",", ":"), ensure_ascii=False)
    print(f"{dest}: {os.path.getsize(dest) // 1024} KB, size {out['size']}")
