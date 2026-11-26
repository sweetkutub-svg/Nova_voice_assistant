import time
import os
import io
import re
import shutil
import subprocess
import queue
import threading
import wave
import pygame
import tempfile
import pyttsx3
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from dotenv import load_dotenv
from elevenlabs import ElevenLabs
from gtts import gTTS

load_dotenv()  # .env file se environment variables load karega

pygame.mixer.init()

ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY")

if not ELEVENLABS_API_KEY:
    raise ValueError(
        "ELEVENLABS_API_KEY not set. Add it to a .env file next to this "
        "script, e.g.:\n  ELEVENLABS_API_KEY=your_key_here"
    )

client = ElevenLabs(api_key=ELEVENLABS_API_KEY)

VOICE_ID = "pNInz6obpgDQGcFmaJgB"   # Adam (Male)
MODEL_ID = "eleven_turbo_v2_5"      # fast/low-latency model

TTS_PROVIDER = os.environ.get("TTS_PROVIDER", "elevenlabs").lower()

# Online TTS (ElevenLabs/gTTS) ko itna time dete hain, warna turant
# Piper (local) pe fallback kar jaate hain.
TTS_TIMEOUT_SECONDS = 8
PIPER_TIMEOUT_SECONDS = 10
PLAYBACK_MAX_SECONDS = 60

# 🔹 Piper voice models — .onnx files jervish.py wale hi folder me
#    hone chahiye (jaha se "python jervish.py" chalate ho). Naam .env
#    se override bhi kar sakte ho agar alag jagah rakhi hon.
PIPER_EN_MODEL = os.environ.get("PIPER_EN_MODEL", "en_US-ryan-medium.onnx")
PIPER_HI_MODEL = os.environ.get("PIPER_HI_MODEL", "hi_IN-rohan-medium.onnx")
PIPER_BN_MODEL = os.environ.get("PIPER_BN_MODEL", "bn_BD-google-medium.onnx")     # Bengali (rhasspy/piper-voices: bn/bn_BD/google/medium)
PIPER_AVAILABLE = shutil.which("piper") is not None

# 🔹 Piper ko IN-PROCESS chalao: voice model ek baar memory me load hota hai
#    aur har sentence pe dobara load nahi hota (pehle har sentence pe
#    "piper" command naya process banata tha aur ~2.5s sirf model load me
#    jaate the). Band karna ho to .env me PIPER_INPROCESS=0.
PIPER_INPROCESS = os.environ.get("PIPER_INPROCESS", "1") != "0"
_piper_voices = {}
_piper_load_lock = threading.Lock()
_piper_synth_lock = threading.Lock()
_piper_inprocess_warned = False

_executor = ThreadPoolExecutor(max_workers=2)


def _is_devanagari(text):
    """Check karta hai ki text me Hindi (Devanagari script) characters hain."""
    return any("\u0900" <= ch <= "\u097F" for ch in text)


def _generate_gtts_bytes(text):
    buf = io.BytesIO()
    tts = gTTS(text=text, lang="en")
    tts.write_to_fp(buf)
    return buf.getvalue(), "mp3"


def _generate_elevenlabs_bytes(text):
    audio_stream = client.text_to_speech.convert(
        voice_id=VOICE_ID,
        model_id=MODEL_ID,
        text=text
    )
    return b"".join(audio_stream), "mp3"


def _load_piper_voice(model):
    """Voice ko ek baar load karke cache me rakhta hai."""
    with _piper_load_lock:
        voice = _piper_voices.get(model)
        if voice is None:
            from piper import PiperVoice
            voice = PiperVoice.load(model)   # config = model + ".json" khud dhoondh leta hai
            _piper_voices[model] = voice
        return voice


PIPER_LENGTH_SCALE = os.environ.get("PIPER_LENGTH_SCALE", "").strip()     # e.g. 1.15 = thoda dheere, 0.9 = thoda tez


