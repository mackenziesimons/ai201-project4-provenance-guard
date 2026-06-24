import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from statistics import mean, pstdev
import re
from collections import Counter

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

app = Flask(__name__)

limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)

LOG_PATH = Path("audit_log.jsonl")
CONTENT_STORE = {}


def log_event(entry):
    event = dict(entry)
    event["timestamp"] = datetime.now(timezone.utc).isoformat()
    with LOG_PATH.open("a", encoding="utf-8") as log_file:
        log_file.write(json.dumps(event) + "\n")


def read_log(limit=20):
    if not LOG_PATH.exists():
        return []

    with LOG_PATH.open(encoding="utf-8") as log_file:
        lines = log_file.readlines()

    entries = []
    for line in lines[-limit:]:
        stripped = line.strip()
        if not stripped:
            continue
        entries.append(json.loads(stripped))
    return entries


def analyze_signal_1_burstiness(text):
    sentences = re.split(r"[.!?]+", text.strip())
    sentences = [s.strip() for s in sentences if s.strip()]

    if len(sentences) < 2:
        return {
            "signal_1_score_ai": 0.5,
            "signal_1_raw_cv": 0.0,
        }

    lengths = [len(sentence.split()) for sentence in sentences]
    avg_len = mean(lengths)
    if avg_len <= 0:
        cv = 0.0
    else:
        cv = pstdev(lengths) / avg_len

    if cv <= 0.25:
        score = 0.85
    elif cv >= 0.65:
        score = 0.15
    else:
        score = 0.85 + ((cv - 0.25) * ((0.35 - 0.85) / (0.65 - 0.25)))

    score = max(0.0, min(1.0, score))
    return {
        "signal_1_score_ai": round(score, 4),
        "signal_1_raw_cv": round(cv, 4),
    }


def analyze_signal_2_lexical_repetition(text):
    tokens = re.findall(r"[A-Za-z0-9']+", text.lower())
    token_count = len(tokens)
    sentence_count = max(1, len([s for s in re.split(r"[.!?]+", text) if s.strip()]))

    ai_markers = [
        "it is important to note",
        "furthermore",
        "moreover",
        "in conclusion",
        "stakeholders",
        "paradigm shift",
        "on the other",
        "studies show",
    ]
    lower_text = text.lower()

    if token_count == 0:
        return {
            "signal_2_score_ai": 0.0,
            "signal_2_raw_repetition_ratio": 0.0,
            "signal_2_raw_ttr": 0.0,
            "signal_2_raw_marker_density": 0.0,
        }

    if token_count < 3:
        raw_ttr = len(set(tokens)) / token_count
        return {
            "signal_2_score_ai": round(max(0.0, min(1.0, 0.35 * (1 - raw_ttr))), 4),
            "signal_2_raw_repetition_ratio": 0.0,
            "signal_2_raw_ttr": round(raw_ttr, 4),
            "signal_2_raw_marker_density": 0.0,
        }

    tri_grams = [tuple(tokens[i : i + 3]) for i in range(token_count - 2)]
    counts = Counter(tri_grams)
    repeated_positions = sum(count - 1 for count in counts.values() if count > 1)
    repeated_ngram_ratio = repeated_positions / len(tri_grams)
    raw_ttr = len(set(tokens)) / token_count

    marker_hits = sum(lower_text.count(marker) for marker in ai_markers)
    raw_marker_density = marker_hits / sentence_count

    marker_density_normalized = min(1.0, raw_marker_density / 0.8)
    raw_repetition_ratio = max(repeated_ngram_ratio, marker_density_normalized)

    repetition_ratio_normalized = max(0.0, min(1.0, raw_repetition_ratio))
    ttr_normalized = max(0.0, min(1.0, raw_ttr))
    score = 0.65 * repetition_ratio_normalized + 0.35 * (1 - ttr_normalized)
    score = max(0.0, min(1.0, score))

    return {
        "signal_2_score_ai": round(score, 4),
        "signal_2_raw_repetition_ratio": round(raw_repetition_ratio, 4),
        "signal_2_raw_ttr": round(raw_ttr, 4),
        "signal_2_raw_marker_density": round(raw_marker_density, 4),
    }


def combine_signal_scores(signal_1_score_ai, signal_2_score_ai, token_count):
    confidence_ai = 0.45 * signal_1_score_ai + 0.55 * signal_2_score_ai

    if abs(signal_1_score_ai - signal_2_score_ai) > 0.35:
        confidence_ai -= 0.08
    if token_count < 80:
        confidence_ai -= 0.12

    return round(max(0.0, min(1.0, confidence_ai)), 4)


def classify_attribution(confidence_ai):
    if confidence_ai < 0.40:
        return "likely_human"
    if confidence_ai <= 0.70:
        return "uncertain"
    return "likely_ai"


