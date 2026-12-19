#!/usr/bin/env python3
"""Night Shift Operator: Retro-Futuristic Mission Patch.

Draws one original mission patch for an autonomous night-shift AI
operator and writes it to ``$MAKEFUN_OUTPUT_DIR/entry.png``
(``/output/entry.png`` by default).

Standard library only -- no PIL, no network, no fonts on disk.  The
picture is painted by a small vector rasteriser in this file
(scanline polygon/circle fills, thick polylines, a hand-drawn stroke
alphabet for the lettering) at twice the final size, then box
down-sampled to 1024x1024 so every edge is anti-aliased.  The PNG is
encoded with zlib.  Everything is deterministic: repeated runs
produce byte-identical output (1024x1024, well under the 1 MiB cap).

Design: a round embroidered sleeve patch.  A navy lettering band
carries NIGHT SHIFT over the top and OPERATOR under the bottom in
cream block letters, with a stitched dashed rim.  Inside, a cream
robot operator wearing an orange headset (mic boom down, voice
waveform for a mouth) sits at its console in front of a big amber
crescent moon, an orbit ring with a satellite, screen-print sunburst
rays and stars -- mid-century space-agency emblem, limited palette,
bold silhouettes that stay readable at patch size.
"""

import math
import os
import random
import struct
import zlib

# ---------------------------------------------------------------- canvas

SIZE = 1024          # final image is SIZE x SIZE
SS = 2               # supersampling factor while painting
W = SIZE * SS        # painting canvas is W x W

# Limited retro palette: navy, teal, cream, amber, burnt orange.
FABRIC = (9, 13, 33)       # cloth outside the patch
INK = (13, 21, 51)         # darkest navy, outlines / face screen
BAND = (20, 32, 77)        # lettering band
SKY_TOP = (27, 42, 102)    # inner field gradient, top
SKY_BOT = (10, 63, 80)     # inner field gradient, bottom
TEAL = (14, 124, 134)
TEAL_DARK = (9, 79, 99)
CREAM = (246, 235, 215)
AMBER = (245, 168, 61)
ORANGE = (228, 87, 46)
PINK = (239, 119, 133)

CX = CY = SIZE / 2.0       # patch centre, in final-image coordinates