def _piper_syn_config():
    """.env me PIPER_LENGTH_SCALE ho to bolne ki speed set karta hai; warna None (voice ka default)."""
    if not PIPER_LENGTH_SCALE:
        return None
    try:
        from piper import SynthesisConfig
        return SynthesisConfig(length_scale=float(PIPER_LENGTH_SCALE))
    except Exception:
        return None


def _generate_piper_inprocess(text, model):
    """Piper Python API se (CLI process banaye bina) wav bytes banata hai."""
    voice = _load_piper_voice(model)
    buf = io.BytesIO()
    with _piper_synth_lock:
        with wave.open(buf, "wb") as wf:
            if hasattr(voice, "synthesize_wav"):
                syn = _piper_syn_config()
                if syn is not None:
                    voice.synthesize_wav(text, wf, syn_config=syn)
                else:
                    voice.synthesize_wav(text, wf)      # piper-tts 1.3+
            else:
                voice.synthesize(text, wf)          # purana piper-tts (1.2.x)
    data = buf.getvalue()
    if len(data) < 100:
        raise RuntimeError("Piper ne khali audio banaya")
    return data, "wav"


def _warm_up_piper():
    """Background me dono voices load + ek chhota test — taaki pehle hi command pe delay na aaye."""
    for model, sample in ((PIPER_EN_MODEL, "Ready."), (PIPER_HI_MODEL, "तैयार।"), (PIPER_BN_MODEL, "প্রস্তুত।")):
        try:
            if os.path.exists(model):
                _generate_piper_inprocess(sample, model)
        except Exception as e:
            print(f"Piper warm-up skipped ({os.path.basename(model)}): {e}")


def _generate_piper_bytes(text):
    """
    Piper se local, offline, fast audio generate karta hai. Text me
    Devanagari (Hindi) characters hain to Hindi voice use karta hai,
    warna English voice.

    IMPORTANT: Windows pe Piper ka andar wala Python UTF-8 ki jagah
    system ka purana codepage (cp1252) use kar leta hai jo Devanagari
    text ko corrupt kar deta hai — isliye PYTHONUTF8=1 env variable
    zaroori hai (verified fix).
    """
    if _is_bengali(text):
        model = PIPER_BN_MODEL
    elif _is_devanagari(text):
        model = PIPER_HI_MODEL
    else:
        model = PIPER_EN_MODEL

    if not os.path.exists(model):
        raise RuntimeError(f"Piper voice model not found: {model}")

    # 1) Tez raasta: in-process (model memory me loaded rehta hai)
    global _piper_inprocess_warned
    if PIPER_INPROCESS:
        try:
            return _generate_piper_inprocess(text, model)
        except Exception as e:
            if not _piper_inprocess_warned:
                _piper_inprocess_warned = True
                print(f"Piper in-process fail ({e}) — purane CLI tareeke pe ja raha hu (slow).")

    # 2) Purana raasta: "piper" command (har baar naya process)
    if not PIPER_AVAILABLE:
        raise RuntimeError("Piper is not installed (pip install piper-tts)")

    with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as tmp:
        filename = tmp.name

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    try:
        result = subprocess.run(
            ["piper", "--model", model, "--output_file", filename],
            input=text.encode("utf-8"),
            capture_output=True,
            env=env,
            timeout=PIPER_TIMEOUT_SECONDS,
        )
        if result.returncode != 0:
            raise RuntimeError(f"Piper failed: {result.stderr.decode(errors='ignore')}")

        with open(filename, "rb") as f:
            data = f.read()
        return data, "wav"
    finally:
        try:
            os.remove(filename)
        except OSError:
            pass


def _generate_offline_bytes(text):
    """
    Windows SAPI (pyttsx3) — 100% offline, kabhi fail/timeout nahi hota.
    Final safety net hai — sabse robotic, par hamesha kaam karta hai.
    """
    with tempfile.NamedTemporaryFile(delete=False, suffix=".wav") as tmp:
        filename = tmp.name
    try:
        engine = pyttsx3.init()
        engine.save_to_file(text, filename)
        engine.runAndWait()
        engine.stop()
        with open(filename, "rb") as f:
            data = f.read()
        return data, "wav"
    finally:
        try:
            os.remove(filename)
        except OSError:
            pass


