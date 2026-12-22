/* OffBeat — vocabulary for the prompt builder, presets and structure templates.
   BPM ranges: research_notes/…/studio_ux_prompting_quality_control.md §2 (sourced) — rows marked ed:true are
   editorial defaults (no citable range was found). */
"use strict";

const PRESETS = [
  { name: "Indie pop · sunrise", style: "English, warm female vocal, indie pop, 112 BPM, bright acoustic guitar, soft drums, polished demo mix",
    lyrics: "[Intro]\n\n[Verse]\nSoft morning light is touching the window\nI hear the city waking below\nCoffee and paper, the radio humming\nEverything quiet, everything slow\n\n[Pre-Chorus]\nAnd I feel it rising, rising in me\n\n[Chorus]\nStay with the rhythm, let it carry us home\nSing with the sunrise, we are never alone\nStay with the rhythm, let it carry us home\nSing with the sunrise, we are never alone\n\n[Verse]\nStreets full of colors, bicycles turning\nSomebody's laughing two doors away\nI used to run from the noise and the morning\nNow I just open the door to the day\n\n[Pre-Chorus]\nAnd I feel it rising, rising in me\n\n[Chorus]\nStay with the rhythm, let it carry us home\nSing with the sunrise, we are never alone\nStay with the rhythm, let it carry us home\nSing with the sunrise, we are never alone\n\n[Outro]\nNever alone" },
  { name: "Synthwave · night drive", style: "English, female vocal, synthwave, retro 80s, 104 BPM, driving bassline, gated drums, analog synth leads, neon, nostalgic, wide stereo",
    lyrics: "[Intro]\n\n[Verse]\nNeon rain on the boulevard\nChrome reflections of a falling star\nYou turn the radio up so loud\nWe disappear in the midnight crowd\n\n[Chorus]\nRun, run into the light\nWe were made for this endless night\nHold on, don't let go\nThe city's burning, the engines glow\n\n[Interlude]\n\n[Verse]\nMiles of highway and empty sky\nWe never ask the reason why\nYour hand on mine on the shifting gear\nThe only future is right here\n\n[Chorus]\nRun, run into the light\nWe were made for this endless night\nHold on, don't let go\nThe city's burning, the engines glow\n\n[Outro]" },
  { name: "Folk · wildflowers", style: "English, warm male vocal, acoustic folk, 92 BPM, fingerpicked guitar, harmonica, upright bass, intimate, live room",
    lyrics: "[Verse]\nRiver keeps on rolling past the old stone mill\nI keep on walking up the winding hill\nMama said the summer never stays too long\nSo I keep it singing in an old man's song\n\n[Chorus]\nCarry me home, carry me slow\nBack to the place where the wildflowers grow\nCarry me home when the evening falls\nI can still hear the valley calls\n\n[Verse]\nPorch light flickers on the county line\nDust on my boots and a cup of wine\nEvery mile I wander brings me closer still\nTo the river rolling past the old stone mill\n\n[Chorus]\nCarry me home, carry me slow\nBack to the place where the wildflowers grow\nCarry me home when the evening falls\nI can still hear the valley calls" },
  { name: "Jazz ballad · last train", style: "English, smoky female vocal, jazz ballad, 68 BPM, piano trio, brushed drums, upright bass, tenor saxophone, late night, intimate",
    lyrics: "[Intro]\n\n[Verse]\nThe last train leaves at a quarter to one\nThe platform's empty, the evening's done\nI kept a seat by the window for you\nBut the night rolled on the way that nights do\n\n[Chorus]\nSo I'll ride alone through the sleeping town\nWith your melody still going round\nAnd if you wake when the morning's new\nI'll be the song that comes back to you\n\n[Interlude]\n\n[Bridge]\nMaybe someday at a different station\nWe'll laugh about this hesitation\n\n[Chorus]\nSo I'll ride alone through the sleeping town\nWith your melody still going round\nAnd if you wake when the morning's new\nI'll be the song that comes back to you\n\n[Outro]" },
  { name: "Rock anthem · fire", style: "English, powerful male vocal, gang vocals, arena rock anthem, 140 BPM, distorted electric guitars, big drums, energetic, euphoric",
    lyrics: "[Intro]\n\n[Verse]\nWe were the kids with the broken radios\nSinging the words that nobody knows\nNow every light in the stadium's on\nAnd we're still standing when the night is gone\n\n[Pre-Chorus]\nSo raise your voice, raise it higher\n\n[Chorus]\nWe are the fire, we are the flame\nNobody's ever gonna tame our name\nWe are the fire, burning bright\nWe own the sky tonight\n\n[Verse]\nScars on our hands from the walls we climbed\nWe left the doubters a mile behind\nOne more chorus and the world is ours\nWe're writing stories in the shooting stars\n\n[Pre-Chorus]\nSo raise your voice, raise it higher\n\n[Chorus]\nWe are the fire, we are the flame\nNobody's ever gonna tame our name\nWe are the fire, burning bright\nWe own the sky tonight\n\n[Outro]" },
  { name: "今晚不眠 · City Pop (official demo, Mandarin)", style: "City Pop, upbeat, danceable, groovy bass, electric guitar, synth, energetic, joyful, neon city night", seed: 12300,
    lyrics: "[Intro]\n\n[Verse]\n路灯眨着眼睛 偷看谁的身影\n街道哼着小调 节奏多轻盈\n晚风染成霓虹 吹乱发际线\n脚步踩着鼓点 不需要终点\n\n[Pre-Chorus]\n旋转的唱片 划破了寂静\n气泡在上升 快乐在飞行\n把烦恼抛去 别再去在意\n这里的空气 充满了魔力\n\n[Chorus]\n今晚不眠 快乐无限\n城市在狂欢 我们在中间\n自由摇摆 光芒盛开\n跟着这节拍 把心打开\n\n今晚不眠 快乐无限\n城市在狂欢 我们在中间\n自由摇摆 光芒盛开\n跟着这节拍 把心打开\n\n[Interlude]\n\n[Bridge]\n像橘子汽水 充满了微醺的甜\n像流星划过 点亮了夜的天\n不需要理由 只要你感觉\n这一刻就是 永恒的瞬间\n\n[Chorus]\n今晚不眠 快乐无限\n城市在狂欢 我们在中间\n自由摇摆 光芒盛开\n跟着这节拍 把心打开\n\n[Outro]\n霓虹色的风 吹向那梦\n摇摆\n闪耀\nYeah" },
  { name: "Instrumental · lo-fi", style: "instrumental, lo-fi hip hop, 80 BPM, dusty drums, mellow Rhodes, vinyl crackle, warm bass, relaxed, study beats",
    lyrics: "[Intro]\n\n[Verse]\n\n[Chorus]\n\n[Verse]\n\n[Chorus]\n\n[Outro]" },
];

