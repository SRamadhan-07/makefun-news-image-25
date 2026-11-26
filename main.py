#!/usr/bin/env python3
"""THE WORLD IN ONE DAY - 25 November 2026.

A one-page newspaper front page that sums up the world news of
Wednesday 25 November 2026 in a single 1024x1024 image.

The program reads four photographic panels held in assets/, composites
them onto a broadsheet-style page and draws every letter itself with a
hand-built stroke font, so no text in the image can be garbled.  The
page is rendered at twice size and reduced, then stored as a
256-colour indexed PNG at /output/entry.png (or
$MAKEFUN_OUTPUT_DIR/entry.png).  Standard library only, no network,
and the output is byte-for-byte identical on every run.
"""

import os
import struct
import sys
import zlib

# ---------------------------------------------------------------- PNG read

def read_png(path):
    """Decode a PNG file to (width, height, rgb_bytes)."""
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG: %s" % path)
    pos = 8
    idat = bytearray()
    palette = None
    trns = None
    header = None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            header = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"PLTE":
            palette = chunk
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break
    width, height, depth, colour, _comp, _filt, interlace = header
    if depth != 8 or interlace != 0:
        raise ValueError("unsupported PNG encoding in %s" % path)
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    out = bytearray(height * stride)
    prev = bytearray(stride)
    src = 0
    for y in range(height):
        ftype = raw[src]
        src += 1
        line = bytearray(raw[src:src + stride])
        src += stride
        if ftype == 1:      # Sub
            for i in range(channels, stride):
                line[i] = (line[i] + line[i - channels]) & 0xFF
        elif ftype == 2:    # Up
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:    # Average
            for i in range(stride):
                left = line[i - channels] if i >= channels else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:    # Paeth
            for i in range(stride):
                a = line[i - channels] if i >= channels else 0
                b = prev[i]
                c = prev[i - channels] if i >= channels else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pred = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pred) & 0xFF
        out[y * stride:(y + 1) * stride] = line
        prev = line
    if colour == 2 and channels == 3:
        return width, height, bytes(out)
    rgb = bytearray(width * height * 3)
    if colour == 3:
        for i in range(width * height):
            idx = out[i] * 3
            rgb[i * 3:i * 3 + 3] = palette[idx:idx + 3]
    elif colour == 6:
        for i in range(width * height):
            rgb[i * 3:i * 3 + 3] = out[i * 4:i * 4 + 3]
    elif colour == 0:
        for i in range(width * height):
            rgb[i * 3] = rgb[i * 3 + 1] = rgb[i * 3 + 2] = out[i]
    elif colour == 4:
        for i in range(width * height):
            rgb[i * 3] = rgb[i * 3 + 1] = rgb[i * 3 + 2] = out[i * 2]
    return width, height, bytes(rgb)


# ------------------------------------------------------------- resampling

def shrink(rgb, sw, sh, dw, dh):
    """Area-average downscale of an RGB buffer from (sw, sh) to (dw, dh)."""
    out = bytearray(dw * dh * 3)
    xscale = sw / dw
    yscale = sh / dh
    for dy in range(dh):
        y0 = dy * yscale
        y1 = y0 + yscale
        sy0 = int(y0)
        sy1 = min(sh, int(y1) + (1 if y1 > int(y1) else 0))
        for dx in range(dw):
            x0 = dx * xscale
            x1 = x0 + xscale
            sx0 = int(x0)
            sx1 = min(sw, int(x1) + (1 if x1 > int(x1) else 0))
            r = g = b = 0.0
            wsum = 0.0
            for sy in range(sy0, sy1):
                wy = min(y1, sy + 1) - max(y0, sy)
                if wy <= 0:
                    continue
                base = sy * sw * 3
                for sx in range(sx0, sx1):
                    wx = min(x1, sx + 1) - max(x0, sx)
                    if wx <= 0:
                        continue
                    wgt = wx * wy
                    off = base + sx * 3
                    r += rgb[off] * wgt
                    g += rgb[off + 1] * wgt
                    b += rgb[off + 2] * wgt
                    wsum += wgt
            doff = (dy * dw + dx) * 3
            out[doff] = int(r / wsum + 0.5)
            out[doff + 1] = int(g / wsum + 0.5)
            out[doff + 2] = int(b / wsum + 0.5)
    return bytes(out)