def _try_online_provider(text):
    generator = _generate_gtts_bytes if TTS_PROVIDER == "gtts" else _generate_elevenlabs_bytes
    future = _executor.submit(generator, text)
    return future.result(timeout=TTS_TIMEOUT_SECONDS)


_EMOJI_PATTERN = re.compile(
    "["
    "\U0001F600-\U0001F64F"  # emoticons
    "\U0001F300-\U0001F5FF"  # symbols & pictographs
    "\U0001F680-\U0001F6FF"  # transport & map symbols
    "\U0001F1E0-\U0001F1FF"  # flags
    "\U00002700-\U000027BF"  # dingbats
    "\U0001F900-\U0001F9FF"  # supplemental symbols & pictographs
    "\U00002600-\U000026FF"  # misc symbols
    "\U0001FA70-\U0001FAFF"  # symbols & pictographs extended-A
    "\U0001F7E0-\U0001F7FF"  # coloured circles/squares
    "\U00002B00-\U00002BFF"  # arrows, stars
    "\U00002300-\U000023FF"  # misc technical
    "‍️︎⃣"  # emoji joiner / variation selectors
    "]+",
    flags=re.UNICODE,
)


def _clean_text_for_speech(text):
    """
    TTS ko bolne se pehle text saaf karta hai: markdown ([link](url), **bold**, # headers, `code`, bullets),
    bare URLs aur emoji hata deta hai. Warna TTS unhe literally bolta hai ("h t t p s colon slash..."),
    jisse lambe jawab me awaaz/speed ulti-seedhi ho jaati hai.
    """
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)            # code block bolne layak nahi
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)                  # ![image](url) -> hata do
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)               # [text](url) -> text
    text = re.sub(r"https?://\S+|www\.\S+", " ", text)                  # bare URL hatao
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)                        # **bold** -> bold
    text = re.sub(r"\*(.*?)\*", r"\1", text)                            # *italic* -> italic
    text = re.sub(r"__(.*?)__", r"\1", text)
    text = re.sub(r"(?<!\w)_(.*?)_(?!\w)", r"\1", text)
    text = re.sub(r"`(.*?)`", r"\1", text)                              # `code` -> code
    text = re.sub(r"^\s*#+\s*", "", text, flags=re.MULTILINE)           # # Headers
    text = re.sub(r"^\s*(?:[-*+•]|\d+[.)])\s+", "", text, flags=re.MULTILINE)   # bullets / numbering
    text = text.replace("*", " ").replace("#", " ").replace("~", " ").replace("|", " ")
    text = re.sub(r"\s*[—–]+\s*", ", ", text)                           # dash -> halka pause
    text = _EMOJI_PATTERN.sub("", text)                                 # emoji hatao
    text = re.sub(r"([!?.,])\1{1,}", r"\1", text)                       # "!!!" / "..." -> ek
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


MAX_TTS_CHARS = int(os.environ.get("MAX_TTS_CHARS", "220") or 220)


def _split_for_tts(text, limit=None):
    """
    Bahut lambe tukde ko comma/space par chhote tukdon me todta hai (<= limit chars). Piper lambi line ko ek
    saans me bolne ki koshish karta hai jisse awaaz/speed ulti-seedhi ho jaati hai; chhote tukde hamesha ek jaise bolte hain.
    """
    limit = limit or MAX_TTS_CHARS
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    pieces, current = [], ""
    for part in re.split(r"(?<=[.!?,;:।])\s+", text):
        if len(part) > limit:                                           # bina punctuation ka lamba hissa: shabdon par todo
            words, chunk = part.split(), ""
            for w in words:
                if chunk and len(chunk) + 1 + len(w) > limit:
                    pieces.append(chunk)
                    chunk = w
                else:
                    chunk = f"{chunk} {w}".strip()
            part = chunk
        if current and len(current) + 1 + len(part) > limit:
            pieces.append(current)
            current = part
        else:
            current = f"{current} {part}".strip()
    if current:
        pieces.append(current)
    return pieces


