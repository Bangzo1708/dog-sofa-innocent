#!/usr/bin/env python3
"""One Image: Dog Pretending It Never Touched the Sofa Cushion.

A flat, charming programmatic illustration drawn with the Python standard
library only (the grader has no Pillow). The scene: a proud golden
retriever sits bolt upright in the middle of an exploded sofa cushion,
surrounded by drifting white stuffing, wearing the most innocent face it
can manage -- raised brows, eyes sliding sideways, a tiny whistling
mouth, and one incriminating tuft of fluff stuck on top of its head.

Rendering: everything is painted into a 2x supersampled RGB buffer with
scanline-span rasterizers (ellipses, rounded rects, polygons, thick
strokes), then box-downsampled to 1024x1024 and written as a PNG built
by hand with struct + zlib.

Output path: argv[1] if given, else $ENTRY_PNG, else /output/entry.png.
"""

import math
import os
import struct
import sys
import zlib

SIZE = 1024          # final image is exactly SIZE x SIZE
SS = 2               # supersampling factor for anti-aliasing
W = SIZE * SS        # internal buffer width/height


# --------------------------------------------------------------------------
# Palette -- warm room, teal sofa, golden dog, white fluff. High contrast
# so the silhouette reads even as a tiny thumbnail.
# --------------------------------------------------------------------------
WALL_TOP = (250, 222, 178)
WALL_BOT = (244, 196, 143)
FLOOR = (176, 118, 74)
FLOOR_DARK = (148, 94, 56)
RUG = (196, 84, 72)
RUG_RING = (222, 142, 104)
SOFA = (23, 112, 112)
SOFA_LIGHT = (36, 138, 134)
SOFA_DARK = (15, 82, 86)
SOFA_SEAM = (13, 70, 74)
PILLOW_CORAL = (232, 101, 79)
PILLOW_CORAL_DK = (196, 72, 55)
PILLOW_MUSTARD = (238, 178, 62)
PILLOW_MUSTARD_DK = (205, 146, 40)
TEAR = (74, 38, 34)
DOG = (232, 170, 84)
DOG_LIGHT = (246, 205, 130)
DOG_DARK = (198, 132, 58)
EAR = (186, 118, 52)
EAR_INNER = (214, 154, 92)
CREAM = (252, 238, 210)
NOSE = (56, 40, 38)
EYE_WHITE = (255, 253, 248)
PUPIL = (40, 30, 28)
BLUSH = (246, 168, 138)
COLLAR = (205, 52, 52)
TAG = (250, 200, 70)
FLUFF = (255, 252, 246)
FLUFF_SHADE = (232, 224, 208)
FLUFF_SHADOW = (214, 204, 188)
WOOD = (110, 70, 42)
FRAME = (120, 76, 46)
SPARK = (255, 214, 92)


