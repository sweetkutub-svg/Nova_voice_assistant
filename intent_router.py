"""
intent_router.py — casual baat ko ek SAHI command me badalta hai.

"yaar notepad khol ke sarukhan ke liye kuch likh de"  ->  "write about Shah Rukh Khan"
"youtube chala do"                                    ->  "open youtube"
"kalank bajao"                                        ->  "play kalank"

Kaise kaam karta hai:
  1. commands.py pehle apne fixed patterns try karta hai (turant, bina AI ke).
  2. Match na ho, aur baat "command jaisi" lage (looks_like_command), to ye file
     AI se bolti hai: "is baat ko in commands me se ek me badlo, ya CHAT bolo."
  3. AI ka jawab wapas commands.py ke patterns se verify hota hai. Match na hua
     ya kuch bhi gadbad hui -> normal AI baatcheet. AI sirf registered commands hi
     trigger kar sakta hai, kuch aur nahi.

Seedhe test karne ke liye (jervish folder me, .env me key ke saath):
    python intent_router.py
    python intent_router.py "yaar notepad khol ke sarukhan ke liye kuch likh de"
"""

import os
import re
import sys

import requests

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

ROUTER_URL = os.environ.get("ROUTER_URL", "https://openrouter.ai/api/v1/chat/completions")
ROUTER_MODEL = os.environ.get("ROUTER_MODEL", "openai/gpt-4o-mini")
ROUTER_TIMEOUT = 6          # second — itne me jawab na aaye to normal baatcheet pe laut jao
MAX_WORDS = 25              # isse lambi baat command nahi, baatcheet hoti hai

# Gate: in shabdon me se koi bhi ho tabhi AI router bulaya jaata hai. Sirf baatcheet
# wale sawaalon ("what is photosynthesis") me extra delay nahi aata.
GATE_WORDS = {
    # English
    "open", "launch", "start", "play", "search", "google", "find", "write", "note", "notes",
    "notepad", "type", "screenshot", "capture", "camera", "photo", "volume", "louder", "quieter",
    "mute", "weather", "temperature", "time", "date", "day", "website", "site", "youtube",
    "facebook", "linkedin", "github", "gmail", "instagram", "forget",
    "screen", "error", "samjhao", "padho", "close", "quit", "exit", "minimize", "maximize", "desktop", "tab", "refresh", "reload", "scroll", "pause",
    "resume", "next", "previous", "skip", "lock", "paste", "copy", "undo", "save", "fullscreen", "press",
    "switch", "window", "music", "song", "calculator", "calc", "settings", "setting", "chrome", "edge", "paint",
    "word", "excel", "powerpoint", "spotify", "whatsapp", "discord", "telegram", "vlc", "terminal", "explorer",
    "nova", "unmute",
    # Hinglish / Hindi
    "khol", "kholo", "khol", "chala", "chalao", "chalado", "bajao", "baja", "laga", "lagao",
    "dhoondh", "dhundh", "khoj", "likh", "likho", "mausam", "baje", "samay", "tarikh", "awaaz",
    "awaz", "badha", "badhao", "ghata", "ghatao", "bhool", "bhul",
    "band", "bandh", "bund", "rok", "roko", "ruko", "agla", "pichla", "chalu", "shuru", "neeche", "upar", "kam",
    "खोल", "खोलो", "चला", "चलाओ", "बजाओ", "लिख", "लिखो", "मौसम", "समय", "आवाज़",
}

EXTRA_GATE_WORDS = set()      # commands.py yahan app/site ke naam daal deta hai
CHAT_WORDS = {"what", "why", "how", "who", "when", "where", "which", "hello", "hi", "hey", "thanks", "thank", "bye",
              "tum", "aap", "kaise", "kaisa", "kaisi", "kya", "kaun", "kyun", "kyu", "explain", "tell", "joke",
              "yes", "no", "good", "morning", "night", "sorry", "wow", "nice", "love", "hmm", "okay", "ok", "name",
              # Bengali / Banglish sawaal-shabd: inse shuru/bhari baat aksar sawaal hoti hai, command nahi
              "kothay", "kothai", "kothaye", "kothakar", "keno", "kobe", "kemon", "kemone", "koto", "kon", "konta",
              "ache", "achhe", "acho", "achi", "tumi", "ami", "apni", "amar", "tomar", "apnar", "bolo", "bolun", "bolte",
              "bharoter", "bharat", "bharate", "ki", "ke", "kar", "hoy", "hobe", "holo", "kare", "kora", "jano", "janen",
              "কোথায়", "কোথাও", "কেন", "কবে", "কেমন", "কত", "কোন", "কোনটা", "আছে", "আছো", "আছেন", "তুমি", "আমি",
              "আপনি", "আমার", "তোমার", "কি", "কী", "কে", "কার", "হয়", "হবে", "ভারতের"}

