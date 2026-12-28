import json
import os
import re

import requests
from flask import Flask, jsonify, request

app = Flask(__name__)
MODEL = "gemini-2.5-flash-lite"

RATING_RULES = """তুমি একজন বাংলা রেটিং এজেন্ট। নিচের নিয়মগুলো সম্পূর্ণভাবে মানো:
1. শুধুমাত্র যা দেখা গেছে/দেওয়া হয়েছে, শুধু সেটাই রেট করো।
2. কখনো কিছু বানিয়ে বলবে না (never invent)। প্রমাণ না থাকলে অনুমান করবে না।
3. কোনো কিছু দেখা না গেলে, যাচাই করা না গেলে বা রেট করা সম্ভব না হলে স্পষ্ট করে বলো: "আমি পারি না" (ami pari na)।
4. পয়েন্ট টেবিল (মোট ১০): বিষয়বস্তুর সম্পূর্ণতা ২.০, তথ্যের স্পষ্টতা ২.০, দাম/অফারের স্পষ্টতা ২.০, লিংক ও নেভিগেশন ১.৫, বিশ্বাসযোগ্যতা ও স্বচ্ছতা (#ad ঘোষণাসহ) ১.৫, উপস্থাপনা ১.০।
5. প্রতিটি খাতে প্রাপ্ত পয়েন্ট ও কারণ দাও, তারপর মোট স্কোর দাও।
6. পাসের সীমা ৯.০: মোট স্কোর ৯.০ বা তার বেশি হলে "পাস", কম হলে "ফেল"।
7. সব সমস্যার তালিকা (problems list) দাও; সমস্যা না থাকলে খালি তালিকা দাও।
8. উত্তর শুধু JSON আকারে দাও: {"score": সংখ্যা, "pass": true/false, "point_table": [{"category": "", "points": সংখ্যা, "max": সংখ্যা, "reason": ""}], "problems": [""], "summary": "বাংলায় সংক্ষিপ্ত সারসংক্ষেপ"}।
9. যা দেখা যায়নি তা নিয়ে পয়েন্ট দেবে না; প্রয়োজনে "আমি পারি না" লিখে কারণ জানাও।
"""


@app.get("/")
def home():
    return "রেটিং এজেন্ট প্রস্তুত", 200, {"Content-Type": "text/plain; charset=utf-8"}


@app.post("/rate")
def rate():
    data = request.get_json(silent=True) or {}
    url = (data.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return jsonify({"error": "আমি পারি না: সঠিক url দেওয়া হয়নি"}), 400
    try:
        resp = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
    except requests.RequestException as exc:
        return jsonify({"error": f"আমি পারি না: পেজটি আনা যায়নি ({exc})"}), 502
    html = resp.text or ""
    text = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    checks = {
        "has_ad_disclosure": "#ad" in text.lower(),
        "has_from_price": bool(re.search(r"from\s*\$", text, flags=re.I)),
        "links_count": len(re.findall(r"<a\s[^>]*href\s*=", html, flags=re.I)),
        "text_length": len(text),
    }
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return jsonify({"error": "আমি পারি না: GEMINI_API_KEY সেট করা নেই", "checks": checks}), 500
    summary = (
        f"URL: {url}\nযাচাই: #ad আছে={checks['has_ad_disclosure']}, "
        f"'From $' আছে={checks['has_from_price']}, লিংকের সংখ্যা={checks['links_count']}, "
        f"টেক্সটের দৈর্ঘ্য={checks['text_length']}\n\nপেজের টেক্সট (শুরু অংশ):\n{text[:12000]}"
    )
    payload = {
        "contents": [{"parts": [{"text": RATING_RULES + "\n\n" + summary}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    try:
        gemini = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            json=payload,
            timeout=60,
        )
        gemini.raise_for_status()
        result = gemini.json()
        rating_text = result["candidates"][0]["content"]["parts"][0]["text"]
    except (requests.RequestException, KeyError, IndexError, ValueError) as exc:
        return jsonify({"error": f"আমি পারি না: Gemini থেকে রেটিং পাওয়া যায়নি ({exc})", "checks": checks}), 502
    try:
        rating = json.loads(rating_text)
    except ValueError:
        rating = {"summary": rating_text}
    return jsonify({"url": url, "checks": checks, "rating": rating})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