def _join_wavs(parts):
    """Kai wav bytes ko ek wav me jodta hai. Sample rate alag ho (Hindi/English voice) to pehle wale par laata hai."""
    frames, params = [], None
    for data in parts:
        with wave.open(io.BytesIO(data), "rb") as w:
            fr = w.readframes(w.getnframes())
            if params is None:
                params = w.getparams()
            elif w.getframerate() != params.framerate:
                import audioop                      # sirf tab, jab voices ka rate alag ho (Python <= 3.12)
                fr = audioop.ratecv(fr, w.getsampwidth(), w.getnchannels(), w.getframerate(), params.framerate, None)[0]
            frames.append(fr)
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams(params)
        w.writeframes(b"".join(frames))
    return out.getvalue()


def _split_by_script(text):
    """
    Hindi (Devanagari) aur English ko alag alag tukdon me baantta hai: [("hi", "मेरा नाम"), ("en", "Jarvis"), ("hi", "है।")].
    Har shabd ki script dekhte hain; sirf punctuation/numbers pichle shabd ki script le lete hain.
    Pehle poora text ek hi voice me padha jaata tha: Hindi character hote hi English shabd bhi Hindi voice me
    (galat uchcharan), ya English text me Hindi shabd English voice me (garbled).
    """
    segments = []
    last = None
    for word in text.split():
        if _is_bengali(word):
            lang = "bn"
        elif _is_devanagari(word):
            lang = "hi"
        elif re.search(r"[A-Za-z]", word):
            lang = "en"
        else:
            lang = last or "en"                       # "123", "—", "?" -> pichle shabd ke saath
        if segments and segments[-1][0] == lang:
            segments[-1][1].append(word)
        else:
            segments.append((lang, [word]))
        last = lang
    return [(lang, " ".join(words)) for lang, words in segments]


def _generate_piper_mixed(piece):
    """Ek chhota tukda: script ke hisaab se Hindi/English voice me bolwao aur jod do."""
    segments = [(l, t) for l, t in _split_by_script(piece) if re.search(r"\w", t)]
    if len(segments) <= 1:
        return _generate_piper_bytes(piece)
    parts = []
    for _lang, seg in segments:
        try:
            data, fmt = _generate_piper_bytes(seg)       # ye khud sahi voice chunta hai (monolingual tukda)
        except Exception as e:
            print(f"TTS: ek tukda skip ({seg[:20]!r}): {e}")
            continue
        if fmt != "wav":
            return _generate_piper_bytes(piece)
        parts.append(data)
    if not parts:
        raise RuntimeError("Piper: koi bhi tukda nahi ban paya")
    return _join_wavs(parts), "wav"


def _generate_piper_chunked(text):
    """Piper: lamba text chhote tukdon me, har tukda script ke hisaab se sahi voice me; sab jod ke ek wav."""
    pieces = _split_for_tts(text)
    if len(pieces) <= 1:
        return _generate_piper_mixed(text)
    parts = []
    for piece in pieces:
        data, fmt = _generate_piper_mixed(piece)
        if fmt != "wav":
            return _generate_piper_bytes(text)
        parts.append(data)
    return _join_wavs(parts), "wav"


# ---------------------------------------------------------------------------
# Bengali (Piper me Bengali voice nahi hai) -> edge-tts (neural, online), fallback gTTS "bn"
# ---------------------------------------------------------------------------
BN_VOICES = [v.strip() for v in os.environ.get("BN_VOICE", "bn-IN-TanishaaNeural,bn-BD-NabanitaNeural").split(",") if v.strip()]
EN_EDGE_VOICE = os.environ.get("EDGE_EN_VOICE", "en-IN-NeerjaNeural")
HI_EDGE_VOICE = os.environ.get("EDGE_HI_VOICE", "hi-IN-SwaraNeural")
BN_TIMEOUT_SECONDS = 12


def _is_bengali(text):
    """Text me Bengali script (\u0980-\u09FF) hai ya nahi."""
    return any("\u0980" <= ch <= "\u09FF" for ch in text)


