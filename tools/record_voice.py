"""Records the game's voice with OpenAI, from a page where you can listen and redo any line.

    python3 tools/record_voice.py          then open http://localhost:8132/tools/record_voice.html

Each phrase is its own request and its own file: voice-recording/<f or m>/clips/<key>.wav.
"Use in the game" packs a finished set into voice-<f or m>.mp3 and .json beside
abc-balloon-pop.html (the ones it replaces go to voice-recording/replaced/). Nothing is published.

The API key comes from the OPENAI_API_KEY environment variable or the macOS Keychain, where
move-arcade/tools/save_openai_key.py saves it. It is only ever sent to OpenAI: never to the page,
a file or the log. Needs only Python and lame.

OpenAI shuts gpt-4o-mini-tts down on 2027-01-06; after that this needs another model.
The keys must match the ones in the game's `L` line helpers.
"""
import array, http.server, json, math, os, re, shutil, subprocess, sys, tempfile, time
import urllib.error, urllib.request, wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("RECORD_OUT", ROOT / "voice-recording"))
GAME = Path(os.environ.get("RECORD_GAME", ROOT))  # these three are changed only by tests
API = os.environ.get("RECORD_API_BASE", "https://api.openai.com/v1")
MODEL = "gpt-4o-mini-tts"
VOICES = {"alloy", "ash", "ballad", "cedar", "coral", "echo", "fable", "marin", "nova", "onyx", "sage", "shimmer", "verse"}
SR = 24000  # the API's pcm format: 24 kHz, 16-bit, mono
TRIES = 3
WORDS = re.search(r'WORDS = """(.*?)"""', (ROOT / "tools/make_voice.py").read_text(), re.S)[1].split()
# the look-alike words in "Find the word"
ALIKE = re.search(r"const ALIKE = .*?`(.*?)`", (ROOT / "abc-balloon-pop.html").read_text(), re.S)[1]
LOOK_WORDS = sorted(set(WORDS) | {w for part in re.split(r"[|\n]", ALIKE) if ":" in part for w in part.split(":")[1].split()})
LETTERS = "abcdefghijklmnopqrstuvwxyz"


class Problem(Exception):
    pass


def phrases():
    """{key: (group, text, extra direction for the voice)}"""
    p = {"hello": ("Greetings and praise", "Let's spell with balloons!", ""),
         "how": ("Greetings and praise", "Drag the balloons to the basket.", ""),
         "levelup": ("Greetings and praise", "Wow! Now the words get longer!", "")}
    for i, t in enumerate(["Great spelling!", "You did it!", "Super job!", "Awesome!", "Up, up and away!", "Wow, look at it go!"]):
        p[f"praise{i}"] = ("Greetings and praise", t, "")
    for c in LETTERS:
        p[f"l_{c}"] = ("Letter names", f"{c.upper()}.",
                       f"Say only the name of the letter {c.upper()}, as in the alphabet song, not the sound it makes.")
    for c in LETTERS:
        p[f"find_{c}"] = ("Find the letter", f"Find the letter {c.upper()}.", "Say the letter's name clearly at the end.")
    for w in WORDS:
        p[f"ask_{w}"] = ("Let's spell", f"Let's spell {w}.", "")
    for w in WORDS:
        p[f"spells_{w}"] = ("Spells", f"spells {w}!",
                            "This finishes a sentence such as 'C, A, T, spells cat!', so don't sound like you're starting a new one.")
    p["hello_read"] = ("Find the word", "Let's find the word!", "")
    p["how_read"] = ("Find the word", "Tap the word that matches the picture.", "")
    p["levelup_read"] = ("Find the word", "Wow! Now the words look more alike!", "")
    for w in WORDS:
        p[f"pick_{w}"] = ("Which word says…", f"Which word says {w}?", f"Say the word '{w}' especially clearly.")
    for w in LOOK_WORDS:
        p[f"w_{w}"] = ("Words by themselves", f"{w.capitalize()}.", f"Say only the single word '{w}', clearly.")
    return p


