"""Offline US map with my grid square and my contacts' squares."""
import json
import math
import os
import time

from gi.repository import Gtk

from . import grid as gridmod

DATA = os.path.join(os.path.dirname(__file__), "data", "us-states.json")


def albers(lon0, lat0, p1, p2):
    n = (math.sin(math.radians(p1)) + math.sin(math.radians(p2))) / 2
    c = math.cos(math.radians(p1)) ** 2 + 2 * n * math.sin(math.radians(p1))
    rho0 = math.sqrt(c - 2 * n * math.sin(math.radians(lat0))) / n

    def proj(lon, lat):
        rho = math.sqrt(max(c - 2 * n * math.sin(math.radians(lat)), 0)) / n
        th = n * math.radians(lon - lon0)
        return rho * math.sin(th), rho0 - rho * math.cos(th)
    return proj


# (projection, lon/lat bounds) for each region
REGIONS = {
    "lower48": (albers(-96, 37.5, 29.5, 45.5), (-125, 24, -66, 50)),
    "AK": (albers(-154, 50, 55, 65), (-170, 51, -129, 72)),
    "HI": (albers(-157, 3, 8, 18), (-161, 18.5, -154, 22.5)),
}


def region_of(lon, lat):
    if lat > 51 and lon < -129:
        return "AK"
    if lat < 23 and lon < -150:
        return "HI"
    if -125 <= lon <= -66 and 24 <= lat <= 50:
        return "lower48"
    return None


class MapView(Gtk.DrawingArea):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.set_hexpand(True)
        self.set_vexpand(True)
        with open(DATA) as f:
            self.states = json.load(f)
        self.filter_group = None
        self.hits = []
        self.set_draw_func(self._draw)
        click = Gtk.GestureClick()
        click.connect("released", self._on_click)
        self.add_controller(click)

    def refresh(self):
        self.queue_draw()

    # geometry ---------------------------------------------------------------
    def _layout(self, w, h):
        """Pixel transforms for the main map and the AK/HI insets."""
        pad = 16
        out = {}
        proj, (w0, s0, e0, n0) = REGIONS["lower48"]
        xs, ys = [], []
        for lon in range(w0, e0 + 1, 2):
            for lat in (s0, n0, (s0 + n0) / 2):
                x, y = proj(lon, lat)
                xs.append(x)
                ys.append(y)
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        scale = min((w - 2 * pad) / (maxx - minx), (h - 2 * pad) / (maxy - miny))
        ox = pad + ((w - 2 * pad) - (maxx - minx) * scale) / 2
        oy = pad + ((h - 2 * pad) - (maxy - miny) * scale) / 2
        out["lower48"] = (proj, scale, ox - minx * scale, oy + maxy * scale)
        # insets bottom left
        for name, frac, box_x in (("AK", 0.22, 0.0), ("HI", 0.12, 0.24)):
            p, (a, b, c, d) = REGIONS[name]
            pts = [p(lon, lat) for lon in (a, c, (a + c) / 2) for lat in (b, d)]
            mnx = min(q[0] for q in pts)
            mxx = max(q[0] for q in pts)
            mny = min(q[1] for q in pts)
            mxy = max(q[1] for q in pts)
            bw, bh = w * frac, h * frac
            sc = min(bw / (mxx - mnx), bh / (mxy - mny))
            x0 = pad + w * box_x
            y0 = h - pad - bh
            out[name] = (p, sc, x0 - mnx * sc, y0 + bh + mny * sc)
        return out

    def _xy(self, lay, region, lon, lat):
        p, sc, tx, ty = lay[region]
        x, y = p(lon, lat)
        return tx + x * sc, ty - y * sc

    # drawing ----------------------------------------------------------------
    def _draw(self, area, cr, w, h):
        style = self.get_style_context()
        fg = style.get_color()
        lay = self._layout(w, h)
        cr.set_line_width(0.6)

        def stroke_ring(region, ring):
            first = True
            for lon, lat in ring:
                x, y = self._xy(lay, region, lon, lat)
                if first:
                    cr.move_to(x, y)
                    first = False
                else:
                    cr.line_to(x, y)
            cr.close_path()

        # grid lines on the main map (squares faint, fields stronger)
        for lon in range(-126, -64, 2):
            strong = (lon + 180) % 20 == 0
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.22 if strong else 0.07)
            for lat in range(24, 51):
                x1, y1 = self._xy(lay, "lower48", lon, lat)
                x2, y2 = self._xy(lay, "lower48", lon, lat + 1)
                cr.move_to(x1, y1)
                cr.line_to(x2, y2)
            cr.stroke()
        for lat in range(24, 51):
            strong = (lat + 90) % 10 == 0
            cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.22 if strong else 0.07)
            for lon in range(-126, -66, 2):
                x1, y1 = self._xy(lay, "lower48", lon, lat)
                x2, y2 = self._xy(lay, "lower48", lon + 2, lat)
                cr.move_to(x1, y1)
                cr.line_to(x2, y2)
            cr.stroke()
        # field labels
        cr.set_font_size(10)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.35)
        for lon in range(-120, -60, 20):
            for lat in (30, 40):
                fld = chr(65 + (lon + 180) // 20) + chr(65 + (lat + 90) // 10)
                x, y = self._xy(lay, "lower48", lon + 1, lat + 9)
                cr.move_to(x, y)
                cr.show_text(fld)

        # states
        for st, rings in self.states.items():
            region = st if st in ("AK", "HI") else "lower48"
            for ring in rings:
                if st == "AK" and ring[0][0] > 0:
                    continue  # Aleutians past 180
                stroke_ring(region, ring)
                cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.05)
                cr.fill_preserve()
                cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.45)
                cr.stroke()

        # inset frames
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.25)
        for name, frac, bx in (("AK", 0.22, 0.0), ("HI", 0.12, 0.24)):
            cr.rectangle(16 + w * bx - 4, h - 16 - h * frac - 4, w * frac + 8, h * frac + 8)
            cr.stroke()

        self.hits = []
        me = self.app.engine.mygrid
        me_xy = self._draw_square(cr, lay, me, (0.22, 0.54, 0.87, 0.9)) if me else None
        if me_xy:
            self._label(cr, me_xy, "You · %s" % me, fg, bold=True)

        groups_filter = self.filter_group
        now = time.time()
        for c in self.app.store.contacts():
            if not c["grid"]:
                continue
            if groups_filter and not self._in_group(c["call"], groups_filter):
                continue
            fresh = c["last_heard"] and now - c["last_heard"] < 86400
            color = (0.11, 0.62, 0.46, 0.85) if fresh else (0.53, 0.53, 0.5, 0.7)
            xy = self._draw_square(cr, lay, c["grid"], color)
            if not xy:
                continue
            if me_xy:
                cr.set_source_rgba(color[0], color[1], color[2], 0.8)
                cr.set_dash([3, 3])
                cr.set_line_width(1)
                cr.move_to(*me_xy)
                cr.line_to(*xy)
                cr.stroke()
                cr.set_dash([])
            parts = [c["call"]]
            desc = gridmod.describe(me, c["grid"]) if me else None
            if desc:
                parts.append(desc)
            if c["last_heard"]:
                parts.append(_ago(now - c["last_heard"]))
            self._label(cr, xy, " · ".join(parts), fg)
            self.hits.append((xy[0], xy[1], c["call"]))

    def _in_group(self, call, group):
        row = self.app.store.db.execute(
            "SELECT 1 FROM messages WHERE conv=? AND sender=? LIMIT 1", (group, call)).fetchone()
        return bool(row)

    def _draw_square(self, cr, lay, g, rgba):
        b = gridmod.box(g)
        if not b:
            return None
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        region = region_of(cx, cy)
        if not region:
            return None
        pts = [self._xy(lay, region, lon, lat) for lon, lat in
               ((b[0], b[1]), (b[2], b[1]), (b[2], b[3]), (b[0], b[3]))]
        xs = [q[0] for q in pts]
        ys = [q[1] for q in pts]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        if x1 - x0 < 6:
            x0, x1 = (x0 + x1) / 2 - 3, (x0 + x1) / 2 + 3
            y0, y1 = (y0 + y1) / 2 - 3, (y0 + y1) / 2 + 3
        cr.set_source_rgba(*rgba)
        cr.rectangle(x0, y0, x1 - x0, y1 - y0)
        cr.fill()
        return (x0 + x1) / 2, (y0 + y1) / 2

    def _label(self, cr, xy, text, fg, bold=False):
        cr.set_font_size(12 if bold else 11)
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 0.95)
        cr.move_to(xy[0] + 10, xy[1] + 4)
        cr.show_text(text)

    def _on_click(self, gesture, n, x, y):
        best = None
        for hx, hy, call in self.hits:
            d = (hx - x) ** 2 + (hy - y) ** 2
            if d < 400 and (best is None or d < best[0]):
                best = (d, call)
        if best:
            self.app.open_conversation(best[1])
            self.app.show_chat()


def _ago(sec):
    if sec < 3600:
        return "%d min" % max(1, sec // 60)
    if sec < 86400:
        return "%d h" % (sec // 3600)
    return "%d d" % (sec // 86400)