def _edge_tts_bytes(text, voice):
    """edge-tts se mp3 bytes (async library ko worker thread me chalata hai). Monkeypatch-friendly."""
    import asyncio
    import edge_tts

    async def _run():
        out = bytearray()
        async for chunk in edge_tts.Communicate(text, voice).stream():
            if chunk.get("type") == "audio":
                out.extend(chunk["data"])
        return bytes(out)

    return asyncio.run(_run())


def _split_by_script_bn(text):
    """Bengali / Hindi / English tukde: [("bn","আমি"), ("en","Nova"), ...]."""
    segments, last = [], None
    for word in text.split():
        if _is_bengali(word):
            lang = "bn"
        elif _is_devanagari(word):
            lang = "hi"
        elif re.search(r"[A-Za-z]", word):
            lang = "en"
        else:
            lang = last or "bn"
        if segments and segments[-1][0] == lang:
            segments[-1][1].append(word)
        else:
            segments.append((lang, [word]))
        last = lang
    return [(l, " ".join(w)) for l, w in segments]


def _edge_segment(lang, seg):
    voices = BN_VOICES if lang == "bn" else [HI_EDGE_VOICE if lang == "hi" else EN_EDGE_VOICE]
    last_err = None
    for voice in voices:
        try:
            data = _edge_tts_bytes(seg, voice)
            if data:
                return data
        except Exception as e:
            last_err = e
    raise RuntimeError(f"edge-tts fail ({lang}): {last_err}")


def _generate_bengali_edge(text):
    parts = []
    for lang, seg in _split_by_script_bn(text):
        if not re.search(r"\w", seg):
            continue
        parts.append(_edge_segment(lang, seg))
    if not parts:
        raise RuntimeError("edge-tts: kuch nahi bana")
    return b"".join(parts), "mp3"


def _generate_bengali_gtts(text):
    buf = io.BytesIO()
    gTTS(text=text, lang="bn").write_to_fp(buf)
    return buf.getvalue(), "mp3"


def _generate_bengali(text):
    """Sirf FALLBACK (Piper Bengali model na mile to): edge-tts -> gTTS(bn), dono online."""
    try:
        return _executor.submit(_generate_bengali_edge, text).result(timeout=BN_TIMEOUT_SECONDS * 2)
    except Exception as e:
        print(f"TTS: Bengali edge-tts failed ({e}), trying gTTS(bn)...")
    return _executor.submit(_generate_bengali_gtts, text).result(timeout=TTS_TIMEOUT_SECONDS)



def _generate_audio(text):
    """
    Fallback chain (Piper primary — fast, free, local):
      1. Piper — local, fast, English + Hindi dono, no cost/quota.
      2. Online provider (ElevenLabs/gTTS) — sirf tab agar Piper na chale
         (model missing, ya piper install na ho).
      3. pyttsx3 — 100% offline, guaranteed kaam karega (final safety net).
    Returns: (audio_bytes, format) jahan format 'mp3' ya 'wav' hai.
    """
    text = _clean_text_for_speech(text)
    if not re.search(r"\w", text):
        raise ValueError(f"bolne layak text nahi hai: {text[:30]!r}")      # khali / sirf symbols: koi voice nahi chalani

    try:
        return _generate_piper_chunked(text)            # English / Hindi / Bengali — teeno Piper (local)
    except Exception as e:
        print(f"TTS: Piper failed for {text[:40]!r} ({str(e).strip().splitlines()[-1] if str(e).strip() else e}), trying online provider...")

    if _is_bengali(text):                               # Piper Bengali model missing: tabhi online (edge-tts / gTTS bn)
        try:
            return _generate_bengali(text)
        except Exception as e:
            print(f"TTS: Bengali online voices failed ({e}), offline voice se kaam chalate hain.")
            return _generate_offline_bytes(text)

    try:
        return _try_online_provider(text)
    except FutureTimeoutError:
        print(f"TTS: online provider took longer than {TTS_TIMEOUT_SECONDS}s, using offline voice instead.")
    except Exception as e:
        print(f"TTS: online provider failed ({e}), using offline voice instead.")

    return _generate_offline_bytes(text)


