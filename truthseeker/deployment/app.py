"""
TruthSeeker — Flask REST API
==============================
Backend service that scores a news claim's credibility and serves the result to
the React frontend.

Verification pipeline (implemented in the /api/verify handler):
  1. Accept raw text, or an uploaded image that is OCR'd to text (Tesseract).
  2. Run the fine-tuned DistilBERT + LoRA model (see inference.py) to get a
     REAL/FAKE probability. If the model is missing, the API returns an error
     instead of a made-up score.
  3. Ask Groq (an LLM) to reason about the claim and return a verdict + score.
  4. Combine the two into a final 0-100 credibility score:
         credibility = 50% ML model + 50% Groq
     which maps to a 3-tier verdict: FAKE / NEEDS REVIEW / REAL.

Cross-cutting concerns handled here:
  • CORS (configurable via CORS_ORIGINS)      • JWT auth for protected routes
  • In-memory response cache (per text+topic) • Simple per-IP rate limiting
  • Best-effort logging of each result to a local SQLite DB

Endpoints:
  POST /api/verify    — analyze text/image and return the credibility breakdown
  GET  /api/health    — liveness + which subsystems are available
  POST /api/register  — create a local account, returns a JWT
  POST /api/login     — authenticate, returns a JWT
  GET  /api/history   — recent verifications (JWT required)
  GET  /api/trends    — verdict counts across all verifications

Start:
  python app.py                            # dev (honours PORT / FLASK_ENV)
  gunicorn -w 4 -b 0.0.0.0:5000 app:app    # production
"""

import os
import io
import json
import base64
import time
import uuid
import sqlite3
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Flask, request, jsonify, g
from flask_cors import CORS
from flask_jwt_extended import (
    JWTManager, create_access_token,
    jwt_required, get_jwt_identity,
)

# OCR is deliberately optional. Text-only verification should still work on a
# machine that does not have the Tesseract binary or Pillow installed; the flag
# below lets /api/health and image uploads report that limitation cleanly.
try:
    import pytesseract
    from PIL import Image
    OCR_AVAILABLE = True
except ImportError:
    OCR_AVAILABLE = False

# HTTP client (used for Groq API calls)
import requests as http_requests

# Inference engine
import sys

# app.py lives in truthseeker/deployment while inference.py lives in
# truthseeker/training, so add that sibling folder before importing. Keeping this
# import here also makes the production entrypoint simple: gunicorn imports
# app:app and the model is loaded once during process startup.
sys.path.insert(0, str(Path(__file__).parent.parent / "training"))
from inference import TruthSeekerInference

# ─── App setup ────────────────────────────────────────────────────────────────

app = Flask(__name__)

# Allow the React frontend origin(s) to call this API from the browser.
# CORS_ORIGINS is a comma-separated list; the defaults cover common local ports.
# In production, set this to the deployed frontend origin instead of using "*";
# the API accepts credentials/JWTs, so broad browser access is best avoided.
cors_origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:3000,http://localhost:8080,http://localhost:5173",
    ).split(",")
    if origin.strip()
]
CORS(app, origins=cors_origins)

# JWT config for /api/register and /api/login. If JWT_SECRET is unset we fall back
# to a random per-process secret — fine for dev, but it invalidates every token on
# restart, so always set JWT_SECRET in production.
app.config["JWT_SECRET_KEY"]       = os.getenv("JWT_SECRET", "change-this-in-production-" + uuid.uuid4().hex)
app.config["JWT_ACCESS_TOKEN_EXPIRES"] = timedelta(hours=24)

jwt = JWTManager(app)

# In-memory state (per process — reset on restart, not shared across gunicorn workers):
# This is intentionally lightweight for local deployment. If the API grows past a
# single-process setup, these two dictionaries should move to Redis or another
# shared store so cache/rate-limit behavior is consistent across workers.
CACHE = {}            # text+topic hash -> previous result, to avoid re-running the model/Groq
REQUEST_COUNTS = {}   # client IP -> recent request timestamps, used for rate limiting