class Canvas:
    """A tiny RGB framebuffer with scanline-span shape painters.

    All public coordinates are in final-image space (0..1024); they are
    scaled by SS internally. Spans are filled with bytes multiplication,
    which keeps even the 2048x2048 buffer fast in pure Python.
    """

    def __init__(self):
        self.buf = bytearray(W * W * 3)

    # -- low level ------------------------------------------------------
    def span(self, y, x0, x1, color):
        """Fill one horizontal run on internal row y, x in [x0, x1)."""
        if y < 0 or y >= W:
            return
        x0 = max(0, x0)
        x1 = min(W, x1)
        if x1 <= x0:
            return
        i = (y * W + x0) * 3
        self.buf[i:i + (x1 - x0) * 3] = bytes(color) * (x1 - x0)

    # -- shapes ---------------------------------------------------------
    def rect(self, x0, y0, x1, y1, color):
        for y in range(int(y0 * SS), int(y1 * SS)):
            self.span(y, int(x0 * SS), int(x1 * SS), color)

    def ellipse(self, cx, cy, rx, ry, color):
        cx, cy, rx, ry = cx * SS, cy * SS, rx * SS, ry * SS
        y0, y1 = int(cy - ry), int(cy + ry) + 1
        for y in range(y0, y1):
            dy = (y + 0.5 - cy) / ry
            if -1.0 < dy < 1.0:
                dx = rx * math.sqrt(1.0 - dy * dy)
                self.span(y, int(cx - dx), int(cx + dx) + 1, color)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def rrect(self, x0, y0, x1, y1, r, color):
        """Rounded rectangle via per-row corner insets."""
        x0, y0, x1, y1, r = x0 * SS, y0 * SS, x1 * SS, y1 * SS, r * SS
        for y in range(int(y0), int(y1) + 1):
            yc = y + 0.5
            if yc < y0 + r:
                dy = (y0 + r - yc) / r
                inset = r - r * math.sqrt(max(0.0, 1.0 - dy * dy))
            elif yc > y1 - r:
                dy = (yc - (y1 - r)) / r
                inset = r - r * math.sqrt(max(0.0, 1.0 - dy * dy))
            else:
                inset = 0.0
            self.span(y, int(x0 + inset), int(x1 - inset) + 1, color)

    def polygon(self, points, color):
        """Scanline polygon fill (points in final-image space)."""
        pts = [(x * SS, y * SS) for x, y in points]
        ys = [p[1] for p in pts]
        for y in range(int(min(ys)), int(max(ys)) + 1):
            yc = y + 0.5
            hits = []
            n = len(pts)
            for i in range(n):
                ax, ay = pts[i]
                bx, by = pts[(i + 1) % n]
                if (ay <= yc < by) or (by <= yc < ay):
                    t = (yc - ay) / (by - ay)
                    hits.append(ax + t * (bx - ax))
            hits.sort()
            for i in range(0, len(hits) - 1, 2):
                self.span(y, int(hits[i]), int(hits[i + 1]) + 1, color)

    def stroke(self, points, width, color):
        """Thick polyline: stamp circles along each segment."""
        r = width / 2.0
        for (ax, ay), (bx, by) in zip(points, points[1:]):
            dist = math.hypot(bx - ax, by - ay)
            steps = max(1, int(dist / max(1.0, r * 0.6)))
            for i in range(steps + 1):
                t = i / steps
                self.circle(ax + (bx - ax) * t, ay + (by - ay) * t, r, color)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color):
        """Elliptical arc stroke, angles in degrees (0 = +x, CCW up)."""
        pts = []
        steps = max(8, int(abs(a1 - a0) / 4))
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.append((cx + rx * math.cos(a), cy - ry * math.sin(a)))
        self.stroke(pts, width, color)

    def sparkle(self, cx, cy, r, color=SPARK):
        """Four-point star sparkle."""
        pts = []
        for i in range(8):
            ang = math.pi / 4 * i
            rad = r if i % 2 == 0 else r * 0.32
            pts.append((cx + rad * math.cos(ang), cy + rad * math.sin(ang)))
        self.polygon(pts, color)


# --------------------------------------------------------------------------
# Scene pieces
# --------------------------------------------------------------------------
def fluff(c, cx, cy, r, shadow=True):
    """One cloud of cushion stuffing: overlapping white puffs with a
    soft shaded underside so it pops against both wall and sofa."""
    if shadow:
        for dx, dy, rr in ((0, 0.34, 0.78), (-0.52, 0.3, 0.55), (0.52, 0.3, 0.55)):
            c.circle(cx + dx * r, cy + dy * r, rr * r, FLUFF_SHADOW)
    for dx, dy, rr in ((0, 0, 0.82), (-0.58, 0.12, 0.58), (0.58, 0.12, 0.58),
                       (-0.3, -0.34, 0.55), (0.32, -0.32, 0.52),
                       (0, 0.3, 0.62)):
        c.circle(cx + dx * r, cy + dy * r, rr * r, FLUFF)
    # a couple of shaded dimples for texture
    c.ellipse(cx - 0.28 * r, cy + 0.18 * r, 0.3 * r, 0.16 * r, FLUFF_SHADE)
    c.ellipse(cx + 0.34 * r, cy - 0.05 * r, 0.24 * r, 0.13 * r, FLUFF_SHADE)