def _play_audio_bytes(audio_bytes, fmt):
    """Audio bytes ko speaker pe bajata hai (aur khatam hone tak ruka rehta hai)."""
    filename = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=f".{fmt}") as tmp:
            filename = tmp.name
        with open(filename, "wb") as f:
            f.write(audio_bytes)

        pygame.mixer.music.stop()
        pygame.mixer.music.unload()
        pygame.mixer.music.load(filename)
        pygame.mixer.music.play()

        waited = 0.0
        while pygame.mixer.music.get_busy():
            time.sleep(0.05)
            waited += 0.05
            if waited > PLAYBACK_MAX_SECONDS:
                print("TTS Error: playback exceeded max wait, stopping.")
                pygame.mixer.music.stop()
                break

        pygame.mixer.music.unload()
    except Exception as e:
        print("TTS Error:", e)
    finally:
        if filename:
            try:
                os.remove(filename)
            except OSError:
                pass


def speak(text):
    """CLI mode ke liye — server pe hi audio play karta hai."""
    try:
        audio_bytes, fmt = _generate_audio(text)
    except Exception as e:
        print("TTS Error (all fallbacks failed):", e)
        return
    _play_audio_bytes(audio_bytes, fmt)


# ============================================================
# 🔹 PIPELINE: AI sentence-by-sentence likhta hai -> TTS har sentence ka
#    audio banata hai -> playback chalta hai. Teeno ek saath, alag
#    threads me, isliye pehli awaaz jaldi aati hai.
# ============================================================
_DONE = object()


def synthesize_stream(sentences):
    """
    `sentences` (text ka iterator/generator) leta hai aur (text, audio_bytes,
    format) tuples ORDER me yield karta hai. Background me AI aur TTS dono
    chalte rehte hain jab tak aap pichla audio play kar rahe ho.
    """
    sentence_q = queue.Queue()
    audio_q = queue.Queue(maxsize=3)  # TTS bahut aage na nikal jaye

    def reader():
        try:
            for s in sentences:
                if s and s.strip():
                    sentence_q.put(s)
        except Exception as e:
            print(f"Stream error: {e}")
        finally:
            sentence_q.put(_DONE)

    def tts_worker():
        while True:
            s = sentence_q.get()
            if s is _DONE:
                audio_q.put(_DONE)
                return
            try:
                audio, fmt = _generate_audio(s)
            except ValueError as e:                  # khali / sirf symbols wala tukda: chup-chaap chhod do
                print(f"TTS skipped: {e}")
                audio, fmt = None, None
            except Exception as e:
                print(f"TTS Error (all fallbacks failed) for {s[:40]!r}: {e!r}")
                audio, fmt = None, None
            audio_q.put((s, audio, fmt))

    threading.Thread(target=reader, daemon=True).start()
    threading.Thread(target=tts_worker, daemon=True).start()

    while True:
        item = audio_q.get()
        if item is _DONE:
            return
        yield item


def speak_stream(sentences):
    """CLI mode: AI ka streaming jawab bolta jaata hai. Poora text return karta hai."""
    spoken = []
    for text, audio, fmt in synthesize_stream(sentences):
        print(f"Nova: {text}")
        spoken.append(text)
        if audio:
            _play_audio_bytes(audio, fmt)
    return " ".join(spoken)


def get_audio_bytes(text):
    """
    Web mode ke liye — (audio_bytes, format) return karta hai. format
    'mp3' ya 'wav' ho sakta hai, taaki frontend sahi mime type se play
    kare.
    """
    try:
        return _generate_audio(text)
    except ValueError as e:                                  # khali text: chup-chaap koi awaaz nahi
        print(f"TTS skipped: {e}")
        return None, None
    except Exception as e:
        print(f"TTS Error (all fallbacks failed): {e!r}")
        return None, None


# Import hote hi background me Piper ko garam kar do (startup block nahi hota)
if PIPER_INPROCESS:
    threading.Thread(target=_warm_up_piper, daemon=True).start()