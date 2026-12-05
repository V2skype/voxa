"""Voxa: hold a key, speak, release -> the text lands in the active window.
Runs locally with Whisper (99 languages). Pill at the screen edge, app window via tray or pill.
"""
import os, sys, re, gc, json, glob, time, math, types, threading, ctypes, faulthandler, winreg, wave, subprocess, urllib.request
from ctypes import wintypes

APP = "Voxa"
APP_VERSION = "1.4.1"  # bump on every release (release.ps1 reads it from here)
UPDATE_REPO = "V2skype/voxa"  # GitHub repository that hosts the releases
APPDIR = os.path.join(os.environ["LOCALAPPDATA"], "diktat")  # old folder name kept: the model lives there
# large-v3 (or large-v3-turbo from the Lite installer) on a GPU; without NVIDIA the smaller, quick "small"
MODEL_DIR = next((os.path.join(APPDIR, m) for m in ("model-large-v3", "model-large-v3-turbo-fp16", "model-large-v3-turbo", "model-small")
                  if os.path.exists(os.path.join(APPDIR, m, "model.bin"))), os.path.join(APPDIR, "model-large-v3"))
SETTINGS_FILE = os.path.join(APPDIR, "settings.json")
HISTORY_FILE = os.path.join(APPDIR, "history.json")
RATE = 16000
os.makedirs(APPDIR, exist_ok=True)

if sys.stdout is None:  # .exe / pythonw: send output and crashes to the log
    sys.stdout = sys.stderr = open(os.path.join(APPDIR, "diktat.log"), "w", buffering=1, encoding="utf-8")
faulthandler.enable()

# make the CUDA DLLs (pip package nvidia-cublas) findable; Whisper in ctranslate2 doesn't need cuDNN
_base = sys._MEIPASS if getattr(sys, "frozen", False) else os.path.join(sys.prefix, "Lib", "site-packages")
for _d in glob.glob(os.path.join(_base, "nvidia", "*", "bin")):
    os.add_dll_directory(_d)
    os.environ["PATH"] = _d + os.pathsep + os.environ["PATH"]
# faster-whisper only needs PyAV to decode files; we pass numpy audio -> saves ~60 MB in the .exe
sys.modules.setdefault("av", types.ModuleType("av"))

import numpy as np
import sounddevice as sd
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QUrl, QLocale, QRect, QRectF, QPointF, QPropertyAnimation, QElapsedTimer, QEasingCurve, QSize
from PySide6.QtGui import (QPainter, QColor, QIcon, QPixmap, QLinearGradient, QRadialGradient, QFont, QAction,
                           QGuiApplication, QPainterPath, QPen, QFontMetrics, QImage, QDesktopServices)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (QApplication, QWidget, QFrame, QLabel, QPushButton, QComboBox, QHBoxLayout,
                               QVBoxLayout, QStackedWidget, QButtonGroup, QAbstractButton, QListWidget,
                               QListWidgetItem, QSystemTrayIcon, QMenu, QLineEdit, QGraphicsOpacityEffect,
                               QGridLayout, QScrollArea, QStyledItemDelegate, QStyle)

# first start follows the Windows language: German UI on German systems, English everywhere else
_SYS = QLocale.system().name()[:2]
_SYS = _SYS if _SYS in "de en es fr it pt nl pl tr ru uk ar hi ja zh ko".split() else "en"
DEFAULTS = {"hotkey": [0x11, 0x5B], "mode": "hold", "insert": "paste", "language": "", "languages": list(dict.fromkeys([_SYS, "en"])),
            "mic": "", "autostart": False, "always_show": True, "fillers": True, "words": [],
            "ui_lang": "de" if _SYS == "de" else "en", "theme": "aurora", "pill_style": "wave", "pill_pos": "bottom", "accent": "",
            "pill_size": "m", "pill_opacity": 100, "sounds": False, "style": "normal", "replace": [], "name": "", "lists": True, "translate": "off",
            "glow": "rainbow", "glow_strength": "normal", "glow_wave": True, "show": "both", "auto_update": True}
LANGUAGES = [("de", "Deutsch"), ("en", "English"), ("es", "Español"), ("fr", "Français"), ("it", "Italiano"),
             ("pt", "Português"), ("nl", "Nederlands"), ("pl", "Polski"), ("tr", "Türkçe"), ("ru", "Русский"),
             ("uk", "Українська"), ("ar", "العربية"), ("hi", "हिन्दी"), ("ja", "日本語"), ("zh", "中文"), ("ko", "한국어")]
# cleanly written example sentence as prompt: keeps Whisper from slipping into "all lowercase, no punctuation"
STYLE_PROMPT = {"de": "Hallo, wie geht's? Ich hoffe, alles ist gut. Bis morgen!",
                "en": "Hello, how are you? I hope everything is fine. See you tomorrow!"}
ICON_FONT = "Segoe Fluent Icons"
CFG = dict(DEFAULTS)  # replaced in main() by the saved settings

THEMES = {
    "aurora": dict(bg="#09090e", side="#0e0d18", card="#101018", input="#15141e", border="#1d1d2a", text="#ececf3",
                   muted="#8a8aa0", a1="#8b5cf6", a2="#f472b6", a3="#22d3ee", hero=("#1d1442", "#120f2b", "#0a1a2e"),
                   pill="#0a0a10", dark=True),
    "ocean": dict(bg="#060a12", side="#0a1020", card="#0c1322", input="#101a2c", border="#18233a", text="#e8f0ff",
                  muted="#8296b5", a1="#3b82f6", a2="#06b6d4", a3="#a5f3fc", hero=("#0b2350", "#0a1630", "#052a33"),
                  pill="#07101d", dark=True),
    "sunset": dict(bg="#0e0907", side="#160d0a", card="#170f0c", input="#1f1410", border="#2c1c16", text="#fff1ea",
                   muted="#b39484", a1="#f97316", a2="#ec4899", a3="#facc15", hero=("#4a1a12", "#2b0f1a", "#3a2a08"),
                   pill="#120a08", dark=True),
    "forest": dict(bg="#060d0a", side="#0a1510", card="#0c1712", input="#102019", border="#18291f", text="#e9fff4",
                   muted="#86a899", a1="#10b981", a2="#84cc16", a3="#2dd4bf", hero=("#0b3324", "#0a1f17", "#1f3308"),
                   pill="#07110c", dark=True),
    "mono": dict(bg="#080808", side="#0e0e0e", card="#121212", input="#181818", border="#232323", text="#f5f5f5",
                 muted="#8f8f8f", a1="#ffffff", a2="#a3a3a3", a3="#e5e5e5", hero=("#262626", "#141414", "#1c1c1c"),
                 pill="#0b0b0b", dark=True),
    "paper": dict(bg="#f5f5f8", side="#ffffff", card="#ffffff", input="#f0f0f5", border="#e3e3ec", text="#16161d",
                  muted="#6c6c80", a1="#7c3aed", a2="#db2777", a3="#0891b2", hero=("#ede9fe", "#fce7f3", "#cffafe"),
                  pill="#16161d", dark=False),
}
PILL_STYLES = ["wave", "line", "orb", "neon", "rec"]
PILL_SCALE = {"s": 0.8, "m": 1.0, "l": 1.3}
ACCENTS = {"violet": ("#8b5cf6", "#c084fc", "#f0abfc"), "blue": ("#3b82f6", "#60a5fa", "#22d3ee"),
           "green": ("#10b981", "#34d399", "#a3e635"), "orange": ("#f97316", "#fb923c", "#facc15"),
           "pink": ("#ec4899", "#f472b6", "#c084fc"), "red": ("#ef4444", "#f97316", "#fb7185"),
           "gold": ("#eab308", "#f59e0b", "#fde68a"), "ice": ("#06b6d4", "#67e8f9", "#e0f2fe")}

TR = {
    "de": dict(
        brand_sub="Sprache zu Text, lokal", nav_home="Start", nav_words="Wörterbuch", nav_history="Verlauf",
        nav_look="Aussehen", nav_settings="Einstellungen", tip="<b>{keys}</b> halten, sprechen, loslassen.",
        morning="Guten Morgen", day="Guten Tag", evening="Guten Abend", night="Gute Nacht", hold_word="Halte",
        hero_rest="und sprich – der Text landet dort, wo dein Cursor ist.",
        loading="Lädt Modell…", ready="Bereit", rec="Hört zu…", busy="Schreibt…", model_missing="Modell fehlt",
        mic_error="Mikrofon-Fehler", stats="STATISTIK", today="Wörter heute", total="Wörter gesamt",
        wpm="Wörter pro Minute", saved="Zeit gespart", recent="ZULETZT",
        words_sub="Namen, Fachbegriffe oder Slang, die Voxa bevorzugt erkennen soll.",
        words_ph="Neues Wort, z. B. Johnny oder Digga", add="Hinzufügen",
        words_empty="Noch keine Wörter.\nFüge Namen hinzu, die oft falsch erkannt werden.",
        words_hint="Klick auf ein Wort entfernt es.", hist_sub="Deine letzten Diktate. Klicken kopiert den Text.",
        search="Suchen…", clear="Verlauf leeren", copied="✓ Kopiert",
        look_sub="Mach Voxa zu deinem.", sec_theme="Farbdesign", sec_pill="Pille",
        app_lang="App-Sprache", app_lang_d="Sprache der Oberfläche", pill_pos="Position der Pille",
        pill_pos_d="Wo die Pille am Bildschirm sitzt", bottom="Unten", top="Oben",
        always_show="Pille immer anzeigen", always_show_d="Sonst nur während der Aufnahme sichtbar", sec_show="Anzeige beim Sprechen",
        show="Was du siehst", show_d="Pille, leuchtender Bildschirmrand oder beides. Ohne Pille öffnest du Voxa übers Tray-Symbol.",
        show_pill="Nur Pille", show_glow="Nur Rand", show_both="Beides",
        set_sub="So verhält sich Voxa.", hotkey="Tastenkürzel", hotkey_d="Zum Diktieren gedrückt halten",
        change="Ändern", press_keys="Tasten drücken…", mode="Modus",
        mode_d="Halten nimmt auf, solange die Taste unten ist. Umschalten startet und stoppt per Druck.", hold="Halten",
        toggle="Umschalten", lang="Sprache", lang_d="Automatisch wählt aus deinen Sprachen, auch gemischt im Satz",
        auto="Automatisch", mylangs="Meine Sprachen",
        mylangs_d="Die Erkennung wählt nur zwischen diesen Sprachen – das macht sie deutlich treffsicherer.",
        mic="Mikrofon", mic_d="Eingabegerät für die Aufnahme", mic_default="Windows-Standard",
        fillers="Füllwörter entfernen", fillers_d="„äh“, „ähm“, „hm“ und englisch „uh“, „um“ fliegen raus",
        insert="Text einfügen", insert_d="Einfügen klappt überall, Tippen hilft in Spielen ohne Strg+V",
        paste="Einfügen", type="Tippen", autostart="Mit Windows starten",
        autostart_d="Voxa beim Anmelden im Hintergrund starten", tray_open="Voxa öffnen", tray_quit="Beenden",
        auto_update="Automatisch aktualisieren", translate="Ins Englische übersetzen", translate_d="Sprich irgendeine Sprache, Voxa schreibt Englisch. „Mit Shift“: nur wenn du beim Diktieren zusätzlich Shift hältst", tr_off="Aus", tr_shift="Mit Shift", tr_always="Immer", auto_update_d="Neue Versionen von GitHub laden, sobald es sie gibt",
        upd_title="Voxa {v} ist da", upd_ready="Klick hier, um Voxa neu zu starten.",
        upd_exe="Lade die neue Version auf GitHub herunter.",
        sec_accent="Akzentfarbe", accent_default="Design", pill_size="Größe der Pille", pill_size_d="Wie groß die Pille ist",
        small="Klein", medium="Normal", large="Groß", pill_opacity="Deckkraft der Pille",
        pill_opacity_d="Wie durchsichtig die Pille ist", name="Dein Name", name_d="Für die Begrüßung auf der Startseite",
        name_ph="Name", style="Schreibstil", style_d="Locker lässt den Schlusspunkt weg, klein schreibt alles klein",
        st_normal="Normal", st_casual="Locker", st_lower="klein", sounds="Töne",
        sounds_d="Kurzer Ton bei Start und Ende der Aufnahme", lists="Listen erkennen",
        lists_d="„Erstens …, dann …“ oder „eins Punkt …“ wird zur nummerierten Liste", words_sec="Wörter", snip_sec="Textbausteine",
        snip_d="Sag das Stichwort – Voxa schreibt den ganzen Text. Klick auf einen Baustein entfernt ihn.",
        snip_from="Wenn ich sage…", snip_to="…schreibe", week="Diese Woche", today_h="Heute", yesterday="Gestern",
        days="Mo Di Mi Do Fr Sa So".split(), copy="Kopieren",
        home_empty="Hier erscheint dein letzter Text. Halte {keys} und fang einfach an zu reden.",
        themes=dict(aurora="Aurora", ocean="Ozean", sunset="Sonnenuntergang", forest="Wald", mono="Mono",
                    paper="Papier"),
        sec_glow="Leuchtrand",
        glows=dict(accent="Farben des Designs", rainbow="Regenbogen", sunset="Sonnenuntergang", fire="Feuer", gold="Gold",
                   candy="Zuckerwatte", pink="Rosa", galaxy="Galaxie", neon="Neon", aurora="Polarlicht", ocean="Ozean",
                   ice="Eis", mint="Minze", red="Rot", white="Weiß"),
        glow_strength="Stärke", glow_strength_d="Wie breit der Rand leuchtet – er atmet mit deiner Stimme",
        soft="Dezent", strong="Stark", glow_wave="Lichtwelle", glow_wave_d="Beim Drücken schwappt Licht aus der Pille über den Bildschirm",
        pills=dict(wave="Welle", line="Linie", orb="Orb", neon="Neon", rec="Rekorder")),
    "en": dict(
        brand_sub="Local speech to text", nav_home="Home", nav_words="Dictionary", nav_history="History",
        nav_look="Appearance", nav_settings="Settings", tip="Hold <b>{keys}</b>, speak, release.",
        morning="Good morning", day="Good afternoon", evening="Good evening", night="Good night", hold_word="Hold",
        hero_rest="and speak – your words appear wherever your cursor is.",
        loading="Loading model…", ready="Ready", rec="Listening…", busy="Writing…", model_missing="Model missing",
        mic_error="Microphone error", stats="STATS", today="Words today", total="Words total",
        wpm="Words per minute", saved="Time saved", recent="RECENT",
        words_sub="Names, jargon or slang Voxa should recognise first.",
        words_ph="New word, e.g. Johnny", add="Add",
        words_empty="No words yet.\nAdd names that often get misheard.",
        words_hint="Click a word to remove it.", hist_sub="Your recent dictations. Click to copy.",
        search="Search…", clear="Clear history", copied="✓ Copied",
        look_sub="Make Voxa yours.", sec_theme="Colour theme", sec_pill="Pill",
        app_lang="App language", app_lang_d="Language of the interface", pill_pos="Pill position",
        pill_pos_d="Where the pill sits on screen", bottom="Bottom", top="Top",
        always_show="Always show pill", always_show_d="Otherwise only visible while recording", sec_show="While you speak",
        show="What you see", show_d="The pill, a glowing screen edge, or both. Without the pill, open Voxa from the tray icon.",
        show_pill="Pill only", show_glow="Edge only", show_both="Both",
        set_sub="How Voxa behaves.", hotkey="Shortcut", hotkey_d="Hold to dictate",
        change="Change", press_keys="Press keys…", mode="Mode",
        mode_d="Hold records while the key is down. Toggle starts and stops with one press.", hold="Hold", toggle="Toggle",
        lang="Language", lang_d="Automatic picks from your languages, even mixed in one sentence",
        auto="Automatic", mylangs="My languages",
        mylangs_d="Detection only chooses between these languages – much more accurate.",
        mic="Microphone", mic_d="Input device for recording", mic_default="Windows default",
        fillers="Remove filler words", fillers_d="“uh”, “um”, “erm” and German “äh”, “ähm” are dropped",
        insert="Insert text", insert_d="Paste works everywhere, Type helps in games without Ctrl+V",
        paste="Paste", type="Type", autostart="Start with Windows",
        autostart_d="Start Voxa in the background when you sign in", tray_open="Open Voxa", tray_quit="Quit",
        auto_update="Update automatically", translate="Translate to English", translate_d="Speak any language, Voxa writes English. “With Shift”: only while you also hold Shift as you dictate", tr_off="Off", tr_shift="With Shift", tr_always="Always", auto_update_d="Download new versions from GitHub as soon as they exist",
        upd_title="Voxa {v} is here", upd_ready="Click here to restart Voxa.",
        upd_exe="Get the new version on GitHub.",
        sec_accent="Accent colour", accent_default="Theme", pill_size="Pill size", pill_size_d="How big the pill is",
        small="Small", medium="Normal", large="Large", pill_opacity="Pill opacity",
        pill_opacity_d="How see-through the pill is", name="Your name", name_d="For the greeting on the home page",
        name_ph="Name", style="Writing style", style_d="Casual drops the final period, lowercase writes everything small",
        st_normal="Normal", st_casual="Casual", st_lower="lowercase", sounds="Sounds",
        sounds_d="Short tone when recording starts and ends", lists="Detect lists",
        lists_d="“First …, then …” or “one dot …” becomes a numbered list", words_sec="Words", snip_sec="Snippets",
        snip_d="Say the trigger – Voxa writes the full text. Click a snippet to remove it.",
        snip_from="When I say…", snip_to="…write", week="This week", today_h="Today", yesterday="Yesterday",
        days="Mon Tue Wed Thu Fri Sat Sun".split(), copy="Copy",
        home_empty="Your latest text shows up here. Hold {keys} and just start talking.",
        themes=dict(aurora="Aurora", ocean="Ocean", sunset="Sunset", forest="Forest", mono="Mono", paper="Paper"),
        sec_glow="Edge glow",
        glows=dict(accent="Theme colours", rainbow="Rainbow", sunset="Sunset", fire="Fire", gold="Gold",
                   candy="Cotton candy", pink="Pink", galaxy="Galaxy", neon="Neon", aurora="Aurora", ocean="Ocean",
                   ice="Ice", mint="Mint", red="Red", white="White"),
        glow_strength="Strength", glow_strength_d="How wide the edge glows – it breathes with your voice",
        soft="Subtle", strong="Strong", glow_wave="Light wave", glow_wave_d="When you press, light washes out of the pill across the screen",
        pills=dict(wave="Wave", line="Line", orb="Orb", neon="Neon", rec="Recorder")),
}


