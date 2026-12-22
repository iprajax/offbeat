"""Picture layers for lyric videos and Shorts (Pillow + numpy; run through uv, never imported by the server).

  DYLD_LIBRARY_PATH=/opt/homebrew/lib uv run --python 3.12 --with pillow --with numpy python tools/share_render.py CMD spec.json ...

  fonts      spec.json              print the fonts picked per script and whether complex shaping (raqm) is on
  background spec.json out.png      the blurred, darkened cover, 12 % larger than the frame (ffmpeg pans across it)
  frames     spec.json              raw RGBA frames (W x H, spec.fps) of the overlay layer on stdout, from spec.start
                                    to spec.end: cover card, title, synced lyrics with a word-by-word wipe, spectrum
                                    bars, progress line. ffmpeg puts them over the panning background.
  still      spec.json T out.png    one finished picture at song time T (background + overlay), for checks/posters

The ffmpeg in this studio has no drawtext/libass, so all text is drawn here. Indic scripts need the raqm layout
engine (brew fribidi + harfbuzz; DYLD_LIBRARY_PATH=/opt/homebrew/lib lets the Pillow wheel find them); without it
Latin text still renders and Devanagari/Gurmukhi vowel signs may sit in the wrong place (reported by `fonts`).

spec: {size: [W, H], fps, start, end, layout: "16:9"|"9:16"|"1:1", style: "cover"|"minimal", title, artist,
       cover: png path or null, audio: mono WAV of start..end (for the bars) or null, duration (song),
       lines: [{t0, t1, text, words: [{w, t0, t1}]}] (song seconds), title_card: [t0, t1] or null,
       accent: "#ff7a59", progress: bool}
"""
import json, math, os, sys, wave

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

RAQM = features.check("raqm")
LAYOUT = ImageFont.Layout.RAQM if RAQM else ImageFont.Layout.BASIC
FONTS = {  # script -> [(path, index for bold, index for regular)]
    "latin": [("/System/Library/Fonts/Avenir Next.ttc", 0, 2), ("/System/Library/Fonts/Helvetica.ttc", 1, 0)],
    "devanagari": [("/System/Library/Fonts/Kohinoor.ttc", 3, 2), ("/System/Library/Fonts/Supplemental/ITFDevanagari.ttc", 1, 2)],
    "gurmukhi": [("/System/Library/Fonts/MuktaMahee.ttc", 6, 1), ("/System/Library/Fonts/Supplemental/Gurmukhi MN.ttc", 1, 0)],
    "arabic": [("/System/Library/Fonts/NotoNastaliq.ttc", 2, 0)],
    "any": [("/Library/Fonts/Arial Unicode.ttf", 0, 0)],
}
WHITE = (242, 239, 233)


def script_of(text):
    counts = {"devanagari": 0, "gurmukhi": 0, "arabic": 0, "latin": 0, "other": 0}
    for c in text:
        o = ord(c)
        if 0x0900 <= o <= 0x097F:
            counts["devanagari"] += 1
        elif 0x0A00 <= o <= 0x0A7F:
            counts["gurmukhi"] += 1
        elif 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F:
            counts["arabic"] += 1
        elif c.isalpha() and o < 0x0250:
            counts["latin"] += 1
        elif c.isalpha():
            counts["other"] += 1
    best = max(("devanagari", "gurmukhi", "arabic", "other"), key=lambda k: counts[k])
    if counts[best] == 0:
        return "latin"
    return "any" if best == "other" else best


_cache = {}


def font(text, px, bold=True):
    sc = script_of(text)
    key = (sc, int(px), bold)
    if key in _cache:
        return _cache[key]
    for path, ib, ir in FONTS[sc] + FONTS["latin"]:
        if os.path.exists(path):
            try:
                f = ImageFont.truetype(path, int(px), index=ib if bold else ir, layout_engine=LAYOUT)
                _cache[key] = f
                return f
            except OSError:
                continue
    f = ImageFont.load_default(int(px))
    _cache[key] = f
    return f


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


# ------------------------------------------------------------------------------------------- layouts

def layout(spec):
    W, H = spec["size"]
    lay, style = spec.get("layout", "16:9"), spec.get("style", "cover")
    L = {"W": W, "H": H}
    if lay == "9:16":
        L.update(cover=(220, 290, 640), title=(W / 2, 150, 46), artist=(W / 2, 212, 32), align="center",
                 lyric=(110, W - 110, 1230), cur_px=70, side_px=40, bars=(150, W - 150, 1580, 90), progress=None)
        if style == "minimal":
            L.update(cover=None, lyric=(100, W - 100, 860), cur_px=84, side_px=48, bars=(110, W - 110, 1420, 160))
    elif lay == "1:1":
        L.update(cover=(340, 60, 400), title=None, artist=None, align="center",
                 lyric=(90, W - 90, 700), cur_px=60, side_px=34, bars=(120, W - 120, 1010, 70), progress=(120, W - 120, 1040))
        if style == "minimal":
            L.update(cover=None, title=(W / 2, 90, 40), artist=(W / 2, 140, 28), lyric=(80, W - 80, 540), cur_px=68,
                     side_px=40, bars=(90, W - 90, 980, 120))
    else:
        L.update(cover=(140, 140, 600), title=(140, 800, 46), artist=(140, 862, 30), align="left",
                 lyric=(860, W - 120, 470), cur_px=76, side_px=40, bars=(860, W - 140, 860, 80),
                 progress=(140, W - 140, 1010))
        if style == "minimal":
            L.update(cover=None, title=(140, 110, 44), artist=(140, 168, 30), lyric=(160, W - 160, 520), cur_px=88,
                     side_px=48, bars=(140, W - 140, 1000, 150))
    return L


# ----------------------------------------------------------------------------------------- the pieces

def rounded_mask(size, r):
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size - 1, size - 1), r, fill=255)
    return m


def load_cover(path, size):
    if path and os.path.exists(path):
        im = Image.open(path).convert("RGB")
    else:                                                   # no cover: a graphite square with a coral glow
        im = Image.new("RGB", (size, size), (24, 22, 21))
        g = Image.new("L", (size, size), 0)
        ImageDraw.Draw(g).ellipse((size * 0.15, size * 0.15, size * 0.85, size * 0.85), fill=150)
        g = g.filter(ImageFilter.GaussianBlur(size * 0.12))
        im = Image.composite(Image.new("RGB", (size, size), (255, 122, 89)), im, g)
    s = min(im.size)
    im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width - s) // 2 + s, (im.height - s) // 2 + s))
    return im.resize((size, size), Image.LANCZOS)


def background(spec, out):
    W, H = spec["size"]
    bw, bh = int(W * 1.12) // 2 * 2, int(H * 1.12) // 2 * 2
    if spec.get("style") == "minimal" or not spec.get("cover"):
        y, x = np.mgrid[0:bh, 0:bw].astype(np.float32)
        d = np.sqrt(((x - bw * 0.5) / bw) ** 2 + ((y - bh * 0.42) / bh) ** 2)
        glow = np.clip(1.0 - d / 0.75, 0, 1) ** 2
        base = np.array([16, 15, 14], np.float32)
        warm = np.array([90, 40, 26], np.float32)
        img = base[None, None, :] + glow[..., None] * warm[None, None, :]
        Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).save(out)
        return
    s = max(bw, bh)
    im = load_cover(spec["cover"], s // 2).resize((s, s), Image.BILINEAR)
    im = im.crop(((s - bw) // 2, (s - bh) // 2, (s - bw) // 2 + bw, (s - bh) // 2 + bh))
    im = im.filter(ImageFilter.GaussianBlur(max(W, H) / 28.0))
    a = np.asarray(im).astype(np.float32) * 0.42            # darken so white text always reads
    y, x = np.mgrid[0:bh, 0:bw].astype(np.float32)
    vig = 1.0 - 0.55 * np.clip(np.sqrt(((x - bw / 2) / (bw / 2)) ** 2 + ((y - bh / 2) / (bh / 2)) ** 2) - 0.35, 0, 1)
    a *= vig[..., None]
    Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).save(out)


def text_img(text, px, color, bold=True, shadow=True):
    """Text with a soft shadow -> (RGBA image, ascent offset). Width/height from the font's real ink box."""
    f = font(text, px, bold)
    x0, y0, x1, y1 = f.getbbox(text)
    pad = int(px * 0.45)
    w, h = int(x1 - min(0, x0)) + 2 * pad, int(y1 - min(0, y0)) + 2 * pad
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    org = (pad - min(0, x0), pad - min(0, y0))
    if shadow:
        sh = Image.new("L", (w, h), 0)
        ImageDraw.Draw(sh).text((org[0], org[1] + px * 0.04), text, font=f, fill=200)
        sh = sh.filter(ImageFilter.GaussianBlur(px * 0.12))
        im.putalpha(sh)
    ImageDraw.Draw(im).text(org, text, font=f, fill=color)
    return im, pad


def shorten(text, px, width, bold=True):
    """The text, cut with an ellipsis when it is wider than width at this size."""
    f = font(text, px, bold)
    if f.getlength(text) <= width:
        return text
    while text and f.getlength(text + "…") > width:
        text = text[:-1].rstrip()
    return text + "…"


def fit_rows(text, px_max, width, min_px=24, max_rows=2):
    """Largest size (down to min_px) at which the line fits in at most two rows -> (px, [row words lists]).
    A single word wider than the row (lines written without spaces) goes smaller still."""
    words = text.split()
    px = px_max
    while True:
        f = font(text, px)
        rows, cur = [], []
        for w in words:
            trial = " ".join(cur + [w])
            if cur and f.getlength(trial) > width:
                rows.append(cur)
                cur = [w]
            else:
                cur.append(w)
        if cur:
            rows.append(cur)
        if (all(f.getlength(" ".join(r)) <= width for r in rows) and (len(rows) <= max_rows or px <= min_px)) or px <= 10:
            return px, rows
        px = int(px * 0.92)


class Line:
    """One lyric line drawn twice (plain, sung) with word x-ranges, so the sung colour can wipe across it."""

    def __init__(self, line, px_max, width, align, accent, dim=False):
        self.line = line
        text = line["text"]
        px, rows = fit_rows(text, px_max, width, max_rows=1 if dim else 2)
        self.px = px
        f = font(text, px)
        gap = int(px * 1.18)
        ascent, descent = f.getmetrics()
        pad = int(px * 0.45)
        self.w = int(width) + 2 * pad
        self.h = gap * (len(rows) - 1) + ascent + descent + 2 * pad
        self.pad = pad
        plain_col = WHITE + (255,) if not dim else WHITE + (120,)
        self.plain = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        self.sung = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        shadow = Image.new("L", (self.w, self.h), 0)
        sd = ImageDraw.Draw(shadow)
        dp, ds = ImageDraw.Draw(self.plain), ImageDraw.Draw(self.sung)
        self.spans = []                                     # per written word: (row y0, y1, x0, x1)
        for r, row in enumerate(rows):
            s = " ".join(row)
            rw = f.getlength(s)
            x = pad + (0 if align == "left" else (width - rw) / 2.0)
            y = pad + r * gap
            sd.text((x, y + px * 0.05), s, font=f, fill=210 if not dim else 120)
            dp.text((x, y), s, font=f, fill=plain_col)
            ds.text((x, y), s, font=f, fill=accent + (255,))
            for k, w in enumerate(row):
                a = f.getlength(" ".join(row[:k]) + (" " if k else ""))
                b = a + f.getlength(w)
                self.spans.append((int(y - pad * 0.3), int(y + ascent + descent + pad * 0.3), x + a, x + b))
        shadow = shadow.filter(ImageFilter.GaussianBlur(px * 0.14))
        sh = Image.new("RGBA", (self.w, self.h), (0, 0, 0, 0))
        sh.putalpha(shadow)
        self.plain = Image.alpha_composite(sh, self.plain)
        self.sung = Image.alpha_composite(sh, self.sung)
        self.words = line.get("words") or []

    def picture(self, t):
        """The line at song time t: words already sung in the accent colour, the current word wiping across."""
        if not self.words or t < self.words[0]["t0"]:
            return self.plain
        if t >= self.words[-1]["t1"] and len(self.words) == len(self.spans):
            return self.sung
        im = self.plain.copy()
        for i, (y0, y1, x0, x1) in enumerate(self.spans):
            if i >= len(self.words):
                break
            w = self.words[i]
            if t <= w["t0"]:
                break
            f = 1.0 if t >= w["t1"] else (t - w["t0"]) / max(0.05, w["t1"] - w["t0"])
            xe = int(round(x0 + (x1 - x0) * f + (self.px * 0.12 if f >= 1.0 else 0)))
            xs = int(x0 - self.px * 0.12)
            if xe > xs:
                box = (max(0, xs), max(0, y0), min(self.w, xe), min(self.h, y1))
                if box[0] < box[2]:
                    im.paste(self.sung.crop(box), box[:2])
        return im


def fade(im, a):
    if a >= 0.999:
        return im
    im = im.copy()
    al = im.getchannel("A").point(lambda v: int(v * max(0.0, a)))
    im.putalpha(al)
    return im


# ------------------------------------------------------------------------------------------------ bars

def read_mono(path):
    with wave.open(path, "rb") as w:
        sr, ch, sw, n = w.getframerate(), w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0 if sw == 2 else np.zeros(1, np.float32)
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def bar_levels(path, fps, nframes, nbands=18):
    """Per video frame, nbands levels 0..1 (log-spaced 45 Hz - 9 kHz), each band scaled to its own range in this
    stretch of audio and gated by the overall level, then smoothed (fast attack, slow release)."""
    if not path or not os.path.exists(path):
        return np.zeros((nframes, nbands), np.float32)
    x, sr = read_mono(path)
    n = 2048
    hop = sr / float(fps)
    win = np.hanning(n).astype(np.float32)
    edges = np.geomspace(45, min(9000, sr / 2 - 1), nbands + 1)
    freqs = np.fft.rfftfreq(n, 1.0 / sr)
    idx = [np.where((freqs >= edges[i]) & (freqs < edges[i + 1]))[0] for i in range(nbands)]
    idx = [ix if len(ix) else np.array([np.argmin(abs(freqs - edges[i]))]) for i, ix in enumerate(idx)]
    xp = np.concatenate([np.zeros(n // 2, np.float32), x, np.zeros(n, np.float32)])
    out = np.zeros((nframes, nbands), np.float32)
    loud = np.zeros(nframes, np.float32)
    for s in range(0, nframes, 256):
        ii = np.arange(s, min(nframes, s + 256))
        starts = (ii * hop).astype(np.int64)
        starts = np.minimum(starts, len(xp) - n)
        fr = xp[starts[:, None] + np.arange(n)[None, :]] * win[None, :]
        p = np.abs(np.fft.rfft(fr, axis=1)) ** 2
        for b in range(nbands):
            out[ii, b] = 10 * np.log10(p[:, idx[b]].mean(axis=1) + 1e-10)
        loud[ii] = 10 * np.log10((fr ** 2).mean(axis=1) + 1e-10)
    lo, hi = np.percentile(out, 15, axis=0), np.percentile(out, 99, axis=0)
    lev = np.clip((out - lo[None, :]) / np.maximum(6.0, hi - lo)[None, :], 0, 1)
    gl, gh = np.percentile(loud, 5), np.percentile(loud, 99)
    gate = np.clip((loud - gl) / max(6.0, gh - gl), 0, 1)
    lev = lev ** 1.4 * (0.35 + 0.65 * gate[:, None]) * np.where(loud[:, None] < gl + 1.0, 0.2, 1.0)
    sm = np.zeros_like(lev)
    cur = np.zeros(nbands, np.float32)
    for i in range(nframes):
        up = lev[i] > cur
        cur = np.where(up, cur + 0.65 * (lev[i] - cur), cur + 0.16 * (lev[i] - cur))
        sm[i] = cur
    return sm


def draw_bars(draw, box, levels, accent):
    """Mirrored bars: lows in the middle, highs to the edges."""
    x0, x1, base, hmax = box
    nb = len(levels)
    order = list(levels[::-1]) + list(levels)
    n = len(order)
    step = (x1 - x0) / float(n)
    bw = max(3.0, step * 0.5)
    r = bw / 2.0
    for i, v in enumerate(order):
        h = max(bw, 4 + v * hmax)
        cx = x0 + step * (i + 0.5)
        alpha = int(120 + 135 * min(1.0, v * 1.3))
        draw.rounded_rectangle((cx - bw / 2, base - h, cx + bw / 2, base), r, fill=accent + (alpha,))
    return nb


# ----------------------------------------------------------------------------------------------- frames

class Overlay:
    def __init__(self, spec):
        self.spec = spec
        self.L = L = layout(spec)
        self.W, self.H = L["W"], L["H"]
        self.accent = hex_rgb(spec.get("accent") or "#ff7a59")
        self.base = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        title, artist = spec.get("title") or "", spec.get("artist") or ""
        if L.get("cover"):
            x, y, s = L["cover"]
            sh = Image.new("L", (s + 120, s + 120), 0)
            ImageDraw.Draw(sh).rounded_rectangle((60, 75, 60 + s, 75 + s), 28, fill=190)
            sh = sh.filter(ImageFilter.GaussianBlur(26))
            shimg = Image.new("RGBA", sh.size, (0, 0, 0, 0))
            shimg.putalpha(sh)
            self.base.alpha_composite(shimg, (x - 60, y - 60))
            cov = load_cover(spec.get("cover"), s).convert("RGBA")
            cov.putalpha(rounded_mask(s, 28))
            self.base.alpha_composite(cov, (x, y))
        for key, text, px, col, bold in (("title", title, None, WHITE + (255,), True),
                                         ("artist", artist, None, self.accent + (255,), False)):
            if not text or not L.get(key):
                continue
            x, y, px = L[key]
            maxw = (L["cover"][2] if (L.get("cover") and L["align"] == "left") else self.W - 160)
            while px > 18 and font(text, px, bold).getlength(text) > maxw:
                px -= 2
            im, pad = text_img(shorten(text, px, maxw, bold), px, col, bold)
            xx = x - pad if L["align"] == "left" else x - im.width / 2.0
            self.base.alpha_composite(im, (int(xx), int(y - pad)))
        if L.get("progress"):
            x0, x1, y = L["progress"]
            ImageDraw.Draw(self.base).rounded_rectangle((x0, y - 2, x1, y + 2), 2, fill=(255, 255, 255, 60))
        self.lines = spec.get("lines") or []
        self._cur = {}
        self._side = {}
        self.card = None
        if spec.get("title_card") and title:
            x0, x1, cy = L["lyric"]
            px = min(int(L["cur_px"] * 1.25), 110)
            while px > 24 and font(title, px).getlength(title) > x1 - x0:
                px = int(px * 0.9)
            self.card = [text_img(shorten(title, px, x1 - x0), px, WHITE + (255,))[0]]
            if artist:
                self.card.append(text_img(shorten(artist, L["side_px"], x1 - x0, False), L["side_px"], self.accent + (255,), False)[0])

    def cur_line(self, i):
        if i not in self._cur:
            x0, x1, _ = self.L["lyric"]
            self._cur = {k: v for k, v in self._cur.items() if abs(k - i) <= 1}
            self._cur[i] = Line(self.lines[i], self.L["cur_px"], x1 - x0, self.L["align"], self.accent)
        return self._cur[i]

    def side_line(self, i):
        if i not in self._side:
            x0, x1, _ = self.L["lyric"]
            self._side = {k: v for k, v in self._side.items() if abs(k - i) <= 2}
            self._side[i] = Line(self.lines[i], self.L["side_px"], x1 - x0, self.L["align"], self.accent, dim=True)
        return self._side[i]

    def state(self, t):
        """(current line index or None, its alpha, previous index or None, next index or None, next alpha)."""
        lines = self.lines
        lead = 0.35
        cur = None
        for i, ln in enumerate(lines):
            if ln["t0"] - lead <= t:
                cur = i
            else:
                break
        if cur is not None:
            ln = lines[cur]
            nxt_t = lines[cur + 1]["t0"] - lead if cur + 1 < len(lines) else 1e9
            hold = min(nxt_t, max(ln["t1"], ln["t0"] + 1.0) + 1.6)
            if t >= hold:
                cur_alpha = 0.0
            else:
                cur_alpha = min(1.0, (t - (ln["t0"] - lead)) / 0.25, (hold - t) / 0.3 if hold < nxt_t else 1.0)
            if cur_alpha <= 0:
                cur = None
        nxt = (cur + 1) if cur is not None else next((i for i, ln in enumerate(lines) if ln["t0"] - lead > t), None)
        if nxt is not None and nxt >= len(lines):
            nxt = None
        nalpha = 0.0
        if nxt is not None:
            until = lines[nxt]["t0"] - t
            nalpha = 1.0 if cur is not None else max(0.0, min(1.0, (4.0 - until) / 0.8))
        prev = None
        if cur is not None and cur > 0 and lines[cur]["t0"] - lines[cur - 1]["t1"] < 6.0:
            prev = cur - 1
        return cur, (cur_alpha if cur is not None else 0.0), prev, nxt, nalpha

    def frame(self, t, levels=None, progress=None):
        im = self.base.copy()
        L = self.L
        x0, x1, cy = L["lyric"]
        cur, ca, prev, nxt, na = self.state(t)
        cardshow = False
        tc = self.spec.get("title_card")
        if self.card and tc and tc[0] <= t < tc[1] and cur is None:
            a = min(1.0, (t - tc[0]) / 0.5, (tc[1] - t) / 0.5)
            hs = sum(c.height for c in self.card)
            y = cy - hs / 2.0
            for c in self.card:
                xx = x0 - 0 if L["align"] == "left" else (x0 + x1) / 2.0 - c.width / 2.0
                im.alpha_composite(fade(c, a), (int(xx), int(y)))
                y += c.height * 0.85
            cardshow = True
        if cur is not None:
            ln = self.cur_line(cur)
            pic = fade(ln.picture(t), ca)
            y = int(cy - ln.h / 2.0)
            im.alpha_composite(pic, (int(x0 - ln.pad), y))
            if prev is not None:
                p = self.side_line(prev)
                im.alpha_composite(fade(p.plain, 0.55 * ca), (int(x0 - p.pad), int(y - p.h + p.pad * 0.6)))
            if nxt is not None:
                n = self.side_line(nxt)
                im.alpha_composite(fade(n.plain, na), (int(x0 - n.pad), int(y + ln.h - n.pad * 0.6)))
        elif nxt is not None and na > 0 and not cardshow:     # gap: the coming line, full size but dimmed
            n = self.cur_line(nxt)
            im.alpha_composite(fade(n.plain, 0.45 * na), (int(x0 - n.pad), int(cy - n.h / 2.0)))
        d = ImageDraw.Draw(im)
        if levels is not None and L.get("bars"):
            draw_bars(d, L["bars"], levels, self.accent)
        if progress is not None and L.get("progress"):
            px0, px1, py = L["progress"]
            d.rounded_rectangle((px0, py - 2, px0 + max(4, (px1 - px0) * progress), py + 2), 2, fill=self.accent + (255,))
        return im


def nframes(spec):
    return int(round((spec["end"] - spec["start"]) * spec["fps"]))


def frames(spec):
    ov = Overlay(spec)
    n = nframes(spec)
    lev = bar_levels(spec.get("audio"), spec["fps"], n)
    dur = float(spec.get("duration") or spec["end"])
    out = sys.stdout.buffer
    for i in range(n):
        t = spec["start"] + i / float(spec["fps"])
        im = ov.frame(t, lev[i], t / dur if spec.get("progress", True) else None)
        try:
            out.write(im.tobytes())
        except BrokenPipeError:
            return
        if i % 300 == 0:
            sys.stderr.write("frame %d/%d\n" % (i, n))
            sys.stderr.flush()
    out.flush()


def still(spec, t, out):
    ov = Overlay(spec)
    W, H = spec["size"]
    bgp = out + ".bg.png"
    background(spec, bgp)
    bg = Image.open(bgp).convert("RGBA")
    os.remove(bgp)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    lev = None
    if spec.get("audio"):
        sub = dict(spec)
        n = nframes(spec)
        allv = bar_levels(spec["audio"], spec["fps"], n)
        lev = allv[max(0, min(n - 1, int((t - spec["start"]) * spec["fps"])))]
    dur = float(spec.get("duration") or spec["end"])
    im = Image.alpha_composite(bg, ov.frame(t, lev, t / dur if spec.get("progress", True) else None))
    im.convert("RGB").save(out)


def main(argv):
    if len(argv) < 3:
        raise SystemExit(__doc__)
    cmd = argv[1]
    with open(argv[2], encoding="utf-8") as f:
        spec = json.load(f)
    if cmd == "fonts":
        texts = {"latin": "mitti meri maa", "devanagari": "मिट्टी मेरी माँ", "gurmukhi": "ਮਿੱਟੀ ਮੇਰੀ ਮਾਂ", "arabic": "مٹی"}
        print(json.dumps({"raqm": RAQM, "fonts": {k: font(v, 40).getname() for k, v in texts.items()}}))
    elif cmd == "background":
        background(spec, argv[3])
    elif cmd == "frames":
        frames(spec)
    elif cmd == "still":
        still(spec, float(argv[3]), argv[4])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