# ---------------------------------------------------------------- canvas

SS = 2                      # supersample factor
PAGE = 1024                 # final page size in pixels
CW = PAGE * SS              # canvas size while drawing

PAPER = (247, 243, 232)
INK = (18, 20, 24)
RED = (178, 32, 24)
BAND = (16, 16, 20)
GOLD = (224, 164, 88)
FAINT = (105, 100, 92)


class Canvas:
    def __init__(self):
        self.px = bytearray(PAPER * (CW * CW))

    def fill_rect(self, x, y, w, h, colour):
        x0, y0 = int(x * SS), int(y * SS)
        x1, y1 = int((x + w) * SS), int((y + h) * SS)
        row = bytes(colour) * (x1 - x0)
        for yy in range(y0, y1):
            off = (yy * CW + x0) * 3
            self.px[off:off + len(row)] = row

    def frame(self, x, y, w, h, colour, thick=1.6):
        self.fill_rect(x, y, w, thick, colour)
        self.fill_rect(x, y + h - thick, w, thick, colour)
        self.fill_rect(x, y, thick, h, colour)
        self.fill_rect(x + w - thick, y, thick, h, colour)

    def photo(self, rgb, sw, sh, x, y, w, h):
        """Paste a photograph, area-averaged to the (supersampled) box."""
        dw, dh = int(w * SS), int(h * SS)
        small = shrink(rgb, sw, sh, dw, dh)
        x0, y0 = int(x * SS), int(y * SS)
        rowbytes = dw * 3
        for yy in range(dh):
            off = ((y0 + yy) * CW + x0) * 3
            self.px[off:off + rowbytes] = small[yy * rowbytes:(yy + 1) * rowbytes]

    def stamp(self, cx, cy, radius, colour):
        """Blend a soft round brush mark centred at (cx, cy) canvas px."""
        r = radius
        x0 = max(0, int(cx - r - 1))
        x1 = min(CW - 1, int(cx + r + 1))
        y0 = max(0, int(cy - r - 1))
        y1 = min(CW - 1, int(cy + r + 1))
        cr, cg, cb = colour
        for yy in range(y0, y1 + 1):
            for xx in range(x0, x1 + 1):
                d2 = (xx - cx) * (xx - cx) + (yy - cy) * (yy - cy)
                if d2 >= r * r:
                    continue
                cov = 1.0 - (d2 ** 0.5) / r
                if cov > 1.0:
                    cov = 1.0
                off = (yy * CW + xx) * 3
                keep = 1.0 - cov
                self.px[off] = int(self.px[off] * keep + cr * cov + 0.5)
                self.px[off + 1] = int(self.px[off + 1] * keep + cg * cov + 0.5)
                self.px[off + 2] = int(self.px[off + 2] * keep + cb * cov + 0.5)

    def reduce(self):
        """Box-average the supersampled canvas down to PAGE x PAGE RGB."""
        return shrink(bytes(self.px), CW, CW, PAGE, PAGE)


# ------------------------------------------------------------ stroke font
# Glyphs are polylines on a 6-wide, 9-tall grid (y grows downward, the
# baseline is y=9 and the cap top is y=0).  Curves are short polylines.

