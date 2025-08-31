# main.py
from flask import Flask, request, jsonify
from flask_cors import CORS
import whisper
from transformers import pipeline
import requests
from urllib.parse import quote
import tempfile
import os
import re
import difflib
import time

app = Flask(__name__)
CORS(app)

# ----------------- Config / Load models -----------------
PRINT_DEBUG = True

print("Loading Whisper model (speech->text). This may take a while...")
whisper_model = whisper.load_model("base")   # change to "tiny" if you want faster smaller model

print("Loading Flan-T5 model (text generation)...")
qa_model = pipeline(
    "text2text-generation",
    model="google/flan-t5-base",
    device=-1  # CPU
)

print("Models loaded.")

# ----------------- Manual facts & helpers -----------------
MANUAL_FACTS = {
    "prime minister of india": "Narendra Modi",
    "who is prime minister of india": "Narendra Modi",
    "current prime minister of india": "Narendra Modi",
    "president of the united states": "Joe Biden",
    "who is president of the united states": "Joe Biden",
}

def normalize_question(q: str) -> str:
    if not q:
        return ""
    q = q.lower().strip()
    q = re.sub(r"[^\w\s]", " ", q)   # remove punctuation
    q = re.sub(r"\b(the|a|an|please|sir|madam)\b", " ", q)  # remove some stopwords
    q = re.sub(r"\s+", " ", q)
    return q.strip()

def manual_lookup(question: str) -> str:
    qn = normalize_question(question)
    # direct substring match
    for k, v in MANUAL_FACTS.items():
        if k in qn:
            return v
    # fuzzy match to keys
    keys = list(MANUAL_FACTS.keys())
    matches = difflib.get_close_matches(qn, keys, n=1, cutoff=0.7)
    if matches:
        return MANUAL_FACTS[matches[0]]
    return ""

FACT_KEYWORDS = [
    "who is", "who's", "who was", "prime minister", "president",
    "capital", "population", "ceo", "founder", "when was", "when is",
    "date of", "born", "died", "current"
]

def looks_like_fact_query(text: str) -> bool:
    if not text:
        return False
    t = normalize_question(text)
    # if it contains one of the fact keywords, consider it factual
    return any(k in t for k in FACT_KEYWORDS)

# ----------------- Wikipedia helper -----------------
wiki_cache = {}

def wiki_summary(query: str) -> (str, str):
    """Return (title, summary) or (None, "")"""
    q = query.strip()
    if not q:
        return None, ""
    if q in wiki_cache:
        return wiki_cache[q]
    try:
        search_url = "https://en.wikipedia.org/w/api.php?action=opensearch&search=" + quote(q) + "&limit=1&namespace=0&format=json"
        r = requests.get(search_url, timeout=6)
        r.raise_for_status()
        items = r.json()
        title = items[1][0] if items and len(items) > 1 and items[1] else None
        if not title:
            wiki_cache[q] = (None, "")
            return None, ""
        summary_url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(title)
        r2 = requests.get(summary_url, timeout=6)
        r2.raise_for_status()
        js = r2.json()
        extract = js.get("extract", "") or ""
        wiki_cache[q] = (title, extract.strip())
        return title, extract.strip()
    except Exception as e:
        if PRINT_DEBUG:
            print("wiki_summary error:", e)
        return None, ""

# ----------------- Core processing -----------------
def process_question_text(question_text: str, debug: bool = False):
    start = time.time()
    debug_info = {}
    question_text = (question_text or "").strip()
    debug_info['raw_question'] = question_text

    if PRINT_DEBUG:
        print("TRANSCRIBED:", question_text)

    # manual override (loose)
    manual = manual_lookup(question_text)
    debug_info['manual_lookup'] = manual

    if manual:
        debug_info['branch'] = 'manual'
        debug_info['elapsed'] = time.time() - start
        return {"you_said": question_text, "answer": manual, "debug": debug_info} if debug else {"you_said": question_text, "answer": manual}

    # Use wiki fallback for factual questions
    if looks_like_fact_query(question_text):
        debug_info['factual_candidate'] = True
        title, summary = wiki_summary(question_text)
        debug_info['wiki_title'] = title
        debug_info['wiki_summary'] = summary
        if title and summary:
            # produce short first sentence
            first_para = summary.split("\n")[0].strip()
            first_sentence = first_para.split(". ")[0].strip()
            answer = first_sentence
            if len(first_sentence) < 6 and len(first_para) > len(first_sentence):
                answer = first_para
            final = f"{answer} (source: Wikipedia)"
            debug_info['branch'] = 'wikipedia'
            debug_info['elapsed'] = time.time() - start
            return {"you_said": question_text, "answer": final, "debug": debug_info} if debug else {"you_said": question_text, "answer": final}

    # Fallback to model generation
    debug_info['factual_candidate'] = False
    prompt = question_text
    debug_info['using_model_prompt'] = prompt
    if PRINT_DEBUG:
        print("Calling model for:", prompt)
    gen = qa_model(
        prompt,
        max_new_tokens=120,
        do_sample=True,
        temperature=0.4,
        top_p=0.9,
        repetition_penalty=1.5,
        no_repeat_ngram_size=3
    )
    generated = gen[0].get("generated_text", "").strip()
    if not generated:
        generated = "I am not sure about that."
    debug_info['model_output'] = generated
    debug_info['branch'] = 'model'
    debug_info['elapsed'] = time.time() - start
    return {"you_said": question_text, "answer": generated, "debug": debug_info} if debug else {"you_said": question_text, "answer": generated}

# ----------------- Endpoints -----------------
@app.route("/ask", methods=["POST"])
def ask():
    if "audio" not in request.files:
        return jsonify({"error": "No audio file uploaded under 'audio'"}), 400

    audio_file = request.files["audio"]
    suffix = os.path.splitext(audio_file.filename)[1] or ".wav"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp_path = tmp.name
        audio_file.save(tmp_path)

    try:
        # Transcribe
        trans = whisper_model.transcribe(tmp_path)
        question_text = (trans.get("text") or "").strip()
        if PRINT_DEBUG:
            print("Transcription result:", question_text)
        # Process question (debug true for easier visibility)
        result = process_question_text(question_text, debug=True)
        return jsonify(result)
    finally:
        try:
            os.remove(tmp_path)
        except Exception:
            pass

@app.route("/ask-text", methods=["POST"])
def ask_text():
    # Useful for quick debugging without audio
    data = request.get_json() or {}
    question = data.get("question", "")
    if not question:
        return jsonify({"error": "Provide JSON {\"question\": \"...\"}"}), 400
    result = process_question_text(question, debug=True)
    return jsonify(result)

@app.route("/ping")
def ping():
    return jsonify({"status": "ok"})

if __name__ == "__main__":
    print("Starting server on http://0.0.0.0:5000")
    app.run(host="0.0.0.0", port=5000, debug=True)