def T(key):
    return TR.get(CFG["ui_lang"], TR["de"])[key]


def TH():
    t = THEMES.get(CFG["theme"], THEMES["aurora"])
    if CFG["accent"] in ACCENTS:
        t = dict(t, **dict(zip(("a1", "a2", "a3"), ACCENTS[CFG["accent"]])))
    return t


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


# ---------------- Text post-processing ----------------
FILLERS = r"ä+h+m*|ö+h+m*|e+h+m+|h+m+"
FILLERS_EN = r"|u+h+m*|u+m+|e+r+m+"  # "um" only in English, in German it's a real word
# words that stay lowercase mid-sentence in German (we can't detect nouns, so only these)
DE_LOWER = set("und oder aber denn dass weil wenn ob als wie was wo wer ich du er sie es wir ihr der die das den dem "
               "des ein eine einen einem einer mit zu in im auf für von vom bei nach aus an am um nicht ja nein dann "
               "also noch auch so sehr schon nur mal doch halt eben".split())


def clean_text(text, lang):
    pat = FILLERS + (FILLERS_EN if lang == "en" else "")
    out = re.sub(rf",?\s*\b(?:{pat})\b,?", " ", text, flags=re.I)
    if out == text:
        return text
    out = re.sub(r"\s+", " ", out)
    out = re.sub(r"\s+([.,!?;:])", r"\1", out)
    out = re.sub(r"([.!?])[.,]+", r"\1", out)
    out = out.strip(" ,;:").lstrip(".!?").strip()
    return re.sub(r"(^|[.!?]\s+)(\w)", lambda m: m.group(1) + m.group(2).upper(), out)


def fix_start(text, lang, prev):
    """First letter: capital at the start of a sentence, lowercase if the previous dictation stopped mid-sentence."""
    if not text:
        return text
    continues = bool(prev) and prev.rstrip()[-1:] not in ".!?"
    first = text.split()[0]
    if continues and first[:1].isupper() and first != "I" and (lang != "de" or first.lower() in DE_LOWER):
        return text[0].lower() + text[1:]
    if not continues:
        return text[0].upper() + text[1:]
    return text


def apply_replacements(text, pairs):
    for src, dst in pairs:  # swallow punctuation right after the trigger only at the end of the text
        text = re.sub(rf"(?<!\w){re.escape(src)}(?!\w)(?:[.!?](?=\s*$))?", lambda m: dst, text, flags=re.I)
    return text


def apply_style(text, style):
    if style != "normal" and text.endswith(".") and not text.endswith(".."):
        text = text[:-1]
    return text.lower() if style == "lower" else text


# ---- Lists: "first ... then ..." or "one dot ..." -> numbered lines
NUM_WORDS = {w: i + 1 for i, w in enumerate("one two three four five six seven eight nine ten".split())}
NUM_WORDS.update({w: i + 1 for i, w in enumerate("eins zwei drei vier fünf sechs sieben acht neun zehn".split())})
_NUMW = "|".join(NUM_WORDS)
# "one dot pizza", "Nummer zwei Punkt Pasta", "3. Käse" – but not "one point five"
_NUM = rf"\d{{1,2}}|{_NUMW}"
SPOKEN_NUM = re.compile(rf"(?<![\w.])(?:(?:number|nummer)\s+({_NUM})[\s,:.]+|({_NUM})\s*(?:dot|point|punkt|\.)(?!\d)[\s,:]*)"
                        rf"(?!(?:{_NUMW})\b)(?=[^\W\d])", re.I)
WORD_NUM = re.compile(rf"(?<![\w.])({_NUMW})\s*(?:dot|point|punkt)[\s,:]*(?!(?:{_NUMW})\b)(?=[^\W\d])", re.I)
LIST_FIRST = r"first of all|firstly|first|to start|als erstes|zuallererst|zuerst|erstens"
LIST_NEXT = (r"after that comes|after that|afterwards|and then|then|next|secondly|second|thirdly|third|fourthly|fourth|"
             r"finally|lastly|and last|und als letztes|als letztes|als nächstes|und dann|danach|anschließend|"
             r"dann|zweitens|drittens|viertens|fünftens|zum schluss|zuletzt|schließlich")
LIST_TAIL = re.compile(r"(?:[,\s]+(?:yeah|yes|okay|ok|ja|genau|und so|etc|usw)\.?)+$", re.I)
# Rankings: "first place, pizza", "Platz zwei: Pasta", "auf dem dritten Platz Döner", "secondly", "zweitens"
ORDS = {}
for _i, _w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split()):
    ORDS[_w], ORDS[_w + "ly"] = _i + 1, _i + 1
for _i, _w in enumerate("erst zweit dritt viert fünft sechst siebt acht neunt zehnt".split()):
    ORDS[_w], ORDS[_w + "ens"] = _i + 1, _i + 1