from dotenv import load_dotenv

# ─── Configuration (environment variables / .env) ─────────────────────────────
# Load .env from three locations so the same code works whether it's run from the
# deployment folder, the package root, or the repo root. load_dotenv does not
# overwrite variables already set, so the most specific (deployment) file wins.
_deployment_dir = Path(__file__).resolve().parent
_truthseeker_dir = _deployment_dir.parent
_repo_root_dir = _truthseeker_dir.parent
load_dotenv(_deployment_dir / ".env")
load_dotenv(_truthseeker_dir / ".env")
load_dotenv(_repo_root_dir / ".env")

# Path to the fine-tuned model. A relative MODEL_PATH is resolved against this
# folder; default is truthseeker/model_output/final_model.
_default_model = Path(__file__).resolve().parent.parent / "model_output" / "final_model"
_model_path_raw       = os.getenv("MODEL_PATH", str(_default_model))
MODEL_PATH            = str((_deployment_dir / _model_path_raw).resolve()) if not Path(_model_path_raw).is_absolute() else _model_path_raw

# Optional base model for LoRA adapters (kept local so inference can run offline).
# Normalise a relative path to absolute and pass it back to inference.py via env.
_base_model_path_raw  = os.getenv("TRUTHSEEKER_BASE_MODEL_PATH") or os.getenv("BASE_MODEL_PATH")
if _base_model_path_raw and not Path(_base_model_path_raw).is_absolute():
    os.environ["TRUTHSEEKER_BASE_MODEL_PATH"] = str((_deployment_dir / _base_model_path_raw).resolve())

GROQ_API_KEY          = os.getenv("GROQ_API_KEY")                          # LLM reasoning layer; output is neutral if missing
GROQ_MODEL            = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile") # which Groq model to call
DB_PATH               = os.getenv("DB_PATH", str(Path(__file__).resolve().parent.parent / "truthseeker.db"))
# Without the trained model the API refuses to score text. Set this to true only for
# frontend development: scores are then placeholders and mean nothing.
ALLOW_MOCK_MODEL      = os.getenv("ALLOW_MOCK_MODEL", "false").strip().lower() in ("1", "true", "yes", "on")

if not GROQ_API_KEY:
    print("⚠️ Warning: GROQ_API_KEY missing from environment (.env). Groq reasoning will be neutral.")

# Load the model once at startup (it's expensive — never per request). If loading
# fails (e.g. weights missing), the API still starts but /api/verify returns an error.
print(f"Loading model from {MODEL_PATH}…")
try:
    engine = TruthSeekerInference(MODEL_PATH)
    print("✅ Model loaded.")
except Exception as e:
    print(f"⚠️  Model not loaded: {e} ")
    engine = None


# ─── Database ─────────────────────────────────────────────────────────────────

def get_db():
    """Return a SQLite connection for the current request.

    The connection is cached on Flask's request-scoped ``g`` object so every
    handler in one request reuses the same connection; ``close_db`` disposes of
    it when the request ends. Rows come back as ``sqlite3.Row`` (dict-like).
    """
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, detect_types=sqlite3.PARSE_DECLTYPES)
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(error):
    """Close the per-request DB connection (runs automatically after each request)."""
    db = g.pop("db", None)
    if db is not None:
        db.close()

def init_db():
    """Create tables if they don't exist and back-fill columns on older DBs.

    Runs once at import time. The CREATE statements are idempotent; the ALTER
    loop adds columns that were introduced after the original schema — each is
    wrapped in try/except so re-adding an existing column is a harmless no-op.
    """
    db = sqlite3.connect(DB_PATH)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT DEFAULT 'user',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS verifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            input_type TEXT,
            input_text TEXT,
            nlp_confidence INTEGER,
            credibility_score INTEGER,
            verdict TEXT,
            reasoning TEXT,
            linguistic_flags TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );
        CREATE TABLE IF NOT EXISTS live_trends (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT,
            hit_count INTEGER DEFAULT 1,
            last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    for col_sql in [
        "ALTER TABLE verifications ADD COLUMN topic TEXT",
        "ALTER TABLE verifications ADD COLUMN model_score INTEGER",
        "ALTER TABLE verifications ADD COLUMN groq_score INTEGER",
        "ALTER TABLE verifications ADD COLUMN groq_reasoning TEXT",
    ]:
        try:
            db.execute(col_sql + ";")
        except sqlite3.OperationalError:
            pass
    db.commit()
    db.close()

init_db()


# ─── Helpers ──────────────────────────────────────────────────────────────────

def ocr_extract(image_data: str) -> str:
    """Extract text from base64-encoded image using Tesseract."""
    if not OCR_AVAILABLE:
        return "[OCR not available — install pytesseract and tesseract-ocr]"
    try:
        # The frontend sends image bytes as a base64 string. Decode them, let
        # Pillow identify the image type, then pass the image object to Tesseract.
        img_bytes = base64.b64decode(image_data)
        img = Image.open(io.BytesIO(img_bytes))
        text = pytesseract.image_to_string(img, lang="eng")
        return text.strip()
    except Exception as e:
        return f"[OCR error: {e}]"


def mock_nlp(text: str) -> dict:
    """Placeholder scores for frontend development, used only when ALLOW_MOCK_MODEL=true.

    The response shape mirrors TruthSeekerInference.predict() so the /api/verify
    pipeline does not need a separate branch for mock mode.
    """
    score = min(95, max(10, 60 + len(text) % 30))
    return {
        "label": "REAL" if score > 50 else "FAKE",
        "nlp_confidence": score,
        "real_prob": score / 100,
        "fake_prob": 1 - score / 100,
        "inference_ms": 12.5,
    }

def detect_topic(text: str) -> str:
    """Guess the claim's topic from keyword matches so Groq can adopt a topic-specific
    fact-checker persona. Returns the first matching topic, or 'general'."""
    text_lower = text.lower()

    topics = {
        "health": ["vaccine", "cure", "disease", "covid", "cancer", 
                   "drug", "medical", "virus", "health", "doctor"],
        "political": ["president", "election", "congress", "senate",
                      "government", "policy", "democrat", "republican", 
                      "minister", "parliament"],
        "finance": ["stock", "revenue", "billion", "trillion", "market",
                    "fed", "interest rate", "gdp", "economy", "shares"],
        "science": ["nasa", "research", "study", "scientists", "telescope",
                    "breakthrough", "discovery", "mit", "physics"],
        "conspiracy": ["microchip", "5g", "illuminati", "staged", "lying",
                       "coverup", "secret", "they dont want", "hidden"],
        "sports": ["championship", "goal", "match", "tournament", "player",
                   "transfer", "league", "coach", "win", "score"],
    }
    
    for topic, keywords in topics.items():
        if any(kw in text_lower for kw in keywords):
            return topic
    
    return "general"

# System-prompt personas keyed by topic. The matching persona is injected into
# BASE_PROMPT so Groq evaluates the claim the way a domain fact-checker would.
TOPIC_PROMPTS = {
    "health": """You are a medical fact-checker. Analyze this health claim with focus on:
- Is this claim supported by WHO, CDC, or peer-reviewed research?
- Does it promote dangerous health behavior?
- Are there known scientific consensus positions that contradict this?""",

    "political": """You are a political fact-checker. Analyze this claim with focus on:
- Is this attributed to a real person or institution?
- Can this be verified through official government sources?
- Is there clear political bias or agenda in the framing?""",

    "finance": """You are a financial fact-checker. Analyze this claim with focus on:
- Are the numbers realistic and verifiable?
- Does this match known company reports or economic data?
- Could this be market manipulation or misleading financial information?""",

    "science": """You are a science fact-checker. Analyze this claim with focus on:
- Is this supported by peer-reviewed research or institutional sources?
- Does it contradict established scientific consensus?
- Are the claims exaggerated beyond what research actually shows?""",

    "conspiracy": """You are a misinformation analyst. Analyze this claim with focus on:
- Does this exhibit common conspiracy theory patterns?
- Is there verifiable evidence or only anecdotal claims?
- Does it promote distrust of legitimate institutions without evidence?""",

    "sports": """You are a sports fact-checker. Analyze this claim with focus on:
- Can this be verified through official league or team sources?
- Are the statistics or results realistic?
- Is this breaking news or a known historical fact?""",

    "general": """You are a general fact-checker. Analyze this claim with focus on:
- Is this verifiable through credible mainstream news sources?
- Are there logical inconsistencies in the claim?
- What is the most likely truth based on available evidence?"""
}

# Prompt template sent to Groq. Placeholders are filled by build_groq_prompt().
# It demands a strict JSON object so the reply can be parsed deterministically.
BASE_PROMPT = """
Claim: "{claim}"
Topic: {topic}

TruthSeeker ML Model: {model_score}% fake probability — {model_label}

{topic_prompt}

Respond in this exact JSON format:
{{
  "verdict": "REAL",
  "reasoning": [
    "point 1",
    "point 2",
    "point 3"
  ],
  "confidence": 80,
  "topic": "{topic}"
}}
NOTE: The 'verdict' MUST be exactly one of: REAL, FAKE, UNVERIFIED, or NEEDS REVIEW. The reasoning should be list of strings.
"""

def build_groq_prompt(claim, topic, model_score, model_label):
    """Fill BASE_PROMPT with the claim, resolved topic, and the ML model's read
    (fake % + REAL/FAKE label) so Groq can weigh the model's opinion in its own."""
    return BASE_PROMPT.format(
        claim=claim,
        topic=topic,
        model_score=model_score,
        model_label=model_label,
        topic_prompt=TOPIC_PROMPTS[topic]
    )

def synthesize_groq(text, user_topic, ml_label, ml_conf):
    """Ask Groq to reason about the claim; returns {score, confidence, reasoning, verdict, topic}.

    Never raises: any failure (missing key, bad JSON, auth/rate-limit errors) returns
    a neutral result (score 50 / UNVERIFIED) so /api/verify always has a usable value
    and the pipeline degrades gracefully to model-only scoring.
    """
    # No usable key -> skip the network call and return a neutral, explanatory result.
    if not GROQ_API_KEY or (isinstance(GROQ_API_KEY, str) and GROQ_API_KEY.strip().lower() in ("", "your_key", "your-groq-api-key")):
        return {"score": 50, "confidence": 50, "reasoning": "Groq API key is missing or not set. Add a valid GROQ_API_KEY to your .env file.", "verdict": "UNVERIFIED", "topic": "general"}

    # 1. Topic resolution: auto-detect from the text, or honour a caller-supplied
    #    topic (falling back to "general" if we have no persona for it).
    if not user_topic or user_topic.lower() == "auto":
        topic = detect_topic(text)
    else:
        topic = user_topic.lower()
        if topic not in TOPIC_PROMPTS:
            topic = "general"

    try:
        # 2. Build the prompt and call Groq's OpenAI-compatible chat endpoint. Low
        #    temperature + json_object format keep the reply stable and parseable.
        prompt = build_groq_prompt(
            claim=text,
            topic=topic,
            model_score=ml_conf,
            model_label=ml_label,
        )

        response = http_requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": GROQ_MODEL,
                "messages": [
                    {"role": "system", "content": "You are TruthSeeker's fact-checking reasoning layer. Respond only with valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.3,
                "max_tokens": 400,
                "response_format": {"type": "json_object"},
            },
            timeout=20,
        )
        response.raise_for_status()
        data = response.json()
        # Pull the assistant's message text out of the OpenAI-style response envelope.
        response_text = data.get("choices", [{}])[0].get("message", {}).get("content", "{}")

        # 3. Parse the JSON and sanitise every field we depend on downstream.
        # Groq is prompted to return JSON, but the API boundary is still treated as
        # untrusted: clamp numeric ranges, normalize verdicts, and tolerate either
        # list-style or plain-string reasoning.
        try:
            parsed = json.loads(response_text)
            groq_conf = max(0, min(100, int(parsed.get("confidence", 50))))   # clamp to 0-100
            verdict = str(parsed.get("verdict", "UNVERIFIED")).upper()
            if verdict not in ["REAL", "FAKE", "NEEDS REVIEW"]:
                verdict = "UNVERIFIED"                                         # reject unexpected labels

            # reasoning may arrive as a list of bullet points or a single string.
            reasoning_list = parsed.get("reasoning", [])
            if isinstance(reasoning_list, list):
                reasoning = "\n".join(f"• {r}" for r in reasoning_list)
            else:
                reasoning = str(reasoning_list)

            # Map (verdict, confidence) -> credibility score (0-100, higher = more credible):
            # REAL keeps the confidence, FAKE inverts it, anything else is neutral.
            if verdict == "REAL":
                groq_score = groq_conf
            elif verdict == "FAKE":
                groq_score = 100 - groq_conf
            else:
                groq_score = 50

            return {"score": groq_score, "confidence": groq_conf, "reasoning": reasoning, "verdict": verdict, "topic": topic}
        except json.JSONDecodeError:
            # Reply wasn't valid JSON despite the format hint — degrade to neutral.
            return {"score": 50, "confidence": 50, "reasoning": "Failed to parse Groq JSON response.", "verdict": "UNVERIFIED", "topic": topic}

    except Exception as e:
        # Network/HTTP failure — translate the common cases into an actionable message.
        err_str = str(e).lower()
        if "401" in err_str or "403" in err_str or "invalid api key" in err_str or "unauthorized" in err_str:
            return {"score": 50, "confidence": 50, "reasoning": "Groq API key is invalid or not allowed. Set a valid GROQ_API_KEY in your .env file.", "verdict": "UNVERIFIED", "topic": topic}
        if "429" in err_str or "rate_limit" in err_str or "quota" in err_str:
            return {"score": 50, "confidence": 50, "reasoning": "Groq quota or rate limit is exhausted for this API key/model. Check Groq Console limits or update GROQ_MODEL.", "verdict": "UNVERIFIED", "topic": topic}
        return {"score": 50, "confidence": 50, "reasoning": "Error computing reasoning via Groq. Please try again later.", "verdict": "UNVERIFIED", "topic": topic}


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    """Liveness probe. Reports whether the ML model and OCR are available so the
    frontend/monitoring can tell if the API is running full or in degraded mode."""
    return jsonify({
        "status":        "ok",
        "model_loaded":  engine is not None,
        "ocr_available": OCR_AVAILABLE,
        "timestamp":     datetime.now(timezone.utc).isoformat(),
    })


@app.post("/api/verify")
def verify():
    """Analyze a claim and return its credibility breakdown.

    Request JSON: { text?, image? (base64), topic?="Auto", force_refresh?=false }
    Runs the full pipeline (OCR -> ML model -> Groq -> combined score), caches the
    result, logs it to SQLite, and returns the score, 3-tier verdict, sub-scores,
    reasoning, and linguistic flags.
    """
    # Core request fields. The frontend can submit plain text or an image; topic
    # defaults to Auto so the backend can choose one of the Groq personas.
    data     = request.get_json()
    text_in  = data.get("text", "").strip()
    user_topic = data.get("topic", "Auto").strip()
    image_b64 = data.get("image", "")   # base64-encoded image (image mode)
    force_refresh = bool(data.get("force_refresh", False))  # bypass the cache when true
    input_type = "image" if image_b64 else "text"

    # Image mode: OCR the image to text, then treat it like any other text claim.
    if image_b64:
        text_in = ocr_extract(image_b64)

    if not text_in:
        return jsonify({"error": "No text or image provided"}), 400

    ip = request.remote_addr
    now = time.time()
    
    # This trims old timestamps on each request and stores only the last minute.
    # It is a coarse local guard against accidental loops, not a hardened abuse
    # prevention layer.
    # ─── Simple Rate Limiting (10 requests per minute) ────────
    if ip:
        reqs = [t for t in REQUEST_COUNTS.get(ip, []) if now - t < 60]
        if len(reqs) >= 10:
            return jsonify({"error": "Rate limit exceeded. Try again in a minute."}), 429
        reqs.append(now)
        REQUEST_COUNTS[ip] = reqs

    # ─── Caching ──────────────────────────────────────────────
    # Hash the normalized input pair instead of using the raw text as a dict key.
    # The topic is included because "Auto" and a forced topic can produce different
    # Groq personas/reasoning for the same claim.
    text_hash = hashlib.md5(f"{text_in}:{user_topic}".encode()).hexdigest()
    if (not force_refresh) and text_hash in CACHE:
        cached_result = CACHE[text_hash].copy()
        cached_result["cached"] = True
        return jsonify(cached_result)

    # ─── NLP Inference ─────────────────────────────────────────
    t0 = time.time()
    if engine is None and not ALLOW_MOCK_MODEL:
        return jsonify({"error": "The model is not loaded. Check MODEL_PATH."}), 503
    nlp = engine.predict(text_in) if engine else mock_nlp(text_in)
    model_fake_prob = float(nlp.get("fake_prob", 0.5))
    model_real_prob = float(nlp.get("real_prob", 1 - model_fake_prob))
    # Derive a fake percentage and a binary label from the probabilities.
    model_fake_pct = int(round(model_fake_prob * 100))
    model_real_pct = 100 - model_fake_pct
    model_label = "FAKE" if model_fake_pct >= 50 else "REAL"
    # The final blend uses "credibility" (higher = more credible) = the REAL %.
    model_score = model_real_pct

    # ─── Groq Reasoning + Score (50% weight) ───────────────────
    # Groq returns a credibility-style score where higher is more believable.
    # synthesize_groq already converts FAKE verdict confidence into a low score,
    # so the final blend can average two scores with the same direction.
    groq_result = synthesize_groq(text_in, user_topic, model_label, model_fake_pct)
    groq_score = groq_result["score"]
    groq_confidence = groq_result.get("confidence", 50)
    groq_reasoning = groq_result["reasoning"]
    groq_verdict = groq_result["verdict"]
    topic_used = groq_result["topic"]

    # ─── Final Credibility Score (50% ML model + 50% Groq) ─────
    cred_score = round(model_score * 0.50 + groq_score * 0.50)
    cred_score = max(0, min(100, cred_score))

    # 3-tier verdict: FAKE < 40, NEEDS REVIEW 40–75, REAL > 75
    if cred_score < 40:
        verdict = "FAKE"
    elif cred_score <= 75:
        verdict = "NEEDS REVIEW"
    else:
        verdict = "REAL"

    # ─── Linguistic Flags ─────────────────────────────────────
    # Cheap heuristics surfaced in the UI as warning chips (clickbait, shouting,
    # emotional punctuation, conspiracy phrasing). They flag style, not truth.
    flags = []
    tl = text_in.lower()
    if any(w in tl for w in ["shocking", "breaking", "urgent", "bombshell"]): flags.append("CLICKBAIT")
    if sum(1 for c in text_in if c.isupper()) / max(len(text_in), 1) > 0.3:  flags.append("EXCESSIVE_CAPS")
    if text_in.count("!") > 2:  flags.append("EMOTIONAL_PUNCTUATION")
    if any(w in tl for w in ["they don't want you to know", "mainstream media won't tell"]): flags.append("CONSPIRACY_LANGUAGE")

    # Response payload. Note: the "gemini_*" keys mirror the "groq_*" values — kept
    # for backward compatibility with the frontend, which reads either name.
    # Avoid removing these compatibility keys until the frontend has fully migrated.
    result = {
        "credibility_score": cred_score,
        "verdict":           verdict,
        "label":             model_label,
        "topic":             topic_used,
        # Individual sub-scores
        "model_score":       model_score,
        "model_fake_pct":    model_fake_pct,
        "model_raw_fake_pct": int(round(float(nlp.get("raw_fake_prob", model_fake_prob)) * 100)),
        "model_calibration": nlp.get("calibration", []),
        "gemini_score":      groq_score,
        "gemini_verdict":    groq_verdict,
        "gemini_confidence": groq_confidence,
        "groq_score":        groq_score,
        "groq_verdict":      groq_verdict,
        "groq_confidence":   groq_confidence,
        # Details
        "gemini_reasoning":  groq_reasoning,
        "groq_reasoning":    groq_reasoning,
        "linguistic_flags":  flags,
        "input_type":        input_type,
        "ocr_text":          text_in if input_type == "image" else None,
        "inference_ms":      nlp.get("inference_ms", 0),
        "total_ms":          round((time.time() - t0) * 1000, 2),
    }

    # Persist to the local SQLite log (best effort — a DB error must never fail the
    # request, so the whole block is wrapped and any exception is swallowed).
    try:
        db = get_db()
        db.execute(
            """INSERT INTO verifications
               (input_type, input_text, nlp_confidence,
                credibility_score, verdict, reasoning, linguistic_flags, topic,
                model_score, groq_score, groq_reasoning)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (input_type, text_in[:500], model_score,
             cred_score, verdict, groq_reasoning[:2000], ",".join(flags), topic_used,
             model_score, groq_score, groq_reasoning[:5000] if groq_reasoning else None)
        )
        db.commit()
    except Exception:
        pass

    CACHE[text_hash] = result   # remember this result for identical future requests
    return jsonify(result)


@app.post("/api/register")
def register():
    """Create a local account (username/email/hashed password) and return a JWT.
    Note: the React app authenticates via Supabase; these endpoints are the
    standalone/local auth path used by the Flask API directly."""
    from werkzeug.security import generate_password_hash
    data = request.get_json()
    username = data.get("username", "").strip()
    email    = data.get("email", "").strip()
    password = data.get("password", "")
    if not all([username, email, password]):
        return jsonify({"error": "All fields required"}), 400
    try:
        # Only a password hash is stored; the raw password is never persisted.
        db = get_db()
        db.execute(
            "INSERT INTO users (username, email, password_hash) VALUES (?,?,?)",
            (username, email, generate_password_hash(password))
        )
        db.commit()
        token = create_access_token(identity=username)
        return jsonify({"token": token, "username": username}), 201
    except sqlite3.IntegrityError:
        return jsonify({"error": "Username or email already exists"}), 409


@app.post("/api/login")
def login():
    """Verify credentials against the local users table and return a JWT."""
    from werkzeug.security import check_password_hash
    data     = request.get_json()
    email    = data.get("email", "").strip()
    password = data.get("password", "")
    db       = get_db()
    user     = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Invalid credentials"}), 401
    # Store the username in the JWT identity because the local history endpoint
    # only needs to know that the request is authenticated, not the full user row.
    token = create_access_token(identity=user["username"])
    return jsonify({"token": token, "username": user["username"], "role": user["role"]})


@app.get("/api/history")
@jwt_required()
def history():
    """Return the 50 most recent verifications from the local DB (JWT required)."""
    db   = get_db()
    rows = db.execute(
        "SELECT * FROM verifications ORDER BY created_at DESC LIMIT 50"
    ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.get("/api/trends")
def trends():
    """Return counts of verifications grouped by verdict (for a simple trends view)."""
    db   = get_db()
    rows = db.execute(
        "SELECT verdict, COUNT(*) as count FROM verifications GROUP BY verdict"
    ).fetchall()
    return jsonify([dict(r) for r in rows])


# ─── Main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Dev entrypoint. In production this file is served by gunicorn (see the module
    # docstring), which imports `app` directly and never runs this block.
    port = int(os.getenv("PORT", 5000))
    debug = os.getenv("FLASK_ENV", "production") == "development"
    print(f"🚀 TruthSeeker API starting on port {port}")
    app.run(host="0.0.0.0", port=port, debug=debug)
