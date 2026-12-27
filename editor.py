"""Video montaj: har bir shablon = qisqa bo'laklar + musiqa."""
import glob, os, subprocess, re, tempfile
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FPS = 30
MAX_LEN = 60  # sekund
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
EMOJI = "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"
FONTS = ["DejaVuSans-Bold", "DejaVuSerif-Bold", "Lobster", "Comfortaa*Bold"]


def papyrus():
    """Repodagi fonts/ papkasidan Papyrus faylini topadi (bo'lmasa None)."""
    here = os.path.dirname(os.path.abspath(__file__))
    for path in glob.glob(os.path.join(here, "**", "*.[ot]tf"), recursive=True):
        if "papyrus" in os.path.basename(path).lower():
            return path


def font_path(i):
    if i == len(FONTS):
        return papyrus() or BOLD
    found = sorted(glob.glob(f"/usr/share/fonts/**/{FONTS[i]}*.[ot]tf", recursive=True))
    return found[0] if found else BOLD


EMOJI_RE = re.compile("([\U0001F000-\U0001FAFF\u2600-\u27BF])")


def run(args):
    p = subprocess.run(["ffmpeg", "-y", "-v", "error", *args], capture_output=True, text=True)
    if p.returncode:
        raise RuntimeError(p.stderr[-800:])


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
    return float(out)


def is_image(path):
    return path.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))


def beats(music, total, min_gap=0.55, max_gap=2.0):
    """Musiqadagi zarblarni topib, kesish vaqtlarini qaytaradi."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", music, "-t", str(total), "-ac", "1",
                          "-ar", "11025", "-f", "s16le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.int16).astype(float)
    hop = 512
    e = np.array([np.sqrt(np.mean(x[i:i + hop] ** 2)) for i in range(0, len(x) - hop, hop)])
    onset = np.maximum(np.diff(e, prepend=e[:1]), 0)
    step = hop / 11025
    cuts, last = [0.0], 0.0
    while total - last > max_gap:
        a, b = int((last + min_gap) / step), int((last + max_gap) / step)
        win = onset[a:b]
        last = (a + int(win.argmax())) * step if len(win) and win.max() > 0 else last + 1.0
        cuts.append(last)
    return cuts + [total]


def text_png(text, size, out, fs, y=0.5, color=(255, 255, 255, 255), full=None, face=BOLD, glow=False):
    """Matnni shaffof rasmga chizadi. full berilsa, joylashuv to'liq matnga qarab hisoblanadi."""
    W, H = size
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(face, fs)
    if "papyrus" in face.lower():  # bu shriftda egri tutuq belgilari yo'q
        fix = str.maketrans("\u2018\u2019\u02bb\u02bc`ЎўҚқҒғҲҳ", "\'\'\'\'\'УуКкГгХх")
        text, full = text.translate(fix), full.translate(fix) if full else full

    def width(t):
        return sum((fs if EMOJI_RE.fullmatch(p) else d.textlength(p, font=font))
                   for p in EMOJI_RE.split(t) if p)

    lines = [""]
    for para_i, para in enumerate((full or text).split("\n")):
        if para_i:
            lines.append("")
        for word in para.split():
            t = (lines[-1] + " " + word).strip()
            if width(t) > W * 0.86 and lines[-1]:
                lines.append(word)
            else:
                lines[-1] = t
    shown = len(text.split())
    lh = int(fs * 1.35)
    top = int(H * y - lh * len(lines) / 2)
    for i, line in enumerate(lines):
        words = line.split()
        take = words[:max(shown, 0)]
        shown -= len(words)
        x = (W - width(line)) / 2
        for p in EMOJI_RE.split(" ".join(take)):
            if not p:
                continue
            if EMOJI_RE.fullmatch(p) and os.path.exists(EMOJI):
                em = Image.new("RGBA", (136, 128), (0, 0, 0, 0))
                ImageDraw.Draw(em).text((0, 0), p, font=ImageFont.truetype(EMOJI, 109), embedded_color=True)
                em = em.resize((fs, int(fs * 128 / 136)))
                img.alpha_composite(em, (int(x), top + i * lh))
                x += fs
            else:
                d.text((x, top + i * lh), p, font=font, fill=color,
                       stroke_width=max(1, fs // 18), stroke_fill=(0, 0, 0, 200))
                x += d.textlength(p, font=font)
    if glow:  # matn atrofida nur
        halo = Image.new("RGBA", size, (120, 180, 255, 0))
        halo.putalpha(img.getchannel("A").filter(ImageFilter.GaussianBlur(fs // 4)).point(lambda v: min(255, v * 3)))
        halo.alpha_composite(img)
        img = halo
    img.save(out)
    return out


def segment(out, size, dur, media=None, start=0.0, png=None, zoom=False,
            flash=False, bw=False, fade_in=False, fade_out=False, anim=None):
    W, H = size
    n = max(2, round(dur * FPS))
    dur = n / FPS
    if media is None:
        args = ["-f", "lavfi", "-i", f"color=black:s={W}x{H}:r={FPS}"]
    elif is_image(media):
        args = ["-loop", "1", "-framerate", str(FPS), "-i", media]
    else:
        start = start % max(duration(media) - 0.1, 0.1)
        args = ["-stream_loop", "-1", "-ss", f"{start:.2f}", "-i", media]
    vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1"
    if zoom:  # zarbga mos "punch" zoom
        k = f"(1+0.12*max(0,1-t/0.35))"
        vf += f",scale=w='2*trunc({W}*{k}/2)':h='2*trunc({H}*{k}/2)':eval=frame,crop={W}:{H}"
    if bw:
        vf += ",hue=s=0,eq=contrast=1.15:brightness=-0.05"
    if flash:
        vf += ",fade=t=in:d=0.12:color=white"
    chain = f"[0:v]{vf}[v]"
    if png:
        args += ["-loop", "1", "-framerate", str(FPS), "-i", png]
        t_fx, pos = "format=rgba", "0:0"
        if anim == "fade":
            t_fx += ",fade=t=in:d=0.35:alpha=1"
        elif anim == "slide":  # pastdan suzib chiqadi
            t_fx += ",fade=t=in:d=0.25:alpha=1"
            pos = "x=0:y='80*pow(max(0,1-t/0.4),2)'"
        elif anim == "pop":  # kattalashib urilib tushadi
            k = "(1+0.25*pow(max(0,1-t/0.3),2))"
            t_fx += f",scale=w='2*trunc(iw*{k}/2)':h='2*trunc(ih*{k}/2)':eval=frame"
            pos = "x='(W-w)/2':y='(H-h)/2'"
        chain += f";[1:v]{t_fx}[tx];[v][tx]overlay={pos}[v]"
    tail = []
    if fade_in:
        tail.append(f"fade=t=in:d={min(0.35, dur / 3):.2f}")
    if fade_out:
        d = min(0.35, dur / 3)
        tail.append(f"fade=t=out:st={dur - d:.2f}:d={d:.2f}")
    tail.append("format=yuv420p")
    chain += ";[v]" + ",".join(tail) + "[o]"
    run([*args, "-filter_complex", chain, "-map", "[o]", "-an", "-frames:v", str(n),
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", out])


def sun_png(size, out):
    """Chap-yuqori chetdan tushadigan iliq quyosh nuri."""
    W, H = size
    y, x = np.mgrid[0:H, 0:W * 5 // 4].astype(np.float32)
    d = np.hypot(x + W * 0.05, y - H * 0.3) / max(W, H)
    a = np.clip(1.15 - d * 1.35, 0, 1) ** 1.4
    rgb = np.dstack([np.full_like(a, 255), 255 - 70 * (1 - a), 255 - 170 * (1 - a)])
    Image.fromarray(np.dstack([rgb, a * 255]).astype(np.uint8), "RGBA").save(out)


def transition(video, times, size, tmp, kind):
    """kind: 0 quyosh portlashi, 1 yumshoq eritish, 2 qora orqali. Kesilish aynan t da yopiladi."""
    W, H = size
    total, out = duration(video), os.path.join(tmp, "tr.mp4")
    inputs, chain, last = ["-i", video], [], "0:v"

    def layer(source, a, d_in, hold_at, d_out):
        nonlocal last
        n = sum(1 for x in inputs if x == "-i")
        inputs.extend(source)
        i = len(chain)
        fade = f"fade=t=in:st={a:.2f}:d={d_in}:alpha=1," if d_in else ""
        chain.append(f"[{n}:v]format=rgba,{fade}fade=t=out:st={hold_at:.2f}:d={d_out}:alpha=1[l{i}];"
                     f"[{last}][l{i}]overlay=0:0:enable='between(t,{a:.2f},{hold_at + d_out:.2f})'[v{i}]")
        last = f"v{i}"

    def still(path):
        return ["-loop", "1", "-framerate", str(FPS), "-t", f"{total:.2f}", "-i", path]

    def solid(color):
        return ["-f", "lavfi", "-i", f"color=c={color}:s={W}x{H}:r={FPS}:d={total:.2f}"]

    if kind == 0:
        sun = os.path.join(tmp, "sun.png")
        sun_png(size, sun)
    for k, t in enumerate(times):
        if kind == 0:  # nur chetdan kirib, butun kadrni qoplaydi, keyingi kadr asta ochiladi
            layer(still(sun), max(t - 0.7, 0), 0.5, t + 0.1, 0.9)
            layer(solid("0xFFF4DE"), max(t - 0.35, 0), 0.33, t + 0.08, 1.1)
        elif kind == 1:  # oldingi kadr asta erib ketadi
            frame = os.path.join(tmp, f"f{k}.png")
            run(["-ss", f"{max(t - 2 / FPS, 0):.3f}", "-i", video, "-frames:v", "1", frame])
            layer(still(frame), t, 0, t, 0.8)
        else:
            layer(solid("black"), max(t - 0.45, 0), 0.43, t + 0.05, 0.7)
    run([*inputs, "-filter_complex", ";".join(chain), "-map", f"[{last}]", "-t", f"{total:.2f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", out])
    return out


def join(parts, music, out, tmp, size, changes=(), tr=0):
    lst = os.path.join(tmp, "list.txt")
    with open(lst, "w") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    silent = os.path.join(tmp, "silent.mp4")
    run(["-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", silent])
    total = duration(silent)
    times = []
    for t in changes:
        if 1 < t < total - 1 and all(abs(t - u) > 2.5 for u in times):
            times.append(t)
    if tr < 3:  # 3 = effektsiz
        silent = transition(silent, times[:8] or [total / 2], size, tmp, tr)
    run(["-i", silent, "-stream_loop", "-1", "-i", music, "-map", "0:v", "-map", "1:a:0",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
         "-af", f"afade=t=out:st={max(total - 1, 0):.2f}:d=1", "-t", f"{total:.2f}",
         "-movflags", "+faststart", out])


def cut_music(src, start, length, out):
    start = min(start, max(duration(src) - 5, 0))
    run(["-ss", f"{start:.2f}", "-i", src, *(["-t", f"{length:.2f}"] if length else []),
         "-vn", "-c:a", "aac", "-b:a", "192k", out])


def render(kind, media, text, music, out, start=0.0, length=None, timed=None, wide=False, font=0, fx=0, tr=0):
    """kind: 1..5. media: fayl yo'llari ro'yxati. text: matn."""
    with tempfile.TemporaryDirectory() as tmp:
        parts, changes, shown, clock = [], [], None, 0.0
        cut = os.path.join(tmp, "music.m4a")
        cut_music(music, start, length, cut)
        music = cut
        mlen = min(duration(music), MAX_LEN)
        size = (1280, 720) if wide else (720, 1280)

        anim = ["fade", "slide", "pop", "fade"][fx]
        face = font_path(font)

        def add(dur, **kw):
            nonlocal shown, clock
            if shown and kw.get("media") != shown:
                changes.append(clock)
            shown = kw.get("media")
            clock += round(dur * FPS) / FPS
            if kw.get("png"):
                kw.setdefault("anim", anim)
            p = os.path.join(tmp, f"s{len(parts):04}.mp4")
            segment(p, size, dur, **kw)
            parts.append(p)

        def png(t, fs, y=0.5, **kw):
            return text_png(t, size, os.path.join(tmp, f"t{len(parts):04}.png"), fs, y,
                            face=face, glow=fx == 3, **kw)

        lines = [l.strip() for l in (text or "").splitlines() if l.strip()]

        if timed and kind in (2, 4):  # Gemini vaqtlari bo'yicha
            pos = 0  # kadrlarda, siljish to'planmasligi uchun
            bg = media[0] if media else None

            def until(sec, **kw):
                nonlocal pos
                end = round(min(sec, mlen) * FPS)
                if end - pos >= 2:
                    add((end - pos) / FPS, media=bg, start=pos / FPS, **kw)
                    pos = end

            for i, (a, b, line, *starts) in enumerate(timed):
                nxt = timed[i + 1][0] if i + 1 < len(timed) else mlen
                b = max(min(b, nxt), a + 0.3)
                until(a)
                if len(media) > 1 and a >= mlen / 2:
                    bg = media[1]
                words = line.split()
                if kind == 2:
                    t0 = starts if starts else [a + (b - a) * 0.85 * j / len(words) for j in range(len(words))]
                    for j in range(len(words)):  # har so'z aytilgan paytida chiqadi
                        until(t0[j + 1] if j + 1 < min(len(words), len(t0)) else max(b, min(nxt, b + 0.5)),
                              png=png(" ".join(words[:j + 1]).upper(), 40, full=line.upper()),
                              anim=anim if j == 0 else None)
                else:
                    until(b, png=png(line.upper(), 38), fade_in=True, fade_out=True)
            until(mlen)
        elif kind == 1:  # savol-javob: kirish + zarbga kesiladigan lavhalar
            total = min(mlen, 25)
            cuts = beats(music, total)
            intro = next((c for c in cuts if c >= min(5, total / 2)), total / 2)
            add(intro, media=media[0], png=png(text, 46, 0.3), fade_in=True)
            rest = media[1:] or media
            times = [intro] + [c for c in cuts if c > intro]
            for i, (a, b) in enumerate(zip(times, times[1:])):
                add(b - a, media=rest[i % len(rest)], start=a, zoom=True,
                    fade_out=b >= total)
        elif kind == 2:  # so'zma-so'z subtitr
            phrases = []
            for l in lines:
                w = l.split()
                phrases += [" ".join(w[i:i + 4]) for i in range(0, len(w), 4)]
            count = sum(len(p.split()) for p in phrases)
            per = max(0.2, min(mlen / count, 0.8))
            t = 0.0
            for ph in phrases:
                words = ph.split()
                for i in range(len(words)):
                    if t >= MAX_LEN:
                        break
                    add(per, media=media[min(int(t * len(media) / (per * count)), len(media) - 1)] if media else None, start=t,
                        png=png(" ".join(words[:i + 1]).upper(), 40, full=ph.upper()),
                        fade_out=i == len(words) - 1, anim=anim if i == 0 else None)
                    t += per
        elif kind == 3:  # fon + matn (bir nechta fon navbatlashadi)
            total = min(mlen, 30)
            each = total / len(media)
            for i, m in enumerate(media):
                add(each, media=m, png=png(text, 34, 0.2), fade_in=True,
                    fade_out=i == len(media) - 1)
        elif kind == 4:  # she'riy subtitr: har qator alohida
            per = max(1.2, min(mlen / len(lines), 4))
            for i, l in enumerate(lines[:int(MAX_LEN / per)]):
                add(per, media=media[i * len(media) // len(lines)] if media else None, start=i * per,
                    png=png(l.upper(), 38), fade_in=True, fade_out=True)
        elif kind == 5:  # men va do'stim: oxiri oq-qora + emoji + nik
            total = min(mlen, 25)
            nick = lines[1] if len(lines) > 1 else ""
            title = lines[0]
            cuts = beats(music, total - 3, 1.2, 3.0)
            for i, (a, b) in enumerate(zip(cuts, cuts[1:])):
                t = title if i == 0 else nick
                add(b - a, media=media[i % len(media)], start=a, fade_in=i == 0,
                    png=png(t, 36, 0.4 if i == 0 else 0.82) if t else None)
            add(3, media=media[-1], start=total - 3, bw=True, zoom=True, fade_out=True,
                png=png("😂\n" + nick, 70, 0.5))
        if not parts:
            raise ValueError("Bo'lak yaratilmadi")
        join(parts, music, out, tmp, size, changes, tr)
    return out
