#!/usr/bin/env python3
"""Quick local subset of the Tiny Tapeout sky130A precheck, for a LibreLane run.

Reads runs/<tag>/final/{gds,lef,pnl} and the official 1x1 tile DEF (from the
tt-support-tools checkout in tt/) and checks:
single top cell named after the design; boundary and prBoundary (235/4) equal the
tile; no met5 (72/*); cell names valid; no zero-area polygons; all vertices on the
5 nm grid; every signal pin in the LEF matches the template DEF exactly; VPWR/VGND
are met4 USE POWER/GROUND stripes >= 1.2 um wide within 10 um of top and bottom.
It does NOT run the KLayout FEOL/BEOL/pin-label/nwell DRC decks; CI does that.
Needs gdstk (pip install gdstk; LibreLane's venv already has it).

Usage: tools/precheck_lite.py [runs/wokwi] [tt/tech/sky130A/def/tt_block_1x1_pg.def]
"""
import re, sys
import gdstk

TOP = "tt_um_widdakay_lockin_impedance"
TILE = (161.0, 111.52)

def template_pins(path):
    txt = open(path).read()
    body = re.search(r"\nPINS \d+ ;(.*?)\nEND PINS", txt, re.S).group(1)
    pins = {}
    for p in re.split(r"\n\s*- ", body)[1:]:
        name = p.split()[0]
        rects = re.findall(r"LAYER (\S+) \( (-?\d+) (-?\d+) \) \( (-?\d+) (-?\d+) \)", p)
        pl = re.search(r"(?:PLACED|FIXED) \( (-?\d+) (-?\d+) \) (\S+)", p)
        x, y = int(pl.group(1)), int(pl.group(2))
        pins[name] = sorted((l, x + int(a), y + int(b), x + int(c), y + int(d)) for l, a, b, c, d in rects)
    return pins

def lef_pins(path):
    txt = open(path).read()
    pins, use = {}, {}
    for m in re.finditer(r"\n  PIN (\S+)\n(.*?)\n  END \1", txt, re.S):
        cur, rects = None, []
        for line in m.group(2).splitlines():
            line = line.strip()
            if line.startswith("LAYER"): cur = line.split()[1]
            if line.startswith("RECT"):
                rects.append((cur, *[round(float(t) * 1000) for t in line.split()[1:5]]))
            if line.startswith("USE"): use[m.group(1)] = line.split()[1]
        pins[m.group(1)] = sorted(rects)
    size = re.search(r"SIZE (\S+) BY (\S+)", txt)
    return pins, use, (float(size.group(1)), float(size.group(2)))

def main():
    run = (sys.argv[1] if len(sys.argv) > 1 else "runs/wokwi").rstrip("/")
    tdef = sys.argv[2] if len(sys.argv) > 2 else "tt/tech/sky130A/def/tt_block_1x1_pg.def"
    fails = []
    def check(ok, msg):
        print(("PASS " if ok else "FAIL ") + msg)
        if not ok: fails.append(msg)

    lib = gdstk.read_gds(f"{run}/final/gds/{TOP}.gds")
    tops = lib.top_level()
    check(len(tops) == 1 and tops[0].name == TOP, f"single top cell {TOP} (found {[c.name for c in tops]})")
    top = tops[0]
    bb = top.bounding_box()
    check(bb is not None and abs(bb[0][0]) < 1e-6 and abs(bb[0][1]) < 1e-6
          and abs(bb[1][0] - TILE[0]) < 1e-6 and abs(bb[1][1] - TILE[1]) < 1e-6, f"bounding box = tile {TILE} (found {bb})")
    pr = [p.bounding_box() for p in top.polygons if (p.layer, p.datatype) == (235, 4)]
    check(any(abs(b[1][0] - TILE[0]) < 1e-6 and abs(b[1][1] - TILE[1]) < 1e-6 for b in pr), "prBoundary 235/4 covers tile")
    layers = lib.layers_and_datatypes() | lib.layers_and_texttypes()
    check(not [l for l in layers if l[0] == 72], "no met5 (72/*) shapes")
    bad = [c.name for c in lib.cells if re.search(r"[^A-Za-z0-9_$-]", c.name)]
    check(not bad, f"cell names valid ({len(lib.cells)} cells)")
    zero = sum(1 for c in lib.cells for p in c.polygons if abs(p.area()) == 0)
    check(zero == 0, f"no zero-area polygons ({zero})")
    off = sum(1 for c in lib.cells for p in c.polygons for x, y in p.points
              if round(x * 1000) % 5 or round(y * 1000) % 5)
    check(off == 0, f"all vertices on 5 nm grid ({off} off-grid)")

    tmpl = template_pins(tdef)
    got, use, size = lef_pins(f"{run}/final/lef/{TOP}.lef")
    check(abs(size[0] - TILE[0]) < 1e-6 and abs(size[1] - TILE[1]) < 1e-6, f"LEF SIZE {size}")
    mism = [k for k, v in tmpl.items() if got.get(k) != v]
    extra = sorted(set(got) - set(tmpl) - {"VPWR", "VGND"})
    check(not mism and not extra, f"{len(tmpl)} signal pins match template DEF (mismatch {mism[:5]}, extra {extra})")
    for p, u in (("VPWR", "POWER"), ("VGND", "GROUND")):
        rects = got.get(p, [])
        ok = rects and use.get(p) == u and all(
            l == "met4" and (x2 - x1) >= 1200 and y1 <= 10000 and y2 >= TILE[1] * 1000 - 10000
            for l, x1, y1, x2, y2 in rects)
        check(bool(ok), f"{p}: {len(rects)} met4 stripes, USE {use.get(p)}, >=1.2 um wide, within 10 um of edges")
    pnl = open(f"{run}/final/pnl/{TOP}.pnl.v").read()
    check("VPWR" in pnl and "VGND" in pnl, "powered netlist has VPWR/VGND")
    print(f"\n{len(fails)} failure(s). KLayout DRC decks not run here (CI only).")
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
