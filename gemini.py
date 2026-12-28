"""Gemini: qo'shiq so'zlarini vaqti bilan yozadi va eng yaxshi joyini tanlaydi."""
import base64, difflib, json, os, subprocess, tempfile, time, urllib.error, urllib.request

KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")

PICK = """Return JSON only: {"start": number, "end": number}
Pick the most catchy part of this song (usually the chorus), 15-30 seconds, starting exactly
where a sung phrase begins and ending where one ends. Seconds from the start of the file."""

WORDS = """Transcribe the singing in this clip with precise word timing. Return JSON only:
{"lines": [{"words": [{"w": string, "s": number, "e": number}]}]}
Include EVERY sung word, including repeats. s/e = seconds from the clip start when that word
is actually sung. One line per sung phrase, max 6 words. Keep the original language
(Uzbek in Latin script). Never invent or translate words. If unsure, listen again."""


def ask(body):
    """Model ishlamasa yoki band bo'lsa, zaxira modelga o'tadi."""
    errors = []
    for model in dict.fromkeys([MODEL, "gemini-3.5-flash-lite", "gemini-flash-latest"]):
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", "x-goog-api-key": KEY.strip()})
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            errors.append(f"{model}: {e.code} {e.read().decode(errors='replace')[:200]}")
            if e.code in (400, 401, 403):  # kalit yoki so'rov xato, boshqa model yordam bermaydi
                break
        except OSError as e:
            errors.append(f"{model}: {e}")
        time.sleep(3)
    raise RuntimeError("\n".join(errors))


def _call(src, start, length, prompt):
    with tempfile.TemporaryDirectory() as tmp:
        mp3 = os.path.join(tmp, "a.mp3")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.2f}", "-i", src,
                        "-t", f"{length:.2f}", "-vn", "-ac", "1", "-b:a", "128k", mp3], check=True)
        with open(mp3, "rb") as f:
            data = base64.b64encode(f.read()).decode()
    body = {"contents": [{"parts": [{"inlineData": {"mimeType": "audio/mp3", "data": data}},
                                    {"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0}}
    parts = ask(body)["candidates"][0]["content"]["parts"]
    return json.loads("".join(p.get("text", "") for p in parts if not p.get("thought")))


def section(res):
    """Javob {..} yoki [{..}] bo'lishi mumkin."""
    if isinstance(res, list):
        res = res[0] if res else {}
    return res


def phrases(res):
    """So'zlarni qanday shaklda qaytarsa ham qatorlarga yig'adi."""
    if isinstance(res, dict):
        res = res.get("lines") or res.get("words") or []
    if res and isinstance(res[0], dict) and "lines" in res[0]:
        res = [line for part in res for line in part["lines"]]
    if res and isinstance(res[0], dict) and ({"w", "word", "s", "start"} & res[0].keys()) and "words" not in res[0]:  # tekis so'zlar ro'yxati
        res = [res[i:i + 5] for i in range(0, len(res), 5)]
    return [line.get("words", []) if isinstance(line, dict) else line for line in res]


def seconds(v):
    """12.5, "12.5" yoki "0:12.5" ko'rinishidagi vaqtni soniyaga aylantiradi."""
    try:
        total = 0.0
        for part in str(v).strip().rstrip("s").split(":"):
            total = total * 60 + float(part)
        return total
    except ValueError:
        return None


def clean(words):
    """Kalit nomlari turlicha yoki vaqti chala bo'lgan so'zlarni bir shaklga keltiradi."""
    out = []
    for w in words:
        if not isinstance(w, dict):
            continue
        text = str(w.get("w") or w.get("word") or w.get("text") or "").strip()
        a = seconds(w.get("s", w.get("start")))
        if text and a is not None:
            out.append({"w": text, "s": a, "e": seconds(w.get("e", w.get("end")))})
    out.sort(key=lambda w: w["s"])
    for i, w in enumerate(out):  # tugash vaqti yo'q bo'lsa, keyingi so'zgacha
        if w["e"] is None or w["e"] <= w["s"]:
            nxt = out[i + 1]["s"] if i + 1 < len(out) else w["s"] + 0.5
            w["e"] = max(min(nxt, w["s"] + 0.6), w["s"] + 0.1)
    return out


def split(ws):
    """Qator: ko'pi bilan 4 so'z; tinish belgisi yoki pauzadan keyin yangisi."""
    out, cur = [], []
    for w in ws:
        if cur and (len(cur) == 4 or float(w["s"]) - float(cur[-1]["e"]) > 0.7
                    or str(cur[-1]["w"]).strip()[-1] in ".!?,;"):
            out.append(cur)
            cur = []
        cur.append(w)
    return out + [cur] if cur else out


def analyze(path, start=None, title="", lyrics=""):
    """(boshlanish, davomiylik, [(a, b, qator, [so'z boshlanishlari])]) qaytaradi."""
    if start is None:
        res = section(_call(path, 0, 240, PICK))
        start = max(seconds(res.get("start")) or 0, 0)
        length = min(max((seconds(res.get("end")) or start + 25) - start, 12), 40)
    else:
        length = 30
    prompt = WORDS
    if title:
        prompt += f"\nSong: {title}"
    if lyrics:
        prompt += ("\nThe user supplied the lyrics below. Use exactly their spelling and only "
                   "the words sung in this clip:\n" + lyrics)
    lines = []
    for words in phrases(_call(path, start, length, prompt)):
        ws = [w for w in clean(words) if 0 <= w["s"] < length]
        for ws in split(ws):
            a = float(ws[0]["s"])
            b = min(max(float(ws[-1]["e"]), a + 0.3), length)
            lines.append((a, b, " ".join(str(w["w"]).strip() for w in ws),
                          *[float(w["s"]) for w in ws]))
    return start, length, sorted(lines)
