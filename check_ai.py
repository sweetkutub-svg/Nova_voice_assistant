"""AI check: python check_ai.py   -> batata hai key sahi hai, balance hai ya nahi, model chal raha hai ya nahi."""
import os
import requests
from dotenv import load_dotenv

load_dotenv(override=True)
key = (os.environ.get("OPENROUTER_API_KEY") or "").strip().strip('"').strip("'")
model = os.environ.get("AI_MODEL", "deepseek/deepseek-chat")
print("AI_MODE  :", os.environ.get("AI_MODE", "auto (default)"))
print("MODEL    :", model)
if not key:
    raise SystemExit("KEY NAHI MILI: .env me  OPENROUTER_API_KEY=sk-or-...  likho (jervish.py wale folder ki .env)")
print("KEY      :", key[:10] + "..." + key[-4:], f"(len {len(key)})", "" if key.startswith("sk-or-") else " <- 'sk-or-' se shuru nahi hota, shayad galat key")

h = {"Authorization": f"Bearer {key}"}
r = requests.get("https://openrouter.ai/api/v1/auth/key", headers=h, timeout=15)
print("\n[1] key check  ->", r.status_code)
if r.ok:
    d = r.json().get("data", {})
    print("    free tier account:", d.get("is_free_tier"), "| limit:", d.get("limit"), "| used:", d.get("usage"), "| remaining:", d.get("limit_remaining"))
else:
    print("    ", r.text[:200])

r = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=h, timeout=40,
                  json={"model": model, "messages": [{"role": "user", "content": "say hi in one word"}], "max_tokens": 10})
print("\n[2] chat test  ->", r.status_code)
print("    ", r.text[:300])
print("\nMatlab: 200=sab theek | 401=key galat | 402=balance/credits nahi | 429=limit/busy | 404=model ka naam galat")