PHRASES = phrases()


def api_key():
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if key:
        return key
    r = subprocess.run(["security", "find-generic-password", "-s", "move-arcade-openai", "-w"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def speak(text, voice, vibe, patience=4):
    key = api_key()
    if not key:
        raise Problem("No API key saved yet.")
    body = {"model": MODEL, "voice": voice, "input": text, "instructions": vibe, "response_format": "pcm"}
    req = urllib.request.Request(API + "/audio/speech", json.dumps(body).encode(),
                                 {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            pcm = r.read()
    except urllib.error.HTTPError as e:
        if e.code == 401:  # OpenAI's own message repeats part of the key
            raise Problem("OpenAI didn't accept the API key. Save it again.")
        try:
            err = json.loads(e.read())["error"]
        except Exception:
            err = {}
        if err.get("code") == "insufficient_quota":
            raise Problem("The OpenAI account has no credit. Add some under Billing on platform.openai.com.")
        if (e.code == 429 or e.code >= 500) and patience:  # too many requests at once, or a hiccup
            time.sleep(3 * (5 - patience))
            return speak(text, voice, vibe, patience - 1)
        raise Problem(f"OpenAI error {e.code}: {err.get('message') or 'no details'}")
    except OSError as e:
        raise Problem(f"Couldn't reach OpenAI: {e}")
    return array.array("h", pcm[: len(pcm) // 2 * 2])


def tidy(a):
    """Cut the silence off both ends and make every clip equally loud."""
    win = SR // 100
    loud = [math.sqrt(sum(x * x for x in a[i:i + win]) / win) for i in range(0, len(a) - win + 1, win)]
    if not loud or max(loud) < 200:
        return None
    on = [i for i, v in enumerate(loud) if v > 0.012 * max(loud)]
    # A little room each side; soft endings (fish, fox) need more.
    a = a[max(0, on[0] * win - SR // 25):(on[-1] + 1) * win + SR // 11]
    gain = 0.89 * 32767 / max(max(a), -min(a))
    out = array.array("h", (int(x * gain) for x in a))
    for i in range(min(SR // 125, len(out) // 4)):  # no clicks at the ends
        f = i / (SR / 125)
        out[i] = int(out[i] * f)
        out[-1 - i] = int(out[-1 - i] * f)
    return out


def odd(key, seconds):
    """Is this an unlikely length for the phrase? Then something was probably added or left out."""
    text = PHRASES[key][1]
    lo, hi = (0.15, 1.3) if key.startswith("l_") else (0.02 * len(text) + 0.15, 0.13 * len(text) + 1.1)
    return not lo <= seconds <= hi


def write_wav(path, a):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, SR, 0, "NONE", ""))
        w.writeframes(a.tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        return array.array("h", w.readframes(w.getnframes()))


def clip_file(tag, key):
    return OUT / tag / "clips" / f"{key}.wav"


def seconds_of(path):
    with wave.open(str(path), "rb") as w:
        return round(w.getnframes() / SR, 2)


def keep_old(path, name):
    if path.exists():
        (OUT / "replaced").mkdir(parents=True, exist_ok=True)
        shutil.move(path, OUT / "replaced" / f"{time.strftime('%Y%m%d-%H%M%S')}-{name}")


def record(req):
    tag, key, voice, vibe = (req.get(k) for k in ("tag", "key", "voice", "vibe"))
    if tag not in ("f", "m") or key not in PHRASES:
        raise Problem("Unknown phrase.")
    if voice not in VOICES:
        raise Problem("Pick a voice first.")
    if not isinstance(vibe, str) or not vibe.strip() or len(vibe) > 2000:
        raise Problem("The Vibe text is empty or too long.")
    _, text, extra = PHRASES[key]
    best = None
    for _ in range(TRIES):
        a = tidy(speak(text, voice, f"{vibe.strip()} {extra}".strip()))
        if a is None:
            continue
        best = a
        if not odd(key, len(a) / SR):
            break
    if best is None:
        raise Problem(f"OpenAI sent silence for: {text}")
    path = clip_file(tag, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    keep_old(path, f"{tag}-{path.name}")
    part = path.with_suffix(".part")
    write_wav(part, best)
    part.rename(path)
    seconds = seconds_of(path)
    return {"seconds": seconds, "odd": odd(key, seconds)}


def use(req):
    tag = req.get("tag")
    if tag not in ("f", "m"):
        raise Problem("Unknown voice.")
    missing = [k for k in PHRASES if not clip_file(tag, k).exists()]
    if missing:
        raise Problem(f"{len(missing)} phrases aren't recorded yet.")
    gap = array.array("h", bytes(2 * int(0.35 * SR)))
    sound, index = array.array("h"), {}
    for key in PHRASES:
        a = read_wav(clip_file(tag, key))
        sound.extend(gap)
        index[key] = [round(len(sound) / SR, 3), round(len(a) / SR, 3)]
        sound.extend(a)
    sound.extend(gap)
    with tempfile.TemporaryDirectory() as d:
        write_wav(Path(d) / "voice.wav", sound)
        subprocess.run(["lame", "--quiet", "-m", "m", "-b", "64", f"{d}/voice.wav", f"{d}/voice.mp3"], check=True)
        for ext in ("mp3", "json"):
            keep_old(GAME / f"voice-{tag}.{ext}", f"voice-{tag}.{ext}")
        shutil.move(f"{d}/voice.mp3", GAME / f"voice-{tag}.mp3")
    (GAME / f"voice-{tag}.json").write_text(json.dumps(index, separators=(",", ":")))
    return {"seconds": round(len(sound) / SR)}


def status():
    clips = {t: {k: seconds_of(clip_file(t, k)) for k in PHRASES if clip_file(t, k).exists()} for t in "fm"}
    return {"key": bool(api_key()), "voices": sorted(VOICES),
            "phrases": [{"key": k, "group": g, "text": t} for k, (g, t, _) in PHRASES.items()],
            "clips": clips, "odd": {t: [k for k, s in c.items() if odd(k, s)] for t, c in clips.items()}}


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args):
        super().__init__(*args, directory=str(ROOT))

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *args):
        pass

    def local(self):
        """Only this computer's own page may use the API: other sites could otherwise spend the credit."""
        host, port, origin = self.headers.get("Host", ""), self.server.server_address[1], self.headers.get("Origin")
        return host in (f"localhost:{port}", f"127.0.0.1:{port}") and origin in (None, f"http://{host}")

    def reply(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/status":
            return self.reply(200, status()) if self.local() else self.reply(403, {"error": "Not allowed."})
        m = re.fullmatch(r"/api/clip/([fm])/(\w+)(\?.*)?", self.path)
        if m:
            path = clip_file(m[1], m[2])
            if m[2] not in PHRASES or not path.exists():
                return self.reply(404, {"error": "Not recorded."})
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        super().do_GET()

    def do_POST(self):
        job = {"/api/record": record, "/api/use": use}.get(self.path)
        if not job:
            return self.reply(404, {"error": "Not found."})
        if not self.local() or self.headers.get("Content-Type") != "application/json":
            return self.reply(403, {"error": "Not allowed."})
        try:
            size = int(self.headers.get("Content-Length") or 0)
            req = json.loads(self.rfile.read(size)) if size < 20000 else None
            if not isinstance(req, dict):
                raise Problem("Bad request.")
            self.reply(200, job(req))
        except Problem as e:
            self.reply(400, {"error": str(e)})
        except ValueError:
            self.reply(400, {"error": "Bad request."})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8132
    print(f"Open http://localhost:{port}/tools/record_voice.html   (Ctrl+C stops it)", flush=True)
    try:
        http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
