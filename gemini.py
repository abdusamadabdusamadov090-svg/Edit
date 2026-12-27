"""Gemini: qo'shiq so'zlarini vaqti bilan yozadi va eng yaxshi joyini tanlaydi."""
import base64, json, os, subprocess, tempfile, urllib.request

KEY = os.environ.get("GEMINI_API_KEY", "")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash")

PROMPT = """Listen to this audio. Return JSON only:
{"start": number, "end": number, "lines": [{"s": number, "e": number, "text": string}]}
start/end: the most catchy, recognizable part (usually the chorus), 15-30 seconds long,
beginning exactly where a sung phrase begins and ending where a phrase ends.
lines: every sung phrase between start and end, max 6 words each, with exact times in
seconds from the beginning of the file. Write the words in the language they are sung in
(Uzbek in Latin script). If there are no vocals, lines is []."""


def analyze(path):
    with tempfile.TemporaryDirectory() as tmp:
        mp3 = os.path.join(tmp, "a.mp3")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-t", "240", "-vn",
                        "-ac", "1", "-b:a", "64k", mp3], check=True)
        with open(mp3, "rb") as f:
            data = base64.b64encode(f.read()).decode()
    body = {"contents": [{"parts": [{"inlineData": {"mimeType": "audio/mp3", "data": data}},
                                    {"text": PROMPT}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
    with urllib.request.urlopen(req, timeout=180) as r:
        answer = json.load(r)
    parts = answer["candidates"][0]["content"]["parts"]
    res = json.loads("".join(p.get("text", "") for p in parts if not p.get("thought")))
    start = max(float(res.get("start", 0)), 0)
    end = float(res.get("end", start + 25))
    if end - start < 8:
        end = start + 20
    end = min(end, start + 45)
    lines = []
    for l in res.get("lines", []):
        a, b = float(l["s"]) - start, min(float(l["e"]), end) - start
        if b > 0.2 and a < end - start and str(l["text"]).strip():
            lines.append((max(a, 0), b, str(l["text"]).strip()))
    return start, end - start, sorted(lines)