def generate_label(confidence_ai):
    attribution = classify_attribution(confidence_ai)
    labels = {
        "likely_ai": {
            "title": "Likely AI-Assisted",
            "body": "This text shows multiple AI-like writing patterns in our heuristic checks. This is a probabilistic assessment, not proof.",
        },
        "likely_human": {
            "title": "Likely Human-Written",
            "body": "This text aligns more strongly with human-like variation patterns in our heuristic checks. This is a probabilistic assessment, not proof.",
        },
        "uncertain": {
            "title": "Uncertain / Mixed Signals",
            "body": "The signal results are mixed or near threshold. The system cannot make a strong attribution for this text.",
        },
    }
    return labels[attribution]


@app.route("/", methods=["GET"])
def home():
    return "Provenance Guard is running."


@app.route("/log", methods=["GET"])
def get_log():
    return jsonify({"entries": read_log()}), 200


@app.route("/submit", methods=["POST"])
@limiter.limit("10 per minute;100 per day")
def submit():
    data = request.get_json(silent=True) or {}
    text = data.get("text")
    creator_id = data.get("creator_id")

    if not isinstance(text, str) or not text.strip():
        return jsonify({"error": "Field 'text' is required."}), 400
    if not isinstance(creator_id, str) or not creator_id.strip():
        return jsonify({"error": "Field 'creator_id' is required."}), 400

    signal_1 = analyze_signal_1_burstiness(text)
    signal_2 = analyze_signal_2_lexical_repetition(text)
    signal_1_score = signal_1["signal_1_score_ai"]
    signal_2_score = signal_2["signal_2_score_ai"]
    token_count = len(re.findall(r"[A-Za-z0-9']+", text))
    confidence = combine_signal_scores(signal_1_score, signal_2_score, token_count)
    attribution = classify_attribution(confidence)
    label = generate_label(confidence)

    content_id = str(uuid.uuid4())
    CONTENT_STORE[content_id] = {
        "content_id": content_id,
        "text": text,
        "creator_id": creator_id,
        "status": "classified",
        "attribution": attribution,
        "confidence": confidence,
        "label_title": label["title"],
        "label": label["body"],
        "signal_1_score": signal_1_score,
        "signal_1_raw_cv": signal_1["signal_1_raw_cv"],
        "signal_2_score": signal_2_score,
        "signal_2_raw_repetition_ratio": signal_2["signal_2_raw_repetition_ratio"],
        "signal_2_raw_ttr": signal_2["signal_2_raw_ttr"],
        "signal_2_raw_marker_density": signal_2["signal_2_raw_marker_density"],
        "appeal_filed": False,
    }

    event = {
        "event_type": "submit",
        "content_id": content_id,
        "creator_id": creator_id,
        "attribution": attribution,
        "confidence": confidence,
        "signal_1_score": signal_1_score,
        "signal_1_raw_cv": signal_1["signal_1_raw_cv"],
        "signal_2_score": signal_2_score,
        "signal_2_raw_repetition_ratio": signal_2["signal_2_raw_repetition_ratio"],
        "signal_2_raw_ttr": signal_2["signal_2_raw_ttr"],
        "signal_2_raw_marker_density": signal_2["signal_2_raw_marker_density"],
        "combined_score_ai": confidence,
        "status": "classified",
        "appeal_filed": False,
    }
    log_event(event)
    return jsonify(
        {
            "content_id": content_id,
            "attribution": attribution,
            "confidence": confidence,
            "label_title": label["title"],
            "label": label["body"],
        }
    ), 200


@app.route("/appeal", methods=["POST"])
def appeal():
    data = request.get_json(silent=True) or {}
    content_id = data.get("content_id")
    reasoning = data.get("creator_reasoning")

    if not content_id or not isinstance(reasoning, str) or not reasoning.strip():
        return jsonify({"error": "Fields 'content_id' and 'creator_reasoning' are required."}), 400

    if content_id not in CONTENT_STORE:
        return jsonify({"error": "content_id not found."}), 404

    CONTENT_STORE[content_id]["status"] = "under_review"
    CONTENT_STORE[content_id]["appeal_filed"] = True

    event = {
        "event_type": "appeal",
        "content_id": str(content_id),
        "creator_id": CONTENT_STORE[content_id].get("creator_id"),
        "attribution": CONTENT_STORE[content_id].get("attribution"),
        "confidence": CONTENT_STORE[content_id].get("confidence"),
        "status": "under_review",
        "appeal_reasoning": reasoning.strip(),
        "appeal_filed": True,
    }
    log_event(event)
    return jsonify(
        {
            "content_id": content_id,
            "status": "under_review",
            "message": "Your appeal was received and is under review.",
        }
    ), 200


if __name__ == "__main__":
    app.run(port=5000, debug=True)