ORDS.update({"1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5})
_PLACE = r"place|platz|spot|position|rank|rang"
RANK = re.compile(
    rf"(?<!\w)(?:(?:on|in|at|the|auf|dem|der|die|das|den|am|im)\s+){{0,2}}"
    rf"(?:(?P<ord>first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|1st|2nd|3rd|4th|5th|"
    rf"erst|zweit|dritt|viert|fünft|sechst|siebt|acht|neunt|zehnt)(?:e[rsnm]?)?\s+(?:{_PLACE})"
    rf"|(?:{_PLACE})\s+(?:number\s+|nummer\s+)?(?P<num>{_NUM})"
    rf"|(?P<adv>(?:first|second|third|fourth|fifth)ly|(?:erst|zweit|dritt|viert|fünft|sechst)ens))\b"
    rf"[\s,:.\-–]*(?:(?:is|ist|goes to|geht an|belongs to|gehört)\b[\s,:]*)?", re.I)


def _rank_num(m):
    if m["num"]:
        return int(m["num"]) if m["num"].isdigit() else NUM_WORDS[m["num"].lower()]
    return ORDS[(m["ord"] or m["adv"]).lower()]


def _item(t):
    t = re.sub(r"^(?:and|und)\s+", "", t.strip(" ,.;:\n"), flags=re.I)
    t = re.sub(r"[\s,]+(?:and|und)$", "", LIST_TAIL.sub("", t), flags=re.I).strip(" ,.;:")
    return t[:1].upper() + t[1:]


def _numbered(head, items):
    lines = [f"{n}. {_item(t)}" for n, t in items if _item(t)]
    head = head.strip(" ,;:.")
    return "\n".join(([head] if head else []) + lines)


def _from_marks(text, marks, nums):
    ends = [m.start() for m in marks[1:]] + [len(text)]
    return _numbered(text[:marks[0].start()], [(n, text[m.end():e]) for n, m, e in zip(nums, marks, ends)])


def format_list(text):
    marks = list(SPOKEN_NUM.finditer(text))
    if len(marks) >= 2:  # spoken numbers
        nums = [int(g) if g.isdigit() else NUM_WORDS[g.lower()] for g in (m.group(1) or m.group(2) for m in marks)]
        return _from_marks(text, marks, nums)
    marks = list(RANK.finditer(text))
    nums = [_rank_num(m) for m in marks]
    if len(marks) >= 2 and len(set(nums)) == len(nums):  # ranking, also counted backwards
        return _from_marks(text, marks, nums)
    text = WORD_NUM.sub(lambda m: f"{NUM_WORDS[m.group(1).lower()]}. ", text)  # a single "one dot" -> "1."
    m = re.match(rf"\s*(?:{LIST_FIRST})\b[\s,:.]*", text, re.I)
    if not m:
        return text
    parts = [p for p in re.split(rf"[\s,.;:]*\b(?:(?:and|und)\s+)?(?:{LIST_NEXT})\b[\s,.;:]*", text[m.end():], flags=re.I) if _item(p)]
    if len(parts) < 2:
        return text
    return _numbered("", list(enumerate(parts, 1)))


assert format_list("First, pizza, then after that comes. Cheese, then pasta, then doner lahmacun, yeah.") == \
    "1. Pizza\n2. Cheese\n3. Pasta\n4. Doner lahmacun"
assert format_list("One dot pizza, two dot pasta, three dot cheese.") == "1. Pizza\n2. Pasta\n3. Cheese"
assert format_list("Einkaufsliste: 1. Milch, 2. Brot, 3. Eier.") == "Einkaufsliste\n1. Milch\n2. Brot\n3. Eier"
assert format_list("Erstens Pizza, zweitens Pasta und drittens Käse.") == "1. Pizza\n2. Pasta\n3. Käse"
assert format_list("Zuerst gehen wir einkaufen, dann kochen wir und danach essen wir.") == \
    "1. Gehen wir einkaufen\n2. Kochen wir\n3. Essen wir"
assert format_list("Okay, number one, buy milk. Number two, call mom.") == "Okay\n1. Buy milk\n2. Call mom"
assert format_list("So, this is my ranking of food. First place, pizza. Second place, pasta. Third place, doner kebab.") \
    == "So, this is my ranking of food\n1. Pizza\n2. Pasta\n3. Doner kebab"
assert format_list("Meine Top 3: Platz drei geht an Sushi, Platz zwei Pasta und auf dem ersten Platz ist Pizza.") == \
    "Meine Top 3\n3. Sushi\n2. Pasta\n1. Pizza"
assert format_list("Erster Platz: Pizza. Zweiter Platz: Döner.") == "1. Pizza\n2. Döner"
assert format_list("I came in first place in the race.") == "I came in first place in the race."
assert format_list("One dot pizza.") == "1. pizza."
assert format_list("It costs one point five euros.") == "It costs one point five euros."
assert format_list("If it rains, then we stay home.") == "If it rains, then we stay home."
assert format_list("First I want to say thanks.") == "First I want to say thanks."
assert format_list("Wir treffen uns um 8. Dann gehen wir.") == "Wir treffen uns um 8. Dann gehen wir."
assert apply_replacements("Schreib an meine Mail.", [["meine mail", "a@b.de"]]) == "Schreib an a@b.de"
assert apply_replacements("Meine Mail. Danke.", [["meine mail", "X"]]) == "X. Danke."
assert apply_replacements("Mailbox", [["mail", "X"]]) == "Mailbox"
assert apply_style("Hallo Welt.", "casual") == "Hallo Welt"
assert apply_style("Wie geht's?", "lower") == "wie geht's?"
assert clean_text("Äh, ich gehe morgen.", "de") == "Ich gehe morgen."
assert clean_text("Ich gehe, ähm, morgen um 14 Uhr.", "de") == "Ich gehe morgen um 14 Uhr."
assert clean_text("Wir treffen uns um 8.", "de") == "Wir treffen uns um 8."
assert clean_text("So, uh, I think, um, yes.", "en") == "So I think yes."
assert clean_text("Hallo. Ähm. Wie geht's?", "de") == "Hallo. Wie geht's?"
assert clean_text("Ich gehe äh.", "de") == "Ich gehe."
assert fix_start("hello johnny", "en", "") == "Hello johnny"
assert fix_start("Und morgen auch.", "de", "Ich gehe heute,") == "und morgen auch."
assert fix_start("Auto fahren.", "de", "Ich will") == "Auto fahren."
assert fix_start("And then.", "en", "We went home") == "and then."
assert fix_start("Neuer Satz.", "de", "Fertig.") == "Neuer Satz."


# ---------------- Win32: read keys and insert text (no hooks) ----------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
SHIFTS = {0x10, 0xA0, 0xA1}  # a shortcut that contains Shift can't also mean "translate"
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.GetKeyNameTextW.argtypes = [wintypes.LONG, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
assert ctypes.sizeof(INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)

MODIFIERS = {0x11: "Strg", 0x10: "Shift", 0x12: "Alt", 0x5B: "Win"}
SKIP_VK = {0x01, 0x02, 0x04, 0x05, 0x06, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5}
EXTENDED_VK = set(range(0x21, 0x2F)) | {0x5D, 0x6F, 0x90}


def pressed(vk):
    if vk == 0x5B:  # left or right Win key
        return bool(user32.GetAsyncKeyState(0x5B) & 0x8000 or user32.GetAsyncKeyState(0x5C) & 0x8000)
    return bool(user32.GetAsyncKeyState(vk) & 0x8000)


def pressed_keys():
    return {vk for vk in range(0x08, 0xFF) if vk not in SKIP_VK and pressed(vk)}


def key_name(vk):
    if vk in MODIFIERS:
        return "Ctrl" if vk == 0x11 and CFG["ui_lang"] == "en" else MODIFIERS[vk]
    buf = ctypes.create_unicode_buffer(32)
    sc = user32.MapVirtualKeyW(vk, 0)
    user32.GetKeyNameTextW((sc << 16) | ((vk in EXTENDED_VK) << 24), buf, 32)
    return buf.value or f"Key {vk}"


def sort_keys(keys):
    order = list(MODIFIERS)
    return sorted(keys, key=lambda k: (order.index(k) if k in order else 9, k))


def hotkey_text(keys):
    return " + ".join(key_name(k) for k in sort_keys(keys))


def _send(events):
    if events:
        user32.SendInput(len(events), (INPUT * len(events))(*events), ctypes.sizeof(INPUT))


def type_text(text):
    events = []
    for n, line in enumerate(text.split("\n")):
        if n:
            events += [INPUT(1, _INPUTUNION(ki=KEYBDINPUT(vk, 0, fl, 0, 0)))
                       for vk, fl in [(0x10, 0), (0x0D, 0), (0x0D, 2), (0x10, 2)]]  # Shift+Enter
        events += _unicode_events(line)
    _send(events)


def _unicode_events(text):
    data = text.encode("utf-16-le")
    events = []
    for i in range(0, len(data), 2):
        unit = int.from_bytes(data[i:i + 2], "little")
        for flags in (0x0004, 0x0004 | 0x0002):  # KEYEVENTF_UNICODE, + KEYUP
            events.append(INPUT(1, _INPUTUNION(ki=KEYBDINPUT(0, unit, flags, 0, 0))))
    return events


def _open_clipboard():
    for _ in range(25):  # another app can block the clipboard for a moment
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


def get_clipboard():
    if not _open_clipboard():
        return None
    try:
        h = user32.GetClipboardData(13)  # CF_UNICODETEXT
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()


def set_clipboard(text):
    buf = ctypes.create_unicode_buffer(text)
    h = kernel32.GlobalAlloc(0x0002, ctypes.sizeof(buf))  # GMEM_MOVEABLE
    ctypes.memmove(kernel32.GlobalLock(h), buf, ctypes.sizeof(buf))
    kernel32.GlobalUnlock(h)
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        return bool(user32.SetClipboardData(13, h))
    finally:
        user32.CloseClipboard()


def paste_text(text):
    old = get_clipboard()
    if not set_clipboard(text.replace("\n", "\r\n")):
        return type_text(text)
    _send([INPUT(1, _INPUTUNION(ki=KEYBDINPUT(vk, 0, fl, 0, 0)))
           for vk, fl in [(0x11, 0), (0x56, 0), (0x56, 2), (0x11, 2)]])  # Ctrl+V
    time.sleep(0.3)  # the target app must paste before the old clipboard comes back
    if old is not None:
        set_clipboard(old)


def trim_memory():
    """Give unused memory back to Windows. The model lives in GPU memory;
    measured: 814 MB -> 7 MB, next dictation only ~0.05 s slower."""
    gc.collect()
    # -1 = own process; pass it as a 64-bit handle, otherwise Windows rejects it (error 6)
    ctypes.windll.psapi.EmptyWorkingSet(ctypes.c_void_p(-1))


# ---------------- Engine: hotkey, recording, Whisper ----------------
MAX_PIECE = 25 * RATE


def split_audio(audio):
    """Split long recordings at the quietest spot so each piece fits Whisper's 30 s window.
    Otherwise words tend to get lost at the 30 s boundary."""
    pieces = []
    while len(audio) > MAX_PIECE:
        start = 12 * RATE
        frames = audio[start:MAX_PIECE].reshape(-1, RATE // 10)  # 0.1 s blocks
        energy = np.convolve((frames ** 2).mean(1), np.ones(3), "same")  # smoothed: a real pause instead of a gap between syllables
        cut = start + int(np.argmin(energy)) * (RATE // 10) + RATE // 20
        pieces.append(audio[:cut])
        audio = audio[cut:]
    return pieces + [audio]


_p = split_audio(np.ones(60 * RATE, np.float32))
assert sum(map(len, _p)) == 60 * RATE and all(len(x) <= MAX_PIECE for x in _p)


def tone(freqs):
    n = int(RATE * 0.07)
    return (np.concatenate([np.sin(2 * np.pi * f * np.arange(n) / RATE) * np.hanning(n) for f in freqs]) * 0.12).astype(np.float32)


SOUND_START, SOUND_STOP = tone([660, 880]), tone([880, 660])


def beep(sound):
    try:
        sd.play(sound, RATE)
    except Exception as e:
        print("Ton-Fehler:", e)


def save_wav(path, audio):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


class Engine(QObject):
    state = Signal(str)               # loading | idle | rec | busy | error
    status = Signal(str)              # keys for T(): loading | ready | model_missing | mic_error
    result = Signal(str, str, float)  # text, language, seconds

    def __init__(self, cfg):
        super().__init__()
        self.cfg, self.model, self.mode, self.device = cfg, None, "loading", ""
        self.level, self.paused, self.recording, self.rec_start = 0.0, False, False, 0.0
        self.chunks, self.stream = [], None
        self.last = ("", None, 0.0)  # last dictation: text, window, time -> context for the next one

    def set_state(self, s):
        self.mode = s
        self.state.emit(s)

    def run(self):
        threading.Thread(target=self._main, daemon=True).start()

    def _main(self):
        self.status.emit("loading")
        if not os.path.exists(os.path.join(MODEL_DIR, "model.bin")):
            # shortcut: no auto-download; the installer puts the model in %LOCALAPPDATA%\diktat
            print("Modell fehlt in", MODEL_DIR)
            self.status.emit("model_missing")
            return self.set_state("error")
        self._load()
        self.status.emit("ready")
        self.set_state("idle")
        self._poll()

    def _load(self):
        from faster_whisper import WhisperModel
        self.model = None
        try:
            self.model = WhisperModel(MODEL_DIR, device="cuda", compute_type="float16")
            self._transcribe(np.zeros(RATE, np.float32), "")  # load CUDA errors and VAD now instead of later
            self.device = "GPU"
        except Exception as e:
            print("GPU nicht nutzbar:", e)
            self.model = WhisperModel(MODEL_DIR, device="cpu", compute_type="int8")
            self.device = "CPU"

    def _poll(self):
        was, idle_since, trimmed = False, time.time(), False
        while True:
            time.sleep(0.012)
            if self.mode != "idle":
                idle_since, trimmed = time.time(), False
            elif not trimmed and time.time() - idle_since > 10:  # give memory back after 10 s of quiet
                trim_memory()
                trimmed = True
            keys = self.cfg["hotkey"]
            now = bool(keys) and not self.paused and all(pressed(k) for k in keys)
            if self.recording and pressed(0x10) and not set(keys) & SHIFTS:
                self.shift = True
            if self.cfg["mode"] == "hold":
                if now and not was:
                    self._start()
                elif was and not now and self.recording:
                    self._finish()
            elif now and not was:
                self._finish() if self.recording else self._start()
            was = now

    def _start(self):
        self.chunks, self.shift = [], False
        self.window = user32.GetForegroundWindow()

        def cb(indata, frames, t, status):
            self.chunks.append(indata[:, 0].copy())
            self.level = min(1.0, (float(np.sqrt(np.mean(indata ** 2))) * 30) ** 0.7)

        try:
            self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32",
                                         device=self._mic_index(), callback=cb)
            self.stream.start()
        except Exception as e:
            print("Mikrofon-Fehler:", e)
            self.status.emit("mic_error")
            return self.set_state("error")
        self.recording, self.rec_start = True, time.time()
        self.set_state("rec")
        if self.cfg["sounds"]:
            beep(SOUND_START)

    def _finish(self):
        time.sleep(0.25)  # don't cut off the last syllable
        self.stream.stop()
        self.stream.close()
        if self.cfg["sounds"]:
            beep(SOUND_STOP)
        self.recording, self.level = False, 0.0
        self.set_state("busy")
        audio = np.concatenate(self.chunks) if self.chunks else np.zeros(0, np.float32)
        prev_text, prev_win, prev_t = self.last
        context = prev_text if prev_win == self.window and time.time() - prev_t < 120 else ""
        text, lang = "", ""
        if len(audio) >= RATE * 0.3:
            try:  # keep the last recording: helps when words go missing
                save_wav(os.path.join(APPDIR, "last.wav"), audio)
            except OSError:
                pass
            mode = self.cfg["translate"]
            translate = mode == "always" or (mode == "shift" and self.shift)
            try:
                text, lang = self._transcribe(audio, "" if translate else context, translate)
            except RuntimeError as e:  # GPU reset by the driver (e.g. a game crashed it): reload once, retry
                print("GPU-Fehler, lade neu:", e)
                self.status.emit("loading")
                self._load()
                self.status.emit("ready")
                text, lang = self._transcribe(audio, "" if translate else context, translate)
            if self.cfg["fillers"]:
                text = clean_text(text, lang)
            text = fix_start(text, lang, context)
        listed = format_list(text) if self.cfg["lists"] else text
        out = apply_style(apply_replacements(listed, self.cfg["replace"]), self.cfg["style"])
        t0 = time.time()  # insert only once the keys are released, otherwise text turns into Ctrl+letter
        while any(pressed(k) for k in self.cfg["hotkey"]) and time.time() - t0 < 5:
            time.sleep(0.01)
        if out:
            (type_text if self.cfg["insert"] == "type" else paste_text)(out + " ")
            self.last = (text, self.window, time.time())
            self.result.emit(out, lang, len(audio) / RATE)
        self.set_state("idle")

    def _transcribe(self, audio, context, translate=False):
        texts, lang = [], ""
        for piece in split_audio(audio):
            text, lang = self._transcribe_piece(piece, context, translate)
            if text:
                texts.append(fix_start(text, lang, context) if texts else text)
                context = text
        return " ".join(texts), lang

    def _transcribe_piece(self, audio, context, translate=False):
        lang, allowed = self.cfg["language"] or None, self.cfg["languages"]
        if not lang and allowed:  # only choose between "my languages"
            _, _, probs = self.model.detect_language(audio)
            p = dict(probs)
            lang = max(allowed, key=lambda l: p.get(l, 0.0))
        # Whisper only translates into English; the prompt then has to be English too
        prompt = context[-300:] if context else STYLE_PROMPT.get("en" if translate else lang)
        # VAD a bit more generous (quiet/fast words stay in); don't drop segments as "silence",
        # because the VAD already removed silence
        segs, info = self.model.transcribe(audio, language=lang, task="translate" if translate else "transcribe",
                                           beam_size=5, vad_filter=True,
                                           vad_parameters=dict(threshold=0.35, speech_pad_ms=500),
                                           no_speech_threshold=None,
                                           condition_on_previous_text=False, initial_prompt=prompt,
                                           hotwords=", ".join(self.cfg["words"]) or None)
        return " ".join(s.text.strip() for s in segs).strip(), "en" if translate else info.language

    def _mic_index(self):
        for i, d in enumerate(sd.query_devices()):
            if d["name"] == self.cfg["mic"] and d["max_input_channels"] > 0 and d["hostapi"] == 0:
                return i
        return None


def input_devices():
    return [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0 and d["hostapi"] == 0
            and "Microsoft Sound Mapper" not in d["name"]]


# ---------------- Graphics ----------------
def gradient(x0, y0, x1, y1, stops=None):
    stops = stops or (TH()["a1"], TH()["a2"], TH()["a3"])
    g = QLinearGradient(x0, y0, x1, y1)
    for i, c in enumerate(stops):
        g.setColorAt(i / (len(stops) - 1), QColor(c))
    return g


def app_icon(size=256, th=None):
    """Logo: a sound wave on the left turns into lines of text on the right – speech to text."""
    th = th or THEMES["aurora"]
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 256
    p.setPen(Qt.NoPen)
    p.setBrush(gradient(0, 0, size, size, (th["a1"], th["a2"], th["a3"])))
    p.drawRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 64 * s, 64 * s)
    shine = QLinearGradient(0, 0, 0, size)
    shine.setColorAt(0, QColor(255, 255, 255, 70))
    shine.setColorAt(0.5, QColor(255, 255, 255, 0))
    p.setBrush(shine)
    p.drawRoundedRect(QRectF(8 * s, 8 * s, 240 * s, 240 * s), 64 * s, 64 * s)
    p.setBrush(QColor(255, 255, 255))
    for x, h in [(52, 56), (82, 112), (112, 80)]:  # wave
        p.drawRoundedRect(QRectF(x * s, (128 - h / 2) * s, 20 * s, h * s), 10 * s, 10 * s)
    p.setBrush(QColor(255, 255, 255, 235))
    for y, w in [(92, 70), (128, 54), (164, 36)]:  # text lines
        p.drawRoundedRect(QRectF(146 * s, (y - 10) * s, w * s, 20 * s), 10 * s, 10 * s)
    p.end()
    return pm


class PillState:
    """State and drawing of the pill – shared by the overlay and the previews."""
    SIZES = {
        "wave": {"idle": (48, 10), "hover": (96, 26), "loading": (96, 26), "busy": (96, 30), "rec": (150, 40), "error": (96, 26)},
        "line": {"idle": (64, 6), "hover": (110, 20), "loading": (110, 22), "busy": (120, 22), "rec": (190, 34), "error": (110, 22)},
        "orb": {"idle": (14, 14), "hover": (30, 30), "loading": (34, 34), "busy": (36, 36), "rec": (56, 56), "error": (30, 30)},
        "neon": {"idle": (44, 6), "hover": (90, 18), "loading": (90, 20), "busy": (100, 22), "rec": (180, 48), "error": (90, 20)},
        "rec": {"idle": (48, 10), "hover": (112, 28), "loading": (112, 30), "busy": (112, 30), "rec": (138, 36), "error": (112, 30)},
    }

    def __init__(self):
        self.w, self.h, self.t, self.glow = 48.0, 10.0, 0.0, 0.0
        self.vw = self.vh = self.acc = 0.0
        self.levels = [0.0] * 17
        self.mode, self.rec_secs = "idle", 0.0

    def step(self, mode, level, hover, style, rec_secs=0.0, dt=0.016):
        self.mode, self.rec_secs = mode, rec_secs
        sizes = self.SIZES.get(style, self.SIZES["wave"])
        tw, th = sizes.get("hover" if mode == "idle" and hover else mode, sizes["idle"])
        # spring instead of linear easing: slight overshoot like the Dynamic Island
        for _ in range(max(1, int(dt / 0.009 + 0.999))):
            h = dt / max(1, int(dt / 0.009 + 0.999))
            self.vw += ((tw - self.w) * 300 - self.vw * 24) * h
            self.vh += ((th - self.h) * 300 - self.vh * 26) * h
            self.w, self.h = max(4.0, self.w + self.vw * h), max(4.0, self.h + self.vh * h)
        self.glow += ((1.0 if mode == "rec" else 0.0) - self.glow) * (1 - math.exp(-dt * 7.5))
        self.t += dt
        self.acc = min(self.acc + dt, 0.1)
        while self.acc >= 1 / 60:  # level history at a fixed rate, no matter how fast we draw
            self.acc -= 1 / 60
            self.levels = self.levels[1:] + [level] if mode == "rec" else [v * 0.85 for v in self.levels]

    def paint(self, p, cx, cy, style, th):
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(cx - self.w / 2, cy - self.h / 2, self.w, self.h)
        c, mode, t = r.center(), self.mode, self.t
        a1, a2, a3 = QColor(th["a1"]), QColor(th["a2"]), QColor(th["a3"])
        grad = gradient(r.left(), 0, r.right(), 0, (th["a1"], th["a2"], th["a3"]))
        p.setPen(Qt.NoPen)
        if self.glow > 0.02 and style != "line":  # soft colour glow
            for i in range(10, 0, -1):
                g = r.adjusted(-i * 2.2, -i * 2.2, i * 2.2, i * 2.2)
                col = QColor(a1 if i % 2 else a3)
                col.setAlpha(int((14 if style == "neon" else 9) * self.glow * (1 + 0.3 * math.sin(t * 3))))
                p.setBrush(col)
                p.drawRoundedRect(g, g.height() / 2, g.height() / 2)
        body = QColor(th["pill"])
        body.setAlpha(242)
        if mode == "error":
            body = QColor(120, 24, 36, 240)
        if not (style == "neon" and mode == "rec"):
            p.setBrush(body)
            p.setPen(QPen(grad, 1.3) if self.glow > 0.3 else QColor(255, 255, 255, 34))
            p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setPen(Qt.NoPen)
        busy = mode in ("busy", "loading")
        level = sum(self.levels[-5:]) / 5

        if style == "orb":
            rad = r.height() / 2
            if mode == "rec":
                rg = QRadialGradient(c, rad)
                rg.setColorAt(0, a3)
                rg.setColorAt(0.6, a2)
                rg.setColorAt(1, a1)
                p.setBrush(rg)
                p.drawEllipse(c, rad * (0.45 + 0.4 * level), rad * (0.45 + 0.4 * level))
                p.setPen(QPen(grad, 2))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, rad * (0.75 + 0.15 * math.sin(t * 4)), rad * (0.75 + 0.15 * math.sin(t * 4)))
            elif busy and rad > 10:
                p.setPen(QPen(grad, 2.5, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(QRectF(c.x() - rad + 6, c.y() - rad + 6, 2 * rad - 12, 2 * rad - 12), int(-t * 360 * 16) % 5760, 100 * 16)
            else:
                p.setBrush(grad)
                p.drawEllipse(c, max(2.5, rad * 0.35), max(2.5, rad * 0.35))
            return

        if style == "line":
            if mode == "rec" or busy:
                path = QPainterPath()
                n = 80
                for i in range(n + 1):
                    x = r.left() + 14 + (r.width() - 28) * i / n
                    env = math.sin(math.pi * i / n)
                    amp = (r.height() / 2 - 5) * (level if mode == "rec" else 0.25)
                    y = c.y() + env * amp * math.sin(i * 0.35 - t * 9) * (0.7 + 0.3 * math.sin(i * 0.11 + t * 2))
                    path.lineTo(x, y) if i else path.moveTo(x, y)
                p.setPen(QPen(grad, 2, Qt.SolidLine, Qt.RoundCap))
                p.drawPath(path)
            elif r.height() > 12:
                p.setPen(QPen(grad, 1.6, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(r.left() + 16, c.y()), QPointF(r.right() - 16, c.y()))
            return

        if style == "rec":
            if mode == "rec":
                red = QColor("#ef4444")
                red.setAlpha(int(160 + 95 * abs(math.sin(t * 3))))
                p.setBrush(red)
                p.drawEllipse(QPointF(r.left() + 17, c.y()), 5, 5)
                p.setPen(QColor(255, 255, 255, 235))
                f = QFont("Segoe UI Variable Text", 9)
                f.setBold(True)
                p.setFont(f)
                secs = int(self.rec_secs)
                p.drawText(QRectF(r.left() + 28, r.top(), 40, r.height()), Qt.AlignVCenter, f"{secs // 60}:{secs % 60:02d}")
                p.setPen(Qt.NoPen)
                p.setBrush(grad)
                for i, lv in enumerate(self.levels[-8:]):
                    bh = 3 + lv * (r.height() - 14)
                    x = r.right() - 60 + i * 6
                    p.drawRoundedRect(QRectF(x, c.y() - bh / 2, 3, bh), 1.5, 1.5)
                return

        if mode == "rec" and r.height() > 24:  # wave + neon: bars
            n = len(self.levels)
            gap = 9.0 if style == "neon" else 6.6
            for i, lv in enumerate(self.levels):
                bh = 4 + lv * (r.height() - 14) * (0.55 + 0.45 * abs(math.sin(t * 7 + i)))
                x = c.x() + (i - (n - 1) / 2) * gap
                if style == "neon":
                    col = QColor(a1 if i < n / 3 else a2 if i < 2 * n / 3 else a3)
                    col.setAlpha(60)
                    p.setBrush(col)
                    p.drawRoundedRect(QRectF(x - 4, c.y() - bh / 2 - 3, 8, bh + 6), 4, 4)
                    p.setBrush(QColor(255, 255, 255, 240))
                    p.drawRoundedRect(QRectF(x - 1.5, c.y() - bh / 2, 3, bh), 1.5, 1.5)
                else:
                    p.setBrush(gradient(c.x() - n * gap / 2, 0, c.x() + n * gap / 2, 0, (th["a1"], th["a2"], th["a3"])))
                    p.drawRoundedRect(QRectF(x - 1.7, c.y() - bh / 2, 3.4, bh), 1.7, 1.7)
        elif r.height() > 16:
            for i in range(7):
                a = 120
                if busy:
                    a = int(110 + 145 * max(0.0, math.sin(t * 6 - i * 0.7)))
                col = QColor([a1, a1, a2, a2, a3, a3, a3][i]) if busy else QColor("white")
                col.setAlpha(a)
                p.setBrush(col)
                p.drawEllipse(QPointF(c.x() + (i - 3) * 8, c.y()), 1.9, 1.9)


def no_activate(widget):
    hwnd = int(widget.winId())
    ex = user32.GetWindowLongPtrW(hwnd, -20)
    user32.SetWindowLongPtrW(hwnd, -20, ex | 0x08000000 | 0x80)  # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW


class Pill(QWidget):
    W, H = 360, 130

    def __init__(self, engine, cfg, on_click):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.engine, self.cfg, self.on_click = engine, cfg, on_click
        self.hover, self.st, self.pos_, self.opacity = False, PillState(), None, None
        self.resize(self.W, self.H)
        self.clock, self.last = QElapsedTimer(), 0.0
        self.clock.start()
        self.timer = QTimer(self, timeout=self.tick, timerType=Qt.PreciseTimer)
        self.timer.start(8)

    def showEvent(self, e):
        no_activate(self)

    def place(self):
        geo = QGuiApplication.primaryScreen().availableGeometry()
        y = geo.top() - 10 if self.cfg["pill_pos"] == "top" else geo.bottom() - self.H + 10
        self.move(geo.center().x() - self.W // 2, y)
        self.pos_ = self.cfg["pill_pos"]

    def tick(self):
        mode = self.engine.mode
        if self.pos_ != self.cfg["pill_pos"]:
            self.place()
        if self.opacity != self.cfg["pill_opacity"]:
            self.opacity = self.cfg["pill_opacity"]
            self.setWindowOpacity(self.opacity / 100)
        visible = self.cfg["show"] != "glow" and (self.cfg["always_show"] or mode != "idle" or self.hover)
        if visible != self.isVisible():
            self.setVisible(visible)
        now = self.clock.elapsed() / 1000
        dt, self.last = min(0.05, now - self.last), now
        self.st.step(mode, self.engine.level, self.hover, self.cfg["pill_style"],
                     time.time() - self.engine.rec_start if mode == "rec" else 0.0, dt)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        # anchor the pill to the screen edge: bottom -> bottom edge fixed, top -> top edge fixed
        s = PILL_SCALE.get(self.cfg["pill_size"], 1.0)
        h = self.st.h * s
        p.translate(self.W / 2, 32 + h / 2 if self.cfg["pill_pos"] == "top" else self.H - 32 - h / 2)
        p.scale(s, s)
        self.st.paint(p, 0, 0, self.cfg["pill_style"], TH())

    def enterEvent(self, e):
        self.hover = True

    def leaveEvent(self, e):
        self.hover = False

    def body_rect(self):
        """Where the pill currently sits on screen (global coordinates)."""
        s = PILL_SCALE.get(self.cfg["pill_size"], 1.0)
        w, h = self.st.w * s, self.st.h * s
        cy = 32 + h / 2 if self.cfg["pill_pos"] == "top" else self.H - 32 - h / 2
        g = self.geometry()
        return QRect(int(g.x() + self.W / 2 - w / 2), int(g.y() + cy - h / 2), int(w), int(h))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.on_click(self.body_rect())


GLOW_COLORS = {"rainbow": ("#ff9f0a", "#ff3b8d", "#b45cff", "#3d7bff", "#2fd3ff"),
               "sunset": ("#ff5e62", "#ff9966", "#ff3b8d", "#b45cff"),
               "fire": ("#ff3d00", "#ff9100", "#ffd60a", "#ff5e3a"),
               "gold": ("#ffb300", "#ffe082", "#ff8f00", "#fff3c4"),
               "candy": ("#ff8fd8", "#c9a7ff", "#8ff0ff", "#ffd6a5"),
               "pink": ("#ff4fa3", "#ff8fc7", "#ffc2e2", "#ff2d87"),
               "galaxy": ("#7c3aed", "#c026d3", "#4f46e5", "#a78bfa"),
               "neon": ("#ff00e5", "#00f0ff", "#7cff4f", "#00f0ff"),
               "aurora": ("#22d3a0", "#2fd3ff", "#8b5cf6", "#34d399"),
               "ocean": ("#0052d4", "#4364f7", "#2fd3ff", "#00c6ab"),
               "ice": ("#3d7bff", "#2fd3ff", "#e0f7ff", "#7c9cff"),
               "mint": ("#00e676", "#b2ff59", "#1de9b6", "#69f0ae"),
               "red": ("#ff1744", "#ff5252", "#b71c1c", "#ff8a80"),
               "white": ("#ffffff", "#c8d0e0", "#ffffff", "#9aa4b8")}
GLOW_WIDTH = {"soft": 4.5, "normal": 7.5, "strong": 11.0}  # width of the edge in pixels / ScreenGlow.S


class ScreenGlow(QWidget):
    """Glowing screen edge while dictating: a light wave out of the pill, then a soft colour edge
    that breathes with your voice. Computed at low resolution with numpy and smoothly upscaled."""
    S = 6  # render resolution = screen / S

    def __init__(self, engine, cfg):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.engine, self.cfg = engine, cfg
        self.env, self.lv, self.wave_t, self.prev, self.img, self.geo = 0.0, 0.0, None, "idle", None, None
        self.clock = QElapsedTimer()
        self.clock.start()
        self.last = 0.0
        self.timer = QTimer(self, timeout=self.tick, timerType=Qt.PreciseTimer)
        self.timer.start(8)

    def showEvent(self, e):
        hwnd = int(self.winId())
        ex = user32.GetWindowLongPtrW(hwnd, -20)
        user32.SetWindowLongPtrW(hwnd, -20, ex | 0x08000000 | 0x80 | 0x20)  # no focus, no taskbar entry, click-through

    def setup(self):
        geo = QGuiApplication.primaryScreen().geometry()
        self.geo = geo
        self.setGeometry(geo)
        w, h = max(8, geo.width() // self.S), max(8, geo.height() // self.S)
        y, x = np.mgrid[0:h, 0:w].astype(np.float32)
        x, y = x + 0.5, y + 0.5
        k = 5.0  # soft minimum of the four edge distances: round corners instead of hard diagonals
        self.d = (-k * np.log(np.exp(-x / k) + np.exp(-(w - x) / k) + np.exp(-y / k) + np.exp(-(h - y) / k)) + k * 0.6).astype(np.float32)
        cx, cy = w / 2, h / 2
        self.ang = (np.arctan2(y - cy, (x - cx) * h / w) / (2 * np.pi) + 0.5).astype(np.float32)  # 0..1 all the way round
        py = h - 6 if self.cfg["pill_pos"] == "bottom" else 6
        self.rr = (np.hypot(x - cx, y - py) / np.hypot(w, h)).astype(np.float32)  # distance to the pill
        self.buf = np.zeros((h, w, 4), np.uint8)
        self.pill_pos = self.cfg["pill_pos"]

    def colors(self):
        style = self.cfg["glow"]
        hexes = (TH()["a1"], TH()["a2"], TH()["a3"]) if style == "accent" else GLOW_COLORS.get(style, GLOW_COLORS["rainbow"])
        return np.array([QColor(c).getRgb()[:3] for c in hexes], np.float32) / 255

    def tick(self):
        now = self.clock.elapsed() / 1000
        dt, self.last = min(0.05, now - self.last), now
        mode = self.engine.mode
        on = self.cfg["show"] != "pill"
        target = (1.0 if mode == "rec" else 0.4 if mode == "busy" else 0.0) if on else 0.0
        if mode == "rec" and self.prev != "rec" and self.cfg["glow_wave"]:
            self.wave_t = now
        self.prev = mode
        self.env += (target - self.env) * (1 - math.exp(-dt * (9 if target > self.env else 5)))
        if self.env < 0.004 and target == 0:
            if self.isVisible():
                self.hide()
                self.img = None
                self.timer.setInterval(30)
            return
        if not self.isVisible():
            if self.geo != QGuiApplication.primaryScreen().geometry() or self.pill_pos != self.cfg["pill_pos"]:
                self.setup()
            self.timer.setInterval(10)
            self.render(now)
            self.show()
        self.lv += (self.engine.level - self.lv) * (1 - math.exp(-dt * 14))
        self.render(now)
        self.update()

    @staticmethod
    def palette(cols, ph):
        """Phase 0..1 -> colour, interpolated in a ring between the palette colours."""
        n = len(cols)
        f = ph * n
        i0 = f.astype(np.int32) % n
        fr = (f - np.floor(f))[..., None]
        return cols[i0] * (1 - fr) + cols[(i0 + 1) % n] * fr

    def render(self, t):
        cols = self.colors()
        width = GLOW_WIDTH.get(self.cfg["glow_strength"], 8.0) * (0.85 + 0.75 * self.lv) * (1 + 0.05 * math.sin(t * 2.1))
        a = np.minimum(1, np.exp(-self.d / np.float32(width)) * 1.05 + np.exp(-self.d) * 0.3)  # glow + bright edge
        ph = (self.ang + np.float32(t * 0.09) + 0.04 * np.sin(np.float32(t * 0.8) + self.ang * np.float32(12.566))) % 1.0
        rgb = self.palette(cols, ph)
        if self.wave_t is not None:  # light wave: out of the pill across the screen, then back to the edge
            k = (t - self.wave_t) / 0.75
            if k >= 1:
                self.wave_t = None
            else:
                front = 0.15 + 1.25 * (1 - (1 - k) ** 2.2)
                fade = (1 - k) ** 1.6
                # warm light floods the screen, the bright front runs ahead
                wave = (np.clip((front - self.rr) / 0.5, 0, 1) * 0.38 + np.exp(-((self.rr - front) / 0.16) ** 2) * 0.55) * fade
                edge = a * min(1.0, k * 2.0)
                a = 1 - (1 - edge) * (1 - wave)
                mix = wave / np.maximum(a, 1e-3)
                warm = self.palette(cols, (self.rr * 0.35 + np.float32(t * 0.25)) % 1.0)
                rgb = rgb + (warm - rgb) * mix[..., None]  # mix colours, not phases: otherwise a seam at 0/1
        a = np.clip(a * self.env, 0, 1)
        out = self.buf
        prem = rgb * (a[..., None] * 255)
        out[..., 0], out[..., 1], out[..., 2] = prem[..., 2], prem[..., 1], prem[..., 0]  # BGRA, premultiplied
        out[..., 3] = (a * 255).astype(np.uint8)
        h, w = out.shape[:2]
        self.img = QImage(out.data, w, h, w * 4, QImage.Format_ARGB32_Premultiplied)

    def paintEvent(self, e):
        if self.img is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawImage(self.rect(), self.img)


def _smooth(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


class Morph(QWidget):
    """Genie effect: the window gets sucked into the pill as if through a funnel (and comes back out the same way).
    The image is cut into thin horizontal strips; each strip gets its own width.
    Own clock instead of a Qt animation (those run at a fixed 60 fps): we draw as often as the screen can."""
    STRIP, DURATION = 2.0, 520

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.k, self.img, self.busy, self.done = 0.0, None, False, None
        self.clock = QElapsedTimer()
        self.timer = QTimer(self, interval=3, timeout=self._tick)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.ease = QEasingCurve(QEasingCurve.InOutSine)

    def showEvent(self, e):
        no_activate(self)

    def warm_up(self):
        """Show once invisibly: otherwise the very first show of a big transparent window stutters."""
        self.setGeometry(-6000, -6000, 1400, 1100)
        self.show()
        QTimer.singleShot(80, self.hide)

    def running(self):
        return self.busy

    def run(self, img, small, big, opening, ready, done):
        """img: image of the window (real pixels, dpr 1); small: pill; big: visible window (global).
        ready: runs once the image lies exactly over the window; done: at the end."""
        self.busy = True
        bound = small.united(big).adjusted(-4, -4, 4, 4)
        self.setGeometry(bound)
        o = QPointF(bound.topLeft())
        self.win, self.pill = QRectF(big).translated(-o), QRectF(small).translated(-o)
        self.flip = self.pill.center().y() < self.win.center().y()  # pill at the top: mirror everything
        if self.flip:
            hgt = bound.height()
            mirror = lambda r: QRectF(r.x(), hgt - r.bottom(), r.width(), r.height())
            self.win, self.pill = mirror(self.win), mirror(self.pill)
            img = QPixmap.fromImage(img.toImage().mirrored(False, True))
        self.img, self.opening, self.done = img, opening, done
        self.k = 1.0 if opening else 0.0
        self.show()
        self.repaint()

        def start():  # only once the image is surely on screen: hide the real window, start the clock
            if ready:
                ready()
            self.clock.start()
            self.timer.start()

        QTimer.singleShot(20, start)

    def _tick(self):
        v = min(1.0, self.clock.elapsed() / self.DURATION)
        e = self.ease.valueForProgress(v)
        self.k = 1.0 - e if self.opening else e
        self.repaint()
        if v >= 1.0:
            self.timer.stop()
            if self.done:
                self.done()  # show the real window while the image still covers it
            QTimer.singleShot(90, self._end)

    def _end(self):
        self.hide()
        self.img, self.busy = None, False

    def paintEvent(self, e):
        if self.img is None:
            return
        k, W, P, img = self.k, self.win, self.pill, self.img
        lerp = lambda x, y, t: x + (y - x) * t
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        if self.flip:
            p.translate(0, self.height())
            p.scale(1, -1)
        if k <= 0.0005:  # rest position: image exactly like the window
            p.drawPixmap(W, img, QRectF(img.rect()))
            return
        p.setOpacity(1.0 - _smooth((k - 0.82) / 0.18))  # fade into the pill at the very end
        funnel = _smooth(k / 0.45)                       # 1. the funnel forms
        top = lerp(W.top(), P.top(), _smooth((k - 0.22) / 0.78))     # 2. the top edge is pulled along
        bot = lerp(W.bottom(), P.bottom(), _smooth((k - 0.05) / 0.6))  # the bottom edge dives in first
        span = max(1.0, P.center().y() - W.top())
        iw, ih = img.width(), img.height()
        y = top
        while y < bot - 0.01:
            h = min(self.STRIP, bot - y)
            f = funnel * _smooth((y + h / 2 - W.top()) / span)
            left, right = lerp(W.left(), P.left(), f), lerp(W.right(), P.right(), f)
            v0, v1 = (y - top) / (bot - top) * ih, (y + h - top) / (bot - top) * ih
            p.drawPixmap(QRectF(left, y, right - left, h + 0.5), img, QRectF(0, v0, iw, v1 - v0))
            y += h


# ---------------- App window ----------------
def build_qss(t):
    def A(key, alpha):
        c = QColor(t[key])
        return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"

    chip = "rgba(255,255,255,0.08)" if t["dark"] else "rgba(0,0,0,0.05)"
    chipb = "rgba(255,255,255,0.16)" if t["dark"] else "rgba(0,0,0,0.10)"
    return f"""
* {{ font-family: 'Segoe UI Variable Text', 'Segoe UI'; color: {t['text']}; font-size: 13px; }}
#root {{ background: {t['bg']}; }}
#sidebar {{ background: {t['side']}; border-right: 1px solid {t['border']}; }}
#brand {{ font-family: 'Bahnschrift SemiBold', 'Bahnschrift'; font-size: 22px; }}
#brandsub, #statlabel, #rowdesc, #sub, #tiptext, #statusdot {{ color: {t['muted']}; }}
#brandsub {{ font-size: 11px; }}
#nav {{ text-align: left; padding: 10px 14px; border: none; border-radius: 10px; background: transparent;
        color: {t['muted']}; font-size: 13px; font-weight: 600; }}
#nav:hover {{ background: {t['input']}; color: {t['text']}; }}
#nav:checked {{ background: {A('a1', 0x22)}; color: {t['text']}; }}
#tip {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 12px; }}
#tiptext {{ font-size: 12px; }}
#statusdot {{ font-size: 12px; }}
#h1 {{ font-family: 'Bahnschrift SemiBold', 'Bahnschrift'; font-size: 32px; }}
#transcript {{ font-family: 'Segoe UI Variable Display'; font-size: 23px; font-weight: 400; }}
#transcript_empty {{ font-family: 'Segoe UI Variable Display'; font-size: 19px; color: {t['muted']}; }}
#toast {{ background: {t['text']}; color: {t['bg']}; border-radius: 10px; padding: 9px 18px; font-weight: 600; }}
QPushButton#link {{ background: transparent; border: none; padding: 0 0 0 12px; color: {t['a1']}; }}
QPushButton#link:hover {{ text-decoration: underline; }}
#sub {{ font-size: 13px; }}
#section {{ font-family: 'Bahnschrift SemiBold', 'Bahnschrift'; font-size: 16px; }}
#group, #card {{ background: {t['card']}; border: 1px solid {t['border']}; border-radius: 16px; }}
#card:hover {{ border-color: {A('a1', 0x66)}; }}
#statnum {{ font-family: 'Bahnschrift SemiBold', 'Bahnschrift'; font-size: 38px; }}
#statlabel {{ font-size: 12px; }}
#rowtitle {{ font-size: 14px; font-weight: 600; }}
#rowdesc {{ font-size: 12px; }}
#sep {{ background: {t['border']}; max-height: 1px; min-height: 1px; }}
#keycap {{ background: {t['input']}; border: 1px solid {t['border']}; border-bottom: 3px solid {t['border']};
           border-radius: 8px; padding: 4px 11px; font-weight: 700; font-size: 12px; }}
#chip {{ background: {chip}; border: 1px solid {chipb}; border-radius: 11px; padding: 3px 10px; font-size: 12px; }}
QPushButton {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 10px; padding: 7px 16px; font-weight: 600; }}
QPushButton:hover {{ border-color: {A('a1', 0x88)}; }}
QPushButton#primary {{ background: {t['a1']}; border: none;
                       color: {'#ffffff' if t['a1'] != '#ffffff' else '#000000'}; }}
#seg {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 11px; }}
#seg QPushButton {{ background: transparent; border: none; border-radius: 8px; padding: 6px 15px; color: {t['muted']}; }}
#seg QPushButton:checked {{ background: {A('a1', 0x38)}; color: {t['text']}; }}
#langchip {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 16px; padding: 7px 14px; color: {t['muted']}; }}
#langchip:checked {{ background: {A('a1', 0x30)}; border-color: {t['a1']}; color: {t['text']}; }}
QComboBox, QLineEdit {{ background: {t['input']}; border: 1px solid {t['border']}; border-radius: 10px; padding: 7px 12px; min-width: 220px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {t['a1']}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: {t['input']}; border: 1px solid {t['border']}; selection-background-color: {A('a1', 0x44)}; outline: 0; padding: 4px; }}
QListWidget, QScrollArea {{ background: transparent; border: none; outline: 0; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QListWidget#history::item {{ background: transparent; border: none; border-bottom: 1px solid {t['border']}; padding: 14px 6px; }}
QListWidget#history::item:hover {{ background: {A('a1', 0x12)}; }}
QListWidget#words::item {{ background: {A('a1', 0x22)}; border: 1px solid {A('a1', 0x66)}; border-radius: 14px; padding: 6px 14px; margin: 4px; color: {t['text']}; }}
QListWidget#words::item:hover {{ border-color: {t['a2']}; color: {t['a2']}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; }}
QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
#empty {{ color: {t['muted']}; font-size: 14px; }}
QMenu {{ background: {t['card']}; border: 1px solid {t['border']}; padding: 5px; border-radius: 10px; }}
QMenu::item {{ padding: 7px 22px; border-radius: 7px; }}
QMenu::item:selected {{ background: {A('a1', 0x44)}; }}
"""


class Combo(QComboBox):
    def wheelEvent(self, e):
        e.ignore()  # mouse wheel scrolls the page instead of silently changing the selection


class Switch(QAbstractButton):
    def __init__(self, checked):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(46, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.pos_ = 1.0 if checked else 0.0
        self.anim = QTimer(self, interval=16, timeout=self._step)
        self.toggled.connect(lambda _: self.anim.start())

    def _step(self):
        target = 1.0 if self.isChecked() else 0.0
        self.pos_ += (target - self.pos_) * 0.3
        if abs(target - self.pos_) < 0.01:
            self.pos_ = target
            self.anim.stop()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(TH()["border"]))
        p.drawRoundedRect(QRectF(0, 0, 46, 26), 13, 13)
        if self.pos_ > 0:
            p.setOpacity(self.pos_)
            p.setBrush(gradient(0, 0, 46, 0, (TH()["a1"], TH()["a3"])))
            p.drawRoundedRect(QRectF(0, 0, 46, 26), 13, 13)
            p.setOpacity(1)
        p.setBrush(QColor("white") if TH()["dark"] or self.pos_ > 0.5 else QColor("#ffffff"))
        p.drawEllipse(QPointF(13 + 20 * self.pos_, 13), 9, 9)


class Stage(QWidget):
    """Heart of the home page: a voice wave growing out from the centre. Newest volume in the middle."""
    HALF = 36

    def __init__(self, engine):
        super().__init__()
        self.engine, self.t, self.glow = engine, 0.0, 0.0
        self.levels = [0.0] * (self.HALF + 1)
        self.setMinimumHeight(230)
        self.timer = QTimer(self, interval=16, timeout=self._tick)

    def showEvent(self, e):
        self.timer.start()

    def hideEvent(self, e):
        self.timer.stop()

    def _tick(self):
        self.t += 0.016
        mode = self.engine.mode
        if mode == "rec":
            self.levels = self.levels[1:] + [self.engine.level]
        else:
            self.levels = [v * 0.9 for v in self.levels]
        target = 1.0 if mode == "rec" else 0.4 if mode in ("busy", "loading") else 0.0
        self.glow += (target - self.glow) * 0.08
        self.update()

    def paintEvent(self, e):
        th = TH()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        if self.glow > 0.01:  # elliptical glow, fading softly to every edge
            col = QColor(th["a1"])
            g = QRadialGradient(0, 0, h / 2)
            col.setAlpha(int((70 if th["dark"] else 40) * self.glow))
            g.setColorAt(0, col)
            col.setAlpha(0)
            g.setColorAt(1, col)
            p.save()
            p.translate(cx, cy)
            p.scale(min(w / h, 3.0), 1)
            p.fillRect(QRectF(-h / 2, -h / 2, h, h), g)
            p.restore()
        n = self.HALF * 2 + 1
        span = min(w - 40, 700)
        gap = span / n
        bw = max(2.0, gap * 0.46)
        x0 = cx - span / 2
        p.setPen(Qt.NoPen)
        p.setBrush(gradient(x0, 0, x0 + span, 0, (th["a1"], th["a2"], th["a3"])))
        busy = self.engine.mode in ("busy", "loading")
        for i in range(n):
            d = abs(i - self.HALF)
            u = d / self.HALF
            lv = self.levels[self.HALF - d]
            env = math.cos(u * math.pi / 2) ** 1.2
            amp = 2 + 2.5 * (0.5 + 0.5 * math.sin(self.t * 1.4 - u * 6))
            if busy:
                amp += 16 * env * max(0.0, math.sin(self.t * 5 - u * 9))
            amp += lv * h * 0.44 * env * (0.75 + 0.25 * math.sin(self.t * 11 + i))
            p.setOpacity(min(1.0, 0.35 + 0.65 * env * (1 if busy else min(1.0, 0.3 + lv * 4))))
            p.drawRoundedRect(QRectF(x0 + i * gap + (gap - bw) / 2, cy - amp, bw, 2 * amp), bw / 2, bw / 2)


class WeekChart(QWidget):
    """Words per day for the last 7 days; today in the accent colour."""

    def __init__(self):
        super().__init__()
        self.data = []
        self.setFixedSize(300, 116)

    def set_data(self, data):
        self.data = data
        self.update()

    def paintEvent(self, e):
        th = TH()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor(th["muted"]))
        p.setFont(QFont("Segoe UI Variable Text", 9))
        p.drawText(QRectF(0, 0, self.width(), 18), Qt.AlignLeft | Qt.AlignVCenter, T("week"))
        if not self.data:
            return
        top = max(1, max(v for _, v in self.data))
        bw = self.width() / len(self.data)
        for i, (label, v) in enumerate(self.data):
            today = i == len(self.data) - 1
            bh = 4 + (v / top) * 62
            r = QRectF(i * bw + bw * 0.22, 92 - bh, bw * 0.56, bh)
            p.setPen(Qt.NoPen)
            p.setBrush(gradient(0, r.bottom(), 0, r.top(), (th["a1"], th["a2"])) if today else QColor(th["border"]))
            p.drawRoundedRect(r, 4, 4)
            p.setPen(QColor(th["text"] if today else th["muted"]))
            p.drawText(QRectF(i * bw, 96, bw, 18), Qt.AlignCenter, label)


class HistoryDelegate(QStyledItemDelegate):
    """History entry: text large, time and language muted below, hairline as divider."""
    PAD = 14

    def paint(self, p, opt, idx):
        meta = idx.data(Qt.UserRole + 1)
        if meta is None:  # day heading
            return super().paint(p, opt, idx)
        th, r = TH(), QRectF(opt.rect).adjusted(6, self.PAD, -6, -self.PAD)
        p.save()
        if opt.state & QStyle.State_MouseOver:
            hover = QColor(th["a1"])
            hover.setAlpha(22)
            p.fillRect(opt.rect, hover)
        p.setPen(QColor(th["border"]))
        p.drawLine(opt.rect.bottomLeft(), opt.rect.bottomRight())
        p.setFont(opt.font)
        p.setPen(QColor(th["text"]))
        used = p.boundingRect(r, Qt.TextWordWrap, idx.data(Qt.UserRole))
        p.drawText(r, Qt.TextWordWrap, idx.data(Qt.UserRole))
        small = QFont(opt.font)
        small.setPointSizeF(opt.font.pointSizeF() * 0.88)
        p.setFont(small)
        p.setPen(QColor(th["muted"]))
        p.drawText(QRectF(r.left(), used.bottom() + 5, r.width(), 20), Qt.AlignLeft | Qt.AlignTop, meta)
        p.restore()

    def sizeHint(self, opt, idx):
        if idx.data(Qt.UserRole + 1) is None:
            return super().sizeHint(opt, idx)
        w = opt.widget.viewport().width() - 12
        text_h = QFontMetrics(opt.font).boundingRect(QRect(0, 0, w, 100000), Qt.TextWordWrap, idx.data(Qt.UserRole)).height()
        return QSize(w, text_h + 2 * self.PAD + 26)


class ThemeCard(QAbstractButton):
    """Mini preview of a colour theme."""

    def __init__(self, key, name):
        super().__init__()
        self.key, self.name = key, name
        self.setCheckable(True)
        self.setFixedSize(196, 132)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, e):
        t, cur = THEMES[self.key], TH()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, 96)
        clip = QPainterPath()
        clip.addRoundedRect(r, 14, 14)
        p.setClipPath(clip)
        p.fillRect(r, QColor(t["bg"]))
        p.fillRect(QRectF(r.left(), r.top(), 46, r.height()), QColor(t["side"]))
        hero = QLinearGradient(56, 0, r.right(), 0)
        for i, c in enumerate(t["hero"]):
            hero.setColorAt(i / 2, QColor(c))
        p.setPen(Qt.NoPen)
        p.setBrush(hero)
        p.drawRoundedRect(QRectF(56, 10, r.width() - 66, 40), 8, 8)
        path = QPainterPath()
        for i in range(41):
            x = 60 + (r.width() - 74) * i / 40
            y = 40 + 6 * math.sin(math.pi * i / 40) * math.sin(i * 0.5)
            path.lineTo(x, y) if i else path.moveTo(x, y)
        p.setPen(QPen(gradient(60, 0, r.right(), 0, (t["a1"], t["a2"], t["a3"])), 2))
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        for i, key in enumerate(["a1", "a2", "a3"]):
            p.setBrush(QColor(t["card"]))
            p.drawRoundedRect(QRectF(56 + i * ((r.width() - 66) / 3 + 1), 58, (r.width() - 66) / 3 - 4, 28), 6, 6)
            p.setBrush(QColor(t[key]))
            p.drawRoundedRect(QRectF(62 + i * ((r.width() - 66) / 3 + 1), 64, 14, 3), 1.5, 1.5)
        for i in range(3):
            p.setBrush(QColor(t["a1"]) if i == 0 else QColor(t["border"]))
            p.drawRoundedRect(QRectF(8, 14 + i * 14, 30, 7), 3, 3)
        p.setClipping(False)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(cur["a1"]), 2.4) if self.isChecked() else QPen(QColor(cur["border"]), 1))
        p.drawRoundedRect(r, 14, 14)
        p.setPen(QColor(cur["text"] if self.isChecked() else cur["muted"]))
        f = QFont("Segoe UI Variable Text", 10)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(4, 102, self.width() - 8, 26), Qt.AlignLeft | Qt.AlignVCenter, ("✓  " if self.isChecked() else "") + self.name)


class AccentDot(QAbstractButton):
    """Round colour swatch for the accent colour ('' = theme colours)."""

    def __init__(self, key, tip, cols=None):
        super().__init__()
        self.key, self.cols = key, cols
        self.setCheckable(True)
        self.setFixedSize(44, 44)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(tip)

    def paintEvent(self, e):
        cur = TH()
        cols = self.cols or ACCENTS.get(self.key) or tuple(THEMES[CFG["theme"]][k] for k in ("a1", "a2", "a3"))
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(gradient(6, 6, 38, 38, cols))
        p.drawEllipse(QRectF(7, 7, 30, 30))
        if not self.key:  # "A" = automatically the theme colours
            p.setPen(QColor(255, 255, 255, 230))
            p.setFont(QFont("Segoe UI Variable Text", 10, QFont.Bold))
            p.drawText(QRectF(7, 7, 30, 30), Qt.AlignCenter, "A")
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(cur["text"]), 2) if self.isChecked() else QPen(QColor(cur["border"]), 1))
        p.drawEllipse(QRectF(2, 2, 40, 40))


