#!/usr/bin/env python3
"""OffBeat: local backend (Python stdlib only).

Runs YuE2-3B through audio.cpp's `audiocpp_cli` (Metal), one process per stage, so a
job can really be cancelled and memory is released between songs. Serves the web UI
from web/ and saves every song (audio + score + semantic tokens + settings) to outputs/.
"""
import bisect, contextlib, fcntl, glob, importlib, json, os, random, re, shutil, signal, subprocess, sys, threading, time, traceback, unicodedata, uuid, zipfile
from fractions import Fraction
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, quote, unquote, parse_qs

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "web")
OUT = os.path.join(ROOT, "outputs")
SONGS = os.path.join(OUT, "songs")
UPLOADS = os.path.join(OUT, "uploads")
MODELS = os.path.join(ROOT, "models")
YUE = os.path.join(MODELS, "Yue2-3B-GGUF")
LOGS = os.path.join(ROOT, "logs")
ENGINE = os.path.join(ROOT, "engine")      # the pinned audio.cpp build from ./install_engine.sh
PORT = int(os.environ.get("STUDIO_PORT", "7870"))
HOSTS = {"127.0.0.1", "localhost", "::1"} | {h.strip().lower() for h in os.environ.get("STUDIO_HOSTS", "").split(",") if h.strip()}
MAX_JSON, MAX_UPLOAD = 16 << 20, 4 << 30
FPS = 25          # semantic frames per second of audio
LEAD = 35         # frames the audio runs ahead of a score without chords (from audio.cpp style_change); else score_lead()
THREADS = os.environ.get("AUDIOCPP_THREADS", "4")

os.environ.setdefault("UV_SYSTEM_CERTS", "1")   # uv skips the macOS keychain by default: behind a TLS proxy every numpy tool fails

for d in (SONGS, UPLOADS, LOGS):
    os.makedirs(d, exist_ok=True)


def find_cli(name):
    for p in (os.environ.get("AUDIOCPP_BIN_DIR", ""), ENGINE, "/opt/homebrew/bin", "/opt/homebrew/opt/audio-cpp/libexec/bin"):
        if p and os.path.exists(os.path.join(p, name)):
            return os.path.join(p, name)
    return shutil.which(name)


CLI = find_cli("audiocpp_cli")
NO_ENGINE = "The audio.cpp engine is not installed. Run ./install_engine.sh"


def engine_version():
    """(0, 9, 9) for the installed audio.cpp, or () when there is none or it cannot say."""
    if CLI and not hasattr(engine_version, "cached"):
        try:
            out = subprocess.run([CLI, "--version"], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        m = re.search(r"audio\.cpp (\d+)\.(\d+)\.(\d+)", out)
        engine_version.cached = tuple(int(x) for x in m.groups()) if m else ()
    return getattr(engine_version, "cached", ())

MAIN_MODELS = [  # (key, file, label)
    ("q8_0", "yue2-3b-q8_0.gguf", "Q8_0 · 4.3 GB · recommended"),
    ("q4_0", "yue2-3b-q4_0.gguf", "Q4_0 · 2.7 GB · lighter"),
    ("bf16", "yue2-3b-bf16.gguf", "BF16 · 7.3 GB · reference"),
]
VAES = [
    ("f16", "yue2-vae-f16.gguf", "VAE F16"),
    ("f32", "yue2-vae-f32.gguf", "VAE F32 · finest"),
]
FLASH = os.path.join(MODELS, "ACE-Music-V1-Flash-GGUF")
FLASH_MODELS = [
    ("q8_0", "ace-music-v1-flash-q8_0.gguf", "Q8_0 · 6.8 GB · recommended"),
    ("q4_0", "ace-music-v1-flash-q4_0.gguf", "Q4_0 · 4.9 GB · lighter, may drop words"),
    ("f16", "ace-music-v1-flash-f16.gguf", "F16 · 10.3 GB · reference"),
]
TOOLS = {
    "sheetsage2": os.path.join(MODELS, "SheetSage2-GGUF", "sheetsage2-orig.gguf"),
    "asr": os.path.join(MODELS, "Qwen3-ASR-1.7B-GGUF", "qwen3-asr-1.7b-q8_0.gguf"),
    "separator": os.path.join(MODELS, "Mel-Band-RoFormer-GGUF", "mel-band-roformer-q8_0.gguf"),
    "stems": os.path.join(MODELS, "HTDemucs-6stems-GGUF", "htdemucs-6stems-q8_0.gguf"),
    "aligner": os.path.join(MODELS, "Qwen3-ForcedAligner-0.6B-GGUF", "qwen3-forced-aligner-0.6b-q8_0.gguf"),
    "vad": os.path.join(MODELS, "silero_vad"),
    "tagger": os.path.join(MODELS, "CED-GGUF", "ced-tiny-f32.gguf"),
    "midi": os.path.join(MODELS, "Dettato-GGUF", "dettato-f16.gguf"),
    "ace": os.path.join(MODELS, "ACE-Step1.5-GGUF", "turbo", "ace-step-1.5-turbo-bf16.gguf"),
    "restore": os.path.join(MODELS, "Apollo-GGUF", "apollo-orig.gguf"),
}
LORAS = os.path.join(MODELS, "loras")
os.makedirs(LORAS, exist_ok=True)

import audiolab, qc, rights  # noqa: E402  (local modules, stdlib + ffmpeg only)


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def read_text(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return default


def write_json(path, obj):
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())   # unique: concurrent writers never collide
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def new_id():
    return time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]


def song_dir(sid):
    if not re.fullmatch(r"[0-9A-Za-z_-]+", sid or ""):
        raise ValueError("bad song id")
    return os.path.join(SONGS, sid)


META_LOCK = threading.RLock()


def update_meta(sid, change):
    """Read-modify-write one song's meta.json under a lock. change: a dict to merge, or fn(meta) editing it in place.
    Jobs run for minutes while the UI renames and stars songs: never write back a meta that was read earlier."""
    path = os.path.join(song_dir(sid), "meta.json")
    with META_LOCK:
        meta = read_json(path)
        if not meta:
            raise ValueError("song not found: %s" % sid)
        if callable(change):
            change(meta)
        else:
            meta.update(change)
        write_json(path, meta)
        return meta


def log_edit(meta, what):
    meta.setdefault("edits", []).append({"t": time.time(), "what": what})


def song_file(sid, name):
    """A file inside a song's folder (song.wav, stems/drums.wav, ...). Raises on anything that points outside it."""
    root = os.path.realpath(song_dir(sid))
    path = os.path.realpath(os.path.join(root, name or "song.wav"))
    if not path.startswith(root + os.sep):
        raise ValueError("bad file name: %s" % name)
    return path


def file_title(title):
    """A song title as part of a file name: letters of any script (with their vowel signs), digits, - and _."""
    keep = "".join(c for c in title or "" if c in " -_" or unicodedata.category(c)[0] in "LMN")
    return "-".join(keep.split())[:40] or "song"


def encode_preview(wav):
    """AAC copy next to a WAV, for the browser. Returns its path."""
    out = os.path.splitext(wav)[0] + ".m4a"
    subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "256000", wav, out],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return out


def strip_chords(abc):
    """Melody-only ABC: drop quoted chord symbols ("Am7") from music lines (cover workflow)."""
    out = []
    for line in abc.splitlines():
        if re.match(r"^[A-Za-z]:", line) or line.startswith("%"):
            out.append(line)
        else:
            out.append(re.sub(r'"[^"]*"', "", line))
    return "\n".join(out)


NOTE_RE = re.compile(r"[A-Ga-g]")


def voice_has_notes(abc, name):
    on, found = False, False
    for line in (abc or "").splitlines():
        if line.startswith("V:"):
            on = line.replace(" ", "").startswith("V:" + name) and "clef" not in line
        elif on and "|" in line and not line.startswith("w:"):
            if NOTE_RE.search(re.sub(r'"[^"]*"', "", line)):
                found = True
    return found


def lead_to_vocal(abc):
    """Instrumental source: SheetSage2 puts the lead melody in "V: Ins" and leaves "V: Vocal" as rests, so YuE2
    would sing nothing. Swap the two voices' music, block by block, so the lead melody becomes the sung line."""
    if voice_has_notes(abc, "Vocal") or not voice_has_notes(abc, "Ins"):
        return abc, False
    lines = abc.splitlines()
    out, i = [], 0
    while i < len(lines):
        line = lines[i]
        if line.replace(" ", "") == "V:Vocal":
            j = i + 1
            vocal = []
            while j < len(lines) and not lines[j].startswith("V:") and not lines[j].startswith("%"):
                vocal.append(lines[j]); j += 1
            if j < len(lines) and lines[j].replace(" ", "") == "V:Ins":
                k = j + 1
                ins = []
                while k < len(lines) and not lines[k].startswith("V:") and not lines[k].startswith("%"):
                    ins.append(lines[k]); k += 1
                out += [line] + ins + [lines[j]] + vocal
                i = k
                continue
        out.append(line)
        i += 1
    return "\n".join(out), True


SUNG = ("verse", "chorus", "pre-chorus", "prechorus", "bridge", "hook", "refrain")


def fit_sections(abc, lyrics):
    """A transcribed instrumental is labelled only "% intro"/"% outro", and YuE2 hums through those. When the lyrics
    have sung sections but the score has none, relabel the score's vocal blocks to follow the lyric sections
    (sized by line count; first block stays the intro, last the outro). Returns (abc, changed)."""
    secs = [l[2:].strip().lower() for l in abc.splitlines() if l.startswith("% ")]
    if any(x in SUNG for x in secs):
        return abc, False
    plan, cur = [], None
    for line in (lyrics or "").splitlines():
        t = line.strip()
        m = re.match(r"^\[([^\]]+)\]$", t)
        if m:
            cur = [m.group(1).strip().lower(), 0]
            plan.append(cur)
        elif t and cur is not None:
            cur[1] += 1
    sung = [x for x in plan if x[1] > 0]
    if not sung:
        return abc, False
    lines = [l for l in abc.splitlines() if not l.startswith("% ")]
    starts = [i for i, l in enumerate(lines) if l.replace(" ", "") == "V:Vocal"]
    if len(starts) < len(sung) + 1:
        return abc, False
    head = 1 if len(starts) >= len(sung) + 3 else 0
    tail = 1 if len(starts) >= len(sung) + 3 else 0
    def bars(i):  # bars in the vocal block that starts at line i
        n = 0
        for l in lines[i + 1:]:
            if l.startswith("V:"):
                break
            z = re.match(r"^Z(\d*)\|", l.strip())
            n += int(z.group(1) or 1) if z else l.count("|")
        return max(1, n)
    mid = starts[head:len(starts) - tail]
    weights = [bars(i) for i in mid]
    total_bars, total_lines = float(sum(weights)), float(sum(n for _, n in sung))
    labels, k, acc, done_lines = {}, 0, 0.0, 0
    if head:
        labels[starts[0]] = "intro"
    for idx, (name, n) in enumerate(sung):
        # start this section at the first block whose bar position reaches its share of the lyrics
        target = total_bars * done_lines / total_lines
        while k < len(mid) - (len(sung) - idx) and acc + weights[k] / 2.0 < target:
            acc += weights[k]
            k += 1
        labels[mid[k]] = name
        acc += weights[k]
        k += 1
        done_lines += n
    if tail:
        labels[starts[-1]] = "outro"
    out = []
    for i, l in enumerate(lines):
        if i in labels:
            out.append("% " + labels[i])
        out.append(l)
    return "\n".join(out), True


def bars_of(line):
    """[(text, length in bars)] of one music line: a "Z4|" rest is four bars, not one."""
    return [(b, int(b.strip()[1:] or 1) if re.fullmatch(r"\s*Z\d*\s*", b) else 1) for b in line.split("|")[:-1]]


def score_lines(abc):
    """Yields (start second, end second, seconds per bar, seconds per unit note, section or None, line) for every music
    line of the score's vocal voice. The section name comes with its first line."""
    bar, whole, unit, seconds, name, vocal = 1.0, 2.0, 1 / 16.0, 0.0, None, False
    for line in (abc or "").splitlines():
        line = line.strip()
        try:
            if line.startswith("M:"):
                bar = float(Fraction(line[2:].strip()))
            elif line.startswith("L:"):
                unit = float(Fraction(line[2:].strip()))
            elif line.startswith("Q:"):
                note, tempo = line[2:].split("=")
                whole = 60 / (float(tempo) * float(Fraction(note.strip())))
        except (ValueError, ZeroDivisionError):
            continue
        if line.startswith("% "):
            name = line[2:].strip()
        elif line.startswith("V:"):
            vocal = line.replace(" ", "").startswith("V:Vocal")
        elif vocal and "|" in line and not line.startswith(("w:", "%")):
            start, n = seconds, sum(n for _, n in bars_of(line))
            seconds += n * bar * whole
            yield start, seconds, bar * whole, unit * whole, name, line
            name = None


NOTE = re.compile(r"([_^=]*[A-Ga-gz][,']*)(\d*)(/?\d*)(-?)")      # pitch or rest, length, divisor, tie


def note_units(num, div):
    return float(num or 1) / (float(div[1:] or 2) if div else 1)


def vocal_onsets(abc):
    """Start second (score time) of every sung note of the score; a tied note counts once."""
    out, tied = [], False
    for t, _, bar, unit, _, line in score_lines(abc):
        for text, n in bars_of(line):
            x = t
            for pitch, num, div, tie in NOTE.findall(re.sub(r'"[^"]*"', "", text)):
                if pitch != "z" and not tied:
                    out.append(x)
                tied = tie == "-"
                x += note_units(num, div) * unit
            t += n * bar
    return out


def score_lead(abc):
    """Seconds the audio runs ahead of its written score, read from the score: it opens with rests up to the first
    chord, and the audio starts about there. Median error 0.2 s on 12 songs, against 0.7 s for the fixed 1.4 s used
    before, which stays for scores without chords. fit_lead() measures it once the words of a take are known."""
    for t, _, bar, unit, _, line in score_lines(abc):
        for text, n in bars_of(line):
            if '"' in text:
                return t + sum(note_units(num, div) * unit for _, num, div, _ in NOTE.findall(text[:text.index('"')]))
            t += n * bar
    return LEAD / FPS


DRIFT_SPAN = 120         # seconds of singing from which a tempo drift can be told from chance


def fit_lead(abc, words):
    """The lead measured on a take: the shift that puts most sung words on a written note. {"lead"}, plus "lead_drift"
    [change per second, middle of the song] for long songs: scores round the tempo, and over 4 minutes that added up to
    0.6 s. None when there are too few words, or when the two halves of the song do not agree. Measured on 12 songs:
    accepted on 10, where a lead fitted on the first half put 82% of the second half's words on a note (score_lead()
    61%, fixed 1.4 s 47%); on a 4 minute song the drift raised that from 68% to 86%."""
    notes, starts, prior = vocal_onsets(abc), [w["t0"] for w in words], score_lead(abc)
    if len(starts) < 20 or not notes:
        return None
    mid = round((starts[0] + starts[-1]) / 2, 1)

    def hits(part, lead):
        near = ((w + lead, bisect.bisect(notes, w + lead)) for w in part)
        return sum(1 for x, k in near if any(abs(n - x) < 0.12 for n in notes[max(0, k - 1):k + 1]))

    def best(part):
        return max((hits(part, k / 50.0), -abs(k / 50.0 - prior), k / 50.0) for k in range(-25, int(50 * max(4, prior + 1))))

    def moved(drift):
        return [w + drift * (w - mid) for w in starts]
    drift = 0
    if starts[-1] - starts[0] >= DRIFT_SPAN:
        drift = max((best(moved(k / 2000.0))[:2], -abs(k), k / 2000.0) for k in range(-16, 17))[2]
    starts = moved(drift)
    whole, a, b = best(starts), best(starts[:len(starts) // 2]), best(starts[len(starts) // 2:])
    if whole[0] < 0.7 * len(starts) or abs(a[2] - b[2]) > 0.3:
        return None
    return dict({"lead": whole[2]}, **({"lead_drift": [drift, mid]} if drift else {}))


def song_lead(meta, abc):
    """The song's measured lead if its take check found one, else the one its score suggests."""
    return meta["lead"] if meta.get("lead") is not None else score_lead(abc)


def score_clock(meta, abc):
    """Function: second of the written score -> second of the song's audio."""
    lead, (drift, mid) = song_lead(meta, abc), meta.get("lead_drift") or (0, 0)
    return lambda t: (t - lead + drift * mid) / (1 + drift)


def score_sections(abc, meta=None, end=None):
    """[{t, name}] of each '% section' of a score, in audio time. end: the song's length, when it may stop early."""
    clock = score_clock(meta or {}, abc)
    found = [{"t": round(max(0.0, clock(start)), 1), "name": name} for start, _, _, _, name, _ in score_lines(abc) if name]
    return [x for x in found if not end or x["t"] < end - 0.5]


def score_length(abc):
    """Seconds of music written in a score, in audio time."""
    end = max((line[1] for line in score_lines(abc)), default=0)
    return max(0.0, end - score_lead(abc)) if end else 0


def title_from(lyrics, style):
    for line in (lyrics or "").splitlines():
        s = line.strip()
        if s and not s.startswith("["):
            return s[:48]
    return (style or "Untitled").split(",")[0][:48] or "Untitled"


# --------------------------------------------------------------------------------------------- jobs

class Cancelled(Exception):
    pass


class Job:
    def __init__(self, kind, params):
        self.id = uuid.uuid4().hex[:10]
        self.kind = kind
        self.params = params
        self.status = "queued"
        self.stage = ""
        self.stages = []        # labels of planned stages
        self.stage_index = 0
        self.progress = 0.0     # 0..1 within the job (best effort)
        self.detail = ""
        self.error = ""
        self.result = None      # {"song": id} or {"transcript": {...}} ...
        self.created = time.time()
        self.started = None
        self.finished = None
        self.proc = None
        self.cancel = False
        self.title = params.get("title") or ""
        self.tracker = None
        self.outputs = {}
        self.eta = None
        self.temp = []          # scratch folders, removed when the job ends however it ends

    def scratch(self, path):
        self.temp.append(path)
        os.makedirs(path, exist_ok=True)
        return path

    def new_song(self):
        """(song id, its work folder): finish_song() turns the folder into the song."""
        sid = new_id()
        return sid, self.scratch(os.path.join(SONGS, ".work-" + sid))

    def cleanup(self):
        """Drop scratch folders; a failed job's engine log is kept in logs/ for diagnosis."""
        for d in self.temp:
            run_log = os.path.join(d, "run.log")
            if self.status == "failed" and os.path.exists(run_log):
                shutil.copy(run_log, os.path.join(LOGS, "failed-%s-%s.log" % (self.kind, self.id)))
            shutil.rmtree(d, ignore_errors=True)
        self.temp = []

    def public(self):
        return {"id": self.id, "kind": self.kind, "status": self.status, "stage": self.stage,
                "stages": self.stages, "stage_index": self.stage_index, "progress": round(self.progress, 3),
                "detail": self.detail, "eta": self.eta, "error": self.error, "group": self.params.get("group"),
                "take": self.params.get("take"), "result": self.result, "title": self.title,
                "song": self.params.get("song") or self.params.get("parent"),
                "created": self.created, "started": self.started, "finished": self.finished,
                "elapsed": round((self.finished or time.time()) - self.started, 1) if self.started else 0}


JOBS = {}
QUEUE = []
LOCK = threading.Lock()
WAKE = threading.Condition(LOCK)


def submit(kind, params):
    job = Job(kind, params)
    enqueue(job)
    save_queue()
    log("queued", job.kind, job.id)
    return job


def enqueue(job):
    with LOCK:
        JOBS[job.id] = job
        QUEUE.append(job)
        WAKE.notify_all()


PERSIST = False      # main() turns this on: tests and tools that import this module must not touch the saved queue
SAVE_LOCK = threading.Lock()


def save_queue():
    """Remember unfinished work so a restart or crash does not lose it (outputs/queue.json)."""
    if not PERSIST:
        return
    with SAVE_LOCK:
        with LOCK:
            jobs = [{"id": j.id, "kind": j.kind, "params": j.params, "created": j.created, "running": j.status == "running"}
                    for j in sorted(JOBS.values(), key=lambda j: j.created) if j.status in ("queued", "running")]
        write_json(os.path.join(OUT, "queue.json"), jobs)


def restore_queue():
    """Queued jobs go back in the queue. A job that was running is listed as failed, not restarted by itself: if it was
    what took the Mac down, retrying it on every start would loop."""
    for e in read_json(os.path.join(OUT, "queue.json"), []) or []:
        if e.get("kind") not in RUNNERS:
            continue
        job = Job(e["kind"], e.get("params") or {})
        job.id, job.created = e["id"], e["created"]
        if e.get("running"):
            job.status, job.finished = "failed", time.time()
            job.error = "Interrupted: OffBeat stopped while this was running. Retry to run it again."
            JOBS[job.id] = job
        else:
            enqueue(job)
    save_queue()


def retry_job(jid):
    old = JOBS.get(jid)
    if not old or old.status not in ("failed", "cancelled"):
        raise ValueError("only a failed or stopped job can be retried")
    job = submit(old.kind, old.params)
    with LOCK:
        JOBS.pop(jid, None)
    return job


RATES_PATH = os.path.join(OUT, "rates.json")
DEFAULT_RATES = {"load_s": 7.0, "abc_tps": 50.0, "sem_tps": 50.0, "nar_ms_frame_step": 1.3, "nar_fixed_s": 2.5,
                 "vae_ms_frame": 2.3, "abc_tok_base": 240.0, "abc_tok_line": 45.0,
                 # ACE Music v1 Flash: music tokens/s, then seconds per second of audio on the Neural Engine / GPU decoder
                 "flash_load_s": 14.0, "flash_abc_s": 12.0, "flash_tps": 85.0, "flash_ane_s": 0.38, "flash_gpu_s": 0.9}
RATES = dict(DEFAULT_RATES, **(read_json(RATES_PATH, {}) or {}))


def lyric_lines(p):
    return len([l for l in (p.get("lyrics") or "").splitlines() if l.strip()])


def abc_tokens_est(p):
    """The score covers the whole song (not capped by max length): ~240 + 45 tokens per lyric line."""
    return RATES["abc_tok_base"] + RATES["abc_tok_line"] * lyric_lines(p)


def expected_seconds(p, abc_text=None):
    """Rough song length: from a supplied score, else from the lyrics; capped by max_seconds."""
    est = None
    if abc_text:
        est = score_length(abc_text)
    if not est:
        lines = [l.strip() for l in (p.get("lyrics") or "").splitlines() if l.strip()]
        words = sum(1 for l in lines if not l.startswith("["))
        tags = sum(1 for l in lines if l.startswith("["))
        est = 10 + words * 4.2 + tags * 5
    est = max(30.0, min(330.0, est))
    if p.get("max_seconds"):
        est = min(est, float(p["max_seconds"]))
    return est


class Tracker:
    """Stage plan for a job: [label, expected seconds, end marker]. Markers come from the engine's TIMING lines."""

    def __init__(self, job, plan):
        self.job, self.plan, self.i, self.t0 = job, plan, 0, time.time()
        job.stages = [p[0] for p in plan]
        job.stage, job.stage_index = plan[0][0], 0
        job.eta = sum(p[1] for p in plan)

    def line(self, text):
        for k in range(self.i, len(self.plan)):
            marker = self.plan[k][2]
            if marker and marker in text:
                self.i, self.t0 = k + 1, time.time()
                if self.i < len(self.plan):
                    self.job.stage, self.job.stage_index = self.plan[self.i][0], self.i
                break

    def tick(self):
        if self.i >= len(self.plan):
            return
        total = sum(p[1] for p in self.plan) or 1
        done = sum(p[1] for p in self.plan[:self.i])
        cur = self.plan[self.i][1]
        el = time.time() - self.t0
        frac = min(0.95, el / cur) if cur else 0.95
        self.job.progress = min(0.98, (done + frac * cur) / total)
        rest = sum(p[1] for p in self.plan[self.i + 1:])
        self.job.eta = round(max(cur - el, cur * 0.05) + rest)


def song_plan(p, plan_needed, seconds, steps, sampling_frames=None, render_only=False):
    r = RATES
    frames = seconds * FPS
    abc_tokens = abc_tokens_est(p)
    plan = [["Starting engine", r["load_s"], "yue2.request "]]
    if plan_needed:
        plan.append(["Writing score", abc_tokens / r["abc_tps"], "yue2.semantic.abc_generate_ms"])
    if not render_only:
        plan.append(["Singing", (sampling_frames if sampling_frames is not None else frames) / r["sem_tps"],
                     "yue2.semantic_ms "])
    plan.append(["Rendering acoustics", r["nar_fixed_s"] + frames * steps * r["nar_ms_frame_step"] / 1000.0,
                 "yue2.nar_ms "])
    plan.append(["Decoding audio", frames * r["vae_ms_frame"] / 1000.0 + 2, "yue2.vae_decode_ms "])
    return plan


def timing(logtxt, key):
    return [float(x) for x in re.findall(r"\] %s ([\d.]+)" % re.escape(key), logtxt)]


def calibrate(logtxt, steps, lines=0):
    """Update the measured speeds from one run's TIMING lines (exponential average)."""
    try:
        new = {}
        abc_ms = timing(logtxt, "yue2.semantic.abc_generate_ms")
        emitted = timing(logtxt, "yue2.ar.generate.emitted_tokens")
        sem_ms, sem_tok = timing(logtxt, "yue2.semantic_ms"), timing(logtxt, "yue2.semantic.tokens")
        if abc_ms and emitted and abc_ms[0] > 1000:
            new["abc_tps"] = emitted[0] / (abc_ms[0] / 1000)
            if lines:
                new["abc_tok_line"] = max(10.0, (emitted[0] - RATES["abc_tok_base"]) / lines)
        if sem_ms and sem_tok:
            ms = sem_ms[-1] - (abc_ms[0] if abc_ms else 0)
            if ms > 2000:
                new["sem_tps"] = sem_tok[-1] / (ms / 1000)
        nar = timing(logtxt, "yue2.nar_ms")
        frames = sem_tok[-1] if sem_tok else None
        if nar and frames and steps:
            new["nar_ms_frame_step"] = max(0.1, nar[-1] - RATES["nar_fixed_s"] * 1000) / (frames * steps)
        vae = timing(logtxt, "yue2.vae_decode_ms")
        if vae and frames:
            new["vae_ms_frame"] = vae[-1] / frames
        for k, v in new.items():
            if v > 0:
                RATES[k] = round(0.6 * RATES[k] + 0.4 * v, 4)
        write_json(RATES_PATH, RATES)
    except Exception:
        traceback.print_exc()


def run_cli(job, args, label, log_path, on_line=None):
    """Run audiocpp_cli, stream its log for progress, raise on failure / cancel."""
    if job.cancel:
        raise Cancelled()
    if not CLI:
        raise RuntimeError(NO_ENGINE)
    cmd = [CLI] + args + ["--log"]
    if args[:2] == ["--task", "gen"] and "--out" in args and engine_version() >= PEAK_MIN_ENGINE:
        cmd += ["--peak-policy", "lookahead"]          # the default hard-clips: a Flash song had 340 samples at full scale
    job.detail = label
    with open(log_path, "a", encoding="utf-8") as lf:
        lf.write("\n$ " + " ".join(a if len(a) < 200 else a[:200] + "…" for a in cmd) + "\n")
    t0 = time.time()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=ROOT,
                            text=True, errors="replace", bufsize=1, start_new_session=True)
    job.proc = proc
    if job.cancel:                      # Stop was pressed while it was starting
        stop_process(proc)
    tail = []
    job.outputs = {}
    with proc.stdout as output, open(log_path, "a", encoding="utf-8") as lf:
        for line in output:
            lf.write(line)
            lf.flush()
            tail.append(line.rstrip())
            tail = tail[-40:]
            m = re.match(r"^(text_output|custom_schema_output|audio_out\[\w+\])=(.*)$", line.rstrip())
            if m:
                job.outputs[m.group(1)] = m.group(2)
            if on_line:
                on_line(line)
            if job.tracker:
                job.tracker.line(line)
    proc.wait()
    job.proc = None
    if job.tracker:
        job.tracker.line("__run_end__ " + label)
    if job.cancel:
        raise Cancelled()
    if proc.returncode != 0:
        msg = "\n".join(t for t in tail if t)[-1500:]
        raise RuntimeError("%s failed (exit %s):\n%s" % (label, proc.returncode, msg))
    return time.time() - t0


def run_batch(job, args, folder, label, log_path):
    """One engine process over every WAV in a folder, so the model is loaded once. Returns {file stem: output line}."""
    out, item = {}, [None]

    def line(text):
        k, _, v = text.rstrip().partition("=")
        if k == "request_id":
            item[0] = v
            job.detail = "%s %d" % (label, len(out) + 1)
        elif k in ("text_output", "custom_schema_output") and item[0]:
            out[item[0]] = v.strip()
    run_cli(job, args + ["--batch-audio-dir", folder], label, log_path, on_line=line)
    return out


def yue_settings(pmeta, p, *keys):
    """Settings for a YuE2 pass over a saved song, with the request's own values for `keys` on top. An ACE Music song
    shares YuE2's tokens but not its settings: its step count means something else there."""
    q = dict(pmeta)
    if q.get("engine") == "ace_music":
        q.pop("steps", None)
    q.update({k: p[k] for k in keys if k in p})
    return q


def model_args(p):
    main = dict((k, f) for k, f, _ in MAIN_MODELS).get(p.get("model") or "q8_0", "yue2-3b-q8_0.gguf")
    vae = dict((k, f) for k, f, _ in VAES).get(p.get("vae") or "f16", "yue2-vae-f16.gguf")
    if not os.path.exists(os.path.join(YUE, main)):
        main = "yue2-3b-q8_0.gguf"
    if not os.path.exists(os.path.join(YUE, vae)):
        vae = "yue2-vae-f16.gguf"
    args = ["--task", "gen", "--family", "yue2", "--model", YUE, "--backend", "metal", "--threads", THREADS,
            "--session-option", "yue2.model_gguf=" + main, "--session-option", "yue2.vae_gguf=" + vae]
    for key in ("ar_lora", "nar_lora"):
        f = lora_path(p.get(key))
        if f:
            args += ["--session-option", "yue2.%s=%s" % (key, f),
                     "--session-option", "yue2.%s_scale=%s" % (key, float(p.get(key + "_scale") or 1.0))]
    return args, main, vae


def lora_path(name):
    if not name:
        return None
    f = os.path.join(LORAS, os.path.basename(name))
    return f if os.path.exists(f) else None


def list_loras():
    out = []
    for f in sorted(os.listdir(LORAS)):
        if f.endswith((".safetensors", ".gguf", ".bin")):
            out.append({"name": f, "mb": round(os.path.getsize(os.path.join(LORAS, f)) / 1e6, 1)})
    return out


SAMPLING_KEYS = ["abc_temperature", "abc_top_p", "abc_top_k", "abc_repetition_penalty", "abc_penalty_window",
                 "abc_min_tokens", "abc_max_tokens", "semantic_temperature", "semantic_top_p", "semantic_top_k",
                 "semantic_repetition_penalty", "semantic_penalty_window", "semantic_min_tokens"]


def yue_request(p, work, seed, style=None, abc_path=None, prefix_path=None, stop_after=None,
                min_tokens=None, max_tokens=None, cot=None):
    """Build the request part of an audiocpp_cli YuE2 call."""
    cot = cot or p.get("cot") or "full"
    args = ["--lyrics", p.get("lyrics") or "", "--seed", str(seed),
            "--request-option", "style=" + (style if style is not None else p.get("style") or ""),
            "--request-option", "cot=" + cot, "--out-dir", work]
    if abc_path and cot != "off":
        args += ["--request-option", "abc_file=" + abc_path]
    if prefix_path:
        args += ["--request-option", "semantic_prefix_file=" + prefix_path]
    if stop_after:
        args += ["--request-option", "stop_after=" + stop_after]
    else:
        args += ["--request-option", "export_semantic=true"]
    if p.get("guidance") not in (None, ""):
        args += ["--request-option", "guidance_scale=%s" % float(p["guidance"])]
    if p.get("steps"):
        args += ["--request-option", "num_inference_steps=%d" % int(p["steps"])]
    sampling = p.get("sampling") or {}
    for k in SAMPLING_KEYS:
        if k == "semantic_min_tokens" and min_tokens is not None:
            continue
        v = sampling.get(k)
        if v not in (None, ""):
            args += ["--request-option", "%s=%s" % (k, v)]
    if min_tokens is not None:
        args += ["--request-option", "semantic_min_tokens=%d" % min_tokens]
    if max_tokens is None and p.get("max_seconds"):
        max_tokens = int(float(p["max_seconds"]) * FPS)
    if max_tokens is not None:
        args += ["--request-option", "semantic_max_tokens=%d" % max_tokens]
    return args


def load_song(sid):
    d = song_dir(sid)
    meta = read_json(os.path.join(d, "meta.json"))
    if not meta:
        raise ValueError("song not found: %s" % sid)
    tokens = read_json(os.path.join(d, "semantic.json"), [])
    abc = None
    if os.path.exists(os.path.join(d, "score.abc")):
        abc = read_text(os.path.join(d, "score.abc"))
    return d, meta, tokens, abc


def finish_song(job, sid, work, meta):
    """Move artifacts into outputs/songs/<sid>/, make an m4a for the browser, write meta.json."""
    d = song_dir(sid)
    os.makedirs(d, exist_ok=True)
    for name in os.listdir(work):
        src = os.path.join(work, name)
        if os.path.isfile(src) and not name.endswith(".log") and name not in ("input.abc", "prefix.json"):
            shutil.move(src, os.path.join(d, name))
    wav = os.path.join(d, "song.wav")
    if os.path.exists(wav):
        job.detail = "encoding preview"
        encode_preview(wav)
    if os.path.exists(os.path.join(work, "run.log")):
        with open(os.path.join(d, "run.log.txt"), "w", encoding="utf-8") as f:
            f.write(read_text(os.path.join(work, "run.log"))[-200000:])
    tokens = read_json(os.path.join(d, "semantic.json"), []) or []
    meta["frames"] = len(tokens)
    if tokens:
        meta["duration"] = round(len(tokens) / FPS, 1)
    elif os.path.exists(wav):
        meta["duration"] = round(audiolab.duration(wav), 1)
    abc_path = os.path.join(d, "score.abc")
    if meta.get("abc_text") and not os.path.exists(abc_path):
        with open(abc_path, "w", encoding="utf-8") as f:
            f.write(meta["abc_text"])
    meta.pop("abc_text", None)
    meta["has_score"] = os.path.exists(abc_path)
    pm = read_json(os.path.join(SONGS, meta["parent"], "meta.json"), {}) or {} if meta.get("parent") else {}
    if meta["has_score"]:
        abc = read_text(abc_path)
        same_start = meta.get("kind") in ("render", "replace", "switch", "extend") or meta.get("from_seconds") is not None
        if same_start and pm.get("lead") is not None and abc.strip() == read_text(os.path.join(song_dir(pm["id"]), "score.abc")).strip():
            meta.update({k: pm[k] for k in ("lead", "lead_drift") if k in pm})      # it begins with the parent's own audio
        meta["sections"] = score_sections(abc, meta, meta.get("duration"))
    meta["has_audio"] = os.path.exists(wav)
    meta["created"] = time.time()
    meta.setdefault("engine", "yue2")
    if pm:
        # work by another engine stays credited, and its licence keeps counting, in everything made from the song
        engines = [rights.engine_key(pm)] + [t for t in pm.get("tools_used") or [] if t in ("yue2", "ace_music")]
        used = list(meta.get("tools_used") or [])
        used += [e for e in dict.fromkeys(engines) if e != rights.engine_key(meta) and e not in used]
        if used:
            meta["tools_used"] = used
    if pm and not meta.get("rights_flags"):
        if pm.get("rights_flags"):
            meta["rights_flags"] = pm["rights_flags"]
        if pm.get("project") and not meta.get("project"):
            meta["project"] = pm["project"]
    meta["rights"] = rights.commercial(meta)
    if meta["has_audio"]:
        try:
            write_json(os.path.join(d, "peaks.json"), audiolab.peaks(wav, 1600))
        except Exception:
            pass
    write_json(os.path.join(d, "meta.json"), meta)
    try:
        rights.write_provenance(d, meta)
    except Exception:
        traceback.print_exc()
    shutil.rmtree(work, ignore_errors=True)
    return meta


def base_meta(job, p, kind, seed, main, vae):
    return {"id": None, "kind": kind, "title": p.get("title") or title_from(p.get("lyrics"), p.get("style")),
            "style": p.get("style") or "", "lyrics": p.get("lyrics") or "", "cot": p.get("cot") or "full",
            "seed": seed, "guidance": p.get("guidance"), "steps": p.get("steps"), "sampling": p.get("sampling") or {},
            "max_seconds": p.get("max_seconds"), "model": main, "vae": vae, "parent": p.get("parent"),
            "note": p.get("note") or "", "job": job.id, "group": p.get("group"), "take": p.get("take"),
            "takes": p.get("takes")}


def pick_seed(p):
    s = p.get("seed")
    try:
        s = int(s)
    except (TypeError, ValueError):
        s = -1
    return s if s >= 0 else random.randrange(0, 2 ** 31)


def job_song(job):
    """Create / remake / restyle / variation / cover / redo-from-time (YuE2).

    Length guard: when the score is written in this job, it is written first (stop_after=abc), measured, and the
    singing pass gets semantic_min_tokens = 90% of the score's length, so the model cannot stop early.
    Auto check: after rendering, the take is checked (vocals, lyric match, loops, ending) unless disabled."""
    p = job.params
    sid, work = job.new_song()
    log_path = os.path.join(work, "run.log")
    seed = pick_seed(p)
    margs, main, vae = model_args(p)
    cot = p.get("cot") or "full"
    abc_text = (p.get("abc") or "").strip()
    abc_path = prefix_path = None
    min_tokens = max_tokens = None
    kind = p.get("mode") or "create"
    fitted = False
    if abc_text and cot != "off":
        abc_text, fitted = fit_sections(abc_text, p.get("lyrics"))
        abc_path = os.path.join(work, "input.abc")
        with open(abc_path, "w", encoding="utf-8") as f:
            f.write(abc_text + "\n")
    if p.get("from_seconds") is not None and p.get("parent"):
        # Redo from a point in time: keep the parent's first N frames, sample the rest.
        _, pmeta, ptokens, pabc = load_song(p["parent"])
        n = max(1, min(len(ptokens), int(float(p["from_seconds"]) * FPS)))
        prefix_path = os.path.join(work, "prefix.json")
        write_json(prefix_path, ptokens[:n])
        if cot != "off" and not abc_path:
            if not pabc:
                raise RuntimeError("the source song has no score; use mode 'Direct' to redo it from a time")
            abc_path = os.path.join(work, "input.abc")
            with open(abc_path, "w", encoding="utf-8") as f:
                f.write(pabc)
            abc_text = pabc
        max_tokens = max(n + FPS, int(float(p.get("max_seconds") or 0) * FPS) or 9000)
    plan_needed = cot != "off" and not abc_path
    guard = p.get("length_guard", True) not in (False, "false", 0)
    steps = int(p.get("steps") or 8)
    seconds = expected_seconds(p, abc_text)
    sampled = None
    if prefix_path:
        seconds = max(seconds, float(p["from_seconds"]) + 20)
        sampled = max(FPS * 5, seconds * FPS - len(read_json(prefix_path, [])))
    plan = song_plan(p, plan_needed, seconds, steps, sampled)
    if plan_needed and guard:
        # two engine passes: score first, then sing it with a minimum length
        plan[1][2] = "__run_end__ Writing score"
        plan.insert(2, ["Starting engine", RATES["load_s"], "yue2.request "])
    checking = p.get("auto_check", True) not in (False, "false", 0) and os.path.exists(TOOLS["separator"]) \
        and os.path.exists(TOOLS["asr"])
    if checking:
        plan += [["Checking take", 25, "__qc_end__"]]
    job.tracker = Tracker(job, plan)
    if plan_needed and guard:
        req = yue_request(p, work, seed, stop_after="abc", cot=cot)
        run_cli(job, margs + req, "Writing score", log_path)
        sp = os.path.join(work, "score.abc")
        if os.path.exists(sp):
            abc_text = read_text(sp)
            abc_path = os.path.join(work, "input.abc")
            shutil.copy(sp, abc_path)
            plan_needed = False
    if abc_path and guard and not prefix_path:
        planned = score_length(abc_text)
        if planned:
            min_tokens = int(planned * FPS * 0.9)
            cap = int(float(p.get("max_seconds") or 0) * FPS) or 9000
            min_tokens = min(min_tokens, max(0, cap - FPS))
    req = yue_request(p, work, seed, abc_path=abc_path, prefix_path=prefix_path,
                      min_tokens=min_tokens, max_tokens=max_tokens, cot=cot)
    t = run_cli(job, margs + req + ["--out", os.path.join(work, "song.wav")], "Generating song", log_path)
    meta = base_meta(job, p, kind, seed, main, vae)
    if fitted:
        meta["note"] = ((meta.get("note") or "") + " · sections fitted to lyrics").strip(" ·")
    meta.update({"id": sid, "seconds_taken": round(t, 1),
                 "abc_source": "supplied" if p.get("abc") else ("generated" if cot != "off" else "none"),
                 "from_seconds": p.get("from_seconds"), "length_guard": bool(min_tokens),
                 "min_tokens": min_tokens})
    for k in ("ar_lora", "nar_lora", "ar_lora_scale", "nar_lora_scale", "rights_flags", "authorship", "project",
              "autofix_depth", "bpm", "key", "language"):
        if p.get(k) not in (None, ""):
            meta[k] = p[k]
    if kind == "cover":
        flags = list(meta.get("rights_flags") or [])
        flags.append("cover")
        if (p.get("source_upload") or "").find("-yt.") >= 0:
            flags.append("youtube")
        if p.get("lyrics_from_asr"):
            flags.append("asr_lyrics")
        meta["rights_flags"] = sorted(set(flags))
        meta["source_upload"] = p.get("source_upload")
    if abc_path and not os.path.exists(os.path.join(work, "score.abc")):
        meta["abc_text"] = abc_text
    logtxt = read_text(log_path)
    tr = timing(logtxt, "yue2.semantic.truncated")
    meta["truncated"] = bool(tr and tr[-1] >= 1)
    calibrate(logtxt, steps, lyric_lines(p) if (cot != "off" and not p.get("abc")) else 0)
    finish_song(job, sid, work, meta)
    job.result = {"song": sid}
    if checking:
        fix = (auto_check(job, sid) or {}).get("fix")
        depth = int(p.get("autofix_depth") or 0)
        if fix and p.get("autofix", True) not in (False, "false", 0) and depth < 1 and fix["at"] > 3:
            q = dict(p)
            q.update({"parent": sid, "from_seconds": round(fix["at"], 1), "seed": -1, "mode": "autofix",
                      "autofix_depth": depth + 1, "note": "auto-fix: %s at %.0f s" % (fix["kind"], fix["at"]),
                      "abc": None, "title": (meta.get("title") or "") + " (fixed)"})
            nj = submit("song", q)
            job.result["autofix_job"] = nj.id


def auto_check(job, sid):
    """Check a finished take as the last stage of its job. The song is already saved, so a failed check only logs."""
    job.stage, job.detail = "Checking take", "separating vocals"
    try:
        return check_song(job, sid)
    except Cancelled:
        raise
    except Exception as e:
        log("check failed", sid, e)
    finally:
        if job.tracker:
            job.tracker.line("__qc_end__")


def job_plan(job):
    """Write the score only (stop_after=abc) so it can be edited before any audio is rendered."""
    p = job.params
    sid, work = job.new_song()
    seed = pick_seed(p)
    margs, main, vae = model_args(p)
    cot = p.get("cot") if p.get("cot") in ("full", "melody") else "full"
    abc_tokens = abc_tokens_est(p)
    job.tracker = Tracker(job, [["Starting engine", RATES["load_s"], "yue2.request "],
                                ["Writing score", abc_tokens / RATES["abc_tps"], "__run_end__"]])
    req = yue_request(p, work, seed, stop_after="abc", cot=cot)
    t = run_cli(job, margs + req, "Writing score", os.path.join(work, "run.log"))
    meta = base_meta(job, p, "plan", seed, main, vae)
    meta.update({"id": sid, "cot": cot, "seconds_taken": round(t, 1), "abc_source": "generated"})
    finish_song(job, sid, work, meta)
    job.result = {"song": sid}


def job_render(job):
    """Re-render a song's exact semantic tokens (e.g. with VAE F32 or more acoustic steps)."""
    p = job.params
    _, pmeta, ptokens, pabc = load_song(p["parent"])
    if not ptokens:
        raise RuntimeError("source song has no semantic tokens")
    sid, work = job.new_song()
    q = yue_settings(pmeta, p, "model", "vae", "steps")
    margs, main, vae = model_args(q)
    prefix = os.path.join(work, "prefix.json")
    write_json(prefix, ptokens)
    abc_path = None
    cot = pmeta.get("cot") or "full"
    if cot != "off":
        if not pabc:
            cot = "off"
        else:
            abc_path = os.path.join(work, "input.abc")
            with open(abc_path, "w", encoding="utf-8") as f:
                f.write(pabc)
    n = len(ptokens)
    job.tracker = Tracker(job, song_plan(q, False, n / FPS, int(q.get("steps") or 8), render_only=True))
    req = yue_request(q, work, pmeta.get("seed") or 0, abc_path=abc_path, prefix_path=prefix,
                      min_tokens=n, max_tokens=n, cot=cot)
    t = run_cli(job, margs + req + ["--out", os.path.join(work, "song.wav")], "Rendering audio",
                os.path.join(work, "run.log"))
    meta = base_meta(job, q, "render", pmeta.get("seed"), main, vae)
    meta.update({"id": sid, "title": pmeta.get("title"), "parent": p["parent"], "cot": cot,
                 "seconds_taken": round(t, 1), "abc_source": pmeta.get("abc_source"),
                 "note": "re-render · %s · %s steps" % (vae.replace("yue2-vae-", "VAE ").replace(".gguf", ""),
                                                        q.get("steps") or "default")})
    if pabc:
        meta["abc_text"] = pabc
    finish_song(job, sid, work, meta)
    job.result = {"song": sid}


def lag(song, take, at, span=30 * FPS, reach=4 * FPS):
    def hits(shift):
        return sum(1 for i in range(max(at - span, -shift, 0), at)
                   if 0 <= i + shift < len(take) and song[i] == take[i + shift])
    best = max(range(-reach, reach + 1), key=hits)
    return best if hits(best) >= 8 else 0


def job_switch(job):
    """Change style part-way through a song (port of audio.cpp examples/yue2_style_change)."""
    p = job.params
    _, pmeta, song, pabc = load_song(p["parent"])
    if not pabc:
        raise RuntimeError("style switch needs a song made with a score (mode Full or Melody)")
    sid, work = job.new_song()
    log_path = os.path.join(work, "run.log")
    q = yue_settings(pmeta, p, "model", "vae", "steps")
    margs, main, vae = model_args(q)
    style_b = p.get("style_b") or ""
    seed = pmeta.get("seed") or 0
    score = os.path.join(work, "score_in.abc")
    with open(score, "w", encoding="utf-8") as f:
        f.write(pabc)
    cut = int(round(float(p["at_seconds"]) * FPS))  # audio time from the waveform = token frames
    r, steps = RATES, int(q.get("steps") or 8)
    rest = max(FPS * 10, len(song) - cut)
    job.tracker = Tracker(job, [
        ["Singing style B", r["load_s"] + len(song) / r["sem_tps"], "__run_end__ take_b"],
        ["Lead-in", r["load_s"] + 12 * FPS / r["sem_tps"], "__run_end__ leg_0"],
        ["Switching style", r["load_s"] + rest / r["sem_tps"], "__run_end__ leg_1"],
        ["Rendering audio", r["load_s"] + r["nar_fixed_s"] + len(song) * (steps * r["nar_ms_frame_step"]
                                                                          + r["vae_ms_frame"]) / 1000, "__run_end__"]])

    def tokens_run(name, style, **kw):
        d = os.path.join(work, name)
        os.makedirs(d, exist_ok=True)
        req = yue_request(q, d, seed, style=style, abc_path=score, stop_after="semantic", **kw)
        run_cli(job, margs + req, name, log_path)
        return read_json(os.path.join(d, "semantic.json"), [])

    def save(name, frames):
        path = os.path.join(work, name)
        write_json(path, frames)
        return path

    take_b = tokens_run("take_b", style_b)
    edits = [(cut - 10 * FPS, 30 * FPS), (cut, 5 * FPS)]
    if edits[0][0] <= edits[0][1] + 4 * FPS or cut >= min(len(song), len(take_b)) - 4 * FPS:
        raise RuntimeError("pick a switch point after 0:47 and at least 6 s before the end (song %d s, style B take %d s)"
                           % (len(song) // FPS, len(take_b) // FPS))
    for index, (at, keep) in enumerate(edits):
        shift = lag(song, take_b, at)
        history = save("history_%d.json" % index, take_b[:at + shift - keep] + song[at - keep:at])
        kw = {"prefix_path": history}
        if index + 1 < len(edits):
            stop = edits[index + 1][0] + shift
            kw.update(min_tokens=stop, max_tokens=stop)
        leg = tokens_run("leg_%d" % index, style_b, **kw)
        song = song[:at] + leg[at + shift:]
    final = save("final.json", song)
    req = yue_request(q, work, seed, style=pmeta.get("style"), abc_path=score, prefix_path=final,
                      min_tokens=len(song), max_tokens=len(song))
    run_cli(job, margs + req + ["--out", os.path.join(work, "song.wav")], "Rendering audio", log_path)
    for name in ("take_b", "leg_0", "leg_1"):
        shutil.rmtree(os.path.join(work, name), ignore_errors=True)
    for name in os.listdir(work):
        if name.endswith(".json") and name != "semantic.json":
            os.remove(os.path.join(work, name))
    os.remove(score)
    meta = base_meta(job, q, "switch", seed, main, vae)
    meta.update({"id": sid, "title": pmeta.get("title"), "parent": p["parent"], "style_b": style_b,
                 "switch_at": round(cut / FPS, 1), "abc_source": pmeta.get("abc_source"),
                 "abc_text": pabc, "note": "switches to: " + style_b[:80]})
    if not os.path.exists(os.path.join(work, "semantic.json")):
        write_json(os.path.join(work, "semantic.json"), song)
    finish_song(job, sid, work, meta)
    job.result = {"song": sid}


def job_transcribe(job):
    """Cover prep: melody score (SheetSage2) + sung lyrics (Qwen3-ASR, on the isolated vocal)."""
    p = job.params
    if p.get("song"):
        src = os.path.join(song_dir(p["song"]), "song.wav")
    else:
        src = os.path.join(UPLOADS, os.path.basename(p.get("upload") or ""))
    if not os.path.isfile(src):
        raise RuntimeError("source audio is gone")
    work = job.scratch(os.path.join(UPLOADS, ".work-" + job.id))
    log_path = os.path.join(work, "run.log")
    wav = os.path.join(work, "input.wav")
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@44100", "-c", "2", src, wav],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not os.path.exists(wav):
        raise RuntimeError("could not decode the audio file (try wav, mp3, m4a, flac)")
    if p.get("restore") and os.path.exists(TOOLS.get("restore", "")):
        fixed = os.path.join(work, "restored.wav")
        run_cli(job, tool_args("apollo", TOOLS["restore"], "s2s") + ["--audio", wav, "--out", fixed],
                "Restoring source", log_path)
        if os.path.exists(fixed):
            wav = fixed
    want_lyrics = p.get("lyrics", True) and os.path.exists(TOOLS["asr"])
    sep = p.get("separate", True) and want_lyrics and os.path.exists(TOOLS["separator"])
    plan = [["Transcribing melody", 60, "__run_end__ Transcribing melody"]]
    if p.get("restore") and os.path.exists(TOOLS["restore"]):
        plan.insert(0, ["Restoring source", 12, "__run_end__ Restoring source"])
    if sep:
        plan.append(["Isolating vocals", 40, "__run_end__ Isolating vocals"])
    if want_lyrics:
        plan.append(["Transcribing lyrics", 40, "__run_end__ Transcribing lyrics"])
    job.tracker = Tracker(job, plan)
    result = {"upload": os.path.basename(src)}
    if not os.path.exists(TOOLS["sheetsage2"]):
        raise RuntimeError("SheetSage2 model missing: run ./download_models.sh cover")
    abc_out = os.path.join(work, "score.abc")
    args = ["--task", "midi", "--family", "sheetsage2", "--model", TOOLS["sheetsage2"], "--backend", "metal",
            "--threads", THREADS, "--audio", wav, "--out", abc_out,
            "--session-option", "sheetsage2.attention_tile_rows=1024"]
    run_cli(job, args, "Transcribing melody", log_path)
    abc = read_text(abc_out)
    abc, swapped = lead_to_vocal(abc)
    result["abc_full"] = abc
    result["abc"] = strip_chords(abc)
    result["lead_swapped"] = swapped
    vocal = wav
    if sep:
        sd = os.path.join(work, "stems")
        args = ["--task", "sep", "--family", "mel_band_roformer", "--model", TOOLS["separator"], "--backend", "metal",
                "--threads", THREADS, "--audio", wav, "--out-dir", sd]
        run_cli(job, args, "Isolating vocals", log_path)
        stems = [f for f in os.listdir(sd)] if os.path.isdir(sd) else []
        voc = [f for f in stems if "voc" in f.lower() and f.endswith(".wav")]
        if voc:
            vocal = os.path.join(sd, voc[0])
    if want_lyrics:
        txt = os.path.join(work, "lyrics.txt")
        args = ["--task", "asr", "--family", "qwen3_asr", "--model", TOOLS["asr"], "--backend", "metal",
                "--threads", THREADS, "--audio", vocal, "--out", txt]
        run_cli(job, args, "Transcribing lyrics", log_path)
        raw = read_text(txt).strip()
        raw = raw or job.outputs.get("text_output", "").strip()
        try:
            j = json.loads(raw)
            raw = j.get("text", raw) if isinstance(j, dict) else raw
        except Exception:
            pass
        result["lyrics_raw"] = raw
        result["lyrics"] = lyrics_from_asr(raw)
    shutil.rmtree(work, ignore_errors=True)
    job.result = {"transcript": result}


def lyrics_from_asr(text):
    """ASR gives one run of text: break it into lines and a first [Verse] so it is ready to edit."""
    text = re.sub(r"^language\s+\w+\s*<asr_text>", "", text.strip(), flags=re.I)
    parts = re.split(r"(?<=[.!?。！？,，])\s+", text)
    lines, cur = [], ""
    for part in parts:
        cur = (cur + " " + part).strip()
        if len(cur) > 28:
            lines.append(cur)
            cur = ""
    if cur:
        lines.append(cur)
    body = []
    for i, line in enumerate(lines):
        if i % 8 == 0:
            body.append("" if i else "")
            body.append("[Verse]" if (i // 8) % 2 == 0 else "[Chorus]")
        body.append(line)
    return "\n".join(body).strip()


# ------------------------------------------------------------------------------ studio tools

def tool_args(family, model, task):
    return ["--task", task, "--family", family, "--model", model, "--backend", "metal", "--threads", THREADS]


def separate_vocals(job, sid, log_path):
    """Mel-Band RoFormer vocals + instrumental, cached in the song folder (stems/vocals.wav, stems/instrumental.wav)."""
    d = song_dir(sid)
    sd = os.path.join(d, "stems")
    voc, inst = os.path.join(sd, "vocals.wav"), os.path.join(sd, "instrumental.wav")
    if os.path.exists(voc) and os.path.exists(inst):
        return voc, inst
    os.makedirs(sd, exist_ok=True)
    tmp = job.scratch(os.path.join(d, ".sep"))
    src44 = os.path.join(tmp, "in44.wav")
    audiolab.to_wav(os.path.join(d, "song.wav"), src44, sr=44100)  # RoFormer needs 44.1 kHz
    run_cli(job, tool_args("mel_band_roformer", TOOLS["separator"], "sep") + ["--audio", src44, "--out-dir", tmp],
            "Isolating vocals", log_path)
    for f in os.listdir(tmp):
        if f.endswith(".wav") and f != "in44.wav":
            dst = voc if "voc" in f.lower() else (inst if "inst" in f.lower() or "acc" in f.lower() else None)
            if dst:
                shutil.move(os.path.join(tmp, f), dst)
    shutil.rmtree(tmp, ignore_errors=True)
    if not os.path.exists(voc):
        raise RuntimeError("vocal separation produced no vocal track")
    return voc, inst


ALIGN_PART = 100          # seconds; the aligner refuses audio of more than about two minutes


def align_words(job, wav, text, log_path, lang=""):
    """Word times for text the recogniser could not time: the aligner knows 11 languages, and returns nothing for Hindi.
    Latin letters read as English work: on a 90 s song the times are within 0.02 s (median) of the usual ones."""
    letters = re.findall(r"[^\W\d_]", qc.romanise(text))
    if not os.path.exists(TOOLS["aligner"]) or sum(c.isascii() for c in letters) < max(8, 0.8 * len(letters)):
        return []
    parts = job.scratch(os.path.join(os.path.dirname(log_path), ".align"))
    audiolab.split_chunks(wav, parts, ALIGN_PART)
    names = sorted(n[:-4] for n in os.listdir(parts) if n.endswith(".wav"))
    texts = {names[0]: text} if len(names) == 1 else run_batch(
        job, tool_args("qwen3_asr", TOOLS["asr"], "asr") + (["--language", lang] if lang else []), parts, "Transcribing vocals", log_path)
    words = []
    for n in names:
        if not texts.get(n):
            continue
        part, out = os.path.join(parts, n + ".wav"), os.path.join(parts, n + ".json")
        try:
            run_cli(job, tool_args("qwen3_forced_aligner", TOOLS["aligner"], "align") +
                    ["--audio", part, "--text", qc.romanise(texts[n]), "--language", "English", "--words-out", out], "Timing the words", log_path)
        except RuntimeError as e:
            log("could not time the words of", os.path.basename(wav), str(e)[-200:])
            continue
        words += [dict(w, t0=round(w["t0"] + int(n), 2), t1=round(w["t1"] + int(n), 2))
                  for w in qc.words_from_aligner(read_json(out, []), sample_rate(part))]
    return words


def transcribe_words(job, wav, log_path, out_json, lang=""):
    """Qwen3-ASR + forced aligner on a vocal track -> (text, [{word,t0,t1}]).
    Fixed 20 s chunks on the separated 44.1 kHz vocal: VAD chunking (the default for timestamps) dropped rap verses
    in local tests (31 vs 61 words on the same take)."""
    sr = sample_rate(wav)
    args = tool_args("qwen3_asr", TOOLS["asr"], "asr") + ["--audio", wav, "--audio-chunk-mode", "fixed",
                                                          "--audio-chunk-seconds", "20"]
    if os.path.exists(TOOLS["aligner"]) and os.path.isdir(TOOLS["vad"]):
        args += ["--session-option", "qwen3_asr.forced_aligner_path=" + TOOLS["aligner"],
                 "--session-option", "qwen3_asr.vad_model_path=" + TOOLS["vad"], "--words-out", out_json + ".raw"]
    run_cli(job, args, "Transcribing vocals", log_path)
    text = job.outputs.get("text_output", "").strip()
    text = re.sub(r"^language\s+\w+\s*<asr_text>", "", text, flags=re.I)
    words = qc.words_from_aligner(read_json(out_json + ".raw", []), sr)
    if os.path.exists(out_json + ".raw"):
        os.remove(out_json + ".raw")
    few = max(4, audiolab.duration(wav) / 6.0)
    if len(text.split()) < few or (words and len(qc.clean_words(words)) < few):
        # the timestamp pass heard almost nothing: retry plain ASR (default chunking) for the lyric-match text
        run_cli(job, tool_args("qwen3_asr", TOOLS["asr"], "asr") + ["--audio", wav], "Transcribing vocals (retry)", log_path)
        alt = re.sub(r"^language\s+\w+\s*<asr_text>", "", job.outputs.get("text_output", "").strip(), flags=re.I)
        if len(alt.split()) > len(text.split()):
            text, words = alt, []
    if len(words) < 0.6 * len(text.split()):
        words = align_words(job, wav, text, log_path, lang) or words
    return text, words


def sample_rate(path):
    try:
        r = subprocess.run([audiolab.FFPROBE, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=sample_rate",
                            "-of", "csv=p=0", path], capture_output=True, text=True, timeout=20)
        return int(r.stdout.strip())
    except Exception:
        return 44100


def check_song(job, sid):
    """Automatic take check: meters, vocals per section, lyric match, loops, ending. Writes qc.json + words.json."""
    d, meta, tokens, abc = load_song(sid)
    log_path = os.path.join(d, "check.log")
    wav = os.path.join(d, "song.wav")
    meters = audiolab.analyze(wav, full=True)
    voc, _ = separate_vocals(job, sid, log_path)
    job.detail = "reading the lyrics back"
    lang = asr_language(meta.get("language")) or ("hi" if re.search("[\u0900-\u097f\u0a00-\u0a7f]", meta.get("lyrics") or "") else "")
    text, words = transcribe_words(job, voc, log_path, os.path.join(d, "words.json"), lang)
    if lang and meta.get("lyrics") and qc.lyric_match(meta["lyrics"], text) < (90 if lang == "hi" else 40):
        # the aligner path picks the language itself (ignores --language): low or converted voices get heard as
        # English. Re-read with the language forced; use it for the lyric match only when it matches better.
        job.detail = "reading the lyrics back (language forced)"
        run_cli(job, tool_args("qwen3_asr", TOOLS["asr"], "asr") + ["--audio", voc, "--language", lang,
                "--audio-chunk-mode", "fixed", "--audio-chunk-seconds", "10"], "Transcribing vocals (language)", log_path)
        alt = job.outputs.get("text_output", "").strip()
        if qc.lyric_match(meta["lyrics"], alt) > qc.lyric_match(meta["lyrics"], text):
            text, words = alt, align_words(job, voc, alt, log_path, lang) or words
    dur = meters.get("duration") or (len(tokens) / FPS if tokens else 0)
    secs, timing = meta.get("sections") or score_sections(abc or "", end=dur), None
    if secs and secs == score_sections(abc or "", meta, dur):       # still the score's own: time them by the singing
        timing = fit_lead(abc, qc.clean_words(words))
        if timing:
            secs = score_sections(abc, timing, dur)
    cuts, names = [], []
    for i, sct in enumerate(secs):
        t0 = sct["t"]
        t1 = secs[i + 1]["t"] if i + 1 < len(secs) else dur
        cuts.append((t0, t1))
        names.append(sct["name"])
    levels = audiolab.section_levels(voc, cuts, dur) if cuts else []
    vocal_sections = [{"name": n, "t0": c[0], "t1": c[1], "db": l} for n, c, l in zip(names, cuts, levels)]
    expected = score_length(abc) if abc else None
    if expected and meta.get("max_seconds"):
        expected = min(expected, float(meta["max_seconds"]))         # a song cut at the length asked for is not too short
    res = qc.evaluate(meta, meters, expected, audiolab.tail_level(wav), audiolab.silences(wav), vocal_sections, text, words)
    res.update({"heard": text, "vocal_sections": vocal_sections, "meters": meters, "checked": time.time()})
    words = res.pop("clean_words", words)
    if meta.get("lyrics"):
        res["lines"] = qc.line_timings(meta["lyrics"], words)
    write_json(os.path.join(d, "words.json"), words)
    write_json(os.path.join(d, "qc.json"), res)
    update_meta(sid, {"qc": {"score": res["score"], "verdict": res["verdict"], "lyric_match": res["lyric_match"],
                             "loops": len(res["loops"]), "fix": res["fix"]},
                      **(dict(timing, sections=secs) if timing else {}),
                      "meters": {k: meters.get(k) for k in ("lufs", "true_peak", "lra", "plr")}, "has_stems": True})
    return res


def job_check(job):
    sid = job.params["song"]
    job.tracker = Tracker(job, [["Isolating vocals", 15, "__run_end__ Isolating vocals"],
                                ["Transcribing vocals", 20, "__run_end__ Transcribing vocals"], ["Scoring", 6, None]])
    check_song(job, sid)
    job.result = {"song": sid, "checked": True}


def job_stems(job):
    """Vocals + instrumental (RoFormer), then drums/bass/guitar/piano/other from the instrumental (HTDemucs 6-stem),
    plus a residual so all stems at unity null back to the mix."""
    sid = job.params["song"]
    d = song_dir(sid)
    log_path = os.path.join(d, "stems.log")
    job.tracker = Tracker(job, [["Isolating vocals", 15, "__run_end__ Isolating vocals"],
                                ["Splitting instruments", 25, "__run_end__ Splitting instruments"], ["Residual", 4, None]])
    voc, inst = separate_vocals(job, sid, log_path)
    sd = os.path.join(d, "stems")
    tmp = job.scratch(os.path.join(d, ".stems6"))
    run_cli(job, tool_args("htdemucs_6stems", TOOLS["stems"], "sep") + ["--audio", inst, "--out-dir", tmp],
            "Splitting instruments", log_path)
    names = []
    for n in ("drums", "bass", "guitar", "piano", "other", "vocals"):
        f = os.path.join(tmp, n + ".wav")
        if os.path.exists(f):
            dst = os.path.join(sd, ("bleed" if n == "vocals" else n) + ".wav")
            shutil.move(f, dst)
            names.append("bleed" if n == "vocals" else n)
    shutil.rmtree(tmp, ignore_errors=True)
    stems = [("vocals", voc)] + [(n, os.path.join(sd, n + ".wav")) for n in names]
    audiolab.residual(os.path.join(d, "song.wav"), stems, os.path.join(sd, "residual.wav"))
    info = []
    for n, f in stems + [("residual", os.path.join(sd, "residual.wav"))]:
        if os.path.exists(f):
            st = audiolab.stats(f)
            info.append({"name": n, "file": "stems/%s.wav" % n, "rms": st["rms"], "peak": st["peak"],
                         "peaks": audiolab.peaks(f, 800)})
    write_json(os.path.join(sd, "stems.json"), info)

    def record(meta):
        meta["stems"] = [{"name": i["name"], "file": i["file"], "rms": i["rms"]} for i in info]
        meta["has_stems"] = True
        used = meta.setdefault("tools_used", [])
        used += [t for t in ("mel_band_roformer", "htdemucs") if t not in used]
    update_meta(sid, record)
    job.result = {"song": sid, "stems": [i["name"] for i in info]}


def save_master(sid, res, what):
    """List a finished master on the song (one entry per file name) and log the edit."""
    keep = ("file", "preview", "preset", "label", "target", "moves", "monobass", "source", "created", "reference")

    def record(meta):
        meta["masters"] = [m for m in meta.get("masters", []) if m.get("file") != res["file"]]
        meta["masters"].append({k: res[k] for k in keep if k in res})
        meta["master_meters"] = res["meters"]
        log_edit(meta, what)
    update_meta(sid, record)


def job_master(job):
    p = job.params
    sid = p["song"]
    d = song_dir(sid)
    src = song_file(sid, p.get("source"))
    if not os.path.exists(src):
        raise RuntimeError("source audio missing")
    job.tracker = Tracker(job, [["Mastering", 8, None]])
    preset = p.get("preset") or "streaming"
    if preset not in audiolab.PRESETS:
        raise ValueError("unknown mastering preset: %s" % preset)
    name = "master-%s.wav" % preset
    out = os.path.join(d, name)
    res = audiolab.master(src, out, preset, p.get("target"), p.get("moves") or (), bool(p.get("monobass")), log=log)
    encode_preview(out)
    res["file"] = name
    res["preview"] = name[:-4] + ".m4a"
    res["source"] = os.path.basename(src)
    res["created"] = time.time()
    res["peaks"] = audiolab.peaks(out, 1600)
    save_master(sid, res, "mastered (%s, %.0f LUFS)" % (res["label"], res["target"]))
    write_json(os.path.join(d, name[:-4] + ".json"), res)
    job.result = {"song": sid, "master": res}


def job_remix(job):
    """Rebalance stems (dB per stem) into mix-remix.wav, optionally mastered after."""
    p = job.params
    sid = p["song"]
    d = song_dir(sid)
    job.tracker = Tracker(job, [["Mixing stems", 6, None]])
    info = read_json(os.path.join(d, "stems", "stems.json"), [])
    if not info:
        raise RuntimeError("split the stems first")
    stems = [(i["name"], os.path.join(d, i["file"])) for i in info]
    out = os.path.join(d, "mix-remix.wav")
    audiolab.remix(stems, p.get("gains") or {}, out)
    gains = p.get("gains") or {}

    def record(meta):
        meta["remix"] = {"gains": gains, "file": "mix-remix.wav", "created": time.time()}
        log_edit(meta, "stem remix " + json.dumps(gains))
    update_meta(sid, record)
    if p.get("master"):
        job.params = {"song": sid, "source": "mix-remix.wav", "preset": p.get("preset") or "streaming",
                      "target": p.get("target"), "moves": p.get("moves") or [], "monobass": p.get("monobass")}
        job_master(job)
    else:
        encode_preview(out)
        job.result = {"song": sid, "remix": "mix-remix.wav"}


# What the transcriber can be told to hear. It has no Punjabi, Urdu, Sanskrit...: read as Hindi they match best.
ASR_CODES = set("zh en yue ar de fr es pt id it ko ru th vi ja tr hi ms nl sv da fi pl cs fa el hu ro".split())


def asr_language(name):
    code = language_code(name, ACE_CODES | FLASH_CODES)
    return "hi" if code in ("pa", "ur", "sa", "ne", "bn", "ta", "te") else code if code in ASR_CODES else ""


def heard_chunks(meta, words, dur):
    """The take check's words as 10 s blocks, when it understood the song: no need to transcribe it again."""
    if ((meta.get("qc") or {}).get("lyric_match") or 0) < 60 or not words:
        return None
    return [{"t0": t, "t1": min(dur, t + 10), "text": " ".join(w["word"] for w in words if t <= w["t0"] < t + 10)}
            for t in range(0, int(dur), 10)]


def job_analyze(job):
    """Deep analysis + emotion trajectory for a library song (tools/analyze_track.py), saved as analysis.json.
    Splits stems first if needed; transcribes the melody/chords for songs without a score."""
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import analyze_track
    sid = job.params["song"]
    d = song_dir(sid)
    meta = read_json(os.path.join(d, "meta.json"), {}) or {}
    need_stems = not os.path.exists(os.path.join(d, "stems", "drums.wav"))
    stages = ([["Isolating vocals", 15, "__run_end__ Isolating vocals"], ["Splitting instruments", 25, "__run_end__ Splitting instruments"],
               ["Residual", 4, None]] if need_stems else [])
    dur = audiolab.duration(os.path.join(d, "song.wav"))
    stages += [["Reading harmony", 25, "__run_end__ Reading harmony"], ["Hearing lyrics", 4 + dur / 10 * 0.4, "__run_end__ Hearing lyrics"],
               ["Tagging", 2 + dur / 10 * 0.2, "__run_end__ Tagging"], ["Mapping emotion", 8, None]]
    if need_stems:
        job_stems(job)
    job.tracker = Tracker(job, stages[3:] if need_stems else stages)
    a = os.path.join(d, "analysis")
    for sub in ("rof", "stems"):
        os.makedirs(os.path.join(a, sub), exist_ok=True)

    def link(src, dst):
        if os.path.exists(src) and not os.path.lexists(dst):
            os.symlink(src, dst)
    link(os.path.join(d, "song.wav"), os.path.join(a, "full.wav"))
    link(os.path.join(d, "stems", "vocals.wav"), os.path.join(a, "rof", "vocals.wav"))
    for n in ("drums", "bass", "guitar", "piano", "other"):
        link(os.path.join(d, "stems", n + ".wav"), os.path.join(a, "stems", n + ".wav"))
    log_path = os.path.join(d, "analysis.log")
    score = os.path.join(a, "score.abc")
    if not os.path.exists(score):
        own = os.path.join(d, "score.abc")
        if os.path.exists(own):
            shutil.copy(own, score)
        else:
            run_cli(job, tool_args("sheetsage2", TOOLS["sheetsage2"], "midi") + [
                "--audio", os.path.join(d, "song.wav"), "--session-option", "sheetsage2.attention_tile_rows=1024",
                "--out", score], "Reading harmony", log_path)
    if job.tracker:
        job.tracker.line("__run_end__ Reading harmony")
    lang = asr_language(meta.get("language")) or "hi"
    voc = os.path.join(a, "rof", "vocals.wav")
    chunks = heard_chunks(meta, read_json(os.path.join(d, "words.json"), []), dur)
    if chunks:
        job.tracker.line("__run_end__ Hearing lyrics")
    elif os.path.exists(voc) and os.path.exists(TOOLS["asr"]):
        folder = audiolab.split_chunks(voc, job.scratch(os.path.join(d, ".hear")))
        heard = run_batch(job, tool_args("qwen3_asr", TOOLS["asr"], "asr") + ["--language", lang], folder,
                          "Hearing lyrics", log_path)
        chunks = [{"t0": t, "t1": min(dur, t + 10), "text": heard.get("%05d" % t, "")} for t in range(0, int(dur), 10)]
    write_json(os.path.join(a, "lyrics_chunks.json"), chunks or [])
    tags = []
    if os.path.exists(TOOLS["tagger"]):
        folder = audiolab.split_chunks(os.path.join(d, "song.wav"), job.scratch(os.path.join(d, ".tag")), shortest=4)
        heard = run_batch(job, tool_args("ced", TOOLS["tagger"], "cls") + ["--request-option", "top_k=8"], folder,
                          "Tagging", log_path)
        for t, raw in sorted((int(k), v) for k, v in heard.items()):
            tags.append({"t": t, "tags": [{"label": x["label"], "score": round(x["score"], 3)}
                                          for x in json.loads(raw)["data"]["scores"]]})
    write_json(os.path.join(a, "tags.json"), tags)
    job.detail = "Mapping emotion"
    secs = [(x["name"], max(0.0, float(x["t"]))) for x in (meta.get("sections") or [])]
    own = os.path.exists(os.path.join(d, "score.abc")) and (meta.get("engine") or "yue2") in ("yue2", "ace_music")
    res = analyze_track.analyse(a, meta.get("title") or sid, secs or None,
                                lead=song_lead(meta, read_text(os.path.join(d, "score.abc"))) if own else 0.0)
    analyze_track.report(res, a)
    write_json(os.path.join(d, "analysis.json"), res)
    update_meta(sid, {"has_analysis": True, "emotion": {k: res["stats"][k] for k in ("v_mean", "a_mean", "path_length")}})
    job.result = {"song": sid, "stats": res["stats"]}


def job_match(job):
    """'Master like this reference': Matchering 2.0 (GPL, run in a uv environment) matches level, tone and width to a
    reference track; the result then goes through the true-peak-safe limiter (Matchering alone overshoots 0 dBTP)."""
    p = job.params
    sid = p["song"]
    d = song_dir(sid)
    src = song_file(sid, p.get("source"))
    ref = os.path.join(UPLOADS, os.path.basename(p.get("reference") or ""))
    if not os.path.exists(ref):
        raise RuntimeError("reference track missing")
    uv = shutil.which("uv") or "/opt/homebrew/bin/uv"
    if not os.path.exists(uv):
        raise RuntimeError("uv is not installed (brew install uv)")
    job.tracker = Tracker(job, [["Matching the reference", 40, "__run_end__ Matching"], ["Limiting", 6, None]])
    tmp = job.scratch(os.path.join(d, ".match"))
    refw = audiolab.to_wav(ref, os.path.join(tmp, "ref.wav"), sr=48000)
    matched = os.path.join(tmp, "matched.wav")
    job.detail = "Matchering"
    proc = subprocess.Popen(audiolab.uv_python(uv, "matchering") + [os.path.join(ROOT, "tools", "match_master.py"), src, refw, matched],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    job.proc = proc
    if job.cancel:                      # Stop was pressed while it was starting
        stop_process(proc)
    out_txt = proc.communicate()[0]
    job.proc = None
    if job.cancel:
        raise Cancelled()
    if proc.returncode != 0 or not os.path.exists(matched):
        raise RuntimeError("Matchering failed: " + out_txt[-800:])
    if job.tracker:
        job.tracker.line("__run_end__ Matching")
    lvl = audiolab.loudness(matched)["i"] or -14.0
    name = "master-match.wav"
    res = audiolab.master(matched, os.path.join(d, name), "transparent", max(-14.0 if p.get("streaming_safe") else -20, lvl),
                          log=log)
    shutil.rmtree(tmp, ignore_errors=True)
    out = os.path.join(d, name)
    encode_preview(out)
    res.update({"file": name, "preview": name[:-4] + ".m4a", "source": os.path.basename(src), "created": time.time(),
                "label": "Matched to reference", "preset": "match", "reference": os.path.basename(ref),
                "peaks": audiolab.peaks(out, 1600)})
    save_master(sid, res, "mastered to a reference track (Matchering)")
    write_json(os.path.join(d, name[:-4] + ".json"), res)
    job.result = {"song": sid, "master": res}


def job_midi(job):
    """Audio -> multi-track MIDI with Dettato (whole mix or one stem)."""
    p = job.params
    sid = p["song"]
    d = song_dir(sid)
    src = song_file(sid, p.get("source"))
    job.tracker = Tracker(job, [["Transcribing to MIDI", 30, None]])
    tmp = job.scratch(os.path.join(d, ".midi"))
    w44 = os.path.join(tmp, "in.wav")
    audiolab.to_wav(src, w44, sr=44100)
    run_cli(job, tool_args("dettato", TOOLS["midi"], "midi") + ["--audio", w44, "--out-dir", tmp],
            "Transcribing to MIDI", os.path.join(d, "midi.log"))
    base = os.path.splitext(os.path.basename(src))[0].replace("stems/", "")
    name = "audio-%s.mid" % base
    if not os.path.exists(os.path.join(tmp, "result.mid")):
        raise RuntimeError("the transcription produced no MIDI")
    shutil.move(os.path.join(tmp, "result.mid"), os.path.join(d, name))
    update_meta(sid, lambda meta: meta.update(midis=sorted(set(meta.get("midis") or []) | {name})))
    job.result = {"song": sid, "midi": name}


def score_midi(sid):
    """Exact MIDI of the written score via abc2midi. Bar 1 of the score is bar 1 of the MIDI file."""
    d, meta, _, abc = load_song(sid)
    if not abc:
        raise RuntimeError("this song has no score")
    exe = shutil.which("abc2midi") or "/opt/homebrew/bin/abc2midi"
    if not os.path.exists(exe):
        raise RuntimeError("abc2midi is not installed: brew install abcmidi")
    src = os.path.join(d, ".score_for_midi.abc")
    body = "\n".join(l for l in abc.splitlines() if not l.lstrip().startswith("%"))
    with open(src, "w", encoding="utf-8") as f:
        f.write(body if body.lstrip().startswith("X:") else "X:1\n" + body)
    out = os.path.join(d, "score.mid")
    r = subprocess.run([exe, src, "-o", out], capture_output=True, text=True, timeout=60)
    os.remove(src)
    if not os.path.exists(out):
        raise RuntimeError("abc2midi failed: " + (r.stdout + r.stderr)[-400:])
    return "score.mid"


def score_check(abc, lyrics="", style="", bpm=None, key=None):
    """'Check for YuE2' rules: voices Vocal/Ins only, no w: lyric lines, sections match the lyrics, header sane."""
    issues = []
    lines = (abc or "").splitlines()
    voices = sorted(set(l.split(":", 1)[1].strip().split()[0] for l in lines if l.startswith("V:") and ":" in l and
                        l.split(":", 1)[1].strip()))
    bad_v = [v for v in voices if v not in ("Vocal", "Ins")]
    if bad_v:
        issues.append({"level": "warn", "msg": "Voices other than Vocal/Ins: %s." % ", ".join(bad_v)})
    if any(l.startswith("w:") for l in lines):
        issues.append({"level": "warn", "msg": "Lyric 'w:' lines found: YuE2 scores should not carry lyrics."})
    for h in ("M:", "L:", "Q:", "K:"):
        if not any(l.startswith(h) for l in lines):
            issues.append({"level": "bad", "msg": "Missing header %s" % h})
    secs = [l[2:].strip().lower() for l in lines if l.startswith("% ")]
    lyr = [m.group(1).strip().lower() for m in re.finditer(r"^\[([^\]]+)\]\s*$", lyrics or "", re.M)]
    sung_l = [x for x in lyr if x.split()[0] in qc.SUNG]
    sung_s = [x for x in secs if x.split()[0] in qc.SUNG]
    if sung_l and not sung_s:
        issues.append({"level": "bad", "msg": "Score has no sung sections (verse/chorus); YuE2 will hum."})
    elif sung_l and len(sung_s) < len(sung_l):
        issues.append({"level": "warn", "msg": "Score has %d sung sections, lyrics have %d." % (len(sung_s), len(sung_l))})
    q = re.search(r"^Q:\s*([\d/]+)\s*=\s*(\d+)", abc or "", re.M)
    k = re.search(r"^K:\s*(\S+)", abc or "", re.M)
    if bpm and q:
        qpm = float(q.group(2)) * float(Fraction(q.group(1))) * 4
        if all(abs(qpm * m - float(bpm)) > 6 for m in (0.5, 1, 2)):
            issues.append({"level": "warn", "msg": "Score tempo %.0f BPM differs from the requested %s BPM." % (qpm, bpm)})
    if key and k:
        want = key.replace(" minor", "m").replace(" major", "").replace("♯", "#").replace("♭", "b").strip()
        have = k.group(1).replace("min", "m").replace("maj", "")
        if want.lower() != have.lower():
            issues.append({"level": "warn", "msg": "Score key %s differs from the requested %s." % (k.group(1), key)})
    return {"ok": not any(i["level"] == "bad" for i in issues), "issues": issues, "length": round(score_length(abc), 1),
            "sections": secs, "key": k.group(1) if k else None, "tempo": q.group(0)[2:].strip() if q else None}


# ---------------------------------------------------------------------------------- ACE-Step

LANGS = {"english": "en", "hindi": "hi", "punjabi": "pa", "urdu": "ur", "bengali": "bn", "tamil": "ta", "telugu": "te",
         "sanskrit": "sa", "nepali": "ne", "mandarin": "zh", "cantonese": "yue", "japanese": "ja", "korean": "ko",
         "spanish": "es", "portuguese": "pt", "french": "fr", "german": "de", "italian": "it", "russian": "ru",
         "arabic": "ar", "turkish": "tr", "indonesian": "id", "afrikaans": "af", "azerbaijani": "az", "bulgarian": "bg",
         "catalan": "ca", "croatian": "hr", "czech": "cs", "danish": "da", "dutch": "nl", "finnish": "fi", "greek": "el",
         "haitian creole": "ht", "hebrew": "he", "hungarian": "hu", "icelandic": "is", "kazakh": "kk", "latin": "la",
         "latvian": "lv", "lithuanian": "lt", "malay": "ms", "norwegian": "no", "persian": "fa", "polish": "pl",
         "romanian": "ro", "serbian": "sr", "slovak": "sk", "swahili": "sw", "swedish": "sv", "tagalog": "tl",
         "thai": "th", "ukrainian": "uk", "vietnamese": "vi", "zulu": "zu"}
# ACE-Step 1.5: VALID_LANGUAGES in its constants.py
ACE_CODES = set("ar az bg bn ca cs da de el en es fa fi fr he hi hr ht hu id is it ja ko la lt ms ne nl no pa pl pt ro ru sa "
                "sk sr sv sw ta te th tl tr uk ur vi yue zh".split())


def language_code(name, codes):
    """The engine's code for a language name or code, or "" when it has none (it then decides from the lyrics)."""
    code = (name or "").strip().lower()
    code = LANGS.get(code, code)
    code = {"no": "nb", "nb": "no"}.get(code, code) if code not in codes else code
    return code if code in codes else ""


def ace_args(p):
    args = ["--task", "gen", "--family", "ace_step", "--model", TOOLS["ace"], "--backend", "metal", "--threads", THREADS]
    f = lora_path(p.get("ace_lora"))
    if f:
        args += ["--session-option", "ace_step.lora=" + f,
                 "--session-option", "ace_step.lora_scale=%s" % float(p.get("ace_lora_scale") or 1.0)]
    return args


def job_ace(job):
    """ACE-Step 1.5 Turbo: text2music (with optional timbre reference), repaint a window, or extend the ending."""
    p = job.params
    if not os.path.exists(TOOLS["ace"]):
        raise RuntimeError("ACE-Step model missing (models/ACE-Step1.5-GGUF/turbo)")
    route = p.get("route") or "text2music"
    sid, work = job.new_song()
    log_path = os.path.join(work, "run.log")
    seed = pick_seed(p) % (2 ** 32)
    args = ace_args(p)
    text = p.get("style") or ""
    lyrics = p.get("lyrics") or ""
    parent_meta = None
    req = ["--text", text, "--lyrics", lyrics, "--seed", str(seed), "--out", os.path.join(work, "song.wav"),
           "--request-option", "use_cot_caption=false"]
    lang = language_code(p.get("language"), ACE_CODES)
    req += ["--language", lang or "unknown"]
    for k in ("bpm", "keyscale", "timesignature"):
        if p.get(k) not in (None, ""):
            req += ["--request-option", "%s=%s" % (k, p[k])]
    if p.get("negative"):
        req += ["--request-option", "negative_prompt=" + p["negative"]]
    dur = float(p.get("max_seconds") or 0) or -1
    if route in ("repaint", "extend"):
        _, parent_meta, _, _ = load_song(p["parent"])
        src = song_file(p["parent"], p.get("source"))
        srcw = os.path.join(work, "source.wav")
        audiolab.to_wav(src, srcw, sr=48000)
        text = text or parent_meta.get("style") or ""
        lyrics = lyrics or parent_meta.get("lyrics") or ""
        req[1], req[3] = text, lyrics
        if route == "extend":
            add = float(p.get("extend_seconds") or 20)
            total = audiolab.duration(srcw)
            padded = os.path.join(work, "padded.wav")
            r = audiolab._run(["-y", "-i", srcw, "-af", "apad=pad_dur=%.2f" % add, "-c:a", "pcm_s16le", padded])
            if r.returncode != 0:
                raise RuntimeError("could not pad the source")
            srcw = padded
            start, end = max(0.0, total - float(p.get("overlap") or 3)), total + add
        else:
            start, end = float(p["start"]), float(p["end"])
        req += ["--task-route", "repaint", "--audio", srcw, "--repaint-start", "%.2f" % start, "--repaint-end", "%.2f" % end]
        if p.get("repaint_mode"):
            req += ["--repaint-mode", p["repaint_mode"]]
        if p.get("repaint_strength") not in (None, ""):
            req += ["--repaint-strength", str(float(p["repaint_strength"]))]
        dur = audiolab.duration(srcw)
    elif route in ("cover", "cover-nofsq", "lego", "complete"):
        # source audio: an upload (e.g. a fetched track or a prepared beat) or a library song
        if p.get("upload"):
            src = os.path.join(UPLOADS, os.path.basename(p["upload"]))
        else:
            _, parent_meta, _, _ = load_song(p["parent"])
            src = song_file(p["parent"], p.get("source"))
        if not os.path.exists(src):
            raise RuntimeError("source audio missing")
        srcw = os.path.join(work, "source.wav")
        audiolab.to_wav(src, srcw, sr=48000)
        if p.get("source_start") not in (None, "") or p.get("source_end") not in (None, ""):
            cut = os.path.join(work, "cut.wav")
            a0 = float(p.get("source_start") or 0)
            a1 = float(p.get("source_end") or audiolab.duration(srcw))
            audiolab._run(["-y", "-ss", "%.3f" % a0, "-t", "%.3f" % (a1 - a0), "-i", srcw, "-c:a", "pcm_s16le", cut])
            os.replace(cut, srcw)
        if p.get("loop_to"):
            looped = os.path.join(work, "looped.wav")
            n = int(float(p["loop_to"]) / max(1.0, audiolab.duration(srcw))) + 1
            audiolab._run(["-y", "-stream_loop", str(n), "-i", srcw, "-t", "%.2f" % float(p["loop_to"]),
                           "-c:a", "pcm_s16le", looped])
            os.replace(looped, srcw)
        req += ["--task-route", route, "--audio", srcw]
        if p.get("track_name"):
            req += ["--track-name", p["track_name"]]
        if p.get("cover_strength") not in (None, ""):
            req += ["--request-option", "audio_cover_strength=%s" % float(p["cover_strength"])]
        if route == "complete" and p.get("track_classes"):
            req += ["--request-option", "complete_track_classes=" + json.dumps(p["track_classes"])]
        dur = audiolab.duration(srcw)
    else:
        req += ["--task-route", "text2music", "--duration-seconds", "%.1f" % dur]
    if p.get("reference"):
        ref = os.path.join(UPLOADS, os.path.basename(p["reference"]))
        if os.path.exists(ref):
            refw = os.path.join(work, "reference.wav")
            audiolab.to_wav(ref, refw, sr=48000)
            req += ["--request-option", "reference_audio=" + refw]
    secs = dur if dur > 0 else 120
    planner = 0 if route != "text2music" else 8 + secs * 0.5
    job.tracker = Tracker(job, [["Starting engine", 16, "ace_step.session.parse_request_ms"],
                                ["Planning song", planner, "ace_step.session.planner_generate_ms"],
                                ["Diffusing", 2 + secs * 0.06, "ace_step.session.diffusion_generate_ms"],
                                ["Decoding audio", 2 + secs * 0.15, "ace_step.session.vae_decode_ms"]])
    t = run_cli(job, args + req + ["--log"], "ACE-Step " + route, log_path)
    for f in ("source.wav", "padded.wav", "reference.wav", "cut.wav", "looped.wav"):
        if os.path.exists(os.path.join(work, f)):
            os.remove(os.path.join(work, f))
    meta = {"id": sid, "engine": "ace_step", "kind": "ace-" + route if route != "text2music" else "create",
            "route": route, "title": p.get("title") or (parent_meta or {}).get("title") or title_from(lyrics, text),
            "style": text, "lyrics": lyrics, "seed": seed, "model": os.path.basename(TOOLS["ace"]), "vae": "",
            "cot": "ace", "steps": 8, "parent": p.get("parent"), "job": job.id, "group": p.get("group"),
            "take": p.get("take"), "takes": p.get("takes"), "seconds_taken": round(t, 1), "language": lang,
            "note": p.get("note") or ("repaint %.1f–%.1f s" % (float(p["start"]), float(p["end"])) if route == "repaint" else
                                      ("extended by %ss" % p.get("extend_seconds", 20) if route == "extend" else "")),
            "reference": os.path.basename(p["reference"]) if p.get("reference") else None,
            "region": [float(p["start"]), float(p["end"])] if route == "repaint" else None,
            "project": p.get("project") or (parent_meta or {}).get("project")}
    for k in ("bpm", "keyscale", "timesignature", "ace_lora", "rights_flags", "authorship", "source_upload"):
        if p.get(k) not in (None, ""):
            meta[k] = p[k]
    if route in ("cover", "cover-nofsq", "lego", "complete") and p.get("upload"):
        meta["source_upload"] = os.path.basename(p["upload"])
        flags = set(meta.get("rights_flags") or [])
        flags.add("cover" if route.startswith("cover") else "sampled")
        if "-yt." in p["upload"]:
            flags.add("youtube")
        meta["rights_flags"] = sorted(flags)
    if parent_meta and parent_meta.get("rights_flags"):
        meta["rights_flags"] = parent_meta["rights_flags"]
    finish_song(job, sid, work, meta)
    job.result = {"song": sid}


# --------------------------------------------------------------------- ACE Music v1 Flash

FLASH_MIN_ENGINE = PEAK_MIN_ENGINE = (0, 9, 9)     # first release with score control and staged memory release for this model
FLASH_TEXT_LIMIT = 4096          # description + lyrics with their headings; the model silently cuts the rest off
# lyric_language.json inside the model package
FLASH_CODES = set("af ar az bg bn ca cs da de el en es fa fi fr he hi hr hu id is it ja kk ko la lt lv ms nb nl pa pl pt ro ru "
                  "sk sr sv sw ta te th tl tr uk ur vi zh zu".split())


def flash_model(key=None):
    """(key, path) of the requested ACE Music v1 Flash package, else the first one downloaded, else (None, None)."""
    have = [(k, os.path.join(FLASH, f)) for k, f, _ in FLASH_MODELS if os.path.exists(os.path.join(FLASH, f))]
    return next((h for h in have if h[0] == key), have[0] if have else (None, None))


def flash_text_size(style, lyrics):
    return len("# Caption\n%s\n\n# Lyric\n%s\n" % (style.strip(), "\n".join(l.strip() for l in lyrics.splitlines())))


def flash_plan(seconds, score, supplied, depth, reference):
    """Stage plan for one run. Music tokens and rendering interleave, so they share one stage; it ends with the run."""
    r = RATES
    tokens = seconds * FPS / r["flash_tps"] * {1: 0.8, 2: 1.0, 3: 1.25}[depth]
    plan = [["Starting engine", r["flash_load_s"], "ace_music.plan.tokens"]]
    if score:
        plan.append(["Writing score", r["flash_abc_s"] * max(0.5, seconds / 60.0), "ace_music.abc.tokens"])
    if not supplied:
        plan.append(["Singing and rendering", tokens + seconds * (r["flash_gpu_s"] if reference else r["flash_ane_s"]),
                     "ace_music.audio.frames"])
    return plan


def calibrate_flash(logtxt, seconds, score, elapsed, reference):
    """Learn this Mac's Flash speeds from one run (same exponential average as calibrate())."""
    def at(key):
        m = re.search(r"ts=(\d{8}-\d{6})\] %s" % re.escape(key), logtxt)
        return time.mktime(time.strptime(m.group(1), "%Y%m%d-%H%M%S")) if m else None
    planned, scored, done = at("ace_music.plan.tokens"), at("ace_music.abc.tokens"), at("ace_music.audio.frames")
    if not planned or not done or seconds < 20:
        return
    began = scored if score and scored else planned
    new = {"flash_load_s": max(1.0, elapsed - (done - planned))}
    if score and scored:
        new["flash_abc_s"] = (scored - planned) / max(0.5, seconds / 60.0)
    key = "flash_gpu_s" if reference else "flash_ane_s"
    new[key] = max(0.05, (done - began - seconds * FPS / RATES["flash_tps"]) / seconds)
    for k, v in new.items():
        RATES[k] = round(0.6 * RATES[k] + 0.4 * v, 4)
    write_json(RATES_PATH, RATES)


def job_flash(job):
    """ACE Music v1 Flash: a song from a description and optional lyrics, up to 10 minutes. It can write an editable
    score first, stop after the score (score_only), or follow a supplied one (an edited score, or a cover's melody).
    The waveform decoder runs on the Neural Engine while the GPU writes the next part of the song."""
    p = job.params
    key, model = flash_model(p.get("flash_model"))
    if not model:
        raise RuntimeError("ACE Music v1 Flash is not downloaded. Run ./download_models.sh flash")
    if engine_version() < FLASH_MIN_ENGINE:
        raise RuntimeError("ACE Music v1 Flash needs audio.cpp 0.9.9 or newer. Run ./install_engine.sh")
    style, lyrics = (p.get("style") or "").strip(), p.get("lyrics") or ""
    if not style:
        raise ValueError("describe the song first: ACE Music needs a style")
    # it garbles Devanagari: 43-47% of a Hindi lyric understood in 3 takes, 91-96% from the same words in Latin letters.
    # Gurmukhi is fine as it is, and so is Devanagari on YuE2 and ACE-Step.
    sung = re.sub("[\u0900-\u097f]+", lambda m: qc.romanise(m.group(0)), lyrics)
    over = flash_text_size(style, sung) - FLASH_TEXT_LIMIT
    if over > 0:
        raise ValueError("style and lyrics are %d characters over ACE Music's limit of %d: shorten them, or the end of "
                         "the lyrics would not be sung" % (over, FLASH_TEXT_LIMIT))
    sid, work = job.new_song()
    log_path = os.path.join(work, "run.log")
    seed = pick_seed(p) % (2 ** 32)
    seconds = max(5.0, min(600.0, float(p.get("max_seconds") or 60)))
    depth = min(3, max(1, int(p.get("loop_depth") or 2)))
    steps = int(p.get("flash_steps") or 15)
    abc_text = fit_sections((p.get("abc") or "").strip(), lyrics)[0]
    score_only = bool(p.get("score_only")) and not abc_text
    want_score = score_only or (bool(p.get("score", True)) and not abc_text)
    reference = p.get("decoder") == "gpu"
    lang = language_code(p.get("language"), FLASH_CODES)
    args = tool_args("ace_music", model, "gen")
    lora = lora_path(p.get("flash_lora"))
    if lora:
        args += ["--session-option", "ace_music.lora=" + lora,
                 "--session-option", "ace_music.lora_scale=%s" % float(p.get("flash_lora_scale") or 1.0)]
    req = ["--text", style, "--seed", str(seed), "--out-dir", work,
           "--request-option", "duration_sec=%.2f" % seconds, "--request-option", "loop_depth=%d" % depth]
    if lyrics.strip():
        req += ["--request-option", "lyrics=" + sung]
    if lang:
        req += ["--request-option", "language=" + lang]
    if abc_text:
        abc_path = os.path.join(work, "input.abc")
        with open(abc_path, "w", encoding="utf-8") as f:
            f.write(abc_text + "\n")
        req += ["--request-option", "abc_file=" + abc_path]
    elif score_only:
        req += ["--request-option", "stop_after=abc"]
    elif want_score:
        req += ["--request-option", "generate_score=true"]
    if not score_only:
        req += ["--request-option", "num_inference_steps=%d" % steps, "--request-option", "export_semantic=true",
                "--out", os.path.join(work, "song.wav")]
    checking = not score_only and lyrics.strip() and p.get("auto_check", True) not in (False, "false", 0) \
        and os.path.exists(TOOLS["separator"]) and os.path.exists(TOOLS["asr"])
    plan = flash_plan(seconds, want_score, score_only, depth, reference)
    if checking:
        plan += [["Checking take", 25, "__qc_end__"]]
    job.tracker = Tracker(job, plan)
    fast = ["--session-option", 'ace_music.exec_plan={"vae":{"impl":"ane"}}', "--session-option", "ace_music.pipeline_overlap=true"]
    label = "Writing score" if score_only else "Generating song"
    if score_only or reference:
        t = run_cli(job, args + req, label, log_path)
    else:
        try:
            t = run_cli(job, args + fast + req, label, log_path)
        except RuntimeError as e:
            if not re.search(r"\bane\b|neural engine", str(e), re.I):
                raise
            log("Neural Engine decoder unavailable, using the GPU:", str(e)[-200:])
            reference = True
            t = run_cli(job, args + req, label, log_path)
    meta = {"id": sid, "engine": "ace_music", "kind": "plan" if score_only else (p.get("mode") or "create"),
            "title": p.get("title") or title_from(lyrics, style), "style": style, "lyrics": lyrics, "seed": seed,
            "model": os.path.basename(model), "vae": "", "cot": "full" if (abc_text or want_score) else "off",
            "steps": steps, "loop_depth": depth, "max_seconds": seconds, "decoder": "gpu" if reference else "ane",
            "parent": p.get("parent"), "note": p.get("note") or "", "job": job.id, "group": p.get("group"),
            "take": p.get("take"), "takes": p.get("takes"), "seconds_taken": round(t, 1), "language": lang,
            "abc_source": "supplied" if abc_text else ("generated" if want_score else "none")}
    for k in ("bpm", "key", "rights_flags", "authorship", "project", "source_upload", "flash_lora"):
        if p.get(k) not in (None, ""):
            meta[k] = p[k]
    if p.get("mode") == "cover":
        flags = set(meta.get("rights_flags") or []) | {"cover"}
        if "-yt." in (p.get("source_upload") or ""):
            flags.add("youtube")
        if p.get("lyrics_from_asr"):
            flags.add("asr_lyrics")
        meta["rights_flags"] = sorted(flags)
    if abc_text:
        meta["abc_text"] = abc_text
    if not score_only:
        calibrate_flash(read_text(log_path), seconds, want_score, t, reference)
    finish_song(job, sid, work, meta)
    job.result = {"song": sid}
    if checking:
        auto_check(job, sid)


# --------------------------------------------------------------------------- YuE2 region tools

def job_replace(job):
    """YuE2 region replace: keep tokens before t1, sample new ones to t2, keep the original after t2, re-render.
    The seam at t2 can be audible (no crossfade at token level) — offered as experimental."""
    p = job.params
    _, pmeta, ptokens, pabc = load_song(p["parent"])
    if not ptokens:
        raise RuntimeError("source song has no semantic tokens")
    t1, t2 = int(float(p["start"]) * FPS), int(float(p["end"]) * FPS)
    t1, t2 = max(1, min(t1, len(ptokens) - FPS)), min(len(ptokens), max(t2, t1 + FPS))
    sid, work = job.new_song()
    log_path = os.path.join(work, "run.log")
    q = yue_settings(pmeta, p, "model", "vae", "steps", "style")
    margs, main, vae = model_args(q)
    cot = pmeta.get("cot") or "full"
    abc_path = None
    if cot != "off" and pabc:
        abc_path = os.path.join(work, "input.abc")
        with open(abc_path, "w", encoding="utf-8") as f:
            f.write(pabc)
    else:
        cot = "off"
    seed = pick_seed(p)
    r, steps = RATES, int(q.get("steps") or 8)
    n = len(ptokens)
    job.tracker = Tracker(job, [["Singing the region", r["load_s"] + (t2 - t1) / r["sem_tps"], "__run_end__ region"],
                                ["Rendering audio", r["load_s"] + r["nar_fixed_s"] + n * (steps * r["nar_ms_frame_step"]
                                                                                       + r["vae_ms_frame"]) / 1000,
                                 "__run_end__ Rendering audio"]])
    pre = os.path.join(work, "prefix.json")
    write_json(pre, ptokens[:t1])
    d1 = os.path.join(work, "region")
    os.makedirs(d1, exist_ok=True)
    req = yue_request(q, d1, seed, abc_path=abc_path, prefix_path=pre, stop_after="semantic", min_tokens=t2, max_tokens=t2,
                      cot=cot)
    run_cli(job, margs + req, "region", log_path)
    new = read_json(os.path.join(d1, "semantic.json"), [])
    if len(new) < t2:
        raise RuntimeError("the region pass stopped early (%d of %d frames)" % (len(new), t2))
    spliced = ptokens[:t1] + new[t1:t2] + ptokens[t2:]
    write_json(pre, spliced)
    shutil.rmtree(d1, ignore_errors=True)
    req = yue_request(q, work, pmeta.get("seed") or 0, abc_path=abc_path, prefix_path=pre, min_tokens=len(spliced),
                      max_tokens=len(spliced), cot=cot)
    run_cli(job, margs + req + ["--out", os.path.join(work, "song.wav")], "Rendering audio", log_path)
    meta = base_meta(job, q, "replace", seed, main, vae)
    meta.update({"id": sid, "title": pmeta.get("title"), "parent": p["parent"], "cot": cot,
                 "abc_source": pmeta.get("abc_source"), "region": [t1 / float(FPS), t2 / float(FPS)],
                 "note": "replaced %.1f–%.1f s" % (t1 / float(FPS), t2 / float(FPS)), "project": pmeta.get("project"),
                 "rights_flags": pmeta.get("rights_flags")})
    if pabc:
        meta["abc_text"] = pabc
    write_json(os.path.join(work, "semantic.json"), spliced)
    finish_song(job, sid, work, meta)
    job.result = {"song": sid}


def job_extend(job):
    """YuE2 extend: continue the song's own tokens for N more seconds (direct mode, no score) and render."""
    p = job.params
    _, pmeta, ptokens, pabc = load_song(p["parent"])
    add = int(float(p.get("extend_seconds") or 20) * FPS)
    sid, work = job.new_song()
    q = yue_settings(pmeta, p, "model", "vae", "steps", "style", "lyrics")
    margs, main, vae = model_args(q)
    pre = os.path.join(work, "prefix.json")
    write_json(pre, ptokens)
    seed = pick_seed(p)
    total = len(ptokens) + add
    steps = int(q.get("steps") or 8)
    job.tracker = Tracker(job, song_plan(q, False, total / FPS, steps, add))
    req = yue_request(q, work, seed, prefix_path=pre, min_tokens=total - FPS * 2, max_tokens=total, cot="off")
    run_cli(job, margs + req + ["--out", os.path.join(work, "song.wav")], "Extending", os.path.join(work, "run.log"))
    meta = base_meta(job, q, "extend", seed, main, vae)
    meta.update({"id": sid, "title": pmeta.get("title"), "parent": p["parent"], "cot": "off",
                 "note": "extended by %d s (YuE2 direct)" % (add // FPS), "project": pmeta.get("project"),
                 "rights_flags": pmeta.get("rights_flags")})
    if pabc:
        meta["abc_text"] = pabc
    finish_song(job, sid, work, meta)
    job.result = {"song": sid}


# --------------------------------------------------------------------------- describe a track

def job_describe(job):
    """'Describe this track': tempo/key/metre from a SheetSage2 score, loudness/tone/width from ffmpeg,
    vocal presence from the separator, sound tags from CED -> an editable, name-free style line."""
    p = job.params
    if p.get("song"):
        src = os.path.join(song_dir(p["song"]), "song.wav")
    else:
        src = os.path.join(UPLOADS, os.path.basename(p.get("upload") or ""))
    if not os.path.isfile(src):
        raise RuntimeError("source audio is gone")
    work = job.scratch(os.path.join(UPLOADS, ".work-" + job.id))
    log_path = os.path.join(work, "run.log")
    job.tracker = Tracker(job, [["Measuring", 6, None], ["Tagging sounds", 4, "__run_end__ Tagging sounds"],
                                ["Reading tempo and key", 50, "__run_end__ Reading tempo and key"],
                                ["Isolating vocals", 15, "__run_end__ Isolating vocals"]])
    wav44 = os.path.join(work, "in44.wav")
    audiolab.to_wav(src, wav44, sr=44100)
    meters = audiolab.analyze(wav44)
    if job.tracker:
        job.tracker.line("__measured__")
        job.tracker.i, job.tracker.t0 = 1, time.time()
        job.stage, job.stage_index = "Tagging sounds", 1
    tags = []
    if os.path.exists(TOOLS["tagger"]):
        run_cli(job, tool_args("ced", TOOLS["tagger"], "cls") + ["--audio", wav44, "--request-option", "top_k=20"],
                "Tagging sounds", log_path)
        try:
            raw = json.loads(job.outputs.get("custom_schema_output") or "{}")
        except Exception:
            raw = {}
        tags = [s for s in (raw.get("data") or {}).get("scores", []) if s.get("score", 0) > 0.03]
    if not tags:
        with open(log_path) as f:
            m = re.search(r"custom_schema_output=(\{.*\})", f.read())
        if m:
            try:
                tags = [s for s in json.loads(m.group(1))["data"]["scores"] if s.get("score", 0) > 0.03]
            except Exception:
                pass
    tempo = key = metre = None
    if os.path.exists(TOOLS["sheetsage2"]) and p.get("tempo_key", True):
        abc_out = os.path.join(work, "score.abc")
        clip = os.path.join(work, "clip.wav")
        audiolab._run(["-y", "-i", wav44, "-t", "90", clip])
        run_cli(job, tool_args("sheetsage2", TOOLS["sheetsage2"], "midi") + [
            "--audio", clip, "--out", abc_out, "--session-option", "sheetsage2.attention_tile_rows=1024"],
                "Reading tempo and key", log_path)
        if os.path.exists(abc_out):
            abc = read_text(abc_out)
            sc = score_check(abc)
            key = sc.get("key")
            qm = re.search(r"^Q:\s*([\d/]+)\s*=\s*(\d+)", abc, re.M)
            mm = re.search(r"^M:\s*(\S+)", abc, re.M)
            if qm:
                tempo = round(float(qm.group(2)) * float(Fraction(qm.group(1))) * 4)
            metre = mm.group(1) if mm else None
            if tempo and metre == "2/4" and tempo < 100:
                tempo, metre = tempo * 2, "4/4"   # SheetSage2 writes fast 4/4 as half-time 2/4
    vocal_db = None
    if os.path.exists(TOOLS["separator"]):
        sd = os.path.join(work, "sep")
        run_cli(job, tool_args("mel_band_roformer", TOOLS["separator"], "sep") + ["--audio", wav44, "--out-dir", sd],
                "Isolating vocals", log_path)
        v = [f for f in os.listdir(sd) if "voc" in f.lower()] if os.path.isdir(sd) else []
        if v:
            vocal_db = audiolab.stats(os.path.join(sd, v[0]))["rms"]
    style = describe_style(meters, tags, tempo, key, metre, vocal_db)
    shutil.rmtree(work, ignore_errors=True)
    job.result = {"describe": {"meters": meters, "tags": tags[:12], "tempo": tempo, "key": key, "metre": metre,
                               "vocal_db": vocal_db, "style": style}}


GENRE_WORDS = {"hip hop": "hip hop", "rap": "rap", "trap": "trap", "electronic": "electronic", "techno": "techno",
               "house": "house", "drum and bass": "drum and bass", "dubstep": "dubstep", "rock": "rock",
               "heavy metal": "metal", "punk": "punk rock", "pop": "pop", "rhythm and blues": "R&B", "soul": "soul",
               "funk": "funk", "jazz": "jazz", "blues": "blues", "country": "country", "folk": "folk", "reggae": "reggae",
               "classical": "classical", "soundtrack": "cinematic", "ambient": "ambient", "carnatic": "carnatic",
               "music of bollywood": "bollywood", "music of asia": "asian fusion", "middle eastern": "middle eastern",
               "afrobeat": "afrobeat", "disco": "disco", "gospel": "gospel", "new-age": "new age", "lo-fi": "lo-fi"}
INSTR_WORDS = ["piano", "electric piano", "synthesizer", "guitar", "electric guitar", "acoustic guitar", "bass guitar",
               "drum", "drum kit", "drum machine", "snare drum", "bass drum", "hi-hat", "tabla", "sitar", "violin",
               "string section", "cello", "flute", "saxophone", "trumpet", "brass instrument", "organ", "harmonium",
               "choir", "orchestra", "harp", "bell", "shakuhachi", "dhol", "mridangam", "veena", "accordion"]


def describe_style(meters, tags, tempo, key, metre, vocal_db):
    labels = [t["label"].lower() for t in tags]
    genres, instr, moods = [], [], []
    for l in labels:
        for k, v in GENRE_WORDS.items():
            if k in l and v not in genres:
                genres.append(v)
        for w in INSTR_WORDS:
            if l == w or l.startswith(w + " ") or l == w + "s":
                if w not in instr:
                    instr.append(w)
        for m in ("happy", "sad", "tender", "exciting", "angry", "scary"):
            if l.startswith(m) and m not in moods:
                moods.append({"happy": "uplifting", "sad": "melancholic", "tender": "tender", "exciting": "energetic",
                              "angry": "aggressive", "scary": "dark"}[m])
    parts = []
    parts += genres[:3]
    if vocal_db is not None:
        parts.append("vocals" if vocal_db > -35 else "instrumental")
    parts += instr[:5]
    parts += moods[:2]
    b = meters.get("bands") or []
    if b and b[0] is not None and b[3] is not None and b[0] - b[3] > -3:
        parts.append("heavy sub bass")
    if meters.get("lufs") is not None:
        parts.append("loud punchy mix" if meters["lufs"] > -10 else ("dynamic mix" if meters["lufs"] < -15 else "polished mix"))
    if meters.get("corr_mean") is not None and meters["corr_mean"] < 0.4:
        parts.append("wide stereo")
    if key:
        k = key.replace("m", " minor") if key.endswith("m") and not key.endswith("maj") else key + " major"
        parts.append(k)
    if tempo:
        parts.append("%d BPM" % tempo)
    if metre and metre not in ("4/4", "2/4", "C"):
        parts.append(metre + " time")
    return ", ".join(parts)


class engine_lock:
    """One heavy model at a time across processes: studio jobs, tools/gpu_run.py and inline test runs share this
    file lock, so two 9 GB models never load together on a 24 GB Mac. Waits politely and honours job.cancel."""

    def __init__(self, job=None):
        self.job, self.f = job, None

    def __enter__(self):
        os.makedirs(OUT, exist_ok=True)
        self.f = open(os.path.join(OUT, ".engine.lock"), "w")
        told = False
        while True:
            try:
                fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if self.job is not None:
                    if self.job.cancel:
                        self.f.close()
                        raise Cancelled()
                    if not told:
                        self.job.detail, told = "waiting for the engine (another model is running)", True
                time.sleep(0.5)

    def __exit__(self, *a):
        try:
            fcntl.flock(self.f, fcntl.LOCK_UN)
        finally:
            self.f.close()


def derive_song(job, parent, wav, title, kind="remix", note="", extra=None, keep=("score.abc", "semantic.json")):
    """Add a rendered mix to the library as a child of <parent>: copies score/tokens so sections, remakes and the
    arranger keep working, makes the m4a preview + peaks, inherits rights flags and project. Returns the new id."""
    pd = song_dir(parent)
    pm = read_json(os.path.join(pd, "meta.json"))
    if not pm:
        raise ValueError("song not found: %s" % parent)
    sid = new_id()
    d = song_dir(sid)
    os.makedirs(d)
    dst = os.path.join(d, "song.wav")
    r = audiolab._run(["-y", "-i", wav, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", dst])
    if r.returncode != 0 or not os.path.exists(dst):
        shutil.rmtree(d, ignore_errors=True)
        raise RuntimeError("could not import the mix: " + r.stderr[-400:])
    encode_preview(dst)
    for f in keep:
        if os.path.exists(os.path.join(pd, f)):
            shutil.copy(os.path.join(pd, f), os.path.join(d, f))
    meta = dict(pm)
    for k in ("has_analysis", "emotion", "qc", "favorite", "rating", "masters", "master_meters", "remix", "edits",
              "group", "take", "takes", "notes", "listen", "release", "cover", "stems", "has_stems"):
        meta.pop(k, None)
    meta.update({"id": sid, "title": title or (pm.get("title") or "song"), "parent": parent, "kind": kind,
                 "created": time.time(), "duration": round(audiolab.duration(dst), 1), "note": note,
                 "job": job.id if job else None, "derived": True, "has_audio": True,
                 "has_score": os.path.exists(os.path.join(d, "score.abc"))})
    meta.update(extra or {})
    meta["rights"] = rights.commercial(meta)
    try:
        write_json(os.path.join(d, "peaks.json"), audiolab.peaks(dst, 1600))
    except Exception:
        pass
    write_json(os.path.join(d, "meta.json"), meta)
    try:
        rights.write_provenance(d, meta)
    except Exception:
        traceback.print_exc()
    return sid


RUNNERS = {"song": job_song, "plan": job_plan, "render": job_render, "switch": job_switch,
           "transcribe": job_transcribe, "check": job_check, "stems": job_stems, "master": job_master,
           "remix": job_remix, "midi": job_midi, "ace": job_ace, "flash": job_flash, "replace": job_replace, "extend": job_extend,
           "describe": job_describe, "match": job_match, "analyze": job_analyze}


# kinds that cannot start without audio.cpp (mastering, remixing and exports only need ffmpeg)
ENGINE_KINDS = {"song", "plan", "render", "switch", "transcribe", "check", "stems", "midi", "ace", "flash", "replace", "extend",
                "describe", "analyze"}


# ---- Lab: feature modules in lab/*.py (see docs/LAB.md). Each may define register(S), JOBS, GET, POST, FILES, CAPS.
LAB = {}
LAB_ERRORS = {}
LAB_FILES = {}


def load_lab():
    ld = os.path.join(ROOT, "lab")
    if not os.path.isdir(ld):
        return
    me = sys.modules[__name__]          # the running module (also when started as __main__): never a second copy
    for n in sorted(f[:-3] for f in os.listdir(ld) if f.endswith(".py") and not f.startswith("_")):
        try:
            mod = importlib.import_module("lab." + n)
            if hasattr(mod, "register"):
                mod.register(me)
            for kind, fn in (getattr(mod, "JOBS", None) or {}).items():
                RUNNERS[kind] = fn
            LAB_FILES.update(getattr(mod, "FILES", None) or {})
            LAB[n] = mod
        except Exception:
            LAB_ERRORS[n] = traceback.format_exc()[-1500:]
            log("lab module failed:", n, LAB_ERRORS[n][-300:])


def lab_info():
    out = {}
    for n, mod in LAB.items():
        try:
            caps = mod.CAPS() if hasattr(mod, "CAPS") else {}
        except Exception as e:
            caps = {"error": str(e)}
        out[n] = {"jobs": sorted((getattr(mod, "JOBS", None) or {}).keys()),
                  "get": sorted((getattr(mod, "GET", None) or {}).keys()),
                  "post": sorted((getattr(mod, "POST", None) or {}).keys()), "caps": caps,
                  "doc": (mod.__doc__ or "").strip().split("\n")[0]}
    return {"modules": out, "errors": LAB_ERRORS}


def lab_call(method, mod, name, params):
    m = LAB.get(mod)
    fn = (getattr(m, method, None) or {}).get(name) if m else None
    if not fn:
        return {"error": "unknown lab endpoint %s/%s" % (mod, name)}, 404
    try:
        r = fn(params)
        return (r if r is not None else {"ok": True}), 200
    except (ValueError, KeyError) as e:
        return {"error": str(e)}, 400


def run_inline(kind, params):
    """Run one job in this process under the engine lock (for tests and tools). Returns the finished Job."""
    job = Job(kind, dict(params))
    job.status, job.started = "running", time.time()
    try:
        with engine_lock(job):
            RUNNERS[kind](job)
        job.status, job.progress = "done", 1.0
    except BaseException:
        job.status = "failed"
        raise
    finally:
        job.finished = time.time()
        job.cleanup()
    return job


@contextlib.contextmanager
def awake():
    """Keeps the Mac from idle sleep while a job runs: sleep froze a render for five minutes in the middle of a check."""
    p = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())])
    try:
        yield
    finally:
        p.terminate()
        p.wait()


def worker():
    while True:
        with LOCK:
            while not QUEUE:
                WAKE.wait()
            job = QUEUE.pop(0)
        job.status, job.started = "running", time.time()
        save_queue()
        log("start", job.kind, job.id)
        try:
            with awake(), engine_lock(job):
                RUNNERS[job.kind](job)
            job.status = "done"
            job.progress = 1.0
            log("done", job.kind, job.id, "%.1fs" % (time.time() - job.started))
        except Cancelled:
            job.status = "cancelled"
            log("cancelled", job.id)
        except Exception as e:
            job.status = "failed"
            job.error = str(e)[-2000:]
            log("failed", job.id, str(e)[:500])
            traceback.print_exc()
        finally:
            job.finished = time.time()
            job.cleanup()
            prune_jobs()
            save_queue()


def prune_jobs():
    with LOCK:
        done = [j for j in JOBS.values() if j.status in ("done", "failed", "cancelled")]
        done.sort(key=lambda j: j.finished or 0)
        for j in done[:-50]:
            JOBS.pop(j.id, None)


def cancel_job(jid):
    job = JOBS.get(jid)
    if not job:
        return False
    job.cancel = True
    with LOCK:
        if job in QUEUE:
            QUEUE.remove(job)
            job.status, job.finished = "cancelled", time.time()
    if job.status == "cancelled":
        save_queue()
        return True
    stop_process(job.proc)
    return True


def stop_process(proc, grace=5):
    """SIGTERM a job's process group, then SIGKILL it if it is still there after the grace period."""
    if not proc or proc.poll() is not None:
        return

    def send(sig):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):          # macOS says "not permitted" for a group that just ended
            pass

    def force():
        try:
            proc.wait(grace)
        except subprocess.TimeoutExpired:
            send(signal.SIGKILL)
    send(signal.SIGTERM)
    threading.Thread(target=force, daemon=True).start()


# ------------------------------------------------------------------------------- live progress

def progress_loop():
    while True:
        time.sleep(0.5)
        for job in list(JOBS.values()):
            if job.status == "running" and job.tracker:
                try:
                    job.tracker.tick()
                except Exception:
                    pass


# ----------------------------------------------------------------------------------- agent edit

AGENT_PROMPT = """You are a music editor working on a song made with YuE2 (lyrics + style prompt + ABC score -> song).
YuE2 scores: ABC notation with a header (X:, T:, M:, L:, Q:, K:), voices such as "V: Vocal", lyric lines "w:",
quoted chord symbols like "Am7", and section comments like "% verse", "% chorus". Lyrics use section tags such as
[Intro] [Verse] [Pre-Chorus] [Chorus] [Bridge] [Interlude] [Outro]; YuE2 sings English and Mandarin.

The user's requested change:
{feedback}

Current style prompt:
{style}

Current lyrics:
{lyrics}

Current ABC score:
{abc}

Revise style, lyrics and/or score to make the requested change. Rules: keep valid ABC in the same layout and voice
names; keep the lyric syllables aligned with the vocal melody ("w:" lines) when you change words or notes; for strict
reharmonization keep melody pitches and rhythm and check sustained notes against the new chords; change only what the
request needs. Reply with ONLY a JSON object, no markdown fence:
{{"summary": "<2-3 sentences on what you changed>", "style": "<full style prompt>", "lyrics": "<full lyrics>",
"abc": "<full ABC score, or empty string to let YuE2 write a new one>"}}"""


def fetch_url(url):
    """Download the audio of a YouTube (or any yt-dlp supported) link into outputs/uploads/ for the Cover tab."""
    exe = shutil.which("yt-dlp") or "/opt/homebrew/bin/yt-dlp"
    if not os.path.exists(exe):
        return {"error": "yt-dlp is not installed — brew install yt-dlp"}
    if not re.match(r"^https?://", url or ""):
        return {"error": "paste a full link (https://…)"}
    base = new_id() + "-yt"
    cmd = [exe, "--no-playlist", "--no-progress", "--match-filter", "duration < 900",
           "-f", "bestaudio[ext=m4a]/bestaudio/best", "-x", "--audio-format", "m4a",
           "-o", os.path.join(UPLOADS, base + ".%(ext)s"), "--print", "after_move:%(title)s\t%(duration)s\t%(filepath)s", url]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except subprocess.TimeoutExpired:
        return {"error": "download timed out"}
    line = [l for l in r.stdout.splitlines() if "\t" in l]
    if r.returncode != 0 or not line:
        return {"error": (r.stderr.strip().splitlines() or ["download failed (videos over 15 min are skipped)"])[-1][-400:]}
    title, dur, path = line[-1].split("\t", 2)
    if not os.path.isfile(path):
        return {"error": "download finished but no audio file was written"}
    log("fetched", url, "->", os.path.basename(path))
    try:
        dur = float(dur)
    except ValueError:
        dur = None
    return {"upload": os.path.basename(path), "name": title, "duration": dur}


def claude_bin():
    for p in (shutil.which("claude"), os.path.expanduser("~/.claude/local/claude"), "/opt/homebrew/bin/claude",
              os.path.expanduser("~/.local/bin/claude")):
        if p and os.path.exists(p):
            return p
    return None


def agent_edit(body):
    exe = claude_bin()
    prompt = AGENT_PROMPT.format(feedback=body.get("feedback", "").strip(), style=body.get("style", ""),
                                 lyrics=body.get("lyrics", ""), abc=body.get("abc") or "(none — direct mode)")
    if not exe:
        return {"ok": False, "prompt": prompt, "error": "Claude Code CLI not found; copy the prompt into any assistant."}
    try:
        r = subprocess.run([exe, "-p", "--output-format", "json", "--tools", ""], input=prompt, capture_output=True,
                           text=True, timeout=600, cwd=OUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "prompt": prompt, "error": "agent timed out"}
    text = r.stdout.strip()
    try:
        outer = json.loads(text)
        text = outer.get("result", text) if isinstance(outer, dict) else text
    except Exception:
        pass
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"ok": False, "prompt": prompt, "error": (r.stderr or text or "no answer")[-800:]}
    try:
        rev = json.loads(m.group(0))
    except Exception as e:
        return {"ok": False, "prompt": prompt, "error": "could not parse the agent's JSON: %s" % e, "raw": text[-4000:]}
    return {"ok": True, "revision": rev}


def song_extra(sid, what):
    d = song_dir(sid)
    if not os.path.isfile(os.path.join(d, "meta.json")):
        raise ValueError("song not found: %s" % sid)   # → 404, so a deleted song never yields a made-up record
    meta = read_json(os.path.join(d, "meta.json"), {}) or {}
    if what == "qc":
        return read_json(os.path.join(d, "qc.json"), {}) or {}
    if what == "words":
        return {"words": read_json(os.path.join(d, "words.json"), []) or []}
    if what == "peaks":
        pk = read_json(os.path.join(d, "peaks.json"))
        if pk is None and os.path.exists(os.path.join(d, "song.wav")):
            pk = audiolab.peaks(os.path.join(d, "song.wav"), 1600)
            write_json(os.path.join(d, "peaks.json"), pk)
        return {"peaks": pk or []}
    if what == "stems":
        st = read_json(os.path.join(d, "stems", "stems.json"), []) or []
        if not st and os.path.isdir(os.path.join(d, "stems")):
            # only the vocal/instrumental split from a take check exists: list it so the UI can still monitor it
            for n in ("vocals", "instrumental"):
                f = os.path.join(d, "stems", n + ".wav")
                if os.path.exists(f):
                    st.append({"name": n, "file": "stems/%s.wav" % n, "peaks": audiolab.peaks(f, 800), "partial": True})
        return {"stems": st}
    if what == "analysis":
        return read_json(os.path.join(d, "analysis.json"), {}) or {}
    if what == "meters":
        mp = os.path.join(d, "meters.json")
        m = read_json(mp)
        if m is None and os.path.exists(os.path.join(d, "song.wav")):
            m = audiolab.analyze(os.path.join(d, "song.wav"))
            write_json(mp, m)
        return m or {}
    if what == "provenance":
        return rights.provenance(meta)
    if what == "release":
        return {"rights": rights.commercial(meta), "disclosure": rights.disclosure_text(meta),
                "platforms": rights.PLATFORMS, "models": [dict(rights.LICENSES[k], key=k) for k in rights.engines_used(meta)
                                                          if k in rights.LICENSES],
                "verified": rights.VERIFIED, "edits": meta.get("edits") or [], "authorship": meta.get("authorship")}
    return {}


def song_action(sid, action, data):
    d = song_dir(sid)
    meta = read_json(os.path.join(d, "meta.json"), {}) or {}
    base = file_title(meta.get("title"))
    ex = os.path.join(d, "exports")
    os.makedirs(ex, exist_ok=True)
    if action == "score-midi":
        _, meta, _, abc = load_song(sid)
        return {"file": score_midi(sid), "lead": round(song_lead(meta, abc), 2)}
    if action == "export":
        fmt = data.get("fmt") or "wav24"
        src = data.get("source") or "song.wav"
        if src.startswith("stems/"):
            srcp = os.path.join(d, "stems", os.path.basename(src))
        else:
            srcp = os.path.join(d, os.path.basename(src))
        if not os.path.exists(srcp):
            return {"error": "source not found"}
        tags = rights.tags_for_export(meta, {"artist": data.get("artist") or meta.get("artist"), "album": data.get("album")})
        suffix = os.path.splitext(os.path.basename(src))[0].replace("song", "mix")
        name = "%s-%s.%s" % (base, suffix, audiolab.EXPORTS[fmt]["ext"])
        audiolab.export(srcp, os.path.join(ex, name), fmt, tags)
        return {"file": "exports/" + name, "url": "/files/songs/%s/exports/%s" % (sid, name)}
    if action == "bundle":
        name = base + "-release.zip"
        zp = os.path.join(ex, name)
        prov = rights.provenance(meta)
        disc = rights.disclosure_text(meta)
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            best = None
            for m in sorted(meta.get("masters") or [], key=lambda x: x.get("created") or 0):
                best = m.get("file")
            audio = os.path.join(d, best) if best else os.path.join(d, "song.wav")
            z.write(audio, "%s-%s" % (base, os.path.basename(audio)))
            for f in ("score.abc", "score.mid"):
                if os.path.exists(os.path.join(d, f)):
                    z.write(os.path.join(d, f), f)
            z.writestr("provenance.json", json.dumps(prov, ensure_ascii=False, indent=1))
            z.writestr("lyrics.txt", meta.get("lyrics") or "")
            lic = "\n".join("%s: %s — %s %s" % (x["name"], x["license"], x["note"], x.get("url", ""))
                            for x in prov["models"])
            z.writestr("LICENSES.txt", "Checked %s. Informational, not legal advice.\n\n%s\n" % (rights.VERIFIED, lic))
            z.writestr("DISCLOSURE.txt", "\n\n".join("%s:\n%s" % (k, v) for k, v in disc.items()))
            if os.path.isdir(os.path.join(d, "stems")) and data.get("stems", True):
                for f in sorted(os.listdir(os.path.join(d, "stems"))):
                    if f.endswith(".wav"):
                        z.write(os.path.join(d, "stems", f), "stems/" + f)
        return {"file": "exports/" + name, "url": "/files/songs/%s/exports/%s" % (sid, name)}
    return {"error": "unknown action"}


# ---------------------------------------------------------------------------------------- HTTP

SONG_CACHE = {}      # meta.json path -> (mtime_ns, size, meta)


def list_songs():
    """Every song's meta, newest first. Only files that changed since the last call are parsed again."""
    items, seen = [], {}
    for sid in os.listdir(SONGS):
        if sid.startswith("."):
            continue
        path = os.path.join(SONGS, sid, "meta.json")
        try:
            st = os.stat(path)
        except OSError:
            continue
        hit = SONG_CACHE.get(path)
        if not hit or hit[:2] != (st.st_mtime_ns, st.st_size):
            hit = (st.st_mtime_ns, st.st_size, read_json(path))
        if hit[2]:
            seen[path] = hit
            items.append(hit[2])
    SONG_CACHE.clear()
    SONG_CACHE.update(seen)
    items.sort(key=lambda m: m.get("created") or 0, reverse=True)
    return items


def capabilities():
    mains = [{"key": k, "label": l, "available": os.path.exists(os.path.join(YUE, f))} for k, f, l in MAIN_MODELS]
    vaes = [{"key": k, "label": l, "available": os.path.exists(os.path.join(YUE, f))} for k, f, l in VAES]
    tools = {k: os.path.exists(v) for k, v in TOOLS.items()}
    tools["flash"] = bool(flash_model()[0]) and engine_version() >= FLASH_MIN_ENGINE
    tools["abc2midi"] = bool(shutil.which("abc2midi") or os.path.exists("/opt/homebrew/bin/abc2midi"))
    tools["ffmpeg"] = os.path.exists(audiolab.FFMPEG)
    flash = [{"key": k, "label": l, "available": os.path.exists(os.path.join(FLASH, f))} for k, f, l in FLASH_MODELS]
    return {"cli": bool(CLI), "cli_path": CLI, "engine_version": ".".join(map(str, engine_version())), "models": mains,
            "vaes": vaes, "flash_models": flash, "flash_text_limit": FLASH_TEXT_LIMIT,
            "languages": {k: {n: language_code(n, codes) for n in LANGS if language_code(n, codes)}
                          for k, codes in (("flash", FLASH_CODES), ("ace", ACE_CODES))}, "tools": tools, "agent": bool(claude_bin()),
            "fps": FPS, "rates": RATES, "loras": list_loras(),
            "presets": [{"key": k, "label": v["label"], "target": v["target"], "desc": v["desc"]}
                        for k, v in audiolab.PRESETS.items()],
            "exports": [{"key": k, "label": v["label"]} for k, v in audiolab.EXPORTS.items()],
            "licenses": rights.LICENSES, "platforms": rights.PLATFORMS, "licenses_verified": rights.VERIFIED,
            "lab": lab_info()}


CTYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
          ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".wav": "audio/wav",
          ".m4a": "audio/mp4", ".abc": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8",
          ".ico": "image/x-icon", ".md": "text/plain; charset=utf-8", ".mid": "audio/midi", ".zip": "application/zip",
          ".flac": "audio/flac", ".mp3": "audio/mpeg", ".woff2": "font/woff2", ".mp4": "video/mp4",
          ".lrc": "text/plain; charset=utf-8"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if "/api/jobs" in self.path or "/api/status" in self.path:
            return
        sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def refuse(self, msg, code):
        """Answer without reading the request body, so the connection cannot be reused."""
        self.close_connection = True
        self.send_json({"error": msg}, code)

    def local_request(self):
        """Only pages served by OffBeat may use it. Without this any website open in the browser could post jobs here
        (cross-site requests carry a foreign Origin), or read the library through DNS rebinding (foreign Host)."""
        def known(url):
            try:
                return (urlparse(url).hostname or "") in HOSTS
            except ValueError:
                return False
        origin = self.headers.get("Origin")
        if known("//" + (self.headers.get("Host") or "")) and (origin is None or known(origin)):
            return True
        self.refuse("OffBeat only answers its own page. To open it under another host name, set STUDIO_HOSTS.", 403)
        return False

    def length(self, limit):
        """Content-Length of the request, or None after an error answer."""
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n < 0:
            self.refuse("bad Content-Length", 400)
        elif n > limit:
            self.refuse("too large (limit %d MB)" % (limit >> 20), 413)
        else:
            return n
        return None

    def save_body(self, path, n):
        """Stream the request body to a file: an upload never sits in memory, and a broken one leaves nothing behind."""
        part = path + ".part"
        try:
            with open(part, "wb") as f:
                while n > 0:
                    chunk = self.rfile.read(min(1 << 20, n))
                    if not chunk:
                        raise ValueError("the upload was cut off")
                    f.write(chunk)
                    n -= len(chunk)
            os.replace(part, path)
        finally:
            if os.path.exists(part):
                os.remove(part)

    def send_file(self, path, download=None):
        if not os.path.isfile(path):
            return self.send_json({"error": "not found"}, 404)
        st = os.stat(path)
        size, etag = st.st_size, '"%x-%x"' % (st.st_mtime_ns, st.st_size)
        ctype = CTYPES.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
        if etag in (self.headers.get("If-None-Match") or ""):
            self.send_response(304)
            self.send_header("ETag", etag)
            self.end_headers()
            return
        start, end = 0, size - 1
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        partial = bool(m and (m.group(1) or m.group(2)))
        if partial:
            if m.group(1):
                start, end = int(m.group(1)), min(int(m.group(2) or end), end)
            else:
                start = max(0, size - int(m.group(2)))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-cache")
        if download:
            plain = re.sub(r'[^\x20-\x7e]|["\\]', "_", download)
            self.send_header("Content-Disposition", "attachment; filename=\"%s\"; filename*=UTF-8''%s" % (plain, quote(download, safe="")))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                left -= len(chunk)

    def do_GET(self):
        if not self.local_request():
            return
        u = urlparse(self.path)
        path = unquote(u.path)
        q = parse_qs(u.query)
        try:
            if path == "/api/status":
                with LOCK:
                    jobs = [j.public() for j in sorted(JOBS.values(), key=lambda j: j.created)]
                return self.send_json({"ok": True, "jobs": jobs, "queue": len(QUEUE)})
            if path == "/api/capabilities":
                return self.send_json(capabilities())
            if path == "/api/songs":
                return self.send_json({"songs": list_songs()})
            m = re.fullmatch(r"/api/songs/([\w-]+)", path)
            if m:
                d, meta, tokens, abc = load_song(m.group(1))
                meta = dict(meta)
                meta["abc"] = abc
                return self.send_json(meta)
            m = re.fullmatch(r"/api/songs/([\w-]+)/(qc|peaks|stems|meters|provenance|release|words|analysis)", path)
            if m:
                return self.send_json(song_extra(m.group(1), m.group(2)))
            if path == "/api/x":
                return self.send_json(lab_info())
            m = re.fullmatch(r"/api/x/(\w+)/([\w-]+)", path)
            if m:
                r, code = lab_call("GET", m.group(1), m.group(2), {k: v[0] for k, v in q.items()})
                return self.send_json(r, code)
            m = re.fullmatch(r"/files/x/(\w+)/([\w./ -]+)", path)
            if m and m.group(1) in LAB_FILES:
                root = os.path.realpath(LAB_FILES[m.group(1)])
                full = os.path.realpath(os.path.join(root, m.group(2)))
                if not full.startswith(root + os.sep):
                    return self.send_json({"error": "forbidden"}, 403)
                return self.send_file(full, os.path.basename(full) if "download" in q else None)
            m = re.fullmatch(r"/api/jobs/(\w+)", path)
            if m:
                j = JOBS.get(m.group(1))
                return self.send_json(j.public() if j else {"error": "unknown job"}, 200 if j else 404)
            m = re.fullmatch(r"/files/uploads/([\w.-]+)", path)
            if m:
                return self.send_file(os.path.join(UPLOADS, m.group(1)))
            m = re.fullmatch(r"/files/songs/([\w-]+)/stems/(?!\.)([^/\\]+)", path)
            if m:
                return self.send_file(os.path.join(song_dir(m.group(1)), "stems", m.group(2)),
                                      m.group(2) if "download" in q else None)
            m = re.fullmatch(r"/files/songs/([\w-]+)/exports/(?!\.)([^/\\]+)", path)
            if m:
                return self.send_file(os.path.join(song_dir(m.group(1)), "exports", m.group(2)), m.group(2))
            m = re.fullmatch(r"/files/songs/([\w-]+)/(?!\.)([^/\\]+)", path)
            if m:
                d = song_dir(m.group(1))
                name = m.group(2)
                dl = None
                if "download" in q:
                    meta = read_json(os.path.join(d, "meta.json"), {})
                    dl = file_title(meta.get("title")) + "-" + name
                return self.send_file(os.path.join(d, name), dl)
            if path == "/" or path == "":
                path = "/index.html"
            full = os.path.normpath(os.path.join(WEB, path.lstrip("/")))
            if not full.startswith(WEB + os.sep):
                return self.send_json({"error": "forbidden"}, 403)
            return self.send_file(full)
        except ValueError as e:
            return self.send_json({"error": str(e)}, 404)
        except Exception as e:
            traceback.print_exc()
            return self.send_json({"error": str(e)}, 500)

    def do_POST(self):
        if not self.local_request():
            return
        path = urlparse(self.path).path
        n = self.length(MAX_UPLOAD if path == "/api/upload" else MAX_JSON)
        if n is None:
            return
        try:
            if path == "/api/upload":
                name = re.sub(r"[^\w.-]", "_", self.headers.get("X-Filename") or "audio")[-60:]
                if self.headers.get("X-Kind") == "lora":
                    if not name.endswith((".safetensors", ".gguf", ".bin")):
                        return self.send_json({"error": "adapters must be .safetensors"}, 400)
                    self.save_body(os.path.join(LORAS, name), n)
                    return self.send_json({"lora": name, "loras": list_loras()})
                fn = new_id() + "-" + name
                self.save_body(os.path.join(UPLOADS, fn), n)
                return self.send_json({"upload": fn})
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("send a JSON object")
            if path == "/api/generate":
                kind = data.pop("kind", "song")
                if kind not in RUNNERS:
                    return self.send_json({"error": "unknown kind"}, 400)
                if not CLI and kind in ENGINE_KINDS:
                    return self.send_json({"error": NO_ENGINE}, 503)
                job = submit(kind, data)
                return self.send_json(job.public())
            m = re.fullmatch(r"/api/jobs/(\w+)/cancel", path)
            if m:
                return self.send_json({"ok": cancel_job(m.group(1))})
            m = re.fullmatch(r"/api/jobs/(\w+)/retry", path)
            if m:
                return self.send_json(retry_job(m.group(1)).public())
            m = re.fullmatch(r"/api/x/(\w+)/([\w-]+)", path)
            if m:
                r, code = lab_call("POST", m.group(1), m.group(2), data)
                return self.send_json(r, code)
            if path == "/api/fetch-url":
                r = fetch_url((data.get("url") or "").strip())
                return self.send_json(r, 400 if "error" in r else 200)
            if path == "/api/agent-prompt":
                return self.send_json({"prompt": AGENT_PROMPT.format(
                    feedback=data.get("feedback", "").strip(), style=data.get("style", ""), lyrics=data.get("lyrics", ""),
                    abc=data.get("abc") or "(none — direct mode)")})
            if path == "/api/agent":
                return self.send_json(agent_edit(data))
            if path == "/api/strip-chords":
                return self.send_json({"abc": strip_chords(data.get("abc", ""))})
            if path == "/api/sections":
                return self.send_json({"sections": score_sections(data.get("abc", ""))})
            if path == "/api/score-check":
                return self.send_json(score_check(data.get("abc", ""), data.get("lyrics", ""), data.get("style", ""),
                                                  data.get("bpm"), data.get("key")))
            m = re.fullmatch(r"/api/songs/([\w-]+)/(export|score-midi|bundle)", path)
            if m:
                r = song_action(m.group(1), m.group(2), data)
                return self.send_json(r, 400 if isinstance(r, dict) and "error" in r else 200)
            m = re.fullmatch(r"/api/songs/([\w-]+)", path)
            if m:
                d = song_dir(m.group(1))
                if not os.path.exists(os.path.join(d, "meta.json")):
                    return self.send_json({"error": "not found"}, 404)

                def edit(meta):
                    for k in ("title", "favorite", "notes", "rating", "tags", "project", "authorship", "artist"):
                        if k in data:
                            meta[k] = data[k]
                    if data.get("edit"):
                        log_edit(meta, str(data["edit"])[:300])
                    meta["rights"] = rights.commercial(meta)
                meta = update_meta(m.group(1), edit)
                rights.write_provenance(d, meta)
                return self.send_json(meta)
            return self.send_json({"error": "not found"}, 404)
        except ValueError as e:
            self.close_connection = True      # a cut-off or malformed body leaves the connection in an unknown state
            return self.send_json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc()
            return self.send_json({"error": str(e)}, 500)

    def do_DELETE(self):
        if not self.local_request():
            return
        m = re.fullmatch(r"/api/songs/([\w-]+)", urlparse(self.path).path)
        if not m:
            return self.send_json({"error": "not found"}, 404)
        sid = m.group(1)
        d = song_dir(sid)
        if not os.path.isdir(d):
            return self.send_json({"error": "song not found"}, 404)
        if any(j.status == "running" and sid in (j.params.get("song"), j.params.get("parent")) for j in list(JOBS.values())):
            return self.send_json({"error": "a job is using this song: stop it first"}, 409)
        shutil.rmtree(d)
        shutil.rmtree(os.path.join(OUT, "mixpro", sid), ignore_errors=True)                      # the mixer's stem copies
        cache = os.path.join(OUT, "lab-edit", "cache", sid + ".json")
        if os.path.exists(cache):
            os.remove(cache)
        return self.send_json({"ok": True})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):       # a closed tab is not an error
            super().handle_error(request, client_address)


load_lab()


def main():
    # leftovers from a crash; skip recent ones: other processes (run_inline, tools) may be using them right now
    for d in glob.glob(os.path.join(SONGS, ".work-*")) + glob.glob(os.path.join(SONGS, "*", ".*")) + glob.glob(os.path.join(UPLOADS, ".work-*")):
        if os.path.isdir(d) and time.time() - os.path.getmtime(d) > 6 * 3600:
            shutil.rmtree(d, ignore_errors=True)
    global PERSIST
    PERSIST = True
    restore_queue()
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=progress_loop, daemon=True).start()
    srv = Server(("127.0.0.1", PORT), Handler)

    def stop(*_):
        global PERSIST
        PERSIST = False             # the saved queue keeps the interrupted job, so the next start can offer Retry
        for j in list(JOBS.values()):
            if j.proc and j.proc.poll() is None:
                try:
                    os.killpg(j.proc.pid, signal.SIGTERM)
                    j.proc.wait(3)
                except Exception:
                    pass
            j.cleanup()
        os._exit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    log("OffBeat on http://127.0.0.1:%d  cli=%s" % (PORT, CLI))
    log("ready")
    srv.serve_forever()


if __name__ == "__main__":
    main()
