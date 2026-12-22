"""Lyric lab: syllables, rhyme scheme, lines vs. melody notes, hooks, rhyme suggestions and gentle advice.

GET   analyze (also POST), rhymes, syllables          (pure text, stdlib; fast enough for every debounced keystroke)

Languages: English, romanised Hindi / Urdu / Punjabi, and Devanagari or Gurmukhi script. Each word is classed as
English or Indic (word lists + spelling cues, then the line's majority for ambiguous words).
  syllables  English: CMUdict counts for 15k common words (lab/data/rhymes_en.txt), else a vowel-group heuristic.
             Romanised Indic: vowel groups with aa/ee/ii/oo/uu/ai/au/ei/ae as one vowel; the final e and a are sung.
             Script: aksharas, with the inherent vowel dropped at the end of a word and in V C _ C V (schwa deletion).
  rhyme      Words become a common phonetic spelling (aspiration dropped, aa/ee/oo long vowels, ai = open e, final a
             long, -iyaan = -iyan, w = v, z = j). Perfect rhyme: same last vowel + coda, and for open endings also the
             syllable before (sapna/apna, not sapna/jaana). Slant: same vowel class with a similar coda (n/m/nasal,
             t/d, k/g, ...). A shared trailing refrain word (radif, e.g. "... aaja ve") is looked past.
  melody     With a song id and a score.abc, sung sections are paired in order with the score's sections that have
             vocal notes; each section's notes are cut into lines at phrase breaks nearest equal time splits.
Rhyme suggestions come from lab/data/rhymes_hi.txt (2k romanised song words, written for this studio),
lab/data/rhymes_en.txt (CMUdict + word frequency) and, for rarer English endings, /usr/share/dict/words.
"""
import os, re, statistics, time, unicodedata

S = None
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "data")
AUDIO_LEAD = 1.4                         # the audio runs this far ahead of the written score

try:
    from . import raga as _raga         # shared ABC reader
except ImportError:                      # pragma: no cover
    import raga as _raga


def register(S_):
    global S
    S = S_
    import threading                       # build the rhyme index in the background so the first keystroke is fast
    threading.Thread(target=warm, name="lyriclab-warm", daemon=True).start()


# ------------------------------------------------------------------------------------------- word lists

_LISTS = {}


def _en():
    if "en" not in _LISTS:
        d = {}
        path = os.path.join(DATA, "rhymes_en.txt")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.startswith("#"):
                        continue
                    p = line.rstrip("\n").split("\t")
                    if len(p) == 3:
                        d[p[0]] = (p[1].split(), int(p[2]))
        _LISTS["en"] = d
    return _LISTS["en"]


def _hi():
    if "hi" not in _LISTS:
        words, tag = {}, "hi"
        path = os.path.join(DATA, "rhymes_hi.txt")
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    m = re.match(r"^\[(\w+)\]$", s)
                    if m:
                        tag = m.group(1)
                        continue
                    for w in s.split():
                        words.setdefault(w.lower(), tag)
        _LISTS["hi"] = words
    return _LISTS["hi"]


def _dict_words():
    if "dict" not in _LISTS:
        out = []
        try:
            with open("/usr/share/dict/words", encoding="utf-8", errors="ignore") as f:
                out = [w.strip() for w in f if w[:1].islower() and 2 < len(w.strip()) <= 10]
        except OSError:
            pass
        _LISTS["dict"] = out
    return _LISTS["dict"]


# -------------------------------------------------------------------------------------------- language

DEV = re.compile("[ऀ-ॿ]")
GUR = re.compile("[਀-੿]")
INDIC_CUES = re.compile(r"(aa|ee|oo|ii|uu|kh|gh|bh|dh|jh|chh|iyaan|iyan|eya|iye|ndi|nda|aan$|ein$|^mai|^tu|^ve$)")
EN_SPELL = re.compile(r"(th$|tion|ight|ough|ck|wh|ph|ing$|ed$|ly$|ness|qu|[aeiou]w|w[aeiou]r|x)")


def tokens(text):
    """Words of a line (letters, marks and apostrophes; hyphenated words stay whole)."""
    return [w for w in re.findall(r"[^\W\d_\u0900-\u0963\u0966-\u097f\u0a00-\u0a7f][\w'’\-]*|[\u0900-\u0963\u0966-\u097f\u0a00-\u0a7f]+",
                                  text or "", re.UNICODE)
            if w.strip("-'’") and not re.fullmatch(r"[\u0964\u0965]+", w)]


def word_lang(w):
    """'en', 'in' (romanised Indic), 'dev', 'gur' or None (ambiguous)."""
    if DEV.search(w):
        return "dev"
    if GUR.search(w):
        return "gur"
    lw = w.lower().strip("'’-")
    en, hi = lw in _en(), lw in _hi()
    if hi and not en:
        return "in"
    if en and not hi:
        return "en" if not INDIC_CUES.search(lw) or EN_SPELL.search(lw) else None
    if en and hi:
        return None
    if INDIC_CUES.search(lw):
        return "in"
    if EN_SPELL.search(lw):
        return "en"
    return None


def line_langs(words, default="in"):
    langs = [word_lang(w) for w in words]
    known = [x for x in langs if x in ("en", "in")]
    major = default
    if known:
        major = "en" if known.count("en") > known.count("in") else "in"
    return [x if x else major for x in langs], major


# ------------------------------------------------------------------------------------------- syllables

LONG = ("aa", "ee", "ii", "oo", "uu", "ai", "au", "ei", "ae", "ou", "oi")


def syl_indic(w):
    """Sung syllables of a romanised Hindi/Punjabi word: vowel nuclei, long vowels and ai/au counting once."""
    s = re.sub(r"[^a-z]", "", w.lower())
    if not s:
        return 0
    s = re.sub(r"(?<=[^aeiou])a[ou]n$", "On", s)   # gaon, paon, chhaon: one nasal vowel
    n, i = 0, 0
    vow = "aeiouO"
    while i < len(s):
        if s[i] in vow:
            n += 1
            if s[i:i + 2] in LONG:
                i += 2
                # a third vowel after a long pair starts a new syllable (aai = aa + i), handled by the loop
                continue
            i += 1
        elif s[i] == "y" and (i == len(s) - 1) and i > 0 and s[i - 1] not in vow:
            n += 1                                   # 'dhy' style endings are rare; a final y after a consonant sings
            i += 1
        else:
            i += 1
    return max(1, n)


EN_SUB = [r"cial", r"tia", r"cius", r"cious", r"giu", r"ion", r"iou", r"sia$", r"[^aeiou]ely$", r"ved$", r"[^td]ed$"]
EN_ADD = [r"ia", r"riet", r"dien", r"iu", r"io", r"ii", r"[aeiouym]bl$", r"[aeiou]{3}", r"^mc", r"ism$",
          r"([^aeiouy])\1l$", r"[^l]lien", r"^coa[dglx].", r"[^gq]ua[^auieo]", r"dnt$", r"[^aeiou]le$"]


def syl_en(w):
    lw = w.lower().strip("'’-")
    hit = _en().get(lw)
    if hit:
        return hit[1]
    s = re.sub(r"[^a-z]", "", lw)
    if not s:
        return 0
    if len(s) <= 3:
        return 1
    s2 = re.sub(r"e$", "", s) if not re.search(r"[^aeiou]le$", s) else s
    n = len(re.findall(r"[aeiouy]+", s2))
    for p in EN_SUB:
        if re.search(p, s):
            n -= 1
    for p in EN_ADD:
        if re.search(p, s):
            n += 1
    return max(1, n)


DEV_CONS = set(chr(c) for c in range(0x0915, 0x093a)) | set(chr(c) for c in range(0x0958, 0x0960))
DEV_IND = set(chr(c) for c in range(0x0904, 0x0915))
DEV_MATRA = set(chr(c) for c in range(0x093e, 0x094d)) | {"ॢ", "ॣ"}
DEV_VIRAMA, DEV_NUKTA = "्", "़"
GUR_CONS = set(chr(c) for c in range(0x0a15, 0x0a3a)) | set(chr(c) for c in range(0x0a59, 0x0a5f))
GUR_IND = set(chr(c) for c in range(0x0a05, 0x0a15))
GUR_MATRA = set(chr(c) for c in range(0x0a3e, 0x0a4d))
GUR_VIRAMA, GUR_NUKTA = "੍", "਼"


def syl_script(w):
    """Aksharas sung in a Devanagari or Gurmukhi word, with schwa deletion (word-final, and V C _ C V)."""
    dev = bool(DEV.search(w))
    cons, ind, matra, virama, nukta = ((DEV_CONS, DEV_IND, DEV_MATRA, DEV_VIRAMA, DEV_NUKTA) if dev else
                                       (GUR_CONS, GUR_IND, GUR_MATRA, GUR_VIRAMA, GUR_NUKTA))
    units = []                                    # per consonant/vowel: 'V' full vowel, 'a' inherent, 'C' dead consonant
    chars = [c for c in w if c != nukta]
    for i, c in enumerate(chars):
        nxt = chars[i + 1] if i + 1 < len(chars) else ""
        if c in ind:
            units.append("V")
        elif c in cons:
            if nxt in matra:
                units.append("V")
            elif nxt == virama:
                units.append("C")
            else:
                units.append("a")
    if not units:
        return 0
    if len(units) > 1 and units[-1] == "a":
        units[-1] = "C"                            # final schwa is not sung (dil, not dila)
    # V C [a] C V: a schwa between two sung vowels drops, right to left (samajhna -> sa-majh-na, dhadkan -> dhad-kan)
    for i in range(len(units) - 2, 0, -1):
        if units[i] == "a" and units[i - 1] in ("V", "a") and units[i + 1] in ("V", "a"):
            units[i] = "C"
    return max(1, sum(1 for u in units if u in ("V", "a")))


def syllables(w, lang):
    if lang in ("dev", "gur"):
        return syl_script(w)
    if lang == "en":
        return syl_en(w)
    return syl_indic(w)


# --------------------------------------------------------------------------------------------- phonetics

GUR_MAP = dict(zip("ਕਖਗਘਙਚਛਜਝਞਟਠਡਢਣਤਥਦਧਨਪਫਬਭਮਯਰਲਵੜਸ਼ਹ",
                   "k kh g gh n c ch j jh n t th d dh n t th d dh n p ph b bh m y r l v r s h".split()))
GUR_VOW = {"ਅ": "a", "ਆ": "aa", "ਇ": "i", "ਈ": "ee", "ਉ": "u", "ਊ": "oo", "ਏ": "e", "ਐ": "ai", "ਓ": "o", "ਔ": "au"}
GUR_MAT = {"ਾ": "aa", "ਿ": "i", "ੀ": "ee", "ੁ": "u", "ੂ": "oo", "ੇ": "e", "ੈ": "ai", "ੋ": "o", "ੌ": "au", "ੰ": "n",
           "ਂ": "n", "੍": "", "ੱ": ""}


def gurmukhi_to_latin(text):
    out, chars = [], list(text)
    for i, c in enumerate(chars):
        if c in GUR_MAP:
            out.append(GUR_MAP[c])
            nxt = chars[i + 1] if i + 1 < len(chars) else ""
            if nxt == "਼":
                nxt = chars[i + 2] if i + 2 < len(chars) else ""
            if nxt not in GUR_MAT and nxt and "਀" <= nxt <= "੿":
                out.append("a")
        elif c in GUR_VOW:
            out.append(GUR_VOW[c])
        elif c in GUR_MAT:
            out.append(GUR_MAT[c])
        elif c == "਼":
            continue
        else:
            out.append(c)
    return "".join(out)


def to_latin(w):
    if DEV.search(w):
        try:
            import qc
            return qc.devanagari_to_latin(w)
        except ImportError:                       # pragma: no cover
            return w
    if GUR.search(w):
        return gurmukhi_to_latin(w)
    return w


ARPA_V = {"AA": "A", "AE": "E", "AH": "a", "AO": "O", "AW": "Au", "AY": "Ai", "EH": "E", "ER": "ar", "EY": "e",
          "IH": "i", "IY": "I", "OW": "o", "OY": "oi", "UH": "u", "UW": "U"}
ARPA_C = {"B": "b", "CH": "c", "D": "d", "DH": "d", "F": "f", "G": "g", "HH": "h", "JH": "j", "K": "k", "L": "l",
          "M": "m", "N": "n", "NG": "n", "P": "p", "R": "r", "S": "s", "SH": "s", "T": "t", "TH": "t", "V": "v",
          "W": "v", "Y": "y", "Z": "j", "ZH": "j"}
VOWELS = set("AaIiUueEoO")


def canon_indic(w):
    """Romanised Hindi/Punjabi word -> canonical phonetic string (see the module doc)."""
    s = unicodedata.normalize("NFKD", to_latin(w).lower())
    s = "".join(c for c in s if c.isalpha() and ord(c) < 128)
    if not s:
        return ""
    for a, b in (("chh", "c"), ("ch", "c"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("jh", "j"), ("th", "t"),
                 ("dh", "d"), ("ph", "f"), ("bh", "b"), ("rh", "r"), ("w", "v"), ("z", "j"), ("q", "k"),
                 ("x", "ks")):
        s = s.replace(a, b)
    s = re.sub(r"h(?=[^aeiou]|$)", "", s) if len(s) > 2 else s
    s = s.replace("aa", "A").replace("ee", "I").replace("ii", "I").replace("oo", "U").replace("uu", "U")
    s = s.replace("ai", "E").replace("ae", "E").replace("au", "O").replace("ei", "E").replace("ou", "O")
    s = re.sub(r"ey$", "e", s)
    s = re.sub(r"(?<=[^aeiouAIUEO])y$", "I", s)   # baby, jaaniy
    s = re.sub(r"a$", "A", s)                     # final a is long when sung (sapna = sapnA)
    s = re.sub(r"i$", "I", s)
    s = re.sub(r"u$", "U", s)
    s = re.sub(r"iyAn$|iyan$", "iyAn", s)         # -iyaan / -iyan / -iyaa
    s = re.sub(r"(.)\1+", r"\1", s)               # doubled consonants (sacchi, pallu)
    return s


def canon_en(w):
    hit = _en().get(w.lower().strip("'’-"))
    if hit:
        out = []
        for p in hit[0]:
            out.append(ARPA_V.get(p) or ARPA_C.get(p, ""))
        return "".join(out), True
    s = w.lower()
    for a, b in ((r"ight$", "Ait"), (r"igh$", "Ai"), (r"y$", "I"), (r"ee", "I"), (r"ea", "I"), (r"oo", "U"),
                 (r"ow$", "o"), (r"ay$", "e"), (r"ai", "e"), (r"([^aeiou])e$", r"\1"), (r"ck", "k"), (r"ph", "f"),
                 (r"th", "t"), (r"sh", "s"), (r"ch", "c"), (r"w", "v"), (r"z", "j"), (r"ng$", "n")):
        s = re.sub(a, b, s)
    return s, False


def canon(w, lang):
    if lang == "en":
        return canon_en(w)[0]
    return canon_indic(w)


def nuclei(c):
    """Positions of vowel nuclei in a canonical string (a vowel run counts once)."""
    out, i = [], 0
    while i < len(c):
        if c[i] in VOWELS:
            j = i
            while j < len(c) and c[j] in VOWELS:
                j += 1
            out.append((i, j))
            i = j
        else:
            i += 1
    return out


def rhyme_keys(w, lang):
    """(key1 = last vowel + coda, key2 = from the vowel before, open ending?)."""
    c = canon(w, lang)
    nu = nuclei(c)
    if not nu:
        return c, c, False
    k1 = c[nu[-1][0]:]
    k2 = c[nu[-2][0]:] if len(nu) > 1 else k1
    return k1, k2, nu[-1][1] == len(c)


VCLASS = {"A": "a", "a": "a", "E": "e", "e": "e", "I": "i", "i": "i", "U": "u", "u": "u", "o": "o", "O": "o"}
CCLASS = {"n": "N", "m": "N", "t": "T", "d": "T", "k": "K", "g": "K", "p": "P", "b": "P", "f": "P", "v": "P",
          "s": "S", "j": "S", "c": "S", "r": "R", "l": "R", "y": "Y", "h": ""}


def _vclass(v):
    return "".join(VCLASS.get(x, x) for x in v)


def _cclass(c):
    return "".join(CCLASS.get(x, x) for x in c)


def _split(k):
    i = 0
    while i < len(k) and k[i] in VOWELS:
        i += 1
    return k[:i], k[i:]


def word_info(w, lang):
    """Everything rhyme_kind needs about one word, computed once: (lower, lang, canon, key1, key2, open, in dict)."""
    c = canon(w, lang)
    k1, k2, op = rhyme_keys(w, lang)
    return (w.lower(), lang, c, k1, k2, op, lang == "en" and canon_en(w)[1])


def rhyme_kind(a, la, b, lb):
    """'identical', 'perfect', 'slant' or None for two end words."""
    return kind_of(word_info(a, la), word_info(b, lb))


def kind_of(A, B):
    a, la, ca, a1, a2, ao, ad = A
    b, lb, cb_, b1, b2, bo, bd = B
    if a == b or (la != "en" and lb != "en" and ca == cb_):
        return "identical"
    if not a1 or not b1:
        return None
    both_dict = ad and bd
    if both_dict:                                  # dictionary pronunciations: rhyme parts from the stressed vowel
        if a2 == b2:
            return "perfect"
        if a1 == b1:
            return "slant"                         # same ending, different stress (window / below)
    if a1 == b1:
        if not ao and not bo:
            return "perfect"
        if a2 == b2 or (a2 != a1 and b2 != b1 and (a2.endswith(b2) or b2.endswith(a2))):
            return "perfect"
        # open endings agree only in the last vowel: a rhyme in sung Hindi when the vowel is long (-aa, -ee)
        return "slant" if a1 not in ("a", "i", "u") else None
    va, ca = _split(a1)
    vb, cb = _split(b1)
    if _vclass(va) == _vclass(vb):
        if _cclass(ca) == _cclass(cb):
            return "slant"
        if (ca[:1] in ("n", "m") and not cb) or (cb[:1] in ("n", "m") and not ca):
            return "slant"                         # nasal endings: jaan / jaa
    if ca and _cclass(ca) == _cclass(cb) and va in ("a", "i", "u", "e", "o") and vb in ("a", "i", "u", "e", "o"):
        return "slant"                             # consonance on short vowels: akh / ikk
    return None


# ------------------------------------------------------------------------------------------------ lyrics

def parse_lyrics(text):
    """[(section name, section index, line text)] for non-empty, non-tag lines; sections in order."""
    out, sec, idx = [], None, -1
    for line in (text or "").splitlines():
        t = line.strip()
        if not t:
            continue
        m = re.match(r"^\[([^\]]+)\]$", t)
        if m:
            sec = m.group(1).strip().lower()
            idx += 1
            continue
        if idx < 0:
            idx = 0
            sec = sec or "verse"
        out.append((sec, idx, t))
    return out


def end_words(words, k=1):
    return words[-k:] if words else []


def pair_rhyme(wa, la, wb, lb):
    """Rhyme between two lines' endings, looking past a shared trailing refrain (radif)."""
    if not wa or not wb:
        return None, 0
    na = [w.lower() if l == "en" else canon(w, l) for w, l in zip(wa, la)]       # English canon is only the
    nb = [w.lower() if l == "en" else canon(w, l) for w, l in zip(wb, lb)]       # rhyme part: compare words
    k = 0
    while k < min(len(na), len(nb)) and na[-1 - k] == nb[-1 - k]:
        k += 1
    if k == 0:
        return rhyme_kind(wa[-1], la[-1], wb[-1], lb[-1]), 0
    if k >= min(len(na), len(nb)):
        return "identical", k
    kind = rhyme_kind(wa[-1 - k], la[-1 - k], wb[-1 - k], lb[-1 - k])
    if kind in ("perfect", "slant", "identical"):
        return ("perfect" if kind == "identical" else kind), k
    return "radif", k                              # same refrain, words before it do not rhyme


LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def norm_phrase(words):
    return " ".join(canon_indic(w) if not word_lang(w) == "en" else w.lower() for w in words)


STOP = set("the a an and to of in on is it i you me my your we our with for from at by as all this that are be so "
           "but or not just up its im i'm dont don't can will was were been have has had do does did no yes "
           "ve ni na te di da de ke ka ki ko se hai hain main mein tu tum hum ho o ae ye yeh vo woh jo ek to bhi nu "
           "ne vich te naal".split())


def loose(c):
    """Canonical string with long vowels shortened, for stem matching (pardesi ~ pardesiya)."""
    return c.replace("A", "a").replace("I", "i").replace("U", "u")


def find_hooks(lines, title=None, chorus_first=()):
    """Repeated phrases (2-6 words) across the lyric with the lines they occur in, best hook first: repeated often,
    longer, opening a chorus, or carrying the title."""
    grams = {}
    for li, ws in enumerate(lines):
        keys = [norm_phrase([w]) for w in ws]
        for n in range(2, 11):
            for i in range(len(keys) - n + 1):
                g = tuple(keys[i:i + n])
                if sum(1 for x in g if x not in STOP) < (1 if n >= 4 else min(2, n)):
                    continue
                e = grams.setdefault(g, {"count": 0, "lines": [], "text": " ".join(ws[i:i + n])})
                e["count"] += 1
                if li not in e["lines"]:
                    e["lines"].append(li)
    tstems = [loose(x) for x in (norm_phrase(tokens(title)).split() if title else []) if x not in STOP]

    def has_title(g):
        return any(len(t) >= 4 and any(loose(x).startswith(t[:max(4, len(t) - 1)]) for x in g) for t in tstems)

    def weight(item):
        g, e = item
        w = min(e["count"], 8) * (1 + 0.15 * min(len(g), 6))
        if set(e["lines"]) & set(chorus_first):
            w *= 1.4
        if has_title(g):
            w *= 1.3
        return w
    cands = [(g, e) for g, e in grams.items() if e["count"] >= 2 and len(e["lines"]) >= 2]
    # drop a phrase that is only ever part of one longer repeated phrase (it repeats no more often than that)
    keep = []
    for g, e in cands:
        s = " " + " ".join(g) + " "
        if any(len(g2) > len(g) and s in " " + " ".join(g2) + " " and e2["count"] >= e["count"] for g2, e2 in cands):
            continue
        keep.append((g, e))
    keep.sort(key=lambda x: -weight(x))
    out = []
    for g, e in keep[:6]:
        if sum(1 for x in g if x not in STOP) == 0:
            continue
        out.append({"phrase": e["text"], "count": e["count"], "lines": e["lines"], "title": has_title(g)})
    return out


def clean_title(t):
    t = re.sub(r"\(.*?\)|\[.*?\]", "", t or "")
    return t.split("·")[0].strip()


def title_count(lines_words, title):
    """(exact, loose): times the whole title is sung, and times its key words are (as a stem: pardesi in
    pardesiya), counted as the rarest key word."""
    tn = norm_phrase(tokens(title))
    if not tn:
        return 0, 0
    exact = 0
    for ws in lines_words:
        exact += (" " + norm_phrase(ws) + " ").count(" " + tn + " ")
    best = None
    for t in tn.split():
        if t in STOP or len(t) < 3:
            continue
        stem = loose(t)[:max(3, len(t) - 1)]
        c = sum(1 for ws in lines_words for x in norm_phrase(ws).split() if loose(x).startswith(stem))
        best = c if best is None else max(best, c)
    return exact, max(exact, best or 0)


# ------------------------------------------------------------------------------------------ score mapping

def score_sections(abc_text):
    """[{label, index, notes: [{t0, t1}] (seconds of the score), qpm}] for blocks with vocal notes."""
    sc = _raga.parse_abc(abc_text)
    ev = _raga.vocal_voice(sc)
    spq = 60.0 / sc["qpm"]
    blocks = {}
    for e in ev:
        b = blocks.setdefault(e["sec_i"], {"label": e["section"] or "", "index": e["sec_i"], "events": []})
        b["events"].append(e)
    out = []
    for i in sorted(blocks):
        b = blocks[i]
        notes, rest, prev_tie = [], 0.0, False
        for e in b["events"]:
            if e["midi"] is None:
                rest += e["dur"]
                prev_tie = False
                continue
            if notes and prev_tie and rest == 0 and notes[-1]["midi"] == e["midi"]:
                notes[-1]["t1"] = (e["t"] + e["dur"]) * spq
            else:
                notes.append({"t0": e["t"] * spq, "t1": (e["t"] + e["dur"]) * spq, "midi": e["midi"],
                              "gap": rest * spq})
            rest, prev_tie = 0.0, e["tie"]
        if notes:
            out.append({"label": b["label"], "index": i, "notes": notes})
    return out


def split_notes(notes, n_lines):
    """Cut a section's notes into n_lines spans: at the phrase break (rest >= ~1 beat) nearest each equal time
    split, else at the nearest note."""
    if n_lines <= 1 or len(notes) <= 1:
        return [notes] + [[] for _ in range(max(0, n_lines - 1))]
    t0, t1 = notes[0]["t0"], notes[-1]["t1"]
    cuts, used = [], set()
    for k in range(1, n_lines):
        ideal = t0 + (t1 - t0) * k / n_lines
        span = (t1 - t0) / n_lines
        best, bi = None, None
        for i in range(1, len(notes)):
            if i in used:
                continue
            d = abs(notes[i]["t0"] - ideal)
            cost = d - (0.2 * span if notes[i]["gap"] >= 0.3 else 0.0)
            if best is None or cost < best:
                best, bi = cost, i
        if bi is not None:
            cuts.append(bi)
            used.add(bi)
    cuts = sorted(cuts)
    out, prev = [], 0
    for c in cuts:
        out.append(notes[prev:c])
        prev = c
    out.append(notes[prev:])
    return out


SKIPPABLE = ("intro", "outro", "interlude", "inst", "instrumental", "solo", "break", "alaap", "alap")


def _base(label):
    l = (label or "").lower()
    for k in ("pre-chorus", "prechorus", "chorus", "verse", "bridge", "hook", "refrain", "intro", "outro", "rap"):
        if k in l:
            return "pre-chorus" if k == "prechorus" else k
    return l


def align_sections(lyric_secs, score_secs):
    """Pair lyric sections (with lines) and score sections (with vocal notes) by label, in order (edit distance):
    a score block labelled intro/outro/interlude may go unpaired cheaply (hums), a lyric section costs more to drop."""
    n, m = len(lyric_secs), len(score_secs)
    INF = 1e9
    D = [[INF] * (m + 1) for _ in range(n + 1)]
    B = [[None] * (m + 1) for _ in range(n + 1)]
    D[0][0] = 0.0
    for i in range(n + 1):
        for j in range(m + 1):
            if D[i][j] >= INF:
                continue
            if i < n and j < m:
                c = 0.0 if _base(lyric_secs[i]["name"]) == _base(score_secs[j]["label"]) else 1.0
                if D[i][j] + c < D[i + 1][j + 1]:
                    D[i + 1][j + 1], B[i + 1][j + 1] = D[i][j] + c, (i, j, "pair")
            if j < m:
                c = 0.3 if _base(score_secs[j]["label"]) in SKIPPABLE else 1.0
                if D[i][j] + c < D[i][j + 1]:
                    D[i][j + 1], B[i][j + 1] = D[i][j] + c, (i, j, "skip_score")
            if i < n:
                if D[i][j] + 1.2 < D[i + 1][j]:
                    D[i + 1][j], B[i + 1][j] = D[i][j] + 1.2, (i, j, "skip_lyric")
    pairs, i, j = [], n, m
    while (i, j) != (0, 0):
        pi, pj, kind = B[i][j]
        if kind == "pair":
            pairs.append((pi, pj))
        i, j = pi, pj
    return list(reversed(pairs))


def fit_of(syl, notes):
    if not notes:
        return None
    if syl > notes * 1.25 + 2:
        return "long"
    if syl < notes * 0.55 - 1:
        return "short"
    return "ok"


# ------------------------------------------------------------------------------------------------ analyze

def analyze(lyrics, lang="auto", title=None, abc=None, words=None, line_times=None):
    """The lyric analysis document. abc: score text (optional); words: the take check's timed words (optional);
    line_times: [t or None] per line (overrides words)."""
    t_start = time.time()
    rows = parse_lyrics(lyrics)
    default = {"en": "en", "hi": "in", "pa": "in"}.get(lang, "in")
    if lang == "auto":
        allw = [w for _, _, t in rows for w in tokens(t)]
        votes = [word_lang(w) for w in allw]
        en_n, in_n = votes.count("en"), votes.count("in") + votes.count("dev") + votes.count("gur")
        default = "en" if en_n > in_n else "in"
    lines, sections = [], []
    for i, (sec, si, text) in enumerate(rows):
        ws = tokens(text)
        langs, major = line_langs(ws, default)
        if lang in ("en", "hi", "pa"):
            langs = ["en" if lang == "en" else (x if x in ("dev", "gur") else "in") for x in langs]
            major = "en" if lang == "en" else "in"
        syl = sum(syllables(w, l) for w, l in zip(ws, langs))
        k1 = rhyme_keys(ws[-1], langs[-1])[0] if ws else ""
        lines.append({"i": i, "section": sec, "section_index": si, "text": text, "syllables": syl,
                      "words": len(ws), "end_word": ws[-1] if ws else "", "rhyme_key": k1, "rhyme": None,
                      "lang": major, "_w": ws, "_l": langs})
        if not sections or sections[-1]["index"] != si:
            sections.append({"index": si, "name": sec, "lines": []})
        sections[-1]["lines"].append(i)
    # rhyme scheme per section
    rhymed = 0
    for s in sections:
        letters, pairs, nxt = {}, [], 0
        idx = s["lines"]
        for a_pos, a in enumerate(idx):
            la = lines[a]
            got = None
            for b in idx[:a_pos]:
                lb = lines[b]
                kind, radif = pair_rhyme(lb["_w"], lb["_l"], la["_w"], la["_l"])
                if kind in ("perfect", "slant", "identical"):
                    pairs.append({"a": b, "b": a, "kind": kind, "radif": 0 if kind == "identical" else radif})
                    if got is None:
                        got = letters[b]
            if got is None:
                got = LETTERS[nxt % 26]
                nxt += 1
            letters[a] = got
            la["rhyme"] = got
        s["scheme"] = "".join(letters[i] for i in idx)
        s["pairs"] = pairs
        counts = {}
        for i in idx:
            counts[letters[i]] = counts.get(letters[i], 0) + 1
        rhymed += sum(1 for i in idx if counts[letters[i]] > 1)
    # melody
    melody = {"source": None, "sections_matched": 0, "note": None}
    if abc:
        try:
            ssec = score_sections(abc)
        except Exception as e:                                    # a broken score must not break the editor
            ssec = []
            melody["note"] = "score unreadable: %s" % str(e)[:120]
        lsec = [s for s in sections if s["lines"]]
        melody["source"] = "score" if ssec else None
        pairs = [(lsec[a], ssec[b]) for a, b in align_sections(lsec, ssec)]
        for s, sc in pairs:
            spans = split_notes(sc["notes"], len(s["lines"]))
            for li, span in zip(s["lines"], spans):
                ln = lines[li]
                ln["notes"] = len(span)
                ln["fit"] = fit_of(ln["syllables"], len(span))
                if span:
                    ln["t"] = round(max(0.0, span[0]["t0"] - AUDIO_LEAD), 2)
                    ln["t_estimated"] = True
            s["score_label"] = sc["label"]
        melody["sections_matched"] = len(pairs)
        if ssec and (len(pairs) != len(lsec) or len(pairs) != len(ssec)):
            melody["note"] = ("the lyrics have %d sung sections and the score %d blocks with vocal notes; %d paired "
                              "by label and order" % (len(lsec), len(ssec), len(pairs)))
    if line_times:
        for ln, t in zip(lines, line_times):
            if t is not None:
                ln["t"] = round(float(t), 2)
                ln["t_estimated"] = False
    elif words:
        try:
            import qc
            lt = qc.line_timings("\n".join(("[%s]\n" % ln["section"] if k == 0 or lines[k - 1]["section_index"] !=
                                            ln["section_index"] else "") + ln["text"] for k, ln in enumerate(lines)),
                                 words)
            for ln, row in zip(lines, lt):
                if row.get("t") is None or row.get("estimated"):
                    continue
                # repeated choruses make the word alignment jump to the wrong copy: trust it only where the score
                # agrees (within 4 s), or where there is no score estimate at all
                if ln.get("t") is None or abs(ln["t"] - row["t"]) <= 4.0:
                    ln["t"] = row["t"]
                    ln["t_estimated"] = False
        except Exception:
            pass
    # hooks
    lw = [ln["_w"] for ln in lines]
    ttl = clean_title(title)
    chorus_first = [s["lines"][0] for s in sections if s["lines"] and _base(s["name"]) in ("chorus", "hook",
                                                                                          "refrain")]
    hooks = find_hooks(lw, ttl, chorus_first)
    for h in hooks:
        ts = [lines[i].get("t") for i in h["lines"] if lines[i].get("t") is not None]
        if ts:
            h["first_t"] = min(ts)
    tcount, tloose = title_count(lw, ttl) if ttl else (0, 0)
    tops = [h["first_t"] for h in hooks[:3] if h.get("first_t") is not None]
    first_hook = min(tops) if tops else None
    syls = [ln["syllables"] for ln in lines]
    stats = {"lines": len(lines), "sections": len(sections),
             "syllables_mean": round(statistics.mean(syls), 1) if syls else 0,
             "syllables_sd": round(statistics.pstdev(syls), 1) if len(syls) > 1 else 0,
             "rhymed_pct": round(100.0 * rhymed / len(lines)) if lines else 0}
    doc = {"lang": "en" if default == "en" else ("auto" if lang == "auto" else lang), "default_lang": default,
           "title": {"text": ttl, "count": tcount, "words_count": tloose}, "lines": lines, "sections": sections, "hooks": hooks,
           "first_hook_t": first_hook, "melody": melody, "stats": stats}
    doc["suggestions"] = suggest(doc)
    for ln in lines:
        ln.pop("_w", None)
        ln.pop("_l", None)
    doc["ms"] = round(1000 * (time.time() - t_start), 1)
    return doc


def _sec_name(s, sections):
    same = [x for x in sections if x["name"] == s["name"]]
    n = same.index(s) + 1 if len(same) > 1 else 0
    return "%s%s" % ((s["name"] or "section").capitalize(), (" %d" % n) if n else "")


def suggest(doc, limit=6):
    lines, sections, out = doc["lines"], doc["sections"], []
    for ln in lines:
        if ln.get("fit") == "long":
            out.append({"line": ln["i"], "kind": "fit",
                        "text": "Line %d has %d syllables; the melody gives it %d notes. Trim a word or two, or let "
                                "short words share a note." % (ln["i"] + 1, ln["syllables"], ln["notes"])})
    for ln in lines:
        if ln.get("fit") == "short":
            out.append({"line": ln["i"], "kind": "fit",
                        "text": "Line %d has %d syllables for %d notes: fine for a held, ornamented line; add a "
                                "word if you want it to sound fuller." % (ln["i"] + 1, ln["syllables"], ln["notes"])})
    for s in sections:
        idx = s["lines"]
        if len(idx) >= 2 and len(set(s["scheme"])) == len(idx) and len(idx) <= 8:
            last = lines[idx[-1]]
            ws = last.get("end_word") or ""
            sug = rhymes_for(lines[idx[-2]]["end_word"], last["lang"], limit=5)["perfect"][:4] if len(idx) >= 2 else []
            text = "%s doesn't rhyme at the line ends (%s)." % (_sec_name(s, sections), s["scheme"])
            if sug:
                text += " To pair the last two lines, words that rhyme with '%s': %s." % (
                    lines[idx[-2]]["end_word"], ", ".join(sug))
            out.append({"line": idx[-1], "kind": "rhyme", "text": text})
        if len(idx) >= 3:
            ss = [lines[i]["syllables"] for i in idx]
            if max(ss) >= 2 * min(ss) and max(ss) - min(ss) >= 6:
                a, b = idx[ss.index(max(ss))], idx[ss.index(min(ss))]
                out.append({"line": a, "kind": "balance",
                            "text": "%s: line %d has %d syllables and line %d has %d. Matched line lengths are easier "
                                    "to sing to one tune." % (_sec_name(s, sections), a + 1, max(ss), b + 1, min(ss))})
    hooks = doc["hooks"]
    chorus = [s for s in sections if _base(s["name"]) in ("chorus", "hook", "refrain")]
    if not hooks and lines:
        out.append({"kind": "hook", "text": "No phrase repeats yet. A chorus usually comes back to one short line "
                                            "2-4 times: it is what listeners remember."})
    if doc["title"]["text"] and doc["title"]["words_count"] == 0 and lines:
        out.append({"kind": "hook", "text": "The title '%s' never appears in the lyrics. Many songs put it in the "
                                            "chorus's first or last line." % doc["title"]["text"]})
    elif doc["title"]["text"] and doc["title"]["count"] == 0 and len(doc["title"]["text"].split()) > 1 and lines:
        out.append({"kind": "hook", "text": "Only part of the title '%s' is sung. Singing it whole once, near the "
                                            "chorus, ties the song to its name." % doc["title"]["text"]})
    if chorus and hooks and not any(set(h["lines"]) & set(chorus[0]["lines"]) for h in hooks):
        out.append({"kind": "hook", "text": "The chorus has no repeated phrase; repeating its key line makes it "
                                            "stick."})
    for h in hooks[:1]:
        if h["count"] >= 8:
            out.append({"kind": "repeat", "text": "'%s' comes %d times. Strong as a hook; past 8 it can feel like "
                                                  "a loop." % (h["phrase"], h["count"])})
    return out[:limit]


# ------------------------------------------------------------------------------------------------ rhymes

_KEYS = {}


def _vocab_keys(lang):
    """{vowel class of the last nucleus: [word_info, ...]} for one vocabulary (built once, about 0.5 s for both)."""
    if lang not in _KEYS:
        idx = {}
        for w in (_en() if lang == "en" else _hi()):
            info = word_info(w, "en" if lang == "en" else "in")
            v, _ = _split(info[3])
            idx.setdefault(_vclass(v)[:1], []).append(info)
        _KEYS[lang] = idx
    return _KEYS[lang]


def warm():
    for lang in ("in", "en"):
        _vocab_keys(lang)


def rhymes_for(word, lang="auto", limit=40):
    w = (word or "").strip()
    if not w:
        raise ValueError("word is required")
    wl = word_lang(w) if lang == "auto" else ("en" if lang == "en" else "in")
    if wl is None:
        wl = "en" if w.lower() in _en() and not INDIC_CUES.search(w.lower()) else "in"
    if wl in ("dev", "gur"):
        wl = "in"
    if DEV.search(w) or GUR.search(w):
        w = to_latin(w)
    me = word_info(w, wl)
    k1, k2 = me[3], me[4]
    perfect, slant = [], []
    order = ["in", "en"] if wl == "in" else ["en", "in"]
    v, cod = _split(k1)
    bucket = _vclass(v)[:1]
    for L in order:
        idx = _vocab_keys(L)
        pool = idx.get(bucket, [])
        if cod and v in ("a", "i", "u", "e", "o"):      # consonance partners can sit under another short vowel
            pool = pool + [x for b in ("a", "i", "u", "e", "o") if b != bucket for x in idx.get(b, [])]
        for info in pool:
            if info[0] == me[0] or (info[1] != "en" and me[1] != "en" and info[2] == me[2]):
                continue                                # the word itself, or a spelling variant of it
            kind = kind_of(me, info)
            if kind == "perfect":
                perfect.append((L != wl, info[0]))
            elif kind == "slant":
                slant.append((L != wl, info[0]))
    perfect = [c for _, c in sorted(perfect, key=lambda x: x[0])]
    slant = [c for _, c in sorted(slant, key=lambda x: x[0])]
    more = []
    if wl == "en" and len(perfect) < 10:
        tail = re.sub(r"[^a-z]", "", w.lower())[-3:]
        if len(tail) == 3:
            seen = set(perfect) | set(slant)
            more = [x for x in _dict_words() if x.endswith(tail) and x != w.lower() and x not in seen][:limit]
    return {"word": word, "key": k1, "key2": k2, "lang": wl, "perfect": perfect[:limit], "slant": slant[:limit],
            "more": more}


# --------------------------------------------------------------------------------------------- endpoints

def _song_inputs(sid):
    d = S.song_dir(sid)
    meta = S.read_json(os.path.join(d, "meta.json"), None)
    if not meta:
        raise ValueError("song not found: %s" % sid)
    abc = None
    p = os.path.join(d, "score.abc")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            abc = f.read()
    words = S.read_json(os.path.join(d, "words.json"), None)
    if not isinstance(words, list) or not words:
        words = None
    lang = {"english": "en", "en": "en", "hindi": "hi", "hi": "hi", "punjabi": "pa", "pa": "pa"}.get(
        str(meta.get("language") or "").lower(), "auto")
    return meta, abc, words, lang


def run_analyze(params):
    lyrics = params.get("lyrics")
    lang = (params.get("lang") or "auto").lower()
    if lang not in ("auto", "en", "hi", "pa"):
        raise ValueError("lang must be auto, en, hi or pa")
    title = params.get("title")
    abc = words = None
    if params.get("song"):
        meta, abc, words, song_lang = _song_inputs(params["song"])
        if lyrics is None:
            lyrics = meta.get("lyrics") or ""
            words = words
        else:
            words = None                                # edited text: the old timings no longer apply
        if title is None:
            title = meta.get("title")
        if lang == "auto" and song_lang != "auto":
            lang = song_lang if song_lang == "en" else "auto"
    if lyrics is None:
        raise ValueError("lyrics or song is required")
    if len(lyrics) > 20000:
        raise ValueError("lyrics are too long (20000 characters at most)")
    return analyze(lyrics, lang, title, abc, words)


def get_rhymes(params):
    try:
        limit = max(1, min(200, int(params.get("limit") or 40)))
    except ValueError:
        raise ValueError("limit must be a number")
    return rhymes_for(params.get("word"), (params.get("lang") or "auto").lower(), limit)


def get_syllables(params):
    text = params.get("text") or ""
    ws = tokens(text)
    lang = (params.get("lang") or "auto").lower()
    langs, _ = line_langs(ws, "en" if lang == "en" else "in")
    if lang in ("en", "hi", "pa"):
        langs = ["en" if lang == "en" else (x if x in ("dev", "gur") else "in") for x in langs]
    out = [{"word": w, "syllables": syllables(w, l), "lang": l} for w, l in zip(ws, langs)]
    return {"count": sum(x["syllables"] for x in out), "words": out}


def CAPS():
    return {"features": {"analyze": True, "rhymes": True, "syllables": True},
            "words": {"hi": len(_hi()), "en": len(_en()), "dict": os.path.exists("/usr/share/dict/words")},
            "license": "No model. Hindi/Punjabi word list written for this studio; English list from CMUdict "
                       "(BSD-2-Clause) ranked by wordfreq (CC BY-SA 4.0).",
            "limits": "Syllables and rhymes come from spelling rules, not a pronunciation model: romanised spelling "
                      "varies, so treat counts within one or two as the same. Lines are matched to the score's notes "
                      "by section order and phrase breaks."}


JOBS = {}
GET = {"analyze": run_analyze, "rhymes": get_rhymes, "syllables": get_syllables}
POST = {"analyze": run_analyze}