class PillCard(QAbstractButton):
    """Live preview of a pill style with a simulated voice."""

    def __init__(self, style, name):
        super().__init__()
        self.style_, self.name, self.st = style, name, PillState()
        self.setCheckable(True)
        self.setFixedSize(138, 124)
        self.setCursor(Qt.PointingHandCursor)
        self.timer = QTimer(self, interval=16, timeout=self._tick)

    def showEvent(self, e):
        self.timer.start()

    def hideEvent(self, e):
        self.timer.stop()

    def _tick(self):
        t = self.st.t
        phase = t % 6  # 4 s speaking, 1 s writing, 1 s quiet
        mode = "rec" if phase < 4 else "busy" if phase < 5 else "hover"
        level = abs(math.sin(t * 5.1) * math.sin(t * 1.7)) * 0.9 if mode == "rec" else 0.0
        self.st.step("idle" if mode == "hover" else mode, level, mode == "hover", self.style_, phase)
        self.update()

    def paintEvent(self, e):
        cur = THEMES["aurora"] if not TH()["dark"] else TH()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, 94)
        bg = QLinearGradient(0, 0, 0, r.height())
        bg.setColorAt(0, QColor("#1a1826"))
        bg.setColorAt(1, QColor("#0d0c14"))
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, 14, 14)
        p.save()
        p.scale(0.66, 0.66)
        self.st.paint(p, r.center().x() / 0.66, r.center().y() / 0.66, self.style_, TH() if TH()["dark"] else cur)
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(TH()["a1"]), 2.4) if self.isChecked() else QPen(QColor(TH()["border"]), 1))
        p.drawRoundedRect(r, 14, 14)
        p.setPen(QColor(TH()["text"] if self.isChecked() else TH()["muted"]))
        f = QFont("Segoe UI Variable Text", 10)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(4, 98, self.width() - 8, 24), Qt.AlignLeft | Qt.AlignVCenter, ("✓  " if self.isChecked() else "") + self.name)


