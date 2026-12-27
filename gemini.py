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


def analyze(path, start=None, title="", lyrics=""):
    """(boshlanish, davomiylik, [(a, b, qator, [so'z boshlanishlari])]) qaytaradi."""
    if start is None:
        res = _call(path, 0, 240, PICK)
        start = max(float(res["start"]), 0)
        length = min(max(float(res["end"]) - start, 12), 40)
    else:
        length = 30
    prompt = WORDS
    if title:
        prompt += f"\nSong: {title}"
    if lyrics:
        prompt += ("\nThe user supplied the lyrics below. Use exactly their spelling and only "
                   "the words sung in this clip:\n" + lyrics)
    lines = []
    for line in _call(path, start, length, prompt).get("lines", []):
        ws = [w for w in line.get("words", []) if str(w.get("w", "")).strip()
              and 0 <= float(w["s"]) < length]
        if ws:
            a = float(ws[0]["s"])
            b = min(max(float(ws[-1]["e"]), a + 0.3), length)
            lines.append((a, b, " ".join(str(w["w"]).strip() for w in ws),
                          *[float(w["s"]) for w in ws]))
    return start, length, sorted(lines)
