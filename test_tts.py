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


# ============================================================
# Hindi + English mix: har hissa apni voice me
# ============================================================
def test_split_by_script_separates_hindi_and_english():
    assert tts._split_by_script("मेरा नाम Jarvis है।") == [("hi", "मेरा नाम"), ("en", "Jarvis"), ("hi", "है।")]
    assert tts._split_by_script("Hello there friend") == [("en", "Hello there friend")]
    assert tts._split_by_script("आप कैसे हैं?") == [("hi", "आप कैसे हैं?")]
    # numbers / punctuation pichle shabd ki script le lete hain
    assert tts._split_by_script("मेरे 5 दोस्त हैं") == [("hi", "मेरे 5 दोस्त हैं")]
    assert tts._split_by_script("Python में 3 loops हैं") == [("en", "Python"), ("hi", "में 3"), ("en", "loops"), ("hi", "हैं")]


def test_mixed_text_uses_matching_voice_for_each_part_in_order(monkeypatch):
    used = []

    def fake_piper(seg):
        used.append(("hi" if tts._is_devanagari(seg) else "en", seg))
        return _wav(500, rate=22050), "wav"
    monkeypatch.setattr(tts, "_generate_piper_bytes", fake_piper)
    data, fmt = tts._generate_piper_chunked("मेरा नाम Jarvis है। My name is Nova और मैं आपकी मदद करूँगा।")
    assert fmt == "wav"
    voices = [v for v, _ in used]
    assert voices == ["hi", "en", "hi", "en", "hi"]
    assert used[1][1] == "Jarvis" and used[3][1] == "My name is Nova"
    with wave.open(io.BytesIO(data)) as w:
        assert w.getnframes() == 500 * len(used)             # sab hisse ek hi awaaz me, kuch gira nahi


def test_pure_english_or_pure_hindi_text_is_single_call(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "_generate_piper_bytes", lambda p: (calls.append(p), (_wav(10), "wav"))[1])
    tts._generate_piper_chunked("Just plain English here.")
    tts._generate_piper_chunked("सिर्फ हिंदी वाक्य।")
    assert calls == ["Just plain English here.", "सिर्फ हिंदी वाक्य।"]


def test_symbol_only_segments_are_not_sent_to_piper(monkeypatch):
    calls = []
    monkeypatch.setattr(tts, "_generate_piper_bytes", lambda p: (calls.append(p), (_wav(10), "wav"))[1])
    tts._generate_piper_mixed("... नमस्ते Nova")
    assert calls == ["नमस्ते", "Nova"]                      # shuru ka "..." Piper ko nahi gaya (wo khali audio par error deta hai)


def test_one_failed_segment_is_skipped_but_rest_still_speaks(monkeypatch):
    def flaky(seg):
        if seg == "Jarvis":
            raise RuntimeError("boom")
        return _wav(100), "wav"
    monkeypatch.setattr(tts, "_generate_piper_bytes", flaky)
    data, _ = tts._generate_piper_mixed("मेरा नाम Jarvis है।")
    with wave.open(io.BytesIO(data)) as w:
        assert w.getnframes() == 200
    monkeypatch.setattr(tts, "_generate_piper_bytes", lambda s: (_ for _ in ()).throw(RuntimeError("all fail")))
    with pytest.raises(RuntimeError):
        tts._generate_piper_mixed("मेरा नाम Jarvis है।")


def test_join_wavs_resamples_if_voices_have_different_rates():
    pytest.importorskip("audioop")                          # Python 3.13+ me audioop nahi hota
    out = tts._join_wavs([_wav(2205, rate=22050), _wav(1600, rate=16000)])
    with wave.open(io.BytesIO(out)) as w:
        assert w.getframerate() == 22050 and abs(w.getnframes() - (2205 + 2200)) < 20


def test_full_pipeline_with_mixed_reply_cleans_then_speaks_each_language(monkeypatch):
    spoken = []
    monkeypatch.setattr(tts, "_generate_piper_bytes", lambda p: (spoken.append(p), (_wav(50), "wav"))[1])
    tts._generate_audio("**मेरा नाम** Nova है 😊 देखो [link](https://x.com) ठीक है।")
    assert spoken == ["मेरा नाम", "Nova", "है देखो", "link", "ठीक है।"]
    assert all("http" not in s and "😊" not in s and "*" not in s for s in spoken)


def test_split_by_script_bn_separates_bengali_hindi_english():
    segs = tts._split_by_script_bn("আমি Nova হই। मेरा नाम ठीक")
    assert [l for l, _ in segs] == ["bn", "en", "bn", "hi"]


def test_bengali_uses_piper_bn_model_not_google(monkeypatch):
    used = []
    monkeypatch.setattr(tts.os.path, "exists", lambda m: True)
    monkeypatch.setattr(tts, "_generate_piper_inprocess", lambda text, model: (used.append((text, model)), (_wav(50), "wav"))[1])
    monkeypatch.setattr(tts, "_edge_tts_bytes", lambda t, v: pytest.fail("online voice nahi chahiye"))
    monkeypatch.setattr(tts, "_generate_bengali_gtts", lambda t: pytest.fail("gTTS nahi chahiye"))
    _, fmt = tts._generate_audio("আমি Nova, তোমার সহকারী।")
    assert fmt == "wav"
    assert used[0] == ("আমি", tts.PIPER_BN_MODEL) and used[1] == ("Nova,", tts.PIPER_EN_MODEL) and used[2][1] == tts.PIPER_BN_MODEL


def test_bengali_online_only_if_piper_model_missing(monkeypatch):
    monkeypatch.setattr(tts.os.path, "exists", lambda m: False)           # bn model file nahi
    monkeypatch.setattr(tts, "_edge_tts_bytes", lambda t, v: b"OK")
    assert tts._generate_audio("আমি ভালো আছি")[0] == b"OK"
    monkeypatch.setattr(tts, "_edge_tts_bytes", lambda t, v: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(tts, "_generate_bengali_gtts", lambda t: (b"G", "mp3"))
    assert tts._generate_audio("আমি ভালো আছি") == (b"G", "mp3")


def test_english_text_never_goes_to_bengali_path(monkeypatch):
    monkeypatch.setattr(tts, "_generate_bengali", lambda t: pytest.fail("galat path"))
    monkeypatch.setattr(tts, "_generate_piper_bytes", lambda p: (_wav(50), "wav"))
    assert tts._generate_audio("Hello there")[1] == "wav"


def test_symbol_only_text_is_skipped_quietly(monkeypatch):
    monkeypatch.setattr(tts, "_generate_piper_chunked", lambda t: pytest.fail("khali text par TTS nahi chalna chahiye"))
    assert tts.get_audio_bytes("?! ...") == (None, None)
    with pytest.raises(ValueError):
        tts._generate_audio("😊 ... --")


if __name__ == "__main__":
    # `python test_tts.py` se seedha chalane par bhi result dikhe
    sys.exit(pytest.main([__file__, "-v"]))