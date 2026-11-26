"""
Poora latency check:  python latency_check.py
Ye wahi code chalata hai jo Nova asli me chalata hai (naya pipeline), aur har hisse ka time batata hai:
  A) Router (casual Hinglish ko command me badalna)   B) AI ka pehla sentence   C) Awaaz (TTS) ek sentence
  D) Poora: bolne se pehli awaaz tak (commands.get_reply_stream + synthesize_stream)
"""
import os
import sys
import time
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import client_deepseek as ai          # noqa: E402
import client_elevenlabs as tts       # noqa: E402
import intent_router as ir            # noqa: E402
import commands                       # noqa: E402


def t(label, fn):
    t0 = time.perf_counter()
    try:
        out = fn()
    except Exception as e:
        out = f"ERROR {type(e).__name__}: {e}"
    dt = time.perf_counter() - t0
    print(f"  {label:<46} {dt:5.2f}s")
    return dt, out


print("AI_MODE:", ai.AI_MODE, "| MODEL:", ai.MODEL, "| ROUTER_MODEL:", ir.ROUTER_MODEL)
print("\n== A) Router: casual line ko command banane me (LLM call; seedhe commands me ye skip hota hai) ==")
for u in ["bhai ek gaana laga de kalank wala", "durgapur me mausam kaisa hai", "bharoter kothay balaji company ache"]:
    print(f"  gate: looks_like_command={ir.looks_like_command(u)}  '{u}'")
    t("  router call", lambda u=u: ir.to_command(u, commands.usages()))

print("\n== B) AI: pehla sentence kitni der me (streaming) ==")
for q in ["what is python in one line", "tumhara naam kya hai"]:
    def first():
        t0 = time.perf_counter()
        for s in ai.ask_ai_stream(q):
            return f"{time.perf_counter() - t0:.2f}s -> {s[:50]!r}"
    t(f"first sentence: {q}", first)

print("\n== C) Awaaz: ek sentence ka audio (model pehle se load, jaise Nova me) ==")
tts._generate_audio("Ready.")          # warm
for txt in ["Sure, opening it now.", "ठीक है, मैं अभी खोल रहा हूँ।", "ঠিক আছে, আমি এখনই খুলছি।"]:
    def one(txt=txt):
        a, f = tts._generate_audio(txt); return f"{f}, {len(a)//1024} KB"
    t(txt[:40], one)

print("\n== D) POORA: command bolne ke baad pehli awaaz tak (yehi user ko feel hota hai) ==")
for u in ["what time is it", "mute kar de yaar", "tell me a fun fact", "tumhara naam kya hai"]:
    def full(u=u):
        t0 = time.perf_counter()
        for text, audio, fmt in tts.synthesize_stream(commands.get_reply_stream(u)):
            if audio:
                return f"{time.perf_counter() - t0:.2f}s pehli awaaz -> {text[:40]!r}"
        return "koi awaaz nahi bani"
    t(f"'{u}'", full)

print("""
Padhne ka tarika:
  * A bada (>1.5s)  -> router wala LLM call dheema/fail: ROUTER_MODEL ko tez/sasta model do, ya .env me ROUTER_MODEL badlo.
  * B bada          -> OpenRouter / provider dheema ya rate-limit (429): thodi der baad dobara, ya AI_MODEL badlo.
  * C bada (>1s)    -> Piper dheema: Piper in-process nahi chal raha (CLI fallback). Console me 'Piper in-process fail' dekho.
  * D me 'what time is it' / 'mute' (bina AI) tez hona chahiye (~0.5s). Jo bhi D me 2-3s hai, A+B+C ka jod hai.
""")