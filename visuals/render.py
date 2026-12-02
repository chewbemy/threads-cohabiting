"""Cohabiting 101 looping MP4: flat homey illustration in cream, sage and terracotta, all made by code.

render(subject, seed, out_path) / still(subject, seed, out_path)
subject = {"figure": "house", "title": "Who loads the dishwasher wrong?"}
The title (the question of the post) is typeset here with a real font, never by an AI model.
All motion is periodic over the clip, so it loops without a jump. Zero AI credits.
"""
import math
import os
import random
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1350
FPS = 30
SECONDS = 6
N = FPS * SECONDS
CRF = 22
SS = 2  # supersampling for smooth shapes

HERE = os.path.dirname(__file__)
SERIF = os.path.join(HERE, "fonts", "CrimsonText-SemiBold.ttf")
SANS_B = os.path.join(HERE, "fonts", "DejaVuSans-Bold.ttf")

CREAM = (247, 239, 224)
CREAM_D = (236, 224, 202)
SAGE = (138, 160, 126)
SAGE_D = (101, 124, 92)
SAGE_L = (190, 205, 176)
TERRA = (199, 108, 76)
TERRA_D = (160, 80, 55)
TERRA_L = (230, 168, 140)
INK = (64, 58, 50)
WARM = (255, 214, 140)

MOTIFS = ["house", "mugs", "keys", "plant", "sofa", "door"]


def figures():
    return list(MOTIFS)


def _font(path, size):
    return ImageFont.truetype(path, size)


def _wrap(d, text, font, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def _heart(d, cx, cy, s, fill):
    d.ellipse([cx - s, cy - s * 0.6, cx, cy + s * 0.4], fill=fill)
    d.ellipse([cx, cy - s * 0.6, cx + s, cy + s * 0.4], fill=fill)
    d.polygon([(cx - s * 0.97, cy - s * 0.02), (cx + s * 0.97, cy - s * 0.02), (cx, cy + s * 1.05)], fill=fill)


def _leaf(d, cx, cy, length, ang, fill):
    pts = []
    for k in range(21):
        t = k / 20
        w = math.sin(math.pi * t) * length * 0.28
        pts.append((t * length, w))
    pts += [(t * length, -math.sin(math.pi * t) * length * 0.28) for t in [k / 20 for k in range(20, -1, -1)]]
    ca, sa = math.cos(ang), math.sin(ang)
    d.polygon([(cx + x * ca - y * sa, cy + x * sa + y * ca) for x, y in pts], fill=fill)


class Scene:
    def __init__(self, subject, seed):
        self.s = subject
        r = self.rng = random.Random(seed)
        self.motif = subject.get("figure") if subject.get("figure") in MOTIFS else r.choice(MOTIFS)
        self.cx, self.cy = W / 2, 520
        self.accent = r.choice([TERRA, SAGE_D])
        self.blobs = [(r.uniform(0, W), r.uniform(0, H), r.uniform(120, 260), r.choice([SAGE_L, TERRA_L, CREAM_D]),
                       r.uniform(20, 50), r.random()) for _ in range(6)]
        self.falling = [(r.uniform(60, W - 60), r.random(), r.uniform(0.5, 0.9), r.uniform(18, 30),
                         r.choice([SAGE, SAGE_D, TERRA_L]), r.random()) for _ in range(r.randint(9, 13))]
        self.hearts = [(r.uniform(-90, 90), r.random(), r.uniform(14, 24)) for _ in range(4)]
        self.text = self._text()

    # ------------------------------------------------------------- text
    def _text(self):
        lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        title = self.s["title"].strip()
        for size in (84, 76, 68, 60, 54):
            f = _font(SERIF, size)
            lines = _wrap(d, title, f, W - 220)
            if len(lines) <= 3:
                break
        lh = size * 1.12
        top = 1010 - (len(lines) - 1) * lh / 2
        # card behind the question
        pad = 46
        widest = max(d.textlength(l, font=f) for l in lines)
        box = [W / 2 - widest / 2 - pad, top - 34, W / 2 + widest / 2 + pad, top + len(lines) * lh + 24]
        d.rounded_rectangle(box, 38, fill=(255, 250, 240, 235), outline=SAGE + (255,), width=4)
        for i, line in enumerate(lines):
            w = d.textlength(line, font=f)
            d.text((W / 2 - w / 2, top + i * lh), line, font=f, fill=INK + (255,))
        brand = "COHABITING 101"
        fb = _font(SANS_B, 24)
        x = W / 2 - (d.textlength(brand, font=fb) + 6 * (len(brand) - 1)) / 2
        for ch in brand:
            d.text((x, H - 92), ch, font=fb, fill=SAGE_D + (255,))
            x += d.textlength(ch, font=fb) + 6
        return lay

    # ------------------------------------------------------------- motifs (drawn at SS scale)
    def _motif(self, d, p):
        S = SS
        cx, cy = self.cx * S, self.cy * S
        bob = math.sin(2 * math.pi * p) * 8 * S
        m = self.motif
        if m == "house":
            base = cy + 230 * S
            d.ellipse([cx - 300 * S, base - 26 * S, cx + 300 * S, base + 26 * S], fill=CREAM_D)
            d.rectangle([cx + 95 * S, cy - 210 * S, cx + 150 * S, cy - 90 * S], fill=TERRA_D)       # chimney
            d.rectangle([cx - 210 * S, cy - 40 * S, cx + 210 * S, base], fill=SAGE)
            d.polygon([(cx - 260 * S, cy - 30 * S), (cx, cy - 250 * S), (cx + 260 * S, cy - 30 * S)], fill=TERRA)
            glow = 0.6 + 0.4 * math.sin(2 * math.pi * 2 * p)
            win = tuple(int(CREAM[i] * (1 - glow) + WARM[i] * glow) for i in range(3))
            for wx in (-130, 70):
                d.rounded_rectangle([cx + wx * S, cy + 20 * S, cx + (wx + 70) * S, cy + 100 * S], 8 * S, fill=win)
            d.rounded_rectangle([cx - 35 * S, cy + 90 * S, cx + 35 * S, base], 30 * S, fill=TERRA_D)
            d.ellipse([cx + 18 * S, cy + 160 * S, cx + 28 * S, cy + 170 * S], fill=WARM)
            for k in range(4):   # smoke puffs rising from the chimney
                q = (p * 2 + k / 4) % 1
                r_ = (18 + 30 * q) * S
                x = cx + 122 * S + math.sin(q * 6) * 20 * S
                y = cy - 220 * S - q * 200 * S
                a = int(200 * (1 - q))
                d.ellipse([x - r_, y - r_, x + r_, y + r_], fill=CREAM_D + (a,))
        elif m == "mugs":
            tilt = max(0.0, math.sin(2 * math.pi * p)) ** 3
            for side, col in ((-1, TERRA), (1, SAGE)):
                ox = cx + side * (150 - 40 * tilt) * S
                top, bot = cy - 60 * S + bob, cy + 170 * S + bob
                d.rounded_rectangle([ox - 105 * S, top, ox + 105 * S, bot], 34 * S, fill=col)
                hx = ox + side * 105 * S
                d.ellipse([hx - 55 * S if side > 0 else hx - 55 * S, top + 50 * S, hx + 55 * S, top + 150 * S],
                          outline=col, width=22 * S)
                d.ellipse([ox - 105 * S, top - 22 * S, ox + 105 * S, top + 22 * S], fill=TERRA_D if side < 0 else SAGE_D)
                _heart(d, ox, cy + 60 * S + bob, 30 * S, CREAM)
                for k in range(2):   # steam
                    pts = []
                    for j in range(30):
                        t = j / 29
                        y = top - 40 * S - t * 170 * S
                        x = ox + (k * 50 - 25) * S + math.sin(2 * math.pi * (t * 1.5 - p * 2) + k) * 18 * S
                        pts.append((x, y))
                    d.line(pts, fill=CREAM_D, width=10 * S)
            if tilt > 0.85:
                for k in range(6):
                    a = k * math.pi / 3
                    d.line([(cx + math.cos(a) * 30 * S, cy - 120 * S + math.sin(a) * 30 * S),
                            (cx + math.cos(a) * 60 * S, cy - 120 * S + math.sin(a) * 60 * S)], fill=self.accent, width=6 * S)
        elif m == "keys":
            ang = math.sin(2 * math.pi * p) * 0.35
            px_, py_ = cx, cy - 230 * S
            d.ellipse([px_ - 18 * S, py_ - 18 * S, px_ + 18 * S, py_ + 18 * S], fill=SAGE_D)
            for k, (col, off) in enumerate(((TERRA, -0.22), (SAGE, 0.22))):
                a = ang + off
                L = 360 * S
                ex, ey = px_ + math.sin(a) * L, py_ + math.cos(a) * L
                ux, uy = math.sin(a), math.cos(a)
                hx, hy = px_ + ux * 110 * S, py_ + uy * 110 * S
                d.ellipse([hx - 80 * S, hy - 80 * S, hx + 80 * S, hy + 80 * S], fill=col)
                d.ellipse([hx - 30 * S, hy - 30 * S, hx + 30 * S, hy + 30 * S], fill=CREAM)
                d.line([(px_, py_), (hx, hy)], fill=SAGE_D, width=8 * S)
                d.line([(hx + ux * 70 * S, hy + uy * 70 * S), (ex, ey)], fill=col, width=34 * S)
                nx, ny = -uy, ux
                for t in (0.72, 0.86):
                    bx, by = px_ + ux * L * t, py_ + uy * L * t
                    d.line([(bx, by), (bx + nx * 50 * S, by + ny * 50 * S)], fill=col, width=26 * S)
        elif m == "plant":
            pot_top = cy + 70 * S
            d.polygon([(cx - 150 * S, pot_top), (cx + 150 * S, pot_top), (cx + 110 * S, cy + 260 * S), (cx - 110 * S, cy + 260 * S)], fill=TERRA)
            d.rectangle([cx - 165 * S, pot_top - 10 * S, cx + 165 * S, pot_top + 40 * S], fill=TERRA_D)
            for k in range(7):
                base_a = -math.pi / 2 + (k - 3) * 0.38
                sway = math.sin(2 * math.pi * (p + k * 0.11)) * 0.08
                L = (230 - abs(k - 3) * 25) * S
                _leaf(d, cx, pot_top, L, base_a + sway, SAGE if k % 2 else SAGE_D)
        elif m == "sofa":
            y0 = cy + 40 * S
            d.rounded_rectangle([cx - 300 * S, y0 - 160 * S, cx + 300 * S, y0 + 40 * S], 50 * S, fill=SAGE_D)
            d.rounded_rectangle([cx - 340 * S, y0 - 60 * S, cx + 340 * S, y0 + 130 * S], 50 * S, fill=SAGE)
            for lx in (-290, 270):
                d.rectangle([cx + lx * S, y0 + 120 * S, cx + (lx + 20) * S, y0 + 190 * S], fill=TERRA_D)
            for k, col in enumerate((TERRA, TERRA_L)):
                sq = 1 + 0.04 * math.sin(2 * math.pi * (p + k * 0.5))
                x = cx + (-140 + 280 * k) * S
                d.rounded_rectangle([x - 90 * S * sq, y0 - 150 * S, x + 90 * S * sq, y0 - 20 * S], 30 * S, fill=col)
        elif m == "door":
            d.rounded_rectangle([cx - 170 * S, cy - 240 * S, cx + 170 * S, cy + 250 * S], 150 * S, fill=SAGE)
            d.rounded_rectangle([cx - 140 * S, cy - 210 * S, cx + 140 * S, cy + 250 * S], 125 * S, fill=SAGE_D)
            d.ellipse([cx + 85 * S, cy + 20 * S, cx + 115 * S, cy + 50 * S], fill=WARM)
            sw = math.sin(2 * math.pi * p) * 0.12   # wreath sways
            for k in range(14):
                a = 2 * math.pi * k / 14 + sw
                _leaf(d, cx + math.cos(a) * 70 * S, cy - 90 * S + math.sin(a) * 70 * S, 60 * S, a + math.pi / 2, SAGE_L if k % 2 else TERRA_L)
            d.rounded_rectangle([cx - 230 * S, cy + 250 * S, cx + 230 * S, cy + 290 * S], 12 * S, fill=TERRA)
        # floating hearts
        for dx, ph, s in self.hearts:
            q = (p + ph) % 1
            a = int(255 * math.sin(math.pi * q))
            _heart(d, cx + dx * S * 2.4, cy - 120 * S - q * 260 * S, s * S, (self.accent if ph > 0.5 else TERRA) + (a,))

    def frame(self, i):
        p = i / N
        img = Image.new("RGBA", (W * SS, H * SS), CREAM + (255,))
        d = ImageDraw.Draw(img, "RGBA")
        for x, y, r_, col, amp, ph in self.blobs:
            ox = x + amp * math.sin(2 * math.pi * (p + ph))
            oy = y + amp * math.cos(2 * math.pi * (p + ph))
            d.ellipse([(ox - r_) * SS, (oy - r_) * SS, (ox + r_) * SS, (oy + r_) * SS], fill=col + (110,))
        # double border
        d.rounded_rectangle([30 * SS, 30 * SS, (W - 30) * SS, (H - 30) * SS], 40 * SS, outline=SAGE, width=4 * SS)
        for x0, t0, dur, size, col, ph in self.falling:
            t = (p - t0) % 1.0
            if t > dur:
                continue
            q = t / dur
            y = (-40 + q * (H + 80)) * SS
            x = (x0 + 40 * math.sin(2 * math.pi * (q * 1.5 + ph))) * SS
            _leaf(d, x, y, size * SS, 2 * math.pi * (q + ph), col + (int(220 * math.sin(math.pi * q)),))
        self._motif(d, p)
        img = img.resize((W, H), Image.LANCZOS)
        img.alpha_composite(self.text)
        return img.convert("RGB")


def _ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def render(subject, seed, out_path, gif_path=None):
    scene = Scene(subject, seed)
    ff = _ffmpeg()
    cmd = [ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
           "-r", str(FPS), "-i", "-", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", str(CRF), "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out_path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(N):
        proc.stdin.write(scene.frame(i).tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    if gif_path:
        subprocess.run([ff, "-y", "-loglevel", "error", "-i", out_path, "-vf",
                        "fps=15,scale=540:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96[p];[b][p]paletteuse",
                        "-loop", "0", gif_path], check=True)
    return out_path


def still(subject, seed, out_path):
    Scene(subject, seed).frame(N // 4).save(out_path, "JPEG", quality=90, optimize=True)
    return out_path