def room(c):
    """Warm wall with a soft vertical gradient, wooden floor, rug,
    and one picture frame knocked crooked by the explosion."""
    for i in range(48):
        t = i / 47.0
        col = tuple(int(WALL_TOP[k] + (WALL_BOT[k] - WALL_TOP[k]) * t)
                    for k in range(3))
        c.rect(0, i * 16, SIZE, i * 16 + 16, col)
    c.rect(0, 768, SIZE, SIZE, FLOOR)
    for x in range(0, SIZE + 128, 128):          # floorboard seams
        c.stroke([(x - 60, SIZE), (x + 30, 768)], 4, FLOOR_DARK)
    c.rect(0, 760, SIZE, 774, FLOOR_DARK)        # skirting line
    c.ellipse(512, 928, 430, 86, RUG)            # rug
    c.ellipse(512, 928, 372, 66, RUG_RING)
    c.ellipse(512, 928, 312, 48, RUG)

    # crooked picture frame, top-left, tilted by the blast
    cx, cy, w, h, tilt = 168, 168, 190, 148, -0.16
    def rot(x, y):
        return (cx + x * math.cos(tilt) - y * math.sin(tilt),
                cy + x * math.sin(tilt) + y * math.cos(tilt))
    c.polygon([rot(-w/2, -h/2), rot(w/2, -h/2), rot(w/2, h/2),
               rot(-w/2, h/2)], FRAME)
    iw, ih = w - 26, h - 26
    c.polygon([rot(-iw/2, -ih/2), rot(iw/2, -ih/2), rot(iw/2, ih/2),
               rot(-iw/2, ih/2)], (168, 214, 226))
    # tiny landscape inside: sun + hills, still crooked with the frame
    sx, sy = rot(-iw/2 + 34, -ih/2 + 32)
    c.circle(sx, sy, 17, SPARK)
    c.polygon([rot(-iw/2, ih/2), rot(-10, 6), rot(38, ih/2)], (96, 168, 104))
    c.polygon([rot(6, ih/2), rot(52, 18), rot(iw/2, ih/2)], (72, 144, 88))

    # wall clock, top-right, also knocked askew
    c.circle(862, 158, 62, FRAME)
    c.circle(862, 158, 52, CREAM)
    c.stroke([(862, 158), (862, 122)], 7, NOSE)
    c.stroke([(862, 158), (892, 172)], 7, NOSE)
    c.circle(862, 158, 7, COLLAR)


def sofa(c):
    """Big teal sofa. The left seat cushion's coral throw pillow has
    exploded; the mustard one on the right survived, barely."""
    c.ellipse(512, 884, 408, 44, (140, 88, 54))          # floor shadow
    for x in (196, 796):                                  # wooden legs
        c.rect(x, 812, x + 30, 872, WOOD)
    c.rrect(148, 322, 876, 656, 64, SOFA)                 # backrest
    c.rrect(176, 348, 496, 622, 48, SOFA_LIGHT)            # back cushions
    c.rrect(528, 348, 848, 622, 48, SOFA_LIGHT)
    for bx in (336, 688):                                 # cushion buttons
        for by in (452, 548):
            c.circle(bx, by, 9, SOFA_SEAM)
    c.rrect(196, 618, 828, 828, 40, SOFA_DARK)             # seat base
    c.rrect(216, 600, 500, 716, 36, SOFA_LIGHT)            # seat cushions
    c.rrect(524, 600, 808, 716, 36, SOFA_LIGHT)
    c.rrect(104, 486, 252, 812, 58, SOFA)                  # armrests
    c.rrect(772, 486, 920, 812, 58, SOFA)
    c.rrect(104, 486, 252, 566, 58, SOFA_LIGHT)
    c.rrect(772, 486, 920, 566, 58, SOFA_LIGHT)
    c.stroke([(512, 356), (512, 614)], 6, SOFA_SEAM)       # centre seam

    # --- the exploded coral pillow, left seat: pushed out toward the
    # armrest and made big, so the crime scene reads at a glance even
    # with the dog sitting in front of its right half ---
    c.rrect(196, 472, 452, 716, 48, PILLOW_CORAL)
    c.rrect(196, 472, 452, 540, 48, (240, 124, 102))
    # white stitching along the pillow's left edge
    for sy in range(516, 690, 34):
        c.stroke([(222, sy), (222, sy + 16)], 6, CREAM)
    # jagged tear, centred on the visible left half: a big dark hole
    # with torn fabric flaps peeling back on every side
    c.polygon([(238, 604), (262, 556), (300, 584), (330, 548), (352, 600),
               (326, 634), (348, 672), (298, 656), (268, 688), (256, 640),
               (222, 632)], TEAR)
    for flap in ([(238, 604), (196, 566), (252, 552)],
                 [(330, 548), (372, 514), (362, 574)],
                 [(268, 688), (238, 728), (300, 708)],
                 [(348, 672), (392, 694), (344, 712)],
                 [(222, 632), (184, 640), (220, 668)]):
        c.polygon(flap, PILLOW_CORAL_DK)
    # stuffing volcano erupting upward out of the tear, kept high
    # enough that the dark hole itself stays visible below it
    fluff(c, 292, 516, 54)
    fluff(c, 244, 566, 40)
    fluff(c, 344, 556, 38)
    fluff(c, 296, 452, 40)

    # --- surviving mustard pillow, right seat: piped border and a
    # centre button so it reads as a cushion, not an envelope ---
    c.rrect(644, 518, 824, 698, 42, PILLOW_MUSTARD_DK)
    c.rrect(660, 534, 808, 682, 34, PILLOW_MUSTARD)
    c.rrect(660, 534, 808, 592, 34, (246, 196, 92))
    c.circle(742, 608, 13, PILLOW_MUSTARD_DK)
    c.circle(742, 608, 6, (238, 178, 62))