// name, BPM range, default tempo, feel, structure template, style words. ed = editorial default (not sourced)
const GENRES = [
  { n: "Pop", bpm: [60, 140], d: 112, tpl: "pop", w: "pop" },
  { n: "Indie pop", bpm: [90, 130], d: 112, tpl: "pop", w: "indie pop", ed: true },
  { n: "City pop", bpm: [100, 120], d: 110, tpl: "pop", w: "city pop", ed: true },
  { n: "Synthwave", bpm: [80, 118], d: 104, tpl: "pop", w: "synthwave, retro 80s", ed: true },
  { n: "Rock", bpm: [80, 160], d: 124, tpl: "rock", w: "rock" },
  { n: "Arena rock", bpm: [110, 150], d: 138, tpl: "rock", w: "arena rock anthem", ed: true },
  { n: "Punk", bpm: [160, 200], d: 176, tpl: "rock", w: "punk rock" },
  { n: "Metal", bpm: [100, 200], d: 150, tpl: "rock", w: "heavy metal", ed: true },
  { n: "Hip-hop", bpm: [70, 100], d: 90, tpl: "hiphop", w: "hip hop" },
  { n: "Boom-bap", bpm: [85, 95], d: 90, tpl: "hiphop", w: "boom bap hip hop" },
  { n: "Trap", bpm: [130, 150], d: 140, feel: "half-time", tpl: "hiphop", w: "trap" },
  { n: "Drill", bpm: [140, 150], d: 142, feel: "half-time", tpl: "hiphop", w: "drill" },
  { n: "Grime", bpm: [140, 145], d: 140, tpl: "hiphop", w: "grime" },
  { n: "Lo-fi hip-hop", bpm: [60, 90], d: 80, tpl: "instr", w: "lo-fi hip hop" },
  { n: "R&B", bpm: [60, 90], d: 78, tpl: "pop", w: "R&B" },
  { n: "Neo-soul", bpm: [80, 95], d: 88, tpl: "pop", w: "neo-soul" },
  { n: "Funk", bpm: [90, 110], d: 100, tpl: "pop", w: "funk" },
  { n: "Disco", bpm: [110, 130], d: 120, tpl: "pop", w: "disco" },
  { n: "House", bpm: [120, 130], d: 124, tpl: "edm", w: "house" },
  { n: "Deep house", bpm: [122, 128], d: 124, tpl: "edm", w: "deep house" },
  { n: "Techno", bpm: [125, 140], d: 130, tpl: "edmi", w: "techno" },
  { n: "Trance", bpm: [126, 140], d: 138, tpl: "edm", w: "trance" },
  { n: "Drum and bass", bpm: [160, 180], d: 174, tpl: "edm", w: "drum and bass" },
  { n: "Dubstep", bpm: [135, 145], d: 140, feel: "half-time", tpl: "edm", w: "dubstep" },
  { n: "UK garage", bpm: [124, 132], d: 130, tpl: "edm", w: "UK garage" },
  { n: "Afrobeats", bpm: [95, 115], d: 104, tpl: "pop", w: "afrobeats" },
  { n: "Amapiano", bpm: [110, 115], d: 112, tpl: "edm", w: "amapiano, log drum" },
  { n: "Reggae", bpm: [60, 90], d: 76, tpl: "pop", w: "reggae" },
  { n: "Dancehall", bpm: [80, 130], d: 100, tpl: "pop", w: "dancehall" },
  { n: "Reggaeton", bpm: [70, 110], d: 92, tpl: "pop", w: "reggaeton, dembow rhythm" },
  { n: "Country", bpm: [70, 160], d: 100, tpl: "folk", w: "country" },
  { n: "Acoustic folk", bpm: [80, 120], d: 96, tpl: "folk", w: "acoustic folk", ed: true },
  { n: "Jazz", bpm: [60, 200], d: 120, feel: "swing", tpl: "ballad", w: "jazz" },
  { n: "Jazz ballad", bpm: [55, 80], d: 68, feel: "swing", tpl: "ballad", w: "jazz ballad", ed: true },
  { n: "Bossa nova", bpm: [110, 140], d: 126, tpl: "ballad", w: "bossa nova", ed: true },
  { n: "Ballad", bpm: [60, 85], d: 72, tpl: "ballad", w: "ballad", ed: true },
  { n: "Cinematic", bpm: [60, 120], d: 84, tpl: "cine", w: "cinematic, orchestral", ed: true },
  { n: "Ambient", bpm: [60, 100], d: 72, tpl: "instr", w: "ambient", ed: true },
  { n: "Bollywood", bpm: [80, 130], d: 104, tpl: "pop", w: "Bollywood film song", ed: true },
  { n: "Bhajan / devotional", bpm: [60, 100], d: 80, tpl: "devo", w: "devotional bhajan", ed: true },
  { n: "Qawwali", bpm: [80, 140], d: 110, tpl: "devo", w: "qawwali, handclaps", ed: true },
  { n: "Ghazal", bpm: [60, 90], d: 72, tpl: "ballad", w: "ghazal", ed: true },
  { n: "Hindustani (madhya)", bpm: [80, 160], d: 110, tpl: "devo", w: "Hindustani classical, madhya laya" },
  { n: "Carnatic", bpm: [70, 140], d: 96, tpl: "devo", w: "Carnatic", ed: true },
  { n: "Vedic chant", bpm: [60, 100], d: 76, tpl: "devo", w: "Vedic chant", ed: true },
];
const FEELS = ["straight", "half-time", "double-time", "swing", "shuffle"];
const KEYS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
const MODES = [
  { k: "major", mood: "bright" }, { k: "minor", mood: "dark" }, { k: "dorian", mood: "soulful" }, { k: "mixolydian", mood: "bluesy" },
  { k: "lydian", mood: "floating" }, { k: "phrygian", mood: "exotic" }, { k: "harmonic minor", mood: "dramatic" },
];
const METRES = ["4/4", "3/4", "6/8", "2/4"];
const LANGUAGES = ["English", "Mandarin", "Cantonese", "Japanese", "Korean", "Hindi", "Sanskrit", "Tamil", "Telugu", "Bengali",
  "Punjabi", "Marathi", "Urdu", "Spanish", "Portuguese", "French", "German", "Italian", "Russian", "Arabic", "Turkish", "Indonesian"];
const INSTRUMENTS = {
  "Drums": ["tight drums", "brushed drums", "gated drums", "live drum kit", "breakbeat", "trap hi-hats", "808 kick", "hand claps", "hand percussion", "four-on-the-floor kick"],
  "Bass": ["electric bass", "slap bass", "upright bass", "synth sub bass", "808 bass", "fretless bass", "acid bassline"],
  "Guitar": ["fingerpicked acoustic guitar", "strummed acoustic guitar", "nylon guitar", "clean electric guitar", "overdriven guitar", "distorted guitars", "palm-muted riffs", "slide guitar", "chorus-washed guitar"],
  "Keys": ["grand piano", "felt piano", "Rhodes", "Wurlitzer", "Hammond organ", "detuned piano", "harpsichord"],
  "Synth": ["analog pads", "synth pluck", "supersaw lead", "arpeggiated synth", "analog synth leads", "vocoder"],
  "Orchestra": ["string section", "legato strings", "pizzicato strings", "solo cello", "French horns", "brass section", "orchestral percussion", "choir pads"],
  "Winds": ["tenor saxophone", "trumpet", "flute", "clarinet", "harmonica"],
  "Indian": ["tabla", "dholak", "dhol", "mridangam", "ghatam", "harmonium", "sitar", "sarod", "santoor", "sarangi", "bansuri", "shehnai", "veena", "tanpura drone"],
  "World": ["oud", "duduk", "kalimba", "erhu", "guzheng", "steel drums", "accordion"],
};
const REGISTERS = ["", "bass", "baritone", "tenor", "alto", "mezzo-soprano", "soprano"];
const VOICES = ["female", "male", "duet", "choir", "instrumental"];
const DELIVERY = ["warm", "breathy", "belted", "powerful", "falsetto", "whispered", "raspy", "smooth", "gritty", "rapped",
  "melismatic", "spoken word", "airy", "smoky", "harmonized", "call and response", "chant", "auto-tuned"];
