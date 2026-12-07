"""Maidenhead grid squares: boxes, distance and bearing."""
import math
import re

_GRID = re.compile(r"^[A-R]{2}([0-9]{2}([A-X]{2})?)?$")


def normalize(grid):
    """Return a clean grid (FN42, FN42hn) or None."""
    if not grid:
        return None
    g = grid.strip()
    if len(g) < 4:
        return None
    g = g[:2].upper() + g[2:4] + g[4:6].lower()
    return g if _GRID.match(g.upper()) else None


def box(grid):
    """(west, south, east, north) in degrees for a 4 or 6 character grid."""
    g = normalize(grid)
    if not g:
        return None
    lon = (ord(g[0]) - 65) * 20 - 180
    lat = (ord(g[1]) - 65) * 10 - 90
    lon += int(g[2]) * 2
    lat += int(g[3])
    w, h = 2.0, 1.0
    if len(g) >= 6:
        lon += (ord(g[4]) - 97) * (2 / 24)
        lat += (ord(g[5]) - 97) * (1 / 24)
        w, h = 2 / 24, 1 / 24
    return lon, lat, lon + w, lat + h


def center(grid):
    b = box(grid)
    if not b:
        return None
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def distance_bearing(from_grid, to_grid):
    """(km, degrees) between grid centres, or None."""
    a, b = center(from_grid), center(to_grid)
    if not a or not b:
        return None
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dlon = lon2 - lon1
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2)
    km = 2 * 6371 * math.asin(math.sqrt(h))
    y = math.sin(dlon) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon)
    brg = (math.degrees(math.atan2(y, x)) + 360) % 360
    return km, brg


_POINTS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
           "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def describe(from_grid, to_grid):
    """'about 120 km SW', precision matched to the grids, or None."""
    db = distance_bearing(from_grid, to_grid)
    if not db:
        return None
    km, brg = db
    coarse = len(normalize(from_grid)) < 6 or len(normalize(to_grid)) < 6
    if coarse:
        km = round(km, -1) if km < 1000 else round(km, -2)
        prefix = "about "
    else:
        km = round(km)
        prefix = ""
    if km < (100 if coarse else 1):
        return "nearby"
    return "%s%d km %s" % (prefix, km, _POINTS[int((brg + 11.25) // 22.5) % 16])