class Window(QWidget):
    def __init__(self, cfg, engine, history, on_look):
        super().__init__()
        self.cfg, self.engine, self.history, self.on_look = cfg, engine, history, on_look
        self.setWindowTitle(APP)
        self.setObjectName("root")
        self.setAttribute(Qt.WA_StyledBackground)
        self.resize(1080, 740)
        self.setMinimumSize(940, 640)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.body, self.status_key, self.page_idx = None, "loading", 0
        self.rec_timer = QTimer(self, interval=15, timeout=self.poll_hotkey)
        self.morph = Morph()
        engine.status.connect(self.on_status)
        engine.state.connect(self.on_state)
        self.rebuild()

    # ---------- Building ----------
    def rebuild(self):
        """Rebuild the whole UI – after changing language or theme."""
        if self.body:
            self.page_idx = self.stack.currentIndex()
            self.body.setParent(None)
            self.body.deleteLater()
        self.setStyleSheet(build_qss(TH()))
        self.setWindowIcon(QIcon(app_icon(256, TH())))
        self.body = QWidget()
        lay = QHBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        side = QFrame(objectName="sidebar")
        side.setFixedWidth(236)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(16, 22, 16, 18)
        sl.setSpacing(4)
        brand = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(app_icon(84, TH()).scaled(40, 40, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        brand.addWidget(logo)
        bt = QVBoxLayout()
        bt.setSpacing(0)
        bt.addWidget(QLabel(APP, objectName="brand"))
        bt.addWidget(QLabel(T("brand_sub"), objectName="brandsub"))
        brand.addLayout(bt)
        brand.addStretch()
        sl.addLayout(brand)
        sl.addSpacing(26)

        self.stack = QStackedWidget()
        self.nav = QButtonGroup(self.body)
        pages = [("", "nav_home", self.home_page), ("", "nav_words", self.words_page),
                 ("", "nav_history", self.history_page), ("", "nav_look", self.look_page),
                 ("", "nav_settings", self.settings_page)]
        for i, (glyph, key, make) in enumerate(pages):
            b = QPushButton(f"  {T(key)}", objectName="nav", checkable=True, cursor=Qt.PointingHandCursor)
            b.setIcon(self.glyph_icon(glyph))
            b.setIconSize(QSize(20, 20))
            b.clicked.connect(lambda _, i=i: self.go(i))
            self.nav.addButton(b, i)
            sl.addWidget(b)
            self.stack.addWidget(self.scrollable(make()))
        sl.addStretch()
        tip = QFrame(objectName="tip")
        tl = QVBoxLayout(tip)
        tl.setContentsMargins(14, 12, 14, 12)
        self.tiptext = QLabel("", objectName="tiptext", wordWrap=True)
        tl.addWidget(self.tiptext)
        sl.addWidget(tip)
        sl.addSpacing(10)
        self.status = QLabel("", objectName="statusdot")
        sl.addWidget(self.status)

        lay.addWidget(side)
        lay.addWidget(self.stack)
        self.layout().addWidget(self.body)
        self.nav.button(self.page_idx).setChecked(True)
        self.stack.setCurrentIndex(self.page_idx)
        self.refresh_hotkey()
        self.refresh_stats()
        self.on_status(self.status_key)
        if self.isVisible():
            dark_titlebar(self)

    @staticmethod
    def scrollable(page):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sa.setWidget(page)
        return sa

    @staticmethod
    def glyph_icon(glyph):
        pm = QPixmap(40, 40)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(QFont(ICON_FONT, 18))
        p.setPen(QColor(TH()["text"]))
        p.drawText(pm.rect(), Qt.AlignCenter, glyph)
        p.end()
        return QIcon(pm)

    def go(self, i):
        self.stack.setCurrentIndex(i)
        page = self.stack.currentWidget()
        eff = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(eff)
        self._fade = QPropertyAnimation(eff, b"opacity", self)
        self._fade.setDuration(220)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.OutCubic)
        self._fade.finished.connect(lambda: page.setGraphicsEffect(None))  # drop the effect, otherwise the text is blurry
        self._fade.start()

    def page(self, title_key=None, sub_key=None):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(36, 30, 36, 26)
        v.setSpacing(4)
        if title_key:
            v.addWidget(QLabel(T(title_key), objectName="h1"))
            v.addWidget(QLabel(T(sub_key), objectName="sub"))
            v.addSpacing(20)
        return w, v

    def group(self, rows):
        g = QFrame(objectName="group")
        v = QVBoxLayout(g)
        v.setContentsMargins(20, 6, 20, 6)
        v.setSpacing(0)
        for i, (title, desc, widget) in enumerate(rows):
            if i:
                v.addWidget(QFrame(objectName="sep"))
            r = QHBoxLayout()
            r.setContentsMargins(0, 13, 0, 13)
            t = QVBoxLayout()
            t.setSpacing(2)
            t.addWidget(QLabel(T(title), objectName="rowtitle"))
            t.addWidget(QLabel(T(desc), objectName="rowdesc"))
            r.addLayout(t)
            r.addStretch()
            r.addWidget(widget)
            v.addLayout(r)
        return g

    def segmented(self, key, options, after=None):
        seg = QFrame(objectName="seg")
        sg = QHBoxLayout(seg)
        sg.setContentsMargins(3, 3, 3, 3)
        sg.setSpacing(2)
        grp = QButtonGroup(seg)
        for value, label in options:
            b = QPushButton(T(label) if label else f"{value} %", checkable=True, checked=self.cfg[key] == value, cursor=Qt.PointingHandCursor)
            b.clicked.connect(lambda _, v=value: (self.set(key, v), after and after()))
            grp.addButton(b)
            sg.addWidget(b)
        return seg

    def switch(self, key, extra=None):
        s = Switch(self.cfg[key])
        s.toggled.connect(lambda on: (extra and extra(on), self.set(key, on)))
        return s

    def keycaps(self, layout, keys, name="keycap"):
        while layout.count():
            it = layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for k in sort_keys(keys):
            layout.addWidget(QLabel(key_name(k), objectName=name))

    # ---------- Pages ----------
    def home_page(self):
        w, v = self.page()
        top = QHBoxLayout()
        h = time.localtime().tm_hour
        self.greeting = T("morning" if 5 <= h < 11 else "day" if h < 17 else "evening" if h < 23 else "night")
        self.hero_title = QLabel("", objectName="h1")
        top.addWidget(self.hero_title)
        top.addStretch()
        self.chip_state = QLabel("", objectName="chip")
        top.addWidget(self.chip_state)
        v.addLayout(top)
        self.update_greeting()
        self.stage = Stage(self.engine)
        v.addWidget(self.stage)
        hint = QHBoxLayout()
        hint.setSpacing(6)
        hint.addStretch()
        hint.addWidget(QLabel(T("hold_word"), objectName="sub"))
        self.hero_keys = QHBoxLayout()
        self.hero_keys.setSpacing(5)
        hint.addLayout(self.hero_keys)
        hint.addWidget(QLabel(T("hero_rest"), objectName="sub"))
        hint.addStretch()
        v.addLayout(hint)
        v.addSpacing(34)
        self.last_text = QLabel("", objectName="transcript", wordWrap=True)
        self.last_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.last_text.setMaximumWidth(760)
        v.addWidget(self.last_text)
        v.addSpacing(6)
        meta = QHBoxLayout()
        self.last_meta = QLabel("", objectName="sub")
        meta.addWidget(self.last_meta)
        self.copy_btn = QPushButton(T("copy"), objectName="link", cursor=Qt.PointingHandCursor,
                                    clicked=lambda: self.copy_text(self.history[-1]["text"]))
        meta.addWidget(self.copy_btn)
        meta.addStretch()
        v.addLayout(meta)
        v.addStretch()
        v.addSpacing(30)
        v.addWidget(QFrame(objectName="sep"))
        v.addSpacing(22)
        row = QHBoxLayout()
        row.setSpacing(44)
        self.stats = {}
        for key in ("today", "wpm", "saved"):
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addStretch()
            num = QLabel("0", objectName="statnum")
            col.addWidget(num)
            col.addWidget(QLabel(T(key), objectName="statlabel"))
            self.stats[key] = num
            row.addLayout(col)
        row.addStretch()
        self.week = WeekChart()
        row.addWidget(self.week)
        v.addLayout(row)
        self.show_last()
        return w

    def show_last(self, animate=False):
        has = bool(self.history)
        self.copy_btn.setVisible(has)
        if not has:
            self.restyle(self.last_text, "transcript_empty")
            self.last_text.setText(T("home_empty").format(keys=hotkey_text(self.cfg["hotkey"])))
            self.last_meta.setText("")
            return
        self.restyle(self.last_text, "transcript")
        h = self.history[-1]
        self.last_meta.setText(f"{dict(LANGUAGES).get(h['lang'], h['lang'].upper())}, {h['time'][-5:]}")
        self.reveal_text, self.reveal_n = h["text"], 0 if animate else len(h["text"])
        self.reveal_step()

    def reveal_step(self):
        """New text appears as if typed – the one motion that says: this is what you just said."""
        self.reveal_n = min(len(self.reveal_text), self.reveal_n + max(1, len(self.reveal_text) // 45))
        self.last_text.setText(self.reveal_text[:self.reveal_n])
        if self.reveal_n < len(self.reveal_text):
            QTimer.singleShot(16, self.reveal_step)

    def history_list(self):
        lst = QListWidget(objectName="history", wordWrap=True)
        lst.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        lst.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lst.itemClicked.connect(self.copy_item)
        lst.setItemDelegate(HistoryDelegate(lst))
        lst.setResizeMode(QListWidget.Adjust)  # recompute the row height for the window width
        lst.setMouseTracking(True)
        return lst

    def words_page(self):
        w, v = self.page("nav_words", "words_sub")
        row = QHBoxLayout()
        self.word_in = QLineEdit(placeholderText=T("words_ph"))
        self.word_in.returnPressed.connect(self.add_word)
        row.addWidget(self.word_in, 1)
        row.addWidget(QPushButton(T("add"), objectName="primary", cursor=Qt.PointingHandCursor, clicked=self.add_word))
        v.addLayout(row)
        v.addSpacing(12)
        v.addWidget(QLabel(T("words_sec"), objectName="section"))
        self.words = QListWidget(objectName="words")
        self.words.setFlow(QListWidget.LeftToRight)
        self.words.setWrapping(True)
        self.words.setResizeMode(QListWidget.Adjust)
        self.words.setSpacing(2)
        self.words.setMinimumHeight(150)
        self.words.itemClicked.connect(self.remove_word)
        v.addWidget(self.words, 1)
        self.words_empty = QLabel(T("words_empty"), objectName="empty", alignment=Qt.AlignCenter)
        self.words_empty.setMinimumHeight(150)
        v.addWidget(self.words_empty, 1)
        v.addWidget(QLabel(T("words_hint"), objectName="rowdesc"))
        v.addSpacing(26)
        v.addWidget(QLabel(T("snip_sec"), objectName="section"))
        v.addWidget(QLabel(T("snip_d"), objectName="rowdesc"))
        v.addSpacing(8)
        srow = QHBoxLayout()
        self.snip_from = QLineEdit(placeholderText=T("snip_from"))
        self.snip_to = QLineEdit(placeholderText=T("snip_to"))
        self.snip_to.returnPressed.connect(self.add_snippet)
        srow.addWidget(self.snip_from, 1)
        srow.addWidget(QLabel("→", objectName="sub"))
        srow.addWidget(self.snip_to, 2)
        srow.addWidget(QPushButton(T("add"), objectName="primary", cursor=Qt.PointingHandCursor, clicked=self.add_snippet))
        v.addLayout(srow)
        v.addSpacing(8)
        self.snips = QListWidget(objectName="words")
        self.snips.setFlow(QListWidget.LeftToRight)
        self.snips.setWrapping(True)
        self.snips.setResizeMode(QListWidget.Adjust)
        self.snips.setMinimumHeight(150)
        self.snips.itemClicked.connect(self.remove_snippet)
        v.addWidget(self.snips, 1)
        for pair in self.cfg["replace"]:
            self.add_snip_item(pair)
        for word in self.cfg["words"]:
            self.words.addItem(f"{word}   ✕")
        self.update_words_empty()
        return w

    def history_page(self):
        w, v = self.page("nav_history", "hist_sub")
        top = QHBoxLayout()
        self.search = QLineEdit(placeholderText=T("search"))
        self.search.textChanged.connect(lambda _: self.fill_history())
        top.addWidget(self.search, 1)
        top.addWidget(QPushButton(T("clear"), cursor=Qt.PointingHandCursor, clicked=self.clear_history))
        v.addLayout(top)
        v.addSpacing(12)
        self.list = self.history_list()
        self.list.setMinimumHeight(480)
        v.addWidget(self.list, 1)
        self.fill_history()
        return w

    def look_page(self):
        w, v = self.page("nav_look", "look_sub")
        v.addWidget(QLabel(T("sec_theme"), objectName="section"))
        v.addSpacing(10)
        grid = QGridLayout()
        grid.setSpacing(14)
        grp = QButtonGroup(w)
        for i, key in enumerate(THEMES):
            card = ThemeCard(key, T("themes")[key])
            card.setChecked(self.cfg["theme"] == key)
            card.clicked.connect(lambda _, k=key: self.change_look("theme", k))
            grp.addButton(card)
            grid.addWidget(card, i // 3, i % 3)
        grid.setColumnStretch(3, 1)
        v.addLayout(grid)
        v.addSpacing(22)
        v.addWidget(QLabel(T("sec_accent"), objectName="section"))
        v.addSpacing(8)
        arow = QHBoxLayout()
        arow.setSpacing(6)
        agrp = QButtonGroup(w)
        for key in [""] + list(ACCENTS):
            dot = AccentDot(key, T("accent_default") if not key else key)
            dot.setChecked(self.cfg["accent"] == key)
            dot.clicked.connect(lambda _, k=key: self.change_look("accent", k))
            agrp.addButton(dot)
            arow.addWidget(dot)
        arow.addStretch()
        v.addLayout(arow)
        v.addSpacing(26)
        v.addWidget(QLabel(T("sec_show"), objectName="section"))
        v.addSpacing(10)
        v.addWidget(self.group([
            ("show", "show_d", self.segmented("show", [("pill", "show_pill"), ("glow", "show_glow"), ("both", "show_both")])),
        ]))
        v.addSpacing(26)
        v.addWidget(QLabel(T("sec_pill"), objectName="section"))
        v.addSpacing(10)
        prow = QHBoxLayout()
        prow.setSpacing(12)
        pgrp = QButtonGroup(w)
        for style in PILL_STYLES:
            card = PillCard(style, T("pills")[style])
            card.setChecked(self.cfg["pill_style"] == style)
            card.clicked.connect(lambda _, s=style: self.set("pill_style", s))
            pgrp.addButton(card)
            prow.addWidget(card)
        prow.addStretch()
        v.addLayout(prow)
        v.addSpacing(14)
        v.addWidget(self.group([
            ("pill_pos", "pill_pos_d", self.segmented("pill_pos", [("bottom", "bottom"), ("top", "top")])),
            ("pill_size", "pill_size_d", self.segmented("pill_size", [("s", "small"), ("m", "medium"), ("l", "large")])),
            ("pill_opacity", "pill_opacity_d", self.segmented("pill_opacity", [(50, None), (75, None), (100, None)])),
            ("always_show", "always_show_d", self.switch("always_show")),
        ]))
        v.addSpacing(26)
        v.addWidget(QLabel(T("sec_glow"), objectName="section"))
        v.addSpacing(8)
        grow = QHBoxLayout()
        grow.setSpacing(6)
        ggrp = QButtonGroup(w)
        for key in ["accent"] + list(GLOW_COLORS):
            dot = AccentDot("" if key == "accent" else key, T("glows")[key], GLOW_COLORS.get(key))
            dot.setChecked(self.cfg["glow"] == key)
            dot.clicked.connect(lambda _, k=key: self.set("glow", k))
            ggrp.addButton(dot)
            grow.addWidget(dot)
        grow.addStretch()
        v.addLayout(grow)
        v.addSpacing(10)
        v.addWidget(self.group([
            ("glow_strength", "glow_strength_d", self.segmented("glow_strength", [("soft", "soft"), ("normal", "medium"), ("strong", "strong")])),
            ("glow_wave", "glow_wave_d", self.switch("glow_wave")),
        ]))
        v.addSpacing(14)
        name_in = QLineEdit(self.cfg["name"], placeholderText=T("name_ph"))
        name_in.textChanged.connect(lambda t: (self.set("name", t.strip()), self.update_greeting()))
        app_lang = Combo()
        for code, name in [("de", "Deutsch"), ("en", "English")]:
            app_lang.addItem(name, code)
        app_lang.setCurrentIndex(max(0, app_lang.findData(self.cfg["ui_lang"])))
        app_lang.currentIndexChanged.connect(lambda _: self.change_look("ui_lang", app_lang.currentData()))
        v.addWidget(self.group([
            ("app_lang", "app_lang_d", app_lang),
            ("name", "name_d", name_in),
        ]))
        v.addStretch()
        return w

    def settings_page(self):
        w, v = self.page("nav_settings", "set_sub")
        hk = QWidget()
        hl = QHBoxLayout(hk)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        self.hk_keys = QHBoxLayout()
        self.hk_keys.setSpacing(6)
        hl.addLayout(self.hk_keys)
        hl.addSpacing(8)
        self.hk_btn = QPushButton(T("change"), cursor=Qt.PointingHandCursor, clicked=self.record_hotkey)
        hl.addWidget(self.hk_btn)

        lang = Combo()
        lang.addItem(T("auto"), "")
        for code, name in LANGUAGES:
            lang.addItem(name, code)
        lang.setCurrentIndex(max(0, lang.findData(self.cfg["language"])))
        lang.currentIndexChanged.connect(lambda _: self.set("language", lang.currentData()))
        mic = Combo()
        mic.addItem(T("mic_default"), "")
        for name in input_devices():
            mic.addItem(name, name)
        mic.setCurrentIndex(max(0, mic.findData(self.cfg["mic"])))
        mic.currentIndexChanged.connect(lambda _: self.set("mic", mic.currentData()))

        v.addWidget(self.group([
            ("hotkey", "hotkey_d", hk),
            ("mode", "mode_d", self.segmented("mode", [("hold", "hold"), ("toggle", "toggle")])),
        ]))
        v.addSpacing(14)
        v.addWidget(self.group([
            ("lang", "lang_d", lang),
            ("mic", "mic_d", mic),
            ("fillers", "fillers_d", self.switch("fillers")),
        ]))
        v.addSpacing(14)
        langs = QFrame(objectName="group")
        ll = QVBoxLayout(langs)
        ll.setContentsMargins(20, 16, 20, 18)
        ll.addWidget(QLabel(T("mylangs"), objectName="section"))
        ll.addWidget(QLabel(T("mylangs_d"), objectName="rowdesc"))
        ll.addSpacing(8)
        lg = QGridLayout()
        lg.setSpacing(8)
        for i, (code, name) in enumerate(LANGUAGES):
            b = QPushButton(name, objectName="langchip", checkable=True, cursor=Qt.PointingHandCursor,
                            checked=code in self.cfg["languages"])
            b.toggled.connect(lambda on, c=code: self.toggle_lang(c, on))
            lg.addWidget(b, i // 6, i % 6)
        ll.addLayout(lg)
        v.addWidget(langs)
        v.addSpacing(14)
        v.addWidget(self.group([
            ("style", "style_d", self.segmented("style", [("normal", "st_normal"), ("casual", "st_casual"),
                                                         ("lower", "st_lower")])),
            ("lists", "lists_d", self.switch("lists")),
            ("translate", "translate_d", self.segmented("translate", [("off", "tr_off"), ("shift", "tr_shift"),
                                                                     ("always", "tr_always")])),
            ("sounds", "sounds_d", self.switch("sounds")),
            ("insert", "insert_d", self.segmented("insert", [("paste", "paste"), ("type", "type")])),
            ("autostart", "autostart_d", self.switch("autostart", set_autostart)),
            ("auto_update", "auto_update_d", self.switch("auto_update")),
        ]))
        v.addStretch()
        return w

    # ---------- Logic ----------
    def set(self, key, value):
        self.cfg[key] = value
        save_json(SETTINGS_FILE, self.cfg)

    def change_look(self, key, value):
        if self.cfg[key] != value:
            self.set(key, value)
            QTimer.singleShot(0, self.on_look)  # rebuild only after the click

    def toggle_lang(self, code, on):
        langs = [c for c, _ in LANGUAGES if (c in self.cfg["languages"] and c != code) or (c == code and on)]
        self.set("languages", langs)

    def on_status(self, key):
        self.status_key = key
        color = {"ready": "#22c55e", "loading": "#eab308"}.get(key, "#ef4444")
        dev = f" ({self.engine.device})" if key == "ready" else ""
        self.status.setText(f"<span style='color:{color}'>●</span>  {T(key)}{dev}")
        self.on_state(self.engine.mode)

    def on_state(self, mode):
        key = {"loading": "loading", "idle": "ready", "rec": "rec", "busy": "busy"}.get(mode, self.status_key)
        color = {"idle": "#22c55e", "rec": TH()["a2"], "busy": TH()["a3"], "error": "#ef4444"}.get(mode, "#eab308")
        dev = f" ({self.engine.device})" if mode == "idle" else ""
        self.chip_state.setText(f"<span style='color:{color}'>●</span>  {T(key)}{dev}")

    def refresh_hotkey(self):
        keys = self.cfg["hotkey"]
        self.keycaps(self.hk_keys, keys)
        self.keycaps(self.hero_keys, keys)
        self.tiptext.setText(T("tip").format(keys=hotkey_text(keys)))

    def record_hotkey(self):
        self.engine.paused = True
        self.rec_keys, self.rec_seen = set(), False
        self.hk_btn.setText(T("press_keys"))
        self.restyle(self.hk_btn, "primary")
        self.rec_timer.start()

    @staticmethod
    def restyle(w, name):
        w.setObjectName(name)
        w.style().unpolish(w)
        w.style().polish(w)

    def poll_hotkey(self):
        now = pressed_keys()
        if now:
            self.rec_seen = True
            self.rec_keys |= now
            self.keycaps(self.hk_keys, self.rec_keys)
        elif self.rec_seen:  # all released -> done
            self.rec_timer.stop()
            self.set("hotkey", sort_keys(self.rec_keys - {0x1B}) or self.cfg["hotkey"])  # Esc alone = cancel
            self.refresh_hotkey()
            self.hk_btn.setText(T("change"))
            self.restyle(self.hk_btn, "")
            self.engine.paused = False

    def update_words_empty(self):
        has = bool(self.cfg["words"])
        self.words.setVisible(has)
        self.words_empty.setVisible(not has)

    def add_word(self):
        word = self.word_in.text().strip()
        if word and word not in self.cfg["words"]:
            self.set("words", self.cfg["words"] + [word])
            self.words.addItem(f"{word}   ✕")
        self.word_in.clear()
        self.update_words_empty()

    def add_snip_item(self, pair):
        it = QListWidgetItem(f"{pair[0]}  →  {pair[1]}   ✕")
        it.setData(Qt.UserRole, pair)
        self.snips.addItem(it)

    def add_snippet(self):
        pair = [self.snip_from.text().strip(), self.snip_to.text().strip()]
        if all(pair) and pair not in self.cfg["replace"]:
            self.set("replace", self.cfg["replace"] + [pair])
            self.add_snip_item(pair)
            self.snip_from.clear()
            self.snip_to.clear()

    def remove_snippet(self, it):
        self.set("replace", [p for p in self.cfg["replace"] if p != it.data(Qt.UserRole)])
        self.snips.takeItem(self.snips.row(it))

    def update_greeting(self):
        self.hero_title.setText(f"{self.greeting}, {self.cfg['name']}" if self.cfg["name"] else self.greeting)

    def remove_word(self, it):
        word = it.text().rsplit("   ✕", 1)[0]
        self.set("words", [x for x in self.cfg["words"] if x != word])
        self.words.takeItem(self.words.row(it))
        self.update_words_empty()

    def fill_history(self):
        q = self.search.text().lower()
        self.list.clear()
        days = {time.strftime("%d.%m."): T("today_h"),
                time.strftime("%d.%m.", time.localtime(time.time() - 86400)): T("yesterday")}
        day = None
        for h in reversed(self.history):
            if q not in h["text"].lower():
                continue
            if h["time"][:6] != day:  # heading per day
                day = h["time"][:6]
                head = QListWidgetItem(days.get(day, day))
                head.setFlags(Qt.NoItemFlags)
                f = QFont("Bahnschrift", 12)
                f.setWeight(QFont.DemiBold)
                head.setFont(f)
                head.setForeground(QColor(TH()["text"]))
                self.list.addItem(head)
            lang = dict(LANGUAGES).get(h["lang"], h["lang"].upper())
            it = QListWidgetItem(h["text"])
            it.setData(Qt.UserRole, h["text"])
            it.setData(Qt.UserRole + 1, f"{h['time'][-5:]}   {lang}")
            self.list.addItem(it)

    def refresh_stats(self):
        count = lambda day: sum(len(h["text"].split()) for h in self.history if h["time"].startswith(day))
        days = [time.localtime(time.time() - i * 86400) for i in range(6, -1, -1)]
        self.week.set_data([(T("days")[d.tm_wday], count(time.strftime("%d.%m.", d))) for d in days])
        words = sum(len(h["text"].split()) for h in self.history)
        timed = [h for h in self.history if h.get("secs")]
        secs = sum(h["secs"] for h in timed)
        saved = max(0, words / 40 * 60 - secs)  # typing: ~40 words/minute
        fmt = lambda n: f"{n:,}".replace(",", ".") if CFG["ui_lang"] == "de" else f"{n:,}"
        self.stats["today"].setText(fmt(count(time.strftime("%d.%m."))))
        tw = sum(len(h["text"].split()) for h in timed)
        self.stats["wpm"].setText(str(round(tw / (secs / 60))) if secs > 5 else "–")
        self.stats["saved"].setText(f"{saved / 60:.0f} min" if saved >= 60 else f"{saved:.0f} s")

    def on_result(self, text, lang, secs):
        self.history.append({"text": text, "lang": lang, "secs": round(secs, 1), "time": time.strftime("%d.%m. %H:%M")})
        del self.history[:-200]
        save_json(HISTORY_FILE, self.history)
        self.fill_history()
        self.refresh_stats()
        self.show_last(animate=True)

    def copy_item(self, it):
        if it.data(Qt.UserRole):
            self.copy_text(it.data(Qt.UserRole))

    def copy_text(self, text):
        QGuiApplication.clipboard().setText(text)
        self.toast(T("copied"))

    def toast(self, text):
        t = QLabel(text, self, objectName="toast")
        t.adjustSize()
        t.move((self.width() - t.width()) // 2, self.height() - t.height() - 28)
        eff = QGraphicsOpacityEffect(t)
        t.setGraphicsEffect(eff)
        t.show()
        t.raise_()
        a = QPropertyAnimation(eff, b"opacity", t)
        a.setDuration(1800)
        a.setKeyValues([(0.0, 0.0), (0.1, 1.0), (0.8, 1.0), (1.0, 0.0)])
        a.finished.connect(t.deleteLater)
        a.start()

    def clear_history(self):
        self.history.clear()
        save_json(HISTORY_FILE, self.history)
        self.fill_history()
        self.refresh_stats()
        self.show_last()

    def toggle(self, pill_rect):
        """Click on the pill: in front -> shrinks into the pill, hidden -> grows out, covered -> to the front."""
        if self.morph.running():
            return
        shown = self.isVisible() and not self.isMinimized()
        if shown and not self.isActiveWindow():
            return self.open()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        if shown:
            vis = self.visible_rect()
            img = self.screen_image(vis)
            self.last_vis, self.last_bar = vis, img.copy(0, 0, img.width(), self.title_height(vis, img))

            def hide_real():
                no_transitions(self, True)  # Windows' own animation off, otherwise it plays twice
                self.hide()

            self.morph.run(img, pill_rect, vis, False, hide_real, lambda: no_transitions(self, False))
        else:
            vis = self.visible_rect()
            no_transitions(self, True)
            self.morph.run(self.window_image(vis), pill_rect, vis, True, None,
                           lambda: (self.open(), self.repaint(), no_transitions(self, False)))

    def visible_rect(self):
        """Visible window frame without the invisible resize borders of Windows 11 (logical pixels)."""
        r = wintypes.RECT()  # works for a hidden window too
        if self.testAttribute(Qt.WA_WState_Created) and not ctypes.windll.dwmapi.DwmGetWindowAttribute(
                wintypes.HWND(int(self.winId())), 9, ctypes.byref(r), 16):
            d = self.devicePixelRatioF()
            return QRect(round(r.left / d), round(r.top / d), round((r.right - r.left) / d), round((r.bottom - r.top) / d))
        return self.frameGeometry()

    def title_height(self, vis, img):
        return max(0, round((self.geometry().top() - vis.top()) * img.height() / max(1, vis.height())))

    def rounded(self, src, w, h):
        """Image with round window corners (like Windows 11), in real pixels, dpr 1."""
        img = QPixmap(w, h)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        r = 8 * self.devicePixelRatioF()
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), r, r)
        p.setClipPath(clip)
        src(p)
        p.end()
        return img

    def screen_image(self, vis):
        """Real screenshot of the window including the Windows title bar: matches pixel for pixel."""
        shot = self.screen().grabWindow(0, vis.x() - self.screen().geometry().x(),
                                        vis.y() - self.screen().geometry().y(), vis.width(), vis.height())
        shot.setDevicePixelRatio(1)
        return self.rounded(lambda p: p.drawPixmap(0, 0, shot), shot.width(), shot.height())

    def window_image(self, vis):
        """For opening: fresh content + title bar from the last close (otherwise painted ourselves)."""
        d = self.devicePixelRatioF()
        w, h = round(vis.width() * d), round(vis.height() * d)
        g, th = self.geometry(), TH()
        client = self.grab()
        client.setDevicePixelRatio(1)
        bar = getattr(self, "last_bar", None)

        def paint(p):
            p.fillRect(0, 0, w, h, QColor(th["side"]))
            top = round((g.top() - vis.top()) * d)
            if bar is not None and bar.width() == w:
                p.drawPixmap(0, 0, bar)
            elif top > 8:
                p.drawPixmap(QRectF(10 * d, (top - 16 * d) / 2, 16 * d, 16 * d), app_icon(64, th), QRectF(0, 0, 64, 64))
                p.setPen(QColor(th["text"]))
                f = QFont("Segoe UI Variable Text")
                f.setPixelSize(round(12 * d))
                p.setFont(f)
                p.drawText(QRectF(34 * d, 0, 300 * d, top), Qt.AlignVCenter, APP)
            p.drawPixmap(round((g.left() - vis.left()) * d), top, client)

        return self.rounded(paint, w, h)

    def open(self):
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized)
        self.show()
        dark_titlebar(self)
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        e.ignore()
        self.hide()

    def hideEvent(self, e):
        QTimer.singleShot(1500, lambda: None if self.isVisible() else trim_memory())


def _ver(tag):
    return tuple(int(x) for x in re.findall(r"\d+", tag)[:3])


assert _ver("v1.10") > _ver("1.9.2") and _ver("v1.2") == _ver("1.2")


class Updater(QObject):
    """Checks GitHub for a new release every few hours. Installer version (pythonw + voxa.pyw):
    download the new voxa.pyw, check it, swap it in; restart with a click. The self-built .exe only reports it."""
    found = Signal(str, bool)  # version, already applied

    def __init__(self, cfg):
        super().__init__()
        self.cfg, self.done = cfg, None
        self.timer = QTimer(self, timeout=self.start, interval=6 * 3600 * 1000)
        self.timer.start()
        QTimer.singleShot(30_000, self.start)

    def start(self):
        if self.cfg["auto_update"] and self.done is None and "/" in UPDATE_REPO and not UPDATE_REPO.startswith("OWNER"):
            threading.Thread(target=self._check, daemon=True).start()

    def _get(self, url):
        req = urllib.request.Request(url, headers={"User-Agent": "Voxa", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read()

    def _check(self):
        try:
            rel = json.loads(self._get(f"https://api.github.com/repos/{UPDATE_REPO}/releases/latest"))
            ver = rel["tag_name"].lstrip("v")
            if _ver(ver) <= _ver(APP_VERSION):
                return
            if getattr(sys, "frozen", False):
                self.done = ver
                return self.found.emit(ver, False)
            url = next(a["browser_download_url"] for a in rel["assets"] if a["name"] == "voxa.pyw")
            src = self._get(url)
            code = src.decode("utf-8")
            compile(code, "voxa.pyw", "exec")  # broken download? then better replace nothing
            if f'APP_VERSION = "{ver}"' not in code:
                raise ValueError("Version passt nicht zum Release")
            me = os.path.abspath(__file__)
            with open(me + ".new", "wb") as fh:
                fh.write(src)
            os.replace(me, me + ".old")
            os.replace(me + ".new", me)
            self.done = ver
            print("Update eingespielt:", ver)
            self.found.emit(ver, True)
        except Exception as e:
            print("Update-Pruefung:", e)


RESTART = [False]


def set_autostart(on):
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
    if on:
        cmd = f'"{sys.executable}" --hidden' if getattr(sys, "frozen", False) else \
            f'"{sys.executable.replace("python.exe", "pythonw.exe")}" "{os.path.abspath(__file__)}" --hidden'
        winreg.SetValueEx(key, APP, 0, winreg.REG_SZ, cmd)
    for old in ["Diktat"] + ([] if on else [APP]):
        try:
            winreg.DeleteValue(key, old)
        except FileNotFoundError:
            pass
    winreg.CloseKey(key)


def colorref(hex_color):
    c = QColor(hex_color)
    return c.red() | (c.green() << 8) | (c.blue() << 16)


def no_transitions(widget, off):
    ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(int(widget.winId())), 3,  # DWMWA_TRANSITIONS_FORCEDISABLED
                                               ctypes.byref(ctypes.c_int(int(off))), 4)


def dark_titlebar(widget):
    t = TH()
    dwm = ctypes.windll.dwmapi
    hwnd = wintypes.HWND(int(widget.winId()))
    dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(ctypes.c_int(1 if t["dark"] else 0)), 4)  # dark mode
    dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(ctypes.c_int(colorref(t["side"]))), 4)      # title bar
    dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(ctypes.c_int(colorref(t["border"]))), 4)    # border
    dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(ctypes.c_int(colorref(t["text"]))), 4)      # title text


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont("Segoe UI Variable Text", 10))

    # single instance: a second start opens the window of the running one
    sock = QLocalSocket()
    sock.connectToServer("diktat-app")
    if sock.waitForConnected(300):
        sock.write(b"show")
        sock.waitForBytesWritten(300)
        return
    QLocalServer.removeServer("diktat-app")
    server = QLocalServer()
    server.listen("diktat-app")

    saved = load_json(SETTINGS_FILE, {})
    if "show" not in saved:  # older versions: glow "off" or pill hidden
        saved["show"] = "glow" if saved.pop("pill_hide", False) else "pill" if saved.get("glow") == "off" else "both"
    if saved.get("glow") not in GLOW_COLORS and saved.get("glow") != "accent":
        saved["glow"] = "rainbow"
    CFG.update(saved)
    cfg = CFG
    history = load_json(HISTORY_FILE, [])
    set_autostart(cfg["autostart"])  # keep the path current (new name / new location of the .exe)
    engine = Engine(cfg)
    tray, menu = QSystemTrayIcon(), QMenu()

    def apply_look():
        win.rebuild()
        tray.setIcon(QIcon(app_icon(64, TH())))
        menu.clear()
        menu.setStyleSheet(build_qss(TH()))
        menu.addAction(QAction(T("tray_open"), menu, triggered=win.open))
        menu.addSeparator()
        menu.addAction(QAction(T("tray_quit"), menu, triggered=app.quit))

    win = Window(cfg, engine, history, apply_look)
    engine.result.connect(win.on_result)
    pill = Pill(engine, cfg, win.toggle)
    glow = ScreenGlow(engine, cfg)  # noqa: F841 – lives as long as the app
    server.newConnection.connect(lambda: (server.nextPendingConnection(), win.open()))

    tray.setToolTip(APP)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: win.open() if r == QSystemTrayIcon.Trigger else None)
    apply_look()
    tray.show()
    updater = Updater(cfg)

    def update_found(ver, ready):
        tray.showMessage(T("upd_title").format(v=ver), T("upd_ready") if ready else T("upd_exe"), QSystemTrayIcon.Information, 15000)

    def update_clicked():
        if updater.done and not getattr(sys, "frozen", False):
            RESTART[0] = True
            app.quit()
        elif updater.done:
            QDesktopServices.openUrl(QUrl(f"https://github.com/{UPDATE_REPO}/releases/latest"))

    updater.found.connect(update_found)
    tray.messageClicked.connect(update_clicked)

    pill.show()
    win.morph.warm_up()
    if "--hidden" not in sys.argv:
        win.open()
    engine.run()
    code = app.exec()
    server.close()  # so the new instance doesn't think Voxa is still running
    if RESTART[0]:
        subprocess.Popen([sys.executable, os.path.abspath(__file__)], creationflags=0x00000008)  # DETACHED_PROCESS
    sys.exit(code)


if __name__ == "__main__":
    main()