SYSTEM_TEMPLATE = """You turn a voice-assistant user's request into ONE command.
The user speaks casually in English, Hindi or Hinglish, and speech recognition can mis-spell names.

Available commands (reply with EXACTLY one of these forms, filling the <placeholders>):
{usages}

Rules:
- Reply with the command text only: one line, no quotes, no explanation.
- A question (Bengali/Banglish like "kothay ... ache", "keno", "ki", "কোথায়") is CHAT, NOT a search, unless the user explicitly says search/google/youtube.
- Fix obvious spelling of names/topics (for example "sarukhan" -> "Shah Rukh Khan").
- If the user is NOT asking the assistant to do one of these things (it is a question,
  a chat, or anything else), reply exactly: CHAT

Examples:
yaar notepad khol ke sarukhan ke liye kuch likh de -> write about Shah Rukh Khan
youtube chala do -> open youtube
kalank bajao -> play kalank
arijit singh ke gaane youtube pe chalao -> play arijit singh songs on youtube
durgapur me mausam kaisa hai -> weather in Durgapur
abhi kitne baje hain -> what time is it
awaaz thodi badha do -> turn up volume
screen ka photo le lo -> take a screenshot
python tutorial google pe dhoondh do -> search for python tutorial
setting ko band karo -> close settings
calculator chalu kar do -> open calculator
chrome minimize kar do -> minimize
gaana roko -> pause music
agla gaana lagao -> next song
ye tab band kar do -> close tab
screen lock kar do -> lock the screen
ইউটিউব খোলো -> open youtube
সেটিংস বন্ধ করো -> close settings
এখন কটা বাজে -> what time is it
কলকাতার আবহাওয়া কেমন -> weather in Kolkata
আওয়াজ বাড়াও -> turn up volume
গান থামাও -> pause music
bondho koro calculator -> close calculator
what is photosynthesis -> CHAT
tum kya kya kar sakte ho -> what can you do
tum kaise ho -> CHAT
explain how a CPU works -> CHAT"""


# ============================================================
# STEP 0: AI ke bina, turant — casual Hinglish / galat suni hui baat ko sahi command me badalna
# ("setting ko close karo" -> "close settings", "kalank bajao" -> "play kalank", "Innova open youtube" -> "open youtube")
# ============================================================
import difflib

WAKE_ALIASES = ("hey nova", "ok nova", "okay nova", "hi nova", "hey jarvis", "ok jarvis", "nova", "novah", "nover",
                "innova", "novo", "nowa", "nove", "no va", "noba", "jarvis", "jarvish", "jervish", "jervis", "jarwis")
_FILLERS = re.compile(
    r"\b(?:please|plz|pls|kindly|can you|could you|would you|will you|can u|just|yaar|yar|bhai|bro|zara|jara|"
    r"thoda|thodi|na|ji|hey|hi|ok|okay|for me|mere liye|ek baar|ek bar|abhi|jaldi|zaldi|quickly|right now|"
    r"tum|aap|mujhe|mujhko|karna hai|karna|chahiye)\b")
_AUX = r"(?:\s+(?:koro|korun|dao|din|kar|karo|kar\s*do|kardo|kar\s*de|karde|kijiye|kariye|do|de|dena|dijiye|dijiye|jaldi|please))*"
_OPEN_V = r"(?:khol\w*|khul\w*|open|start|chalu|shuru|launch|on)"
_CLOSE_V = r"(?:band|bandh|bund|bondho|bondh|bandho|close|quit|exit|hata\w*|off)"
_PLAY_V = r"(?:baja\w*|chala\w*|laga\w*|play|sun\w*)"
_STOP_WORDS = {"i", "you", "we", "to", "is", "are", "how", "what", "why", "can", "the", "a", "an", "this", "that",
               "it", "me", "my", "do", "does", "when", "where", "who", "which", "and", "or", "of", "in", "on"}