def dog(c):
    """The culprit: sitting bolt upright, chest out, halo polished.
    Eyes slide sideways, brows are raised to the ceiling, mouth is a
    tiny innocent whistle. Absolutely nothing happened here."""
    # tail wagging out to the right, with motion arcs
    c.stroke([(628, 806), (724, 830), (796, 790), (820, 716)], 52, DOG_DARK)
    c.stroke([(796, 790), (820, 716)], 46, DOG_LIGHT)
    c.arc(812, 700, 62, 62, 18, 78, 9, DOG_DARK)
    c.arc(812, 700, 92, 92, 24, 72, 9, DOG_DARK)

    # haunches + body, proud and upright
    c.ellipse(392, 796, 96, 84, DOG)
    c.ellipse(632, 796, 96, 84, DOG)
    c.ellipse(512, 668, 158, 182, DOG)
    c.ellipse(512, 706, 104, 132, CREAM)                  # chest/belly
    c.ellipse(512, 640, 70, 78, DOG_LIGHT)                # chest fluff sheen

    # hind paws splayed out, pink pads up -- the picture of relaxation
    for px in (356, 668):
        c.ellipse(px, 866, 66, 40, DOG_LIGHT)
        c.ellipse(px, 862, 30, 20, (238, 150, 150))
        for tx in (-38, 38):
            c.circle(px + tx, 842, 13, (238, 150, 150))

    # front legs ramrod straight, paws neatly together
    for lx in (452, 534):
        c.rrect(lx, 690, lx + 42, 862, 20, DOG)
        c.ellipse(lx + 21, 866, 36, 24, DOG_LIGHT)
        c.stroke([(lx + 8, 852), (lx + 8, 872)], 5, DOG_DARK)
        c.stroke([(lx + 34, 852), (lx + 34, 872)], 5, DOG_DARK)

    # red collar with a gold tag -- a good boy, obviously
    c.arc(512, 512, 118, 66, 196, 344, 30, COLLAR)
    c.circle(512, 584, 21, TAG)
    c.circle(512, 584, 21, TAG)
    c.sparkle(512, 584, 11, (255, 236, 160))

    # floppy ears, darker than the head
    c.ellipse(382, 452, 58, 118, EAR)
    c.ellipse(642, 452, 58, 118, EAR)
    c.ellipse(390, 462, 32, 84, EAR_INNER)
    c.ellipse(634, 462, 32, 84, EAR_INNER)

    # head
    c.circle(512, 428, 140, DOG)
    c.ellipse(512, 372, 112, 78, DOG_LIGHT)               # forehead sheen
    c.stroke([(486, 300), (478, 272)], 11, DOG_DARK)      # head tuft
    c.stroke([(516, 296), (518, 264)], 11, DOG_DARK)
    c.stroke([(544, 302), (556, 276)], 11, DOG_DARK)

    # muzzle
    c.ellipse(512, 496, 82, 60, CREAM)
    c.ellipse(512, 468, 34, 24, NOSE)
    c.ellipse(500, 460, 11, 7, (120, 98, 94))             # nose shine
    c.stroke([(512, 490), (512, 508)], 6, NOSE)
    # the tiny whistling "o" -- nothing to see here, officer
    c.circle(540, 526, 15, NOSE)
    c.circle(540, 526, 8, (150, 84, 84))
    c.arc(478, 512, 30, 22, 205, 300, 6, NOSE)            # smug half-smile

    # blush: he is not embarrassed, he is glowing with innocence
    c.ellipse(404, 500, 30, 17, BLUSH)
    c.ellipse(620, 500, 30, 17, BLUSH)

    # eyes: wide, shiny, and sliding hard to the left, away from the
    # exploded cushion. He has never seen that pillow in his life.
    for ex in (452, 572):
        c.ellipse(ex, 416, 34, 40, EYE_WHITE)
        c.circle(ex - 15, 406, 17, PUPIL)                 # pupils look away
        c.circle(ex - 20, 398, 6, EYE_WHITE)              # highlights
        c.circle(ex - 8, 414, 3, EYE_WHITE)
    # brows raised to maximum innocence
    c.arc(452, 372, 40, 26, 24, 156, 13, EAR)
    c.arc(572, 372, 40, 26, 24, 156, 13, EAR)

    # musical notes: the casual whistle of a dog with no secrets
    for nx, ny, s in ((700, 330, 1.0), (756, 262, 0.78)):
        c.ellipse(nx, ny, 17 * s, 13 * s, NOSE)
        c.stroke([(nx + 15 * s, ny - 2), (nx + 15 * s, ny - 56 * s)],
                 7 * s, NOSE)
        c.polygon([(nx + 15 * s, ny - 56 * s), (nx + 42 * s, ny - 44 * s),
                   (nx + 42 * s, ny - 24 * s), (nx + 15 * s, ny - 36 * s)],
                  NOSE)