const MOODS = ["upbeat", "melancholic", "dreamy", "energetic", "intimate", "euphoric", "dark", "uplifting", "nostalgic",
  "aggressive", "peaceful", "devotional", "tense", "playful", "epic", "romantic"];
const PRODUCTION = ["polished mix", "dry upfront vocal", "lo-fi tape", "live room", "wide stereo", "reverb-drenched",
  "vintage analog", "punchy", "warm", "crisp modern", "cinematic depth", "minimal", "sparse"];

// Structure templates (bar counts from production guides; see research notes §2)
const TEMPLATES = {
  pop:   { n: "Pop / song form", s: [["Intro", 4], ["Verse", 8], ["Pre-Chorus", 4], ["Chorus", 8], ["Verse", 8], ["Pre-Chorus", 4], ["Chorus", 8], ["Bridge", 8], ["Chorus", 8], ["Outro", 4]] },
  hiphop:{ n: "Hip-hop · 16-bar verses, 8-bar hooks", s: [["Intro", 4], ["Verse", 16], ["Hook", 8], ["Verse", 16], ["Hook", 8], ["Verse", 16], ["Hook", 8], ["Outro", 4]] },
  edm:   { n: "EDM · vocal (drop replaces chorus)", s: [["Intro", 8], ["Verse", 16], ["Build", 8], ["Drop", 16], ["Verse", 16], ["Build", 8], ["Drop", 16], ["Outro", 8]] },
  edmi:  { n: "EDM · club (short form)", s: [["Intro", 16], ["Build", 8], ["Drop", 16], ["Breakdown", 16], ["Build", 8], ["Drop", 16], ["Outro", 16]] },
  rock:  { n: "Rock · with solo", s: [["Intro", 4], ["Verse", 8], ["Chorus", 8], ["Verse", 8], ["Chorus", 8], ["Solo", 8], ["Bridge", 8], ["Chorus", 8], ["Outro", 4]] },
  ballad:{ n: "Ballad", s: [["Intro", 4], ["Verse", 8], ["Verse", 8], ["Chorus", 8], ["Verse", 8], ["Chorus", 8], ["Bridge", 4], ["Chorus", 8], ["Outro", 4]] },
  folk:  { n: "Folk / country (verse–chorus)", s: [["Verse", 8], ["Chorus", 8], ["Verse", 8], ["Chorus", 8], ["Verse", 8], ["Chorus", 8]] },
  devo:  { n: "Devotional · refrain-led", s: [["Intro", 4], ["Chorus", 8], ["Verse", 8], ["Chorus", 8], ["Verse", 8], ["Chorus", 8], ["Outro", 4]] },
  cine:  { n: "Cinematic · rising", s: [["Intro", 8], ["Verse", 8], ["Build", 8], ["Chorus", 8], ["Interlude", 8], ["Chorus", 8], ["Outro", 8]] },
  instr: { n: "Instrumental loop form", s: [["Intro", 4], ["Verse", 8], ["Chorus", 8], ["Verse", 8], ["Chorus", 8], ["Outro", 4]] },
};
const SECTION_TAGS = ["Intro", "Verse", "Pre-Chorus", "Chorus", "Hook", "Bridge", "Drop", "Build", "Breakdown", "Solo", "Interlude", "Outro"];
const SUNG_TAGS = ["verse", "chorus", "pre-chorus", "hook", "bridge"];   // YuE2 hums through the rest

const AGENT_CHIPS = ["Jazz version with a sax solo, keep the melody", "Slower and more intimate", "Add a bridge before the last chorus",
  "Reharmonize the chorus, keep the melody", "Translate the lyrics to English", "Make the chorus catchier", "Turn it into a rock anthem"];
const COT_HINT = { full: "plans melody + chords first", melody: "plans the melody only", off: "no score · can't be score-edited" };
const KIND = { create: "Song", hum: "From a hum", plan: "Score", variation: "Variation", redo: "Redo", restyle: "Restyle", remake: "Remake",
  render: "Studio render", switch: "Style switch", cover: "Cover", agent: "Agent edit", replace: "Region replace",
  extend: "Extend", autofix: "Auto-fix", "ace-repaint": "Repaint", "ace-extend": "Extend", remix: "Remix", reference: "Reference",
  song: "Song", "ace-cover": "Cover", "ace-lego": "Added part", air: "Air added", arc: "Arc shaped", groove: "New groove", candy: "Ear candy", layer: "Texture layer",
  "vocal-tune": "Tuned vocal", "vocal-clarity": "Clearer words", "voice-swap": "Voice changed" };
// plain words for job kinds in the queue (the Lab tools; older kinds show as they are)
const JOB_WORDS = { kit: "drum kit", groove: "groove", candy: "ear candy", layer: "texture", "vocal-notes": "vocal notes", "vocal-tune": "tune",
  "vocal-clarity": "clearer words", "voice-swap": "voice", listen: "listening", ask: "question", "arc-shape": "arc", air: "air",
  extract: "pull out", "release-pack": "release pack", mulacover: "cover", analyze: "emotion map",
  "mix-bounce": "stem mix", "mix-prepare": "stems for the mixer", "ref-match": "reference match", "stereo-fix": "stereo fix", restore: "restore",
  "retune-song": "key & tempo", cut: "radio edit", mashup: "mashup", harmony: "harmonies", insight: "structure & chords", "insight-index": "library index",
  instruments: "instrument timeline", raga: "raga", taal: "taal", "hum-song": "hum to song", "take-farm": "take farm", "lyric-video": "lyric video",
  "short-clip": "short", "karaoke-prep": "karaoke" };
const ACCENTS = { coral: "#ff8a6b", mint: "#5fe3b5", lime: "#c9f26d", sand: "#e9d6b4", mono: "#f4f4f6" };
const AUTHORSHIP = [["lyrics", "Lyrics"], ["composition", "Composition / melody"], ["vocals", "Vocals"],
  ["instrumentation", "Instrumentation"], ["post_production", "Mix & master"], ["artwork", "Artwork"]];
const SHORTCUTS = [
  ["Space", "Play / pause"], ["← / →", "Seek 5 s (⇧ 1 s)"], ["Home", "Back to start"], ["L", "Loop the region on/off"],
  ["+ / −", "Zoom in / out"], ["0", "Zoom to fit (plays a pad when drum pads are on screen)"],
  ["1 – 4", "Switch take (plays a pad when drum pads are on screen)"], ["1 – 0", "Groove / atlas: play a drum pad"],
  ["V", "Vocal view on/off"], ["G", "Groove view on/off"], ["D", "Edit view on/off (key, tempo, radio edit, mashup)"],
  ["E", "Emotion view on/off"], ["F", "Emotion view fullscreen"], ["K", "Karaoke"], ["A", "Genre atlas"],
  ["B", "A/B: flip between two versions"], ["M", "Mute the focused stem"], ["S", "Solo the focused stem"],
  ["↑ / ↓", "Library: move between songs (⇧ extends the selection)"], ["↵", "Library: open the focused song"],
  ["⇧ / ⌘ click", "Library: select several songs"], ["⌘ A", "Library: select all shown songs"],
  ["Delete", "Library: delete the focused or selected songs (asks first)"], ["⇧ F10", "Library: song menu (or right-click)"],
  ["Tab", "Move between controls; ← / → move between tabs"],
  ["Esc", "Close the open menu, dialog or fullscreen; else clear the region"],
  ["⌘ ↵", "Submit the open tab (Create / Score / Cover / Agent)"], ["?", "This overlay"]];
