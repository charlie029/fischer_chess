#!/usr/bin/env python3
"""Build a World Tour map region (static/tour/<name>.json) from Natural Earth land polygons.

    python3 scripts/make_tour_region.py ne_10m_land.geojson pnw

Natural Earth is public domain (https://www.naturalearthdata.com). Get the file from
https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_10m_land.geojson

The region is projected to Web Mercator pixels at zoom ZOOM, clipped to the region's box and
simplified, so the browser only loads a small SVG path. The page projects destination markers
with the same formula (see static/tour.js), so a destination only needs a latitude and longitude.
"""

import json
import math
import os
import sys

ZOOM = 8
# name: (west, south, east, north, decor). decor: map art placed by latitude/longitude.
# kind "poke" is a Pokédex sprite id, "emoji" is a character. Habitat: water, forest, mountain, city.
REGIONS = {
    "pnw": {
        "box": (-127.0, 46.0, -120.0, 51.0),
        "decor": [
            {"poke": 131, "lon": -124.5, "lat": 47.3, "size": 86}, {"poke": 129, "lon": -124.9, "lat": 48.6, "size": 56},
            {"poke": 72, "lon": -124.2, "lat": 48.5, "size": 56}, {"poke": 54, "lon": -124.6, "lat": 49.2, "size": 56},
            {"emoji": "⛵", "lon": -123.0, "lat": 48.55, "size": 34}, {"emoji": "⛴️", "lon": -122.6, "lat": 48.0, "size": 30},
            {"emoji": "🌲", "lon": -123.9, "lat": 47.75, "size": 34}, {"emoji": "🌲", "lon": -123.3, "lat": 47.6, "size": 30},
            {"emoji": "🏔️", "lon": -123.6, "lat": 47.85, "size": 40}, {"emoji": "🌲", "lon": -123.25, "lat": 47.9, "size": 28},
            {"poke": 43, "lon": -123.95, "lat": 47.62, "size": 58}, {"poke": 10, "lon": -123.4, "lat": 47.4, "size": 50},
            {"poke": 16, "lon": -124.0, "lat": 47.9, "size": 50}, {"emoji": "🌲", "lon": -122.2, "lat": 48.7, "size": 30},
            {"emoji": "🏔️", "lon": -121.9, "lat": 48.0, "size": 40}, {"emoji": "🌲", "lon": -121.7, "lat": 49.0, "size": 30},
            {"poke": 143, "lon": -122.0, "lat": 49.4, "size": 70}, {"emoji": "🌲", "lon": -124.9, "lat": 49.3, "size": 34},
            {"poke": 1, "lon": -125.1, "lat": 49.75, "size": 56}, {"poke": 25, "lon": -122.1, "lat": 47.45, "size": 58},
            {"emoji": "🏔️", "lon": -122.05, "lat": 47.8, "size": 36}, {"poke": 46, "lon": -121.95, "lat": 48.4, "size": 50},
            {"poke": 69, "lon": -122.2, "lat": 48.2, "size": 50},
        ],
    },
}


def project(lon, lat):
    n = 256 * 2 ** ZOOM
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
    w, s, e, n = spec["box"]
    pad = 0.5     # a little land beyond the box so panning never shows a hard edge
    x0, y1 = project(w - pad, s - pad)
    x1, y0 = project(e + pad, n + pad)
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
                pts = [project(lon, max(-85, min(85, lat))) for lon, lat in ring]
                pts = clip(pts, x0, y0, x1, y1)
                pts = simplify(pts, 0.8)
                if len(pts) < 3:
                    continue
                path.append("M" + "L".join(f"{x - x0:.1f} {y - y0:.1f}" for x, y in pts) + "Z")
    return {"name": name, "zoom": ZOOM, "origin": [round(x0, 2), round(y0, 2)],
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