def chaos(c):
    """Stuffing everywhere: airborne, on the sofa, across the floor --
    and the one damning tuft stuck on top of his head."""
    airborne = [
        (120, 330, 34), (216, 252, 26), (300, 356, 30), (150, 470, 24),
        (262, 150, 30), (420, 140, 24), (610, 118, 28), (716, 168, 22),
        (828, 300, 32), (898, 428, 26), (856, 560, 30), (180, 620, 26),
        (96, 716, 30), (930, 700, 28), (660, 420, 20), (368, 300, 20),
        (540, 196, 18), (770, 452, 18),
    ]
    for x, y, r in airborne:
        fluff(c, x, y, r)
    # small drifting wisps
    for x, y in ((240, 430), (480, 250), (800, 380), (330, 190),
                 (690, 540), (140, 560), (900, 620)):
        c.ellipse(x, y, 20, 10, FLUFF)
        c.ellipse(x + 14, y - 6, 13, 8, FLUFF)
    # piles on the sofa arms and seat
    fluff(c, 178, 500, 44)
    fluff(c, 848, 496, 40)
    fluff(c, 726, 690, 38)
    fluff(c, 300, 726, 42)
    # drifts across the floor and rug
    for x, y, r in ((150, 896, 52), (300, 940, 62), (512, 962, 58),
                    (724, 940, 62), (880, 892, 50), (212, 846, 36),
                    (816, 842, 38), (430, 916, 34), (600, 918, 34)):
        fluff(c, x, y, r)
    # sparkles: the halo effect
    c.sparkle(330, 240, 20)
    c.sparkle(700, 108, 16)
    c.sparkle(902, 250, 18)
    c.sparkle(112, 240, 15)

    # THE punchline: one tuft of stuffing perched on his head like a
    # tiny guilty hat, plus a wisp caught on his right ear.
    fluff(c, 512, 282, 46)
    fluff(c, 646, 372, 26)


# --------------------------------------------------------------------------
# PNG output (hand-rolled: downsample, filter-0 rows, zlib, CRC chunks)
# --------------------------------------------------------------------------
def downsample(buf):
    """Box-average the 2x supersampled buffer down to SIZE x SIZE."""
    out = bytearray(SIZE * SIZE * 3)
    src_row = W * 3
    for y in range(SIZE):
        r0 = (2 * y) * src_row
        r1 = r0 + src_row
        o = y * SIZE * 3
        for x in range(SIZE):
            i0 = r0 + 6 * x
            i1 = r1 + 6 * x
            out[o] = (buf[i0] + buf[i0 + 3] + buf[i1] + buf[i1 + 3]) >> 2
            out[o + 1] = (buf[i0 + 1] + buf[i0 + 4] +
                          buf[i1 + 1] + buf[i1 + 4]) >> 2
            out[o + 2] = (buf[i0 + 2] + buf[i0 + 5] +
                          buf[i1 + 2] + buf[i1 + 5]) >> 2
            o += 3
    return bytes(out)


def write_png(path, rgb):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    raw = bytearray()
    stride = SIZE * 3
    for y in range(SIZE):
        raw.append(0)                       # filter type: none
        raw += rgb[y * stride:(y + 1) * stride]
    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    parent = os.path.dirname(os.path.abspath(path))
    if parent and not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    out = (sys.argv[1] if len(sys.argv) > 1
           else os.environ.get("ENTRY_PNG", "/output/entry.png"))
    c = Canvas()
    room(c)
    sofa(c)
    dog(c)
    chaos(c)
    n = write_png(out, downsample(c.buf))
    print(f"wrote {out}: {SIZE}x{SIZE}, {n} bytes")


if __name__ == "__main__":
    main()