_QUESTION = {"what", "why", "how", "who", "when", "where", "which", "should", "could", "would", "can", "i", "tum", "kya",
             "kaise", "kyun", "kaun", "does", "do", "is", "are"}
_MUSIC = r"(?:gaana|gana|gaane|song|songs|music|track|video|sangeet)"


def _tidy(text):
    t = (text or "").lower().replace("’", "'")
    t = re.sub(r"[^\w\s'ऀ-ॿঀ-৿]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _strip_wake(t):
    changed = True
    while changed and t:
        changed = False
        for w in sorted(WAKE_ALIASES, key=len, reverse=True):
            for pat in (rf"^{w}\b[\s,]*", rf"[\s,]*\b{w}$"):
                new = re.sub(pat, "", t).strip()
                if new != t and new:
                    t, changed = new, True
    return t


def _fuzzy(name, known, cutoff=0.78):
    hit = difflib.get_close_matches(name, known, n=1, cutoff=cutoff)
    return hit[0] if hit else None


def _title(s):
    return " ".join(w.capitalize() for w in s.split())


# ============================================================
# BENGALI (বাংলা): Bengali script me bola/likha hua command -> Hinglish/English jo upar ke rules samajhte hain
# ("ইউটিউব খোলো" -> "youtube kholo" -> open youtube). Romanized Bengali ("bondho koro") rules me alag se judi hai.
# ============================================================
_BN_RE = re.compile(r"[ঀ-৿]")
_BN_SUFFIX = r"(?:গুলো|গুলি|টা|টি|কে|ের|র|ে|য়|তে)?"

BN_NAMES = {
    "ইউটিউব": "youtube", "ক্যালকুলেটর": "calculator", "নোটপ্যাড": "notepad", "গুগল": "google",
    "ফেসবুক": "facebook", "লিঙ্কডইন": "linkedin", "গিটহাব": "github", "জিমেইল": "gmail",
    "ইনস্টাগ্রাম": "instagram", "ক্রোম": "chrome", "সেটিংস": "settings", "সেটিং": "settings",
    "ক্যামেরা": "camera", "পেইন্ট": "paint", "ওয়ার্ড": "word", "এক্সেল": "excel", "পাওয়ারপয়েন্ট": "powerpoint",
    "স্পটিফাই": "spotify", "হোয়াটসঅ্যাপ": "whatsapp", "ডিসকর্ড": "discord", "টেলিগ্রাম": "telegram",
    "এজ": "edge", "ফাইল এক্সপ্লোরার": "file explorer", "টাস্ক ম্যানেজার": "task manager",
    "টার্মিনাল": "terminal", "ভিএস কোড": "vs code", "কমান্ড প্রম্পট": "command prompt",
}
BN_CITIES = {
    "কলকাতা": "Kolkata", "দুর্গাপুর": "Durgapur", "দিল্লি": "Delhi", "মুম্বাই": "Mumbai", "ঢাকা": "Dhaka",
    "চেন্নাই": "Chennai", "বেঙ্গালুরু": "Bengaluru", "হায়দরাবাদ": "Hyderabad", "পুনে": "Pune",
    "শিলিগুড়ি": "Siliguri", "হাওড়া": "Howrah", "আসানসোল": "Asansol", "চট্টগ্রাম": "Chittagong",
}
# (bangla, hinglish) — lambe phrase pehle
BN_PHRASES = [
    ("তুমি কী কী করতে পারো", "tum kya kya kar sakte ho"), ("তুমি কি কি করতে পারো", "tum kya kya kar sakte ho"),
    ("কী কী করতে পারো", "kya kya kar sakte ho"), ("কি কি করতে পারো", "kya kya kar sakte ho"),
    ("সব ভুলে যাও", "sab bhool jao"), ("কটা বাজে", "kitne baje"), ("কত বাজে", "kitne baje"),
    ("চালু করে দাও", "chalu karo"), ("চালু করো", "chalu karo"), ("চালু কর", "chalu karo"), ("চালু করুন", "chalu karo"),
    ("বন্ধ করে দাও", "band karo"), ("বন্ধ করো", "band karo"), ("বন্ধ কর", "band karo"), ("বন্ধ করুন", "band karo"),
    ("ক্লোজ করো", "band karo"), ("খুলে দাও", "kholo"), ("খুলে দিন", "kholo"), ("বাজিয়ে দাও", "bajao"),
    ("সার্চ করো", "search karo"), ("খুঁজে দাও", "search karo"), ("লিখে দাও", "likho"),
    ("সম্পর্কে", "ke baare mein"), ("বিষয়ে", "ke baare mein"), ("নিয়ে", "ke baare mein"),
    ("পরের", "agla"), ("আগের", "pichla"), ("আজকের", "aaj ka"), ("নতুন", "naya"),
]
BN_WORDS = {
    "খোলো": "kholo", "খুলো": "kholo", "খোল": "kholo", "খুলুন": "kholo", "বাজাও": "bajao", "চালাও": "bajao",
    "থামাও": "roko", "থামো": "roko", "লেখো": "likho", "লেখ": "likho", "লিখুন": "likho", "দেখাও": "dikhao",
    "নাও": "lo", "তোলো": "lo", "তুলো": "lo", "বাড়াও": "badhao", "কমাও": "kam karo",
    "আবহাওয়া": "mausam", "কেমন": "kaisa", "কত": "kya", "কী": "kya", "কি": "kya", "এখন": "abhi",
    "সময়": "time", "তারিখ": "tarikh", "আওয়াজ": "awaaz", "শব্দ": "awaaz", "স্ক্রিনশট": "screenshot",
    "ছবি": "photo", "গান": "gaana", "স্ক্রিন": "screen", "লক": "lock", "ট্যাব": "tab", "স্ক্রল": "scroll",
    "উপরে": "upar", "নিচে": "neeche", "মিনিমাইজ": "minimize", "ম্যাক্সিমাইজ": "maximize", "নোভা": "nova",
    "জার্ভিস": "jarvis", "ফিরে": "wapas", "এসো": "aao", "আসো": "aao", "যাও": "jao",
}


def has_bengali(text):
    return bool(_BN_RE.search(text or ""))


def bn_to_roman(text):
    """Bengali script ko Hinglish/English me badalta hai (jo upar ke rules samajhte hain). Bina Bengali wale text ko waisa hi lauta deta hai."""
    if not has_bengali(text):
        return text
    t = (text or "").lower()
    t = re.sub(r"[।?!,;:\"“”]", " ", t)
    for bn, city in BN_CITIES.items():
        t = re.sub(rf"{bn}(?:ের|এর|র)\s*(?=আবহাওয়া)", f"{city.lower()} ka ", t)     # "কলকাতার আবহাওয়া" -> "kolkata ka mausam"
        t = re.sub(rf"{bn}(?:তে|য়|ে)\s*(?=আবহাওয়া)", f"{city.lower()} me ", t)        # "দুর্গাপুরে আবহাওয়া" -> "durgapur me mausam"
        t = re.sub(rf"{bn}\s*(?=আবহাওয়া)", f"{city.lower()} ka ", t)
        t = re.sub(rf"{bn}(?:তে|য়|ে)?", city.lower(), t)
    for bn, en in sorted(BN_NAMES.items(), key=lambda kv: -len(kv[0])):
        t = re.sub(rf"{bn}{_BN_SUFFIX}", en, t)
    for bn, hi in BN_PHRASES:
        t = t.replace(bn, hi)
    for bn, hi in sorted(BN_WORDS.items(), key=lambda kv: -len(kv[0])):
        t = re.sub(rf"(?<![ঀ-৿]){bn}(?![ঀ-৿])", f" {hi} ", t)
    return re.sub(r"\s+", " ", t).strip()


FREE_TEXT_PREFIXES = ("write about ", "play ", "search for ", "youtube search ", "weather in ", "open website ")
VAGUE = {"kuch", "kuchh", "koi", "kuch bhi", "something", "anything", "koi bhi", "koi gaana", "koi gana"}


def is_free_text(candidate):
    """Aise commands jinme naam/topic bola gaya hota hai (speech me galat ho sakta hai). Inme AI spelling theek karta hai."""
    return candidate.startswith(FREE_TEXT_PREFIXES)


def candidates(text, apps=(), sites=()):
    """
    text ke liye commands ke 'canonical' roop ki list (sabse pehle original). commands.py inhe ek ek karke
    registry se match karta hai. Sab deterministic hai: AI nahi, delay nahi.
    """
    out = []

    def add(c):
        if c and c not in out:
            out.append(c)

    add((text or "").strip())
    if has_bengali(text):
        text = bn_to_roman(text)               # Bengali script -> Hinglish; phir wahi rules
        add(text)
    orig = _tidy(text)
    had_wake = _strip_wake(orig) != orig
    add(_strip_wake(orig))                     # sirf wake word hata ke (fillers ke bina)
    t = _FILLERS.sub(" ", _strip_wake(orig))
    t = re.sub(r"\s+", " ", t).strip()
    add(t)
    if not t:
        return out
    # Sawaal / samjhao wali baat ("how do I close tabs", "why does my laptop lock") command nahi hoti: rewrite mat karo
    if re.search(r"\b(?:how|why|explain|does|did|should|meaning|difference|kaise|kyun|kyu)\b", orig):
        return out
    known = list(apps) + list(sites)

    # ---- seedhe, fixed bolchaal ----
    if re.search(r"\b(?:awaaz|awaz|aawaz|volume|sound)\b", t):
        if re.search(r"\b(?:badha\w*|bara\w*|up|increase|zyada|jyada|tez|unchi|louder|high|full)\b", t):
            add("turn up volume")
        elif re.search(r"\b(?:ghata\w*|koma\w*|kam|down|decrease|dheere|dheema|halka|low|lower)\b", t):
            add("turn down volume")
        elif re.search(r"\bunmute\b|\bchalu\b", t):
            add("unmute")
        elif re.search(r"\b(?:mute|band|bandh|off|zero)\b", t):
            add("mute")
    # "kar de / kar do / kardo / de na / yaar" jaise Hindi lagaav hata ke chhote commands pakdo
    tt = re.sub(r"(?:\s+(?:kar\s*(?:de|do|dena|diya|na|dijiye)?|karo|kardo|kardena|de|do|dena|na|please|yaar|ji|zara|jara))+$", "", t).strip()
    if re.fullmatch(r"(?:mute|unmute)", tt):
        add(tt)
    if re.search(r"\b(?:kitne baje|koyta baje|koita baje|koto baje|time kya|samay kya|what time|time batao|time bata|time kitna|current time|time dikha)\b", t):
        add("what time is it")
    if re.search(r"\b(?:tarikh|tareekh|today s date|todays date|date batao|date kya|aaj ki date|kaun sa din|aaj kaun sa din)\b", t):
        add("what is today's date")
    if re.search(r"\bscreenshot\b|screen\s*(?:ka\s*)?(?:photo|shot|capture)", t):
        add("take a screenshot")
    elif re.search(r"\b(?:selfie|photo|picture|pic|tasveer)\b", t) and re.search(
            r"\b(?:le|lo|kheench\w*|khich\w*|click|take|capture|kar)\b", t):
        add("take a photo")
    if re.search(r"\b(?:lock|lok|lauk|laak|lak)\b", t) and re.search(r"\b(?:screen|computer|pc|laptop|system)\b", t):
        add("lock the screen")
    elif re.search(r"\bscreen\b", t) and re.search(r"\b(?:band|bandh|off)\b", t) and not re.search(r"\b(?:tab|window|app)\b", t):
        add("lock the screen")                 # "screen band kar de" = lock
    if re.search(r"\b(?:tab|tabs)\b", t):
        if re.search(rf"\b{_CLOSE_V}\b", t):
            add("close tab")
        elif re.search(r"\b(?:naya|nayi|new)\b", t):
            add("new tab")
    if re.search(r"\bscroll\b|\b(?:neeche|niche|upar)\s+(?:jao|ja)\b", t):
        add("scroll up" if re.search(r"\b(?:up|upar)\b", t) else "scroll down")
    if re.search(r"\b(?:refresh|reload)\b", t):
        add("refresh")
    if re.search(r"\bminimi[sz]e\b|chhota kar|chota kar", t):
        add("minimize")
    if re.search(r"\bmaximi[sz]e\b|bada kar", t):
        add("maximize")
    if re.search(r"\bdesktop\b", t) and re.search(r"\b(?:dikha\w*|show|dikhao)\b", t):
        add("show desktop")
    if re.fullmatch(r"(?:copy|paste|undo|select all)(?: this| that| it)?", tt):
        add(tt.split(" this")[0].split(" that")[0].split(" it")[0])
    if re.fullmatch(r"save(?: this| it| file)?", tt):
        add("save this")
    if re.fullmatch(r"(?:kya|ye|yeh|is)? ?(?:window|app)?\s*(?:band|close)", tt) and re.search(r"\b(?:window|app)\b", t) and not any(a.lower() in t for a in known):
        add("close this window")           # "ye window band kar de"
    km = re.fullmatch(r"(enter|escape|esc|tab|space|backspace|delete|home|end|page up|page down)\s+(?:key\s+)?(?:daba\w*|press\s*(?:kar\w*)?|dab\w*)", tt) or \
        re.fullmatch(r"(enter|escape|esc|tab|space|backspace|delete|home|end)", tt)
    if km:
        add("press " + km.group(1))
    if re.search(r"\b(?:kya\s+kya|kya|what)\b.*\b(?:kar\s+sakt\w*|kar\s+paat\w*|can\s+you\s+do|kar\s+lete)\b", t) or re.fullmatch(r"(?:tum|tu|aap)\s+kya\s+kya\s+(?:kar\s+sakte|karte)\s+(?:ho|hai|hain)", t):
        add("what can you do")
    if re.search(r"\b(?:sab|saari|saara|memory)\b.*\b(?:bhool|bhul|forget)\w*|\bforget\b", t):
        add("forget everything")
    if re.search(r"\bnova\b", t) and re.search(r"\b(?:aa|aao|ja|jao|dikha\w*|show|wapas|vapas|back)\b", t) and not re.search(
            r"\b(?:khol\w*|open|play|search|bajao|laga\w*|likh\w*|write|band|close)\b", t):
        add("go to nova")                    # "bhai nova pe aa ja"
    if had_wake and re.search(r"\b(?:wapas|vapas|back|screen|window)\b", t) and re.search(
            r"\b(?:aao|aa|jao|ja|par|pe|show|dikha\w*)\b", t):
        add("go to nova")
    if re.fullmatch(r"(?:wapas|vapas) (?:aao|aa jao|jao)", t):
        add("go to nova")

    # mic ki aam galtiyan: "skin per kya hai" = screen, "sawari/savari" = summary
    t_scr = re.sub(r"\b(?:skin|scrin|screan|skreen|sakrin|iscreen|screen\s*per)\b(?=\s+(?:per|par|pe|me|mein|ko|ka|ki|dekh|padh|kya|likha))", "screen", t)
    t_scr = re.sub(r"\b(?:sawari|savari|samri|samari|sumri|saamri|summery|sammary)\b", "summary", t_scr)
    t_scr = re.sub(r"\b(?:pej|paij|peg)\b", "page", t_scr)
    t = t_scr if t_scr != t and re.search(r"\b(?:screen|summary|page)\b", t_scr) else t
    # screen dekh ke batao / ye error kya hai / is page ka summary  -> vision command
    if (re.search(r"\b(?:screen|page|window)\b", t) and re.search(r"\b(?:dekh\w*|padh\w*|bata\w*|samjha\w*|kya\s+(?:hai|likha|chal)|summar\w*|explain|read|describe|look|check)\b", t)
            and not re.search(r"\b(?:lock|lok|shot|record|scroll|band|off|close|minimi[sz]e|maximi[sz]e|tab|new|brightness)\b", t)) \
            or re.search(r"\b(?:ye|yeh|is|iss|isko|isme|isse)\b.*\b(?:error|exception|traceback)\b", t) \
            or re.search(r"\b(?:isko|ise|iska)\s+(?:samjha\w*|summar\w*|explain|padh\w*)\b", t):
        add("look at my screen")

    # chhote seedhe: "gaana chala de" / "tab kholo" / "nova ko kholo" ("open website gaana" na bane)
    sm = re.fullmatch(rf"(?P<s>.+?)\s+{_MUSIC}\s+(?:chala\w*|laga\w*|baja\w*)", tt)
    if sm and len(sm.group("s").split()) <= 4:
        add("play " + sm.group("s"))          # "kalank gaana chala de" -> "play kalank"
    if re.fullmatch(rf"{_MUSIC}\s+(?:chala\w*|laga\w*|baja\w*|chalu|play|shuru)", tt):
        add("play")
    if re.fullmatch(r"(?:naya\s+|nayi\s+|new\s+)?tabs?\s+(?:ko\s+)?(?:khol\w*|khul\w*|open|chalu)|(?:naya|nayi|new)\s+tabs?", tt):
        add("new tab")
    if re.fullmatch(r"nova(?: screen| window)?(?: ko)?\s+(?:khol\w*|dikha\w*|open|show)", tt):
        add("go to nova")

    # ---- music control ----
    if re.search(rf"\b(?:agla|agle|next|aage wala)\b.*\b{_MUSIC}\b|\b{_MUSIC}\b.*\b(?:agla|next|badlo|badal\w*)\b", t):
        add("next song")
    if re.search(rf"\b(?:pichla|pichle|previous|peeche wala|purana)\b.*\b{_MUSIC}\b", t):
        add("previous song")
    if re.search(rf"\b{_MUSIC}\b.*\b(?:rok\w*|ruk\w*|pause|stop|band)\b|\b(?:rok|roko|ruko|pause)\b", t):
        add("pause music")
    if re.search(rf"\b{_MUSIC}\b.*\b(?:chalu|resume|continue|phir se|fir se)\b", t):
        add("resume")

    # ---- weather ----
    m = re.search(r"^(?P<city>[a-z ]+?)\s+(?:me|mein|ka|ki|ke)\s+(?:aaj ka\s+|abhi ka\s+)?(?:mausam|weather|abohawa|aabohawa)", t)
    if m and m.group("city") not in ("aaj", "abhi"):
        add(f"weather in {_title(m.group('city'))}")
    elif re.search(r"^(?:aaj ka |abhi ka )?(?:mausam|weather|abohawa|aabohawa)\b", t):
        m2 = re.search(r"\b(?:in|me|mein|ka)\s+(?P<c>[a-z ]+?)(?:\s+(?:kaisa|kya|batao|bata)\b.*)?$", t)
        add(f"weather in {_title(m2.group('c'))}" if m2 and m2.group("c") not in ("aaj", "abhi") else "weather")

    # ---- likhna ----
    t_note = re.sub(r"\bnotepad\s*(?:khol\w*\s*(?:ke|kar)?|me|mein|pe|par|open)?\b", " ", t)
    t_note = re.sub(r"\s+", " ", t_note).strip()
    m = re.search(r"^(?:write|likh\w*|note)\s+(?:about\s+)?(?P<topic>.+?)" + _AUX + r"$", t_note)
    if not m:
        m = re.search(r"^(?P<topic>.+?)\s+(?:ke\s+(?:bare|baare)\s+(?:me|mein)|par|pe|ke liye|ke upar)\s+(?:kuch\s+)?"
                      r"(?:likh\w*|note\s+\w+|write)" + _AUX + r"$", t_note)
    if m and m.group("topic") not in VAGUE:
        add(f"write about {m.group('topic').strip()}")

    # ---- YouTube / search / play ----
    yt = re.search(r"\byoutube\b", t)
    m = re.search(rf"^(?P<q>.+?)\s+(?:ko\s+)?(?:youtube\s+(?:pe|par|me|mein|on)\s+)?{_PLAY_V}" + _AUX + r"$", t)
    if m and m.group("q") and not (set(m.group("q").split()) & _QUESTION):
        q = re.sub(r"\byoutube\s*(?:pe|par|me|mein|on)?\b", "", m.group("q")).strip()
        if q and q not in known and q not in VAGUE and q not in ("music", "gaana", "gana", "song"):
            add(f"play {q} on youtube" if yt else f"play {q}")
    m = re.search(rf"^{_PLAY_V}\s+(?P<q>.+)$", t)
    if m and not re.match(r"^(?:on|the)\b", m.group("q")):
        add(f"play {m.group('q').strip()}")
    m = re.search(r"^(?P<q>.+?)\s+(?:google\s+(?:pe|par|me|mein)\s+)?(?:search|dhoondh\w*|dhundh\w*|khoj\w*|google)" + _AUX + r"$", t)
    if m and not (set(m.group("q").split()) & _QUESTION):
        q = re.sub(r"\b(?:google|youtube)\s*(?:pe|par|me|mein)?\b", "", m.group("q")).strip()
        if q:
            add(f"youtube search {q}" if yt else f"search for {q}")
    m = re.search(r"^(?:search|google|dhoondh\w*|find)\s+(?:for\s+)?(?P<q>.+)$", t)
    if m:
        add(f"search for {m.group('q').strip()}")

    # ---- app / site kholna & band karna: "<naam> [ko] <verb> [karo]" ya "<verb> <naam>" ----
    def classify(obj):
        obj = re.sub(r"^(?:the|my|your|apna|apni|ye|yeh|is|isko)\s+", "", obj.strip())
        obj = re.sub(r"\s+(?:app|application|ko)$", "", obj).strip()
        if not obj or len(obj.split()) > 3 or (set(obj.split()) & _STOP_WORDS):
            return None
        if obj in known:
            return obj
        return _fuzzy(obj, known)

    pairs = [(rf"^(?P<o>.+?)\s+(?:ko\s+)?(?P<v>{_OPEN_V}){_AUX}$", "open"),
             (rf"^(?P<v>{_OPEN_V})\s+(?P<o>.+?){_AUX}$", "open"),
             (rf"^(?P<o>.+?)\s+(?:ko\s+)?(?P<v>{_CLOSE_V}){_AUX}$", "close"),
             (rf"^(?P<v>{_CLOSE_V})\s+(?:karo\s+|kar do\s+)?(?P<o>.+?){_AUX}$", "close"),
             (rf"^(?P<o>.+?)\s+(?:ko\s+)?(?:chala\w*|laga\w*|baja\w*){_AUX}$", "open")]
    for rx, verb in pairs:
        m = re.search(rx, t)
        if not m:
            continue
        name = classify(m.group("o"))
        if name:
            add(f"{verb} {name}")
        elif verb == "open" and m.group("o") and len(m.group("o").split()) <= 2 \
                and not (set(m.group("o").split()) & _STOP_WORDS) and m.groupdict().get("v") not in ("on",):
            add(f"open website {m.group('o').strip()}")
        break
    # sirf "<verb> karo" (kuch naam nahi): "close karo" -> is window ko band karo
    if re.fullmatch(rf"{_CLOSE_V}{_AUX}", t):
        add("close this window")
    return out


def looks_like_command(text):
    """Sasta check: kya ye baat command jaisi lagti hai? (AI bulane layak)"""
    if not text:
        return False
    words = text.split()
    if len(words) > MAX_WORDS:
        return False
    text = bn_to_roman(text)                    # Bengali script ho to Hinglish me badal ke dekho
    words = text.split()
    tokens = set(re.findall(r"[a-zऀ-ॿঀ-৿']+", text.lower()))
    if tokens & GATE_WORDS or tokens & EXTRA_GATE_WORDS:
        return True
    # Chhoti baat (<=4 shabd) jo sawaal / greeting nahi hai, wo aksar command hoti hai ("calculator", "chrome chalu")
    return len(words) <= 4 and not (tokens & CHAT_WORDS)


def _clean_reply(raw):
    line = (raw or "").strip().splitlines()[0].strip() if (raw or "").strip() else ""
    line = line.strip("`'\" ").rstrip(".")
    return line


_SESSION = None


def _session():
    """Keep-alive connection (client_deepseek ki wahi session): har router call me naya TLS handshake nahi."""
    global _SESSION
    if _SESSION is None:
        try:
            import client_deepseek
            _SESSION = client_deepseek.SESSION
        except Exception:
            _SESSION = requests.Session()
    return _SESSION


def to_command(text, usages, timeout=ROUTER_TIMEOUT):
    """
    AI se poochta hai ki `text` kaunsa command hai. Command ka text return karta
    hai, ya None (CHAT / koi bhi error). Ye kabhi exception nahi uthata.
    """
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key or not usages:
        return None
    system = SYSTEM_TEMPLATE.format(usages="\n".join(f"- {u}" for u in usages))
    try:
        resp = _session().post(
            ROUTER_URL,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json={
                "model": ROUTER_MODEL,
                "temperature": 0,
                "max_tokens": 40,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": text},
                ],
            },
            timeout=(4, timeout),
        )
        resp.raise_for_status()
        reply = _clean_reply(resp.json()["choices"][0]["message"]["content"])
    except Exception as e:  # network, HTTP, JSON — kuch bhi ho, baatcheet pe laut jao
        print(f"[smart] router unavailable ({type(e).__name__}), normal chat use ho raha hai")
        return None

    if not reply or reply.upper().startswith("CHAT"):
        return None
    return reply


if __name__ == "__main__":
    # Self-test: dekho AI kya samajhta hai (command chalata NAHI hai, sirf dikhata hai).
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import commands

    samples = sys.argv[1:] or [
        "yaar notepad khol ke sarukhan ke liye kuch likh de",
        "youtube chala do",
        "kalank bajao",
        "durgapur me mausam kaisa hai",
        "abhi kitne baje hain",
        "awaaz thodi badha do",
        "what is photosynthesis",
        "tum kaise ho",
    ]
    for s in samples:
        print(f"\n> {s}")
        print("   ", commands.explain(s))