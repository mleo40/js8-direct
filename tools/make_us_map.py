#!/usr/bin/env python3
"""Convert the Census cartographic boundary file (public domain) into the
compact state outline JSON bundled with JS8 Direct.

Usage: make_us_map.py cb_2018_us_state_20m.zip js8_direct/data/us-states.json
"""
import io
import json
import struct
import sys
import zipfile

SKIP = {"PR"}  # territories not drawn


def read_dbf(data):
    nrec, hlen, rlen = struct.unpack("<IHH", data[4:12])
    fields, pos = [], 32
    while data[pos] != 0x0D:
        name = data[pos:pos + 11].split(b"\0")[0].decode()
        fields.append((name, data[pos + 16]))
        pos += 32
    rows = []
    for i in range(nrec):
        rec = data[hlen + i * rlen + 1:hlen + (i + 1) * rlen]
        row, off = {}, 0
        for name, size in fields:
            row[name] = rec[off:off + size].decode("latin-1").strip()
            off += size
        rows.append(row)
    return rows


def read_shp(data):
    shapes, pos = [], 100
    while pos < len(data):
        _, clen = struct.unpack(">ii", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + clen * 2]
        pos += 8 + clen * 2
        stype = struct.unpack("<i", body[:4])[0]
        if stype != 5:
            shapes.append([])
            continue
        nparts, npts = struct.unpack("<ii", body[36:44])
        parts = list(struct.unpack("<%di" % nparts, body[44:44 + 4 * nparts]))
        pts_off = 44 + 4 * nparts
        pts = [struct.unpack("<dd", body[pts_off + 16 * j:pts_off + 16 * j + 16])
               for j in range(npts)]
        parts.append(npts)
        rings = []
        for a, b in zip(parts, parts[1:]):
            ring = [[round(x, 2), round(y, 2)] for x, y in pts[a:b]]
            dedup = [ring[0]] + [p for k, p in enumerate(ring[1:], 1) if p != ring[k - 1]]
            if len(dedup) >= 4:
                rings.append(dedup)
        shapes.append(rings)
    return shapes


def main():
    z = zipfile.ZipFile(sys.argv[1])
    name = [n for n in z.namelist() if n.endswith(".shp")][0][:-4]
    rows = read_dbf(z.read(name + ".dbf"))
    shapes = read_shp(z.read(name + ".shp"))
    out = {}
    for row, rings in zip(rows, shapes):
        if row["STUSPS"] in SKIP or not rings:
            continue
        out[row["STUSPS"]] = rings
    with open(sys.argv[2], "w") as f:
        json.dump(out, f, separators=(",", ":"))
    print(len(out), "states")


if __name__ == "__main__":
    main()
