"""
Tests: bolne se pehle text ki safai, lambe text ko chhote tukdon me todna, wav jodna.
Chalao:  python -m pytest -q test_tts.py
(Piper / pygame / API keys ki zarurat nahi: wo sab nakli hain.)
"""
import importlib.util
import io
import os
import sys
import types
import wave
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _load_real_tts():
    """
    client_elevenlabs.py ko alag naam se load karo. Audio device / API wale packages (pygame, pyttsx3,
    elevenlabs, gtts) sirf load ke dauran nakli hote hain, phir asli wapas (baaki tests par asar nahi).
    """
    fakes = {
        "pygame": types.SimpleNamespace(mixer=types.SimpleNamespace(init=lambda *a, **k: None)),
        "pyttsx3": types.ModuleType("pyttsx3"),
        "gtts": types.SimpleNamespace(gTTS=object),
        "dotenv": types.SimpleNamespace(load_dotenv=lambda *a, **k: None),
        "elevenlabs": types.SimpleNamespace(ElevenLabs=lambda *a, **k: None),
    }
    saved = {k: sys.modules.get(k) for k in fakes}
    had_key = "ELEVENLABS_API_KEY" in os.environ
    os.environ.setdefault("ELEVENLABS_API_KEY", "test-key")      # module import par key maangta hai
    try:
        sys.modules.update(fakes)
        spec = importlib.util.spec_from_file_location("tts_real", HERE / "client_elevenlabs.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        if not had_key:
            os.environ.pop("ELEVENLABS_API_KEY", None)
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


tts = _load_real_tts()

USER_REPLY = ("Got it! Switching to English conversation mode now. 😊 Since you're a developer, feel free to ask me "
              "anything—code bugs, tech discussions, or even random dev rants! Always happy to geek out. 🔥 What's on "
              "your mind today? 🚀 *(P.S. Your name twin [SK Kutubuddin](https://www.codewithkutub.online) sends good vibes!)*")


def test_cleaning_removes_emoji_links_urls_and_markdown():
    out = tts._clean_text_for_speech(USER_REPLY)
    for bad in ("😊", "🔥", "🚀", "http", "www", "](", "*", "[", "]"):
        assert bad not in out, bad
    assert "SK Kutubuddin" in out and "Got it!" in out          # link ka naam bachta hai, URL nahi
    assert "  " not in out


def test_cleaning_handles_lists_headers_code_and_dashes():
    text = "# Title\n- one\n- two\n1. three\n```python\nprint(1)\n```\nUse `pip install x` now — quickly!!!"
    out = tts._clean_text_for_speech(text)
    assert "print(1)" not in out and "```" not in out and "#" not in out
    assert out.startswith("Title one two three")
    assert "!!!" not in out and "—" not in out


def test_long_text_is_split_into_short_pieces_without_losing_words():
    long_text = " ".join(f"This is sentence number {i}, with a comma and some more words." for i in range(12))
    pieces = tts._split_for_tts(long_text, limit=120)
    assert len(pieces) > 3 and all(len(p) <= 120 for p in pieces)
    assert " ".join(pieces).split() == long_text.split()            # ek bhi shabd nahi gira
    assert tts._split_for_tts("Short one.", limit=120) == ["Short one."]
    nopunct = "word " * 100
    assert all(len(p) <= 120 for p in tts._split_for_tts(nopunct, limit=120))


def _wav(n_frames, value=1, rate=22050):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(value.to_bytes(2, "little", signed=True) * n_frames)
    return b.getvalue()


def test_chunked_piper_joins_pieces_into_one_valid_wav(monkeypatch):
    calls = []

    def fake_piper(piece):
        calls.append(piece)
        return _wav(1000), "wav"
    monkeypatch.setattr(tts, "_generate_piper_bytes", fake_piper)
    monkeypatch.setattr(tts, "MAX_TTS_CHARS", 100)
    text = tts._clean_text_for_speech(USER_REPLY)
    data, fmt = tts._generate_piper_chunked(text)
    assert fmt == "wav" and len(calls) == len(tts._split_for_tts(text, 100)) > 1
    with wave.open(io.BytesIO(data)) as w:
        assert w.getframerate() == 22050 and w.getnframes() == 1000 * len(calls)


def test_short_text_uses_single_piper_call(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "_generate_piper_bytes", lambda p: (calls.append(p), (_wav(10), "wav"))[1])
    tts._generate_piper_chunked("Hello there.")
    assert calls == ["Hello there."]


def test_generate_audio_cleans_before_speaking(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "_generate_piper_bytes", lambda p: (spoken.append(p), (_wav(10), "wav"))[1])
    tts._generate_audio(USER_REPLY)
    joined = " ".join(spoken)
    assert "http" not in joined and "😊" not in joined and "*" not in joined
