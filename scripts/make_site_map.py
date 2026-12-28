"""Write docs/assets/home/map.js: the borders of Europe shown on the home page.

Source: Natural Earth 1:50m countries (public domain), projected with the equal-area projection
the EU uses for its own maps (centred on 52° N, 10° E). Countries eurofin does not list are
drawn as plain land, without borders.

    uv run python scripts/make_site_map.py [ne_50m_admin_0_countries.geojson]
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import httpx

from eurofin.countries import COUNTRIES

SOURCE = (
    "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2"
    "/geojson/ne_50m_admin_0_countries.geojson"
)
OUT = Path(__file__).parent.parent / "docs" / "assets" / "home" / "map.js"
WEST, EAST, SOUTH, NORTH = -2000, 2480, -2080, 2440  # km around the centre
WIDTH = 1000
SCALE = WIDTH / (EAST - WEST)
GRID = 2  # points per unit: shared borders are rounded alike, so they still meet
PART_OF = {"AX": "FI"}  # Åland belongs to Finland

Point = tuple[float, float]


def project(lon: float, lat: float) -> Point:
    """Lambert azimuthal equal-area, in map units with y pointing down."""
    lam, phi, phi0 = math.radians(lon - 10), math.radians(lat), math.radians(52)
    cos_c = math.sin(phi0) * math.sin(phi) + math.cos(phi0) * math.cos(phi) * math.cos(lam)
    k = 6371 * math.sqrt(2 / (1 + max(cos_c, -0.9)))
    x = k * math.cos(phi) * math.sin(lam)
    y = k * (math.cos(phi0) * math.sin(phi) - math.sin(phi0) * math.cos(phi) * math.cos(lam))
    return (x - WEST) * SCALE, (NORTH - y) * SCALE


def clip(ring: list[Point]) -> list[Point]:
    """Keep the part of a ring inside the frame (Sutherland-Hodgman)."""
    height = (NORTH - SOUTH) * SCALE
    for axis, limit, side in ((0, 0.0, 1), (0, float(WIDTH), -1), (1, 0.0, 1), (1, height, -1)):
        kept: list[Point] = []
        for a, b in zip([ring[-1], *ring[:-1]] if ring else [], ring, strict=True):
            a_in, b_in = (a[axis] - limit) * side >= 0, (b[axis] - limit) * side >= 0
            if a_in != b_in:
                t = (limit - a[axis]) / (b[axis] - a[axis])
                kept.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
            if b_in:
                kept.append(b)
        ring = kept
    return ring


def path(geometry: dict[str, Any]) -> str:
    polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
    parts = []
    for ring in (ring for polygon in polygons for ring in polygon):
        if all(lat < 25 or abs(lon) > 100 for lon, lat, *_ in ring):  # overseas
            continue
        points: list[tuple[int, int]] = []
        for x, y in clip([project(p[0], p[1]) for p in ring]):
            point = (round(x * GRID), round(y * GRID))
            if not points or point != points[-1]:
                points.append(point)
        if len(set(points)) < 3:
            continue
        x, y = points[0]
        steps = [f"M{x / GRID:g} {y / GRID:g}l"]
        for nx, ny in points[1:]:
            steps.append(f"{(nx - x) / GRID:g} {(ny - y) / GRID:g} ")
            x, y = nx, ny
        parts.append("".join(steps).rstrip() + "z")
    return "".join(parts)


def main() -> None:
    if len(sys.argv) > 1:
        world = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    else:
        world = httpx.get(SOURCE, timeout=60, follow_redirects=True).raise_for_status().json()
    ours = {c.code for c in COUNTRIES}
    shapes: dict[str, str] = {}
    labels: dict[str, list[int]] = {}
    land = ""
    for feature in world["features"]:
        info = feature["properties"]
        code = PART_OF.get(info["ISO_A2_EH"], info["ISO_A2_EH"])
        lon, lat = info["LABEL_X"], info["LABEL_Y"]
        if code in ours:
            shapes[code] = shapes.get(code, "") + path(feature["geometry"])
            if code == info["ISO_A2_EH"]:
                labels[code] = [round(v) for v in project(lon, lat)]
        elif -40 < lon < 110 and lat > 10:
            land += path(feature["geometry"])
    missing = ours - shapes.keys()
    if missing:
        raise SystemExit(f"No borders for {sorted(missing)}")
    data = {
        "size": [WIDTH, round((NORTH - SOUTH) * SCALE)],
        "land": land,
        "countries": {c: {"path": shapes[c], "label": labels[c]} for c in sorted(shapes)},
    }
    OUT.write_text(
        "// Written by scripts/make_site_map.py from Natural Earth (public domain): do not edit.\n"
        "window.EUROFIN_MAP = " + json.dumps(data, separators=(",", ":")) + ";\n",
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    main()