GLYPHS = {
    "A": [[(0, 9), (3, 0), (6, 9)], [(1.3, 6.3), (4.7, 6.3)]],
    "B": [[(0, 0), (0, 9)],
          [(0, 0), (3.6, 0), (5.3, 1.1), (5.3, 3.3), (3.6, 4.4), (0, 4.4)],
          [(3.6, 4.4), (5.5, 5.6), (5.5, 7.9), (3.6, 9), (0, 9)]],
    "C": [[(5.8, 2.0), (4.6, 0.6), (2.8, 0), (1.2, 0.8), (0.2, 3.0),
           (0.2, 6.0), (1.2, 8.2), (2.8, 9), (4.6, 8.4), (5.8, 7.0)]],
    "D": [[(0, 0), (0, 9)],
          [(0, 0), (3.4, 0), (5.6, 2.2), (5.6, 6.8), (3.4, 9), (0, 9)]],
    "E": [[(5.8, 0), (0, 0), (0, 9), (5.8, 9)], [(0, 4.5), (4.8, 4.5)]],
    "F": [[(5.8, 0), (0, 0), (0, 9)], [(0, 4.5), (4.6, 4.5)]],
    "G": [[(5.8, 2.0), (4.6, 0.6), (2.8, 0), (1.2, 0.8), (0.2, 3.0),
           (0.2, 6.0), (1.2, 8.2), (2.8, 9), (4.8, 8.6), (6, 7.4),
           (6, 5.4), (3.6, 5.4)]],
    "H": [[(0, 0), (0, 9)], [(6, 0), (6, 9)], [(0, 4.5), (6, 4.5)]],
    "I": [[(3, 0), (3, 9)], [(1, 0), (5, 0)], [(1, 9), (5, 9)]],
    "J": [[(3.4, 0), (5.6, 0), (5.6, 6.4), (4.6, 8.4), (2.8, 9),
           (1.2, 8.2), (0.4, 6.8)]],
    "K": [[(0, 0), (0, 9)], [(5.8, 0), (0.4, 4.8)], [(2.0, 3.8), (6, 9)]],
    "L": [[(0, 0), (0, 9), (5.8, 9)]],
    "M": [[(0, 9), (0, 0), (3, 5.5), (6, 0), (6, 9)]],
    "N": [[(0, 9), (0, 0), (6, 9), (6, 0)]],
    "O": [[(3, 0), (5, 0.8), (6, 3.0), (6, 6.0), (5, 8.2), (3, 9),
           (1, 8.2), (0, 6.0), (0, 3.0), (1, 0.8), (3, 0)]],
    "P": [[(0, 9), (0, 0), (3.8, 0), (5.6, 2.2), (3.8, 4.6), (0, 4.6)]],
    "Q": [[(3, 0), (5, 0.8), (6, 3.0), (6, 6.0), (5, 8.2), (3, 9),
           (1, 8.2), (0, 6.0), (0, 3.0), (1, 0.8), (3, 0)],
          [(4.0, 6.4), (6.2, 9.4)]],
    "R": [[(0, 9), (0, 0), (3.8, 0), (5.6, 2.2), (3.8, 4.6), (0, 4.6)],
          [(3.4, 4.6), (6, 9)]],
    "S": [[(5.6, 1.4), (4.4, 0.3), (2.6, 0), (1.0, 0.9), (0.6, 2.4),
           (1.4, 3.8), (4.2, 5.2), (5.4, 6.4), (5.2, 8.0), (3.8, 9),
           (1.8, 8.8), (0.4, 7.6)]],
    "T": [[(0, 0), (6, 0)], [(3, 0), (3, 9)]],
    "U": [[(0, 0), (0, 6.2), (1.0, 8.2), (3, 9), (5, 8.2), (6, 6.2),
           (6, 0)]],
    "V": [[(0, 0), (3, 9), (6, 0)]],
    "W": [[(0, 0), (1.4, 9), (3, 4.5), (4.6, 9), (6, 0)]],
    "X": [[(0, 0), (6, 9)], [(6, 0), (0, 9)]],
    "Y": [[(0, 0), (3, 4.2)], [(6, 0), (3, 4.2), (3, 9)]],
    "Z": [[(0, 0), (6, 0), (0, 9), (6, 9)]],
    "0": [[(3, 0), (4.8, 0.8), (5.6, 3.0), (5.6, 6.0), (4.8, 8.2),
           (3, 9), (1.2, 8.2), (0.4, 6.0), (0.4, 3.0), (1.2, 0.8), (3, 0)]],
    "1": [[(1.6, 1.8), (3.2, 0.2), (3.2, 9)], [(1.2, 9), (5, 9)]],
    "2": [[(0.6, 1.8), (1.4, 0.5), (3.4, 0), (5.2, 1.2), (5.4, 3.0),
           (4.4, 4.8), (0.4, 9), (5.8, 9)]],
    "3": [[(0.6, 1.4), (2.0, 0.2), (4.0, 0.4), (5.2, 1.8), (4.6, 3.6),
           (3.0, 4.4)],
          [(3.0, 4.4), (4.8, 5.0), (5.6, 6.8), (4.6, 8.6), (2.4, 9),
           (0.6, 7.8)]],
    "4": [[(4.6, 9), (4.6, 0), (0.4, 6.4), (6, 6.4)]],
    "5": [[(5.6, 0), (1.0, 0), (0.8, 4.2)],
          [(0.8, 4.2), (3.4, 3.8), (5.2, 5.2), (5.4, 7.2), (4.2, 8.8),
           (2.0, 9), (0.4, 7.9)]],
    "6": [[(5.4, 1.6), (3.8, 0.4), (1.8, 1.4), (0.6, 4.6), (0.8, 7.4),
           (2.2, 8.9), (4.0, 8.8), (5.4, 7.4), (5.2, 5.6), (3.8, 4.6),
           (1.6, 5.2)]],
    "7": [[(0.4, 0), (5.8, 0), (2.8, 9)]],
    "8": [[(3, 0), (4.6, 0.6), (5.0, 2.0), (4.4, 3.6), (3, 4.2),
           (1.6, 3.6), (1.0, 2.0), (1.4, 0.6), (3, 0)],
          [(3, 4.2), (5.0, 4.8), (5.6, 6.6), (4.6, 8.6), (3, 9),
           (1.4, 8.6), (0.4, 6.6), (1.0, 4.8), (3, 4.2)]],
    "9": [[(0.6, 7.4), (2.2, 8.6), (4.2, 7.6), (5.4, 4.4), (5.2, 1.6),
           (3.8, 0.1), (2.0, 0.2), (0.6, 1.6), (0.8, 3.4), (2.2, 4.4),
           (4.4, 3.8)]],
    " ": [],
    ".": [[(3, 8.3), (3, 8.9)]],
    ",": [[(3, 8.3), (3, 8.9)], [(3.2, 8.6), (2.6, 9.8)]],
    "'": [[(3.1, 0), (2.7, 2.2)]],
    "-": [[(1.0, 4.5), (5.0, 4.5)]],
    ":": [[(3, 2.3), (3, 2.9)], [(3, 6.5), (3, 7.1)]],
    ";": [[(3, 2.3), (3, 2.9)], [(3.2, 6.6), (2.6, 8.6)]],
    "/": [[(1.0, 9), (5.4, 0)]],
    "(": [[(4.6, 0.4), (2.4, 2.4), (2.4, 6.6), (4.6, 8.6)]],
    ")": [[(1.4, 0.4), (3.6, 2.4), (3.6, 6.6), (1.4, 8.6)]],
    "$": [[(5.6, 1.4), (4.4, 0.3), (2.6, 0), (1.0, 0.9), (0.6, 2.4),
           (1.4, 3.8), (4.2, 5.2), (5.4, 6.4), (5.2, 8.0), (3.8, 9),
           (1.8, 8.8), (0.4, 7.6)],
          [(3, -0.6), (3, 9.6)]],
    "%": [[(0.6, 9), (5.4, 0)],
          [(1.5, 0.6), (2.5, 1.1), (2.2, 2.4), (1.2, 2.0), (1.5, 0.6)],
          [(4.5, 6.6), (5.5, 7.1), (5.2, 8.4), (4.2, 8.0), (4.5, 6.6)]],
    "+": [[(3, 1.8), (3, 7.2)], [(0.6, 4.5), (5.4, 4.5)]],
    "!": [[(3, 0), (3, 6.0)], [(3, 8.3), (3, 8.9)]],
    "?": [[(0.8, 1.6), (2.0, 0.2), (4.2, 0.2), (5.4, 1.6), (4.8, 3.6),
           (3.0, 4.8), (3.0, 6.2)], [(3, 8.3), (3, 8.9)]],
    '"': [[(1.9, 0), (1.6, 2.0)], [(4.5, 0), (4.2, 2.0)]],
}

ADVANCE = 7.6       # glyph advance in grid units (6 wide + 1.6 spacing)


def text_width(text, size):
    """Width in final pixels of a line at cap-height `size`."""
    return len(text) * ADVANCE * size / 9.0


def draw_text(cv, x, y, text, size, colour, align="left", weight=0.16):
    """Draw one line of text; (x, y) is the cap-top line position.

    `size` is the cap height in final pixels; `weight` is the stroke
    thickness as a fraction of the cap height.
    """
    text = text.upper()
    width = text_width(text, size)
    if align == "center":
        x = x - width / 2.0
    elif align == "right":
        x = x - width
    unit = size * SS / 9.0
    radius = max(0.75, size * weight * SS / 2.0)
    ox = x * SS
    oy = y * SS
    for ch in text:
        strokes = GLYPHS.get(ch)
        if strokes:
            for stroke in strokes:
                for i in range(len(stroke) - 1):
                    x0, y0 = stroke[i]
                    x1, y1 = stroke[i + 1]
                    steps = max(2, int(max(abs(x1 - x0), abs(y1 - y0)) * unit / (radius * 0.55)) + 1)
                    for s in range(steps + 1):
                        t = s / steps
                        cv.stamp(ox + (x0 + (x1 - x0) * t) * unit,
                                 oy + (y0 + (y1 - y0) * t) * unit,
                                 radius, colour)
        ox += ADVANCE * unit
    return width


# ------------------------------------------------------- palette and PNG

BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))


def build_palette(rgb, npix):
    """Median-cut palette of at most 256 colours from an RGB buffer."""
    hist = [0] * 32768
    for i in range(0, npix * 3, 3):
        hist[((rgb[i] >> 3) << 10) | ((rgb[i + 1] >> 3) << 5) | (rgb[i + 2] >> 3)] += 1
    present = [b for b in range(32768) if hist[b]]
    boxes = [present]
    sums = [sum(hist[b] for b in present)]
    while len(boxes) < 256:
        best = -1
        bestscore = -1
        for bi, box in enumerate(boxes):
            if len(box) < 2:
                continue
            lo = [32, 32, 32]
            hi = [-1, -1, -1]
            for b in box:
                for c in range(3):
                    v = (b >> (10 - 5 * c)) & 31
                    if v < lo[c]:
                        lo[c] = v
                    if v > hi[c]:
                        hi[c] = v
            score = sums[bi] * max(hi[c] - lo[c] for c in range(3))
            if score > bestscore:
                bestscore = score
                best = bi
        if best < 0:
            break
        box = boxes.pop(best)
        total = sums.pop(best)
        lo = [32, 32, 32]
        hi = [-1, -1, -1]
        for b in box:
            for c in range(3):
                v = (b >> (10 - 5 * c)) & 31
                if v < lo[c]:
                    lo[c] = v
                if v > hi[c]:
                    hi[c] = v
        chan = 0
        for c in range(3):
            if hi[c] - lo[c] > hi[chan] - lo[chan]:
                chan = c
        shift = 10 - 5 * chan
        box.sort(key=lambda b: ((b >> shift) & 31, b))
        acc = 0
        cut = 0
        half = total / 2.0
        for i, b in enumerate(box):
            acc += hist[b]
            if acc >= half:
                cut = i
                break
        cut = max(0, min(len(box) - 2, cut))
        left, right = box[:cut + 1], box[cut + 1:]
        boxes.append(left)
        boxes.append(right)
        sums.append(sum(hist[b] for b in left))
        sums.append(sum(hist[b] for b in right))
    palette = []
    for box in boxes:
        total = sum(hist[b] for b in box)
        r = g = bl = 0.0
        for b in box:
            wgt = hist[b]
            r += (((b >> 10) & 31) * 8 + 4) * wgt
            g += (((b >> 5) & 31) * 8 + 4) * wgt
            bl += ((b & 31) * 8 + 4) * wgt
        palette.append((int(r / total + 0.5), int(g / total + 0.5),
                        int(bl / total + 0.5)))
    lut = [0] * 32768
    for b in range(32768):
        if not hist[b]:
            continue
        cr, cg, cb = ((b >> 10) & 31) * 8 + 4, ((b >> 5) & 31) * 8 + 4, (b & 31) * 8 + 4
        besti, bestd = 0, None
        for i, (pr, pg, pb) in enumerate(palette):
            d = (pr - cr) * (pr - cr) + (pg - cg) * (pg - cg) + (pb - cb) * (pb - cb)
            if bestd is None or d < bestd:
                bestd, besti = d, i
        lut[b] = besti
    return palette, lut, hist


def quantise(rgb, width, height, palette, lut, hist):
    """Map RGB pixels to palette indices with ordered Bayer dithering."""
    out = bytearray(width * height)
    for y in range(height):
        brow = BAYER[y & 3]
        base = y * width
        for x in range(width):
            off = (base + x) * 3
            delta = brow[x & 3] - 7.5
            r = rgb[off] + delta
            g = rgb[off + 1] + delta
            bl = rgb[off + 2] + delta
            r = 0 if r < 0 else (255 if r > 255 else int(r))
            g = 0 if g < 0 else (255 if g > 255 else int(g))
            bl = 0 if bl < 0 else (255 if bl > 255 else int(bl))
            bucket = ((r >> 3) << 10) | ((g >> 3) << 5) | (bl >> 3)
            if hist[bucket]:
                out[base + x] = lut[bucket]
            else:
                besti, bestd = 0, None
                for i, (pr, pg, pb) in enumerate(palette):
                    d = (pr - r) * (pr - r) + (pg - g) * (pg - g) + (pb - bl) * (pb - bl)
                    if bestd is None or d < bestd:
                        bestd, besti = d, i
                out[base + x] = besti
    return out


def write_png(path, width, height, palette, indices):
    def chunk(ctype, payload):
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    plte = bytearray()
    for r, g, b in palette:
        plte += bytes((r, g, b))
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += indices[y * width:(y + 1) * width]
    blob = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"PLTE", bytes(plte)) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 6)) +
            chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(blob)
    return len(blob)


# ---------------------------------------------------------------- layout

MARGIN = 30
RIGHT = PAGE - MARGIN


def build_page(assets):
    cv = Canvas()

    # Masthead
    draw_text(cv, PAGE / 2, 16, "THE WORLD IN ONE DAY", 42, INK,
              align="center", weight=0.17)
    draw_text(cv, PAGE / 2, 68, "THE DAY'S WORLD NEWS IN ONE PICTURE", 12,
              FAINT, align="center", weight=0.18)
    cv.fill_rect(MARGIN, 88, RIGHT - MARGIN, 3, INK)
    cv.fill_rect(MARGIN, 95, RIGHT - MARGIN, 1.2, INK)

    # Date band
    cv.fill_rect(MARGIN, 104, RIGHT - MARGIN, 36, RED)
    draw_text(cv, PAGE / 2, 112, "WEDNESDAY, 25 NOVEMBER 2026", 20,
              PAPER, align="center", weight=0.17)

    # Hero photograph and story
    w, h, rgb = assets["fire"]
    cv.photo(rgb, w, h, MARGIN, 150, RIGHT - MARGIN, 250)
    cv.frame(MARGIN, 150, RIGHT - MARGIN, 250, INK)
    draw_text(cv, MARGIN, 412, "INDONESIA - CIKANDE, BANTEN", 13.5, RED,
              weight=0.2)
    for i, line in enumerate(("FACTORY FIRE:", "FIRST VICTIM NAMED,",
                              "30 STILL MISSING")):
        draw_text(cv, MARGIN, 434 + i * 42, line, 36, INK, weight=0.165)
    draw_text(cv, MARGIN, 566,
              "POLICE NAME MUHAMMAD MA'RUPIN, 31, FIRST OF 26 VICTIMS RECOVERED;",
              13.5, INK, weight=0.17)
    draw_text(cv, MARGIN, 584,
              "DNA RESULTS FOR THE REST DUE IN 3-4 DAYS; NEGLIGENCE INVESTIGATION OPEN.",
              13.5, INK, weight=0.17)
    cv.fill_rect(MARGIN, 618, RIGHT - MARGIN, 1.6, INK)

    # Three grid stories
    columns = (("gavel", "UNITED STATES - TECH TRIAL",
                ("HUAWEI GUILTY ON", "10 OF 12 COUNTS"),
                ("CONVICTS ON TRADE-SECRET THEFT,",
                 "FRAUD, IRAN SANCTIONS; NO RICO")),
               ("rocket", "SPACE - SHENZHOU-24, CHINA",
                ("FIRST FOREIGN", "ASTRONAUT TO TIANGONG"),
                ("PAKISTAN'S ALI LAUNCHES FROM",
                 "JIUQUAN ABOARD LONG MARCH-2F")),
               ("siege", "COLOMBIA - CARTAGENA",
                ("GUNMEN HOLD 20 HOSTAGE", "IN SUPERMARKET SIEGE"),
                ("FAILED CASH-TRUCK RAID ENDS IN",
                 "STORE STANDOFF; 10 FREED")))
    colw = (RIGHT - MARGIN - 38) / 3.0
    for i, (key, kicker, headline, sub) in enumerate(columns):
        x = MARGIN + i * (colw + 19)
        w, h, rgb = assets[key]
        cv.photo(rgb, w, h, x, 630, colw, 120)
        cv.frame(x, 630, colw, 120, INK)
        draw_text(cv, x, 758, kicker, 11, RED, weight=0.2)
        for j, line in enumerate(headline):
            draw_text(cv, x, 774 + j * 21, line, 16.5, INK, weight=0.17)
        for j, line in enumerate(sub):
            draw_text(cv, x, 822 + j * 15, line, 11, INK, weight=0.17)

    # Briefing band
    cv.fill_rect(MARGIN, 852, RIGHT - MARGIN, 162, BAND)
    draw_text(cv, MARGIN + 14, 864, "ALSO ON 25 NOVEMBER", 13, PAPER,
              weight=0.18)
    cv.fill_rect(MARGIN + 14, 886, RIGHT - MARGIN - 28, 1.4, GOLD)
    items = (("UKRAINE", "ZAPORIZHZHIA FLATS STRIKE KILLS 2, INJURES DOZENS INCL. A BABY"),
             ("RUSSIA", "PUTIN VOWS 'INEVITABLE' REVENGE FOR UKRAINIAN SHIP STRIKES"),
             ("HORMUZ", "IRAN SAYS MORE TANKERS HIT MINES; US DENIES - CLAIM UNVERIFIED"),
             ("MARKETS", "BITCOIN BELOW $60K AS ETF OUTFLOWS HIT RECORD $4.7BN"),
             ("CONGO", "WHO EVACUATES EBOLA TEAM FROM HOSPITAL; DEATHS REACH 5,775"))
    for i, (tag, line) in enumerate(items):
        y = 898 + i * 20.5
        tagw = draw_text(cv, MARGIN + 14, y, tag, 12.5, GOLD, weight=0.19)
        draw_text(cv, MARGIN + 14 + tagw + 16, y, line, 12.5, PAPER,
                  weight=0.16)
    draw_text(cv, MARGIN + 14, 1000,
              "SOURCES: REUTERS - XINHUA - US JUSTICE DEPT. - SKY NEWS - KYIV INDEPENDENT - FINNHUB - WHO - BERITANASIONAL",
              9, (150, 146, 138), weight=0.18)
    return cv


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    assets = {}
    for name in ("fire", "gavel", "rocket", "siege"):
        assets[name] = read_png(os.path.join(here, "assets", name + ".png"))
    cv = build_page(assets)
    rgb = cv.reduce()
    palette, lut, hist = build_palette(rgb, PAGE * PAGE)
    indices = quantise(rgb, PAGE, PAGE, palette, lut, hist)
    outdir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(outdir, exist_ok=True)
    size = write_png(os.path.join(outdir, "entry.png"), PAGE, PAGE,
                     palette, indices)
    print("entry.png: %dx%d, %d bytes" % (PAGE, PAGE, size))
    return 0


if __name__ == "__main__":
    sys.exit(main())