class Canvas:
    """An RGB framebuffer painted in final-image coordinates."""

    def __init__(self):
        self.rows = [bytearray(W * 3) for _ in range(W)]

    # -- low level ----------------------------------------------------
    def _span(self, y, x0, x1, color, alpha=1.0):
        """Fill pixels x0..x1 (canvas coords) on canvas row y."""
        if y < 0 or y >= W:
            return
        x0 = max(0, x0)
        x1 = min(W - 1, x1)
        if x1 < x0:
            return
        row = self.rows[y]
        if alpha >= 1.0:
            row[x0 * 3:(x1 + 1) * 3] = bytes(color) * (x1 - x0 + 1)
        else:
            r, g, b = color
            ia = 1.0 - alpha
            for x in range(x0, x1 + 1):
                i = x * 3
                row[i] = int(row[i] * ia + r * alpha)
                row[i + 1] = int(row[i + 1] * ia + g * alpha)
                row[i + 2] = int(row[i + 2] * ia + b * alpha)

    def fill_all(self, color):
        line = bytes(color) * W
        for y in range(W):
            self.rows[y][:] = line

    # -- shapes (coordinates in final-image space) --------------------
    def circle(self, cx, cy, r, color, alpha=1.0):
        y0 = int(math.floor((cy - r) * SS))
        y1 = int(math.ceil((cy + r) * SS))
        for y in range(y0, y1 + 1):
            dy = (y + 0.5) / SS - cy
            if abs(dy) >= r:
                continue
            dx = math.sqrt(r * r - dy * dy)
            self._span(y, int(math.floor((cx - dx) * SS)),
                       int(math.ceil((cx + dx) * SS)) - 1, color, alpha)

    def annulus(self, cx, cy, r_out, r_in, color, alpha=1.0):
        y0 = int(math.floor((cy - r_out) * SS))
        y1 = int(math.ceil((cy + r_out) * SS))
        for y in range(y0, y1 + 1):
            dy = (y + 0.5) / SS - cy
            if abs(dy) >= r_out:
                continue
            dxo = math.sqrt(r_out * r_out - dy * dy)
            if abs(dy) < r_in:
                dxi = math.sqrt(r_in * r_in - dy * dy)
                self._span(y, int(math.floor((cx - dxo) * SS)),
                           int(math.ceil((cx - dxi) * SS)) - 1, color, alpha)
                self._span(y, int(math.floor((cx + dxi) * SS)),
                           int(math.ceil((cx + dxo) * SS)) - 1, color, alpha)
            else:
                self._span(y, int(math.floor((cx - dxo) * SS)),
                           int(math.ceil((cx + dxo) * SS)) - 1, color, alpha)

    def crescent(self, cx, cy, r, cut_cx, cut_cy, cut_r, color):
        """Disc with a second disc bitten out of it (the moon)."""
        y0 = int(math.floor((cy - r) * SS))
        y1 = int(math.ceil((cy + r) * SS))
        for y in range(y0, y1 + 1):
            yy = (y + 0.5) / SS
            dy = yy - cy
            if abs(dy) >= r:
                continue
            dx = math.sqrt(r * r - dy * dy)
            spans = [(cx - dx, cx + dx)]
            dyc = yy - cut_cy
            if abs(dyc) < cut_r:
                dxc = math.sqrt(cut_r * cut_r - dyc * dyc)
                lo, hi = cut_cx - dxc, cut_cx + dxc
                cut = []
                for a, b in spans:
                    if lo > a:
                        cut.append((a, min(b, lo)))
                    if hi < b:
                        cut.append((max(a, hi), b))
                spans = [(a, b) for a, b in cut if b > a]
            for a, b in spans:
                self._span(y, int(math.floor(a * SS)),
                           int(math.ceil(b * SS)) - 1, color)

    def polygon(self, pts, color, alpha=1.0):
        ys = [p[1] for p in pts]
        y0 = int(math.floor(min(ys) * SS))
        y1 = int(math.ceil(max(ys) * SS))
        n = len(pts)
        for y in range(y0, y1 + 1):
            yy = (y + 0.5) / SS
            nodes = []
            for i in range(n):
                x1, yy1 = pts[i]
                x2, yy2 = pts[(i + 1) % n]
                if (yy1 <= yy < yy2) or (yy2 <= yy < yy1):
                    nodes.append(x1 + (yy - yy1) * (x2 - x1) / (yy2 - yy1))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self._span(y, int(math.floor(nodes[i] * SS)),
                           int(math.ceil(nodes[i + 1] * SS)) - 1,
                           color, alpha)

    def rect(self, x0, y0, x1, y1, color, alpha=1.0):
        self.polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], color, alpha)

    def rounded_rect(self, x0, y0, x1, y1, r, color, alpha=1.0):
        pts = []
        for cx, cy, start in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                              (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
            for i in range(9):
                a = math.radians(start + i * 11.25)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.polygon(pts, color, alpha)

    def line(self, p, q, width, color, alpha=1.0):
        """One thick segment with round caps."""
        dx, dy = q[0] - p[0], q[1] - p[1]
        length = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / length * width / 2.0, dx / length * width / 2.0
        self.polygon([(p[0] + nx, p[1] + ny), (q[0] + nx, q[1] + ny),
                      (q[0] - nx, q[1] - ny), (p[0] - nx, p[1] - ny)],
                     color, alpha)
        self.circle(p[0], p[1], width / 2.0, color, alpha)
        self.circle(q[0], q[1], width / 2.0, color, alpha)

    def polyline(self, pts, width, color, alpha=1.0):
        for p, q in zip(pts, pts[1:]):
            self.line(p, q, width, color, alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color, rot=0.0, alpha=1.0):
        """Elliptical arc, angles in degrees, optionally rotated."""
        steps = max(8, int(abs(a1 - a0) / 3))
        cr, sr = math.cos(rot), math.sin(rot)
        pts = []
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            ex, ey = rx * math.cos(a), ry * math.sin(a)
            pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
        self.polyline(pts, width, color, alpha)
        return pts

    def sparkle(self, cx, cy, r, color, alpha=1.0):
        """Four-point retro star."""
        pts = []
        for i in range(8):
            a = math.radians(i * 45 - 90)
            rad = r if i % 2 == 0 else r * 0.22
            pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
        self.polygon(pts, color, alpha)


# ------------------------------------------------------------- lettering
# Hand-drawn stroke alphabet.  Each glyph is a list of polylines in a
# unit box: x 0..1 left to right, y 0..1 bottom to top.  Drawn with a
# thick round-capped stroke this reads as bold block lettering and
# stays crisp at any size -- and it is spelled by construction.

GLYPHS = {
    "A": [[(0, 0), (0.5, 1), (1, 0)], [(0.24, 0.38), (0.76, 0.38)]],
    "E": [[(1, 1), (0, 1), (0, 0), (1, 0)], [(0, 0.52), (0.74, 0.52)]],
    "F": [[(1, 1), (0, 1), (0, 0)], [(0, 0.54), (0.74, 0.54)]],
    "G": [[(0.96, 0.8), (0.72, 1), (0.3, 1), (0.05, 0.74), (0.05, 0.26),
           (0.3, 0), (0.74, 0), (0.96, 0.2), (0.96, 0.44), (0.56, 0.44)]],
    "H": [[(0, 0), (0, 1)], [(1, 0), (1, 1)], [(0, 0.5), (1, 0.5)]],
    "I": [[(0.5, 0), (0.5, 1)], [(0.08, 0), (0.92, 0)],
          [(0.08, 1), (0.92, 1)]],
    "N": [[(0, 0), (0, 1), (1, 0), (1, 1)]],
    "O": [[(0.26, 0), (0.74, 0), (1, 0.26), (1, 0.74), (0.74, 1),
           (0.26, 1), (0, 0.74), (0, 0.26), (0.26, 0)]],
    "P": [[(0, 0), (0, 1), (0.74, 1), (1, 0.82), (1, 0.62),
           (0.74, 0.44), (0, 0.44)]],
    "R": [[(0, 0), (0, 1), (0.74, 1), (1, 0.82), (1, 0.62),
           (0.74, 0.44), (0, 0.44)], [(0.54, 0.44), (1, 0)]],
    "S": [[(0.9, 0.86), (0.64, 1), (0.3, 1), (0.08, 0.8), (0.14, 0.58),
           (0.5, 0.48), (0.86, 0.38), (0.92, 0.18), (0.64, 0), (0.3, 0),
           (0.08, 0.14)]],
    "T": [[(0, 1), (1, 1)], [(0.5, 1), (0.5, 0)]],
    "0": [[(0.28, 0), (0.72, 0), (0.96, 0.28), (0.96, 0.72), (0.72, 1),
           (0.28, 1), (0.04, 0.72), (0.04, 0.28), (0.28, 0)]],
    "3": [[(0.14, 0.9), (0.5, 1), (0.86, 0.84), (0.8, 0.62),
           (0.44, 0.52), (0.82, 0.42), (0.86, 0.16), (0.5, 0),
           (0.14, 0.1)]],
}


def draw_glyph(cv, ch, place, gw, gh, stroke, color):
    """place(lx, ly) maps glyph-local coords (lx right, ly up, both
    centred on 0) to canvas coordinates."""
    if ch == ":":
        for ly in (-0.22, 0.22):
            x, y = place(0, ly * gh)
            cv.circle(x, y, stroke * 0.62, color)
        return
    for stroke_pts in GLYPHS[ch]:
        pts = [place((x - 0.5) * gw, (y - 0.5) * gh) for x, y in stroke_pts]
        cv.polyline(pts, stroke, color)


def curved_text(cv, text, radius, centre_deg, top, gw, gh, stroke, color):
    """Lettering along the patch band.  ``top`` text reads left to
    right over the top with letter tops pointing out; bottom text
    reads left to right under the bottom with tops pointing in."""
    advance = gw + gw * 0.34
    total = advance * len(text) - gw * 0.34
    span = math.degrees(total / radius)
    for i, ch in enumerate(text):
        if ch == " ":
            continue
        frac = (i * advance + gw / 2.0) / radius
        if top:
            theta = math.radians(centre_deg) - span / 2 * math.pi / 180 + frac
            radial = (math.cos(theta), math.sin(theta))
            tangent = (-math.sin(theta), math.cos(theta))
            up = radial
        else:
            theta = math.radians(centre_deg) + span / 2 * math.pi / 180 - frac
            radial = (math.cos(theta), math.sin(theta))
            tangent = (math.sin(theta), -math.cos(theta))
            up = (-radial[0], -radial[1])
        gx = CX + radius * radial[0]
        gy = CY + radius * radial[1]

        def place(lx, ly, gx=gx, gy=gy, tangent=tangent, up=up):
            return (gx + lx * tangent[0] + ly * up[0],
                    gy + lx * tangent[1] + ly * up[1])

        draw_glyph(cv, ch, place, gw, gh, stroke, color)


def straight_text(cv, text, cx, cy, gw, gh, stroke, color):
    advance = gw + gw * 0.34
    total = advance * len(text) - gw * 0.34
    for i, ch in enumerate(text):
        if ch == " ":
            continue
        gx = cx - total / 2 + i * advance + gw / 2

        def place(lx, ly, gx=gx):
            return (gx + lx, cy - ly)

        draw_glyph(cv, ch, place, gw, gh, stroke, color)


# ----------------------------------------------------------------- scene

def paint():
    cv = Canvas()
    rng = random.Random(300)  # 03:00 -- the operator's hour

    # Cloth outside the patch, with a faint woven dot grid.
    cv.fill_all(FABRIC)
    for gy in range(16, SIZE, 32):
        for gx in range(16 + (16 if (gy // 32) % 2 else 0), SIZE, 32):
            if math.hypot(gx - CX, gy - CY) > 492:
                cv.circle(gx, gy, 2.2, CREAM, alpha=0.10)

    # Patch body: amber rim, navy band, inner field.
    cv.circle(CX, CY, 484, INK)          # drop shadow edge
    cv.circle(CX, CY, 478, AMBER)        # outer rim
    cv.circle(CX, CY, 464, BAND)         # lettering band
    # Inner sky: vertical screen-print gradient.
    r_in = 386
    for y in range(int((CY - r_in) * SS), int((CY + r_in) * SS) + 1):
        yy = (y + 0.5) / SS
        dy = yy - CY
        if abs(dy) >= r_in:
            continue
        dx = math.sqrt(r_in * r_in - dy * dy)
        t = (yy - (CY - r_in)) / (2 * r_in)
        color = tuple(int(SKY_TOP[i] + (SKY_BOT[i] - SKY_TOP[i]) * t)
                      for i in range(3))
        cv._span(y, int(math.floor((CX - dx) * SS)),
                 int(math.ceil((CX + dx) * SS)) - 1, color)

    # Sunburst rays behind the emblem (mid-century screen print).
    for i in range(24):
        if i % 2:
            continue
        a0 = math.radians(i * 15)
        a1 = math.radians(i * 15 + 7.5)
        cv.polygon([(CX, 470),
                    (CX + 400 * math.cos(a0), 470 + 400 * math.sin(a0)),
                    (CX + 400 * math.cos(a1), 470 + 400 * math.sin(a1))],
                   CREAM, alpha=0.055)

    # Stars in the inner field.
    for _ in range(90):
        a = rng.uniform(0, 2 * math.pi)
        rr = 372 * math.sqrt(rng.uniform(0.04, 1.0))
        x, y = CX + rr * math.cos(a), CY + rr * math.sin(a)
        if math.hypot(x - CX, y - 455) < 272:
            continue  # keep the moon disc clean
        cv.circle(x, y, rng.uniform(1.6, 3.4), CREAM,
                  alpha=rng.uniform(0.45, 0.95))
    for x, y, r in ((238, 300, 17), (792, 262, 14), (828, 470, 12),
                    (206, 520, 12), (700, 196, 11), (322, 196, 11)):
        cv.sparkle(x, y, r, CREAM, alpha=0.95)

    # Small ringed planet, upper left.
    cv.circle(248, 282, 27, TEAL)
    cv.circle(239, 273, 8, CREAM, alpha=0.35)
    cv.arc(248, 282, 46, 13, 8, 172, 6, AMBER, rot=math.radians(-16))

    # The big amber crescent moon behind the operator.
    # Orange offset crescent first, as a rim light behind the amber.
    cv.crescent(CX - 7, 455, 262, 605, 388, 228, ORANGE)
    cv.crescent(CX, 455, 262, 612, 388, 228, AMBER)
    # Craters on the lit limb.
    for x, y, r in ((300, 420, 17), (330, 540, 13), (282, 330, 11),
                    (420, 672, 12)):
        cv.circle(x, y, r, ORANGE, alpha=0.55)

    # Orbit ring behind the operator, with its satellite.
    rot = math.radians(-17)
    cv.arc(CX, 478, 362, 118, 0, 360, 9, CREAM, rot=rot, alpha=0.9)
    # satellite riding the ring at upper right
    a = math.radians(-38)
    ex, ey = 362 * math.cos(a), 118 * math.sin(a)
    sx = CX + ex * math.cos(rot) - ey * math.sin(rot)
    sy = 478 + ex * math.sin(rot) + ey * math.cos(rot)
    cv.polygon([(sx - 44, sy - 9), (sx - 14, sy - 16), (sx - 14, sy + 2),
                (sx - 44, sy + 9)], TEAL)                    # left panel
    cv.polygon([(sx + 14, sy - 16), (sx + 44, sy - 9), (sx + 44, sy + 9),
                (sx + 14, sy + 2)], TEAL)                    # right panel
    cv.rounded_rect(sx - 15, sy - 15, sx + 15, sy + 15, 6, CREAM)
    cv.circle(sx, sy, 6, ORANGE)

    # Horizon grid lines low in the field.
    for i, yy in enumerate(range(742, 880, 26)):
        cv.line((150, yy), (874, yy), 3, TEAL, alpha=0.35)

    # ---- the operator -------------------------------------------------
    # Jacket / shoulders.
    cv.polygon([(344, 782), (388, 622), (636, 622), (680, 782)], INK)
    cv.polygon([(356, 782), (396, 634), (628, 634), (668, 782)], TEAL)
    cv.polygon([(452, 634), (512, 712), (572, 634), (540, 634),
                (512, 676), (484, 634)], CREAM)              # collar V
    cv.line((392, 668), (448, 668), 13, ORANGE)              # shoulder bars
    cv.line((576, 668), (632, 668), 13, ORANGE)
    # Chest badge on the left breast: amber disc, navy crescent.
    cv.circle(416, 706, 23, AMBER)
    cv.crescent(416, 706, 15, 423, 701, 12, INK)
    cv.sparkle(608, 706, 17, CREAM)
    cv.rect(486, 592, 538, 640, TEAL_DARK)                   # neck

    # Head: cream shell, navy face screen.
    cv.rounded_rect(352, 290, 672, 592, 78, INK)
    cv.rounded_rect(362, 300, 662, 582, 70, CREAM)
    cv.rounded_rect(394, 346, 630, 536, 54, INK)
    # Face: glowing eyes, waveform mouth, cheeks.
    for ex in (460, 564):
        cv.circle(ex, 438, 34, AMBER, alpha=0.28)            # glow
        cv.circle(ex, 438, 25, AMBER)
        cv.circle(ex - 8, 430, 8, CREAM)
    for i, h in enumerate((20, 38, 54, 38, 20)):             # voice bars
        bx = 452 + i * 30
        cv.rounded_rect(bx - 8, 502 - h / 2, bx + 8, 502 + h / 2, 8, AMBER)
    cv.circle(424, 492, 15, PINK, alpha=0.75)
    cv.circle(600, 492, 15, PINK, alpha=0.75)
    # Brow line / forehead lamp.
    cv.line((452, 392), (572, 392), 9, TEAL)
    cv.circle(CX, 392, 11, ORANGE)

    # Headset: band over the shell, ear cups, mic boom.
    cv.arc(CX, 452, 178, 196, 180, 360, 30, ORANGE)
    cv.arc(CX, 452, 178, 196, 180, 360, 10, AMBER)
    for ex in (352, 672):
        cv.rounded_rect(ex - 27, 412, ex + 27, 532, 24, INK)
        cv.rounded_rect(ex - 20, 420, ex + 20, 524, 18, ORANGE)
        cv.circle(ex, 472, 13, CREAM)
        cv.circle(ex, 472, 6, INK)
    # Mic boom from the right cup to the mouth.
    boom = [(672, 518), (668, 562), (632, 582), (596, 568)]
    cv.polyline(boom, 15, INK)
    cv.polyline(boom, 8, CREAM)
    cv.circle(590, 565, 17, INK)
    cv.circle(590, 565, 12, AMBER)

    # Antenna with a star on top.
    cv.line((CX, 306), (CX, 238), 13, INK)
    cv.sparkle(CX, 214, 36, AMBER)
    cv.circle(CX, 214, 9, ORANGE)

    # Front sweep of the orbit ring, crossing the jacket.
    cv.arc(CX, 478, 362, 118, 18, 162, 9, CREAM, rot=rot, alpha=0.95)
    cv.circle(196, 560, 10, AMBER)                           # ring bead

    # ---- console -------------------------------------------------------
    cv.polygon([(322, 856), (702, 856), (664, 748), (360, 748)], INK)
    cv.polygon([(334, 846), (690, 846), (656, 758), (368, 758)], BAND)
    cv.line((368, 758), (656, 758), 7, AMBER)
    # Screen with the night waveform.
    cv.rounded_rect(424, 772, 600, 828, 12, INK)
    wave = [(438, 800), (462, 800), (474, 782), (488, 816), (500, 800),
            (528, 800), (540, 788), (552, 810), (564, 800), (586, 800)]
    cv.polyline(wave, 7, TEAL)
    cv.polyline(wave, 3, CREAM)
    # Buttons and the 03:00 clock.
    for i, c in enumerate((ORANGE, AMBER, TEAL)):
        cv.circle(388 + i * 4, 786 + i * 22, 10, c)
        cv.circle(636 - i * 4, 786 + i * 22, 10, c)
    # Clock on the console brow, clear of the screen.
    cv.rounded_rect(452, 716, 572, 752, 10, INK)
    straight_text(cv, "03:00", CX, 734, 17, 24, 5.5, AMBER)

    # ---- band, stitching, lettering (painted last, clips the scene) ---
    cv.annulus(CX, CY, 478, 464, AMBER)
    cv.annulus(CX, CY, 464, r_in, BAND)
    cv.annulus(CX, CY, r_in + 7, r_in, AMBER)                # inner pinstripe
    # Stitched dashes just inside both edges of the band.
    for radius in (459, 392):
        for i in range(60):
            a0 = i * 6
            cv.arc(CX, CY, radius, radius, a0, a0 + 3.2, 5, CREAM,
                   alpha=0.85)
    curved_text(cv, "NIGHT SHIFT", 426, -90, True, 39, 53, 10.5, CREAM)
    curved_text(cv, "OPERATOR", 426, 90, False, 39, 53, 10.5, CREAM)
    cv.sparkle(86, CY, 24, AMBER)                            # separators
    cv.sparkle(938, CY, 24, AMBER)
    cv.circle(86, CY, 6, ORANGE)
    cv.circle(938, CY, 6, ORANGE)

    return cv


# ------------------------------------------------------------------- png

def downsample(cv):
    """Box-average the 2x canvas to SIZE x SIZE RGB rows."""
    out = []
    for y in range(SIZE):
        top = cv.rows[2 * y]
        bot = cv.rows[2 * y + 1]
        row = bytearray(SIZE * 3)
        for x in range(SIZE):
            i = x * 6
            j = x * 3
            row[j] = (top[i] + top[i + 3] + bot[i] + bot[i + 3] + 2) >> 2
            row[j + 1] = (top[i + 1] + top[i + 4] + bot[i + 1]
                          + bot[i + 4] + 2) >> 2
            row[j + 2] = (top[i + 2] + top[i + 5] + bot[i + 2]
                          + bot[i + 5] + 2) >> 2
        out.append(bytes(row))
    return out


def encode_png(rows):
    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))

    raw = b"".join(b"\x00" + row for row in rows)
    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    png = encode_png(downsample(paint()))
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    out = os.path.join(out_dir, "entry.png")
    try:
        os.makedirs(out_dir, exist_ok=True)
        with open(out, "wb") as fh:
            fh.write(png)
    except OSError:
        out = os.path.join(os.getcwd(), "entry.png")
        with open(out, "wb") as fh:
            fh.write(png)
    print(out)


if __name__ == "__main__":
    main()
