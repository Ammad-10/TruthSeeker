"""
TruthSeeker: inference engine
================================
Loads the fine-tuned DistilBERT (optionally with a LoRA adapter) and turns a piece
of text into a credibility read consumed by the Flask API (app.py).

predict() returns:
  • label          : 3-tier: REAL / NEEDS REVIEW / FAKE
  • nlp_confidence : 0-100 confidence in that label
  • real_prob / fake_prob       : calibrated probabilities
  • raw_real_prob / raw_fake_prob: the model's uncalibrated softmax
  • calibration    : notes on any adjustments that were applied

Short/sensational inputs are calibrated (see _calibrate_probs) because the model
was trained mostly on longer article text and is otherwise overconfident on
headline-length claims.

Expected model directory:
  - tokenizer files saved by transformers
  - sequence-classification weights, or a LoRA adapter directory
  - optional model_meta.json describing max_length, labels, and LoRA settings

Usage:
  from inference import TruthSeekerInference
  engine = TruthSeekerInference("./model_output/final_model")
  result = engine.predict("Breaking: Scientists discover...")
"""

import json
import os
import re
import time
from pathlib import Path

import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification
from peft import PeftModel

from preprocess import clean_text


class TruthSeekerInference:
    """Wraps the trained classifier: loads it once, then scores text via predict().

    ``fake_threshold`` is used by the batch path; ``review_low``/``review_high``
    define the 3-tier bands for single predictions (see _classify). The Flask API
    creates one instance at startup and reuses it for every request.
    """
    def __init__(self, model_path: str, device: str = None, base_model_path: str = None,
                 fake_threshold: float = 0.60,
                 review_low: float = 0.30, review_high: float = 0.75):
        # Prefer GPU when available; fall back to CPU (the deployment image is CPU-only).
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model_path = Path(model_path)
        self.base_model_path = Path(base_model_path) if base_model_path else None
        # Keep thresholds configurable so the product can tune review sensitivity
        # without retraining or changing the saved model artifacts.
        self.fake_threshold = fake_threshold
        self.review_low = review_low      # fake_prob below this = REAL
        self.review_high = review_high    # fake_prob above this = FAKE; in between = NEEDS REVIEW

        # Load metadata saved next to the weights (max_length, label map, LoRA flag).
        # Fall back to sensible defaults if the file is missing.
        meta_file = self.model_path / "model_meta.json"
        if meta_file.exists():
            with open(meta_file) as f:
                self.meta = json.load(f)
        else:
            # Defaults match the common binary classifier layout used by the
            # original training pipeline: index 0 = FAKE, index 1 = REAL.
            self.meta = {"max_length": 512, "id2label": {"0": "FAKE", "1": "REAL"}}

        self.max_length = self.meta.get("max_length", 512)
        # id2label maps class index -> "FAKE"/"REAL"; JSON keys are strings, so cast to int.
        self.id2label   = {int(k): v for k, v in self.meta.get("id2label", {"0":"FAKE","1":"REAL"}).items()}

        # Tokenizer ships inside the model directory.
        self.tokenizer = AutoTokenizer.from_pretrained(str(self.model_path))

        # A LoRA model is a small adapter on top of a base model: load the base first,
        # then apply the adapter. A regular fine-tune loads in a single step.
        is_lora = self.meta.get("lora", False)
        if is_lora:
            base_model_name = self.meta.get("model", "distilbert-base-uncased")
            base_model_path = self._resolve_base_model_path(base_model_name)
            local_base = Path(base_model_path).exists()   # run offline if we have a local copy
            # PEFT stores only the adapter weights, so the base classifier must be
            # reconstructed with the same label mapping before the adapter is loaded.
            base_model = AutoModelForSequenceClassification.from_pretrained(
                base_model_path, num_labels=2, id2label=self.id2label,
                label2id={v: k for k, v in self.id2label.items()},
                local_files_only=local_base,
            )
            self.model = PeftModel.from_pretrained(base_model, str(self.model_path), local_files_only=True)
        else:
            self.model = AutoModelForSequenceClassification.from_pretrained(str(self.model_path))

        self.model.to(self.device)
        self.model.eval()   # inference mode: disables dropout, etc.

    def _resolve_base_model_path(self, base_model_name: str) -> str:
        """Find the LoRA base model, preferring a local copy so inference can run offline.

        Checks, in order: an explicit constructor arg, the TRUTHSEEKER_BASE_MODEL_PATH /
        BASE_MODEL_PATH env var, then the bundled model_output/base_models folder.
        Falls back to the HuggingFace hub id if no local copy is found.
        """
        candidates = []
        if self.base_model_path:
            candidates.append(self.base_model_path)

        env_path = os.getenv("TRUTHSEEKER_BASE_MODEL_PATH") or os.getenv("BASE_MODEL_PATH")
        if env_path:
            # Environment variables are useful in deployment, where the base model
            # may be mounted outside the repo to avoid committing large weights.
            candidates.append(Path(env_path))

        package_root = Path(__file__).resolve().parents[1]
        candidates.append(package_root / "model_output" / "base_models" / base_model_name)

        # Accept the first candidate that looks like a real model dir (config + weights).
        for candidate in candidates:
            if (candidate / "config.json").exists() and (
                (candidate / "model.safetensors").exists() or (candidate / "pytorch_model.bin").exists()
            ):
                return str(candidate)

        # Nothing local: return the hub id so transformers can download it.
        # This is convenient in development, but production should prefer a local
        # base model to avoid network dependency during startup.
        return base_model_name

    def _calibrate_probs(self, original_text: str, fake_prob: float, real_prob: float) -> tuple[float, float, list]:
        """
        The fine-tuned model was trained mostly on article-style text, so raw softmax
        can be too confident on short claims. Calibrate short/sensational inputs
        toward review instead of letting them become fake=0 or real=100.
        """
        notes = []
        # The API surfaces these notes as model_calibration so the frontend can show
        # why a probability was softened or nudged.
        text = original_text or ""
        text_lower = text.lower()
        words = re.findall(r"\b[\w']+\b", text_lower)
        word_count = len(words)

        if word_count < 40:
            # Only damp genuinely tiny inputs (a headline-length claim), and gently.
            # A high floor keeps most of the model's confidence so correct, confident
            # predictions are not flattened into "NEEDS REVIEW".
            length_factor = max(0.6, word_count / 40)
            fake_prob = 0.5 + (fake_prob - 0.5) * length_factor
            notes.append("SHORT_TEXT_CALIBRATION")

        # Accumulate a "risk" score from sensational-writing signals (clickbait words,
        # shouting punctuation/caps, and known conspiracy phrasing).
        risk = 0.0
        if any(w in text_lower for w in ["shocking", "breaking", "urgent", "bombshell"]):
            risk += 0.10
        if text.count("!") > 2:
            risk += 0.10
        if sum(1 for c in text if c.isupper()) / max(len(text), 1) > 0.30:
            risk += 0.08
        if any(p in text_lower for p in [
            "they don't want you to know",
            "doctors don't want you to know",
            "doctors do not want you to know",
            "mainstream media won't tell",
            "secret cure",
            "miracle cure",
        ]):
            risk += 0.18

        # Nudge fake_prob upward for risky text, but cap the floor at 0.85 so it
        # informs rather than overrides the model's own judgement.
        if risk > 0:
            fake_prob = max(fake_prob, min(0.85, 0.35 + risk))
            notes.append("LINGUISTIC_RISK_CALIBRATION")

        fake_prob = max(0.0, min(1.0, fake_prob))   # keep in [0, 1]
        real_prob = 1.0 - fake_prob
        return fake_prob, real_prob, notes

    def _classify(self, fake_prob: float, real_prob: float):
        """3-tier classification: REAL / NEEDS REVIEW / FAKE"""
        if fake_prob >= self.review_high:
            return "FAKE", fake_prob
        elif fake_prob >= self.review_low:
            return "NEEDS REVIEW", max(fake_prob, real_prob)
        else:
            return "REAL", real_prob

    @torch.no_grad()
    def predict(self, text: str) -> dict:
        """
        Returns:
          label           : "REAL", "NEEDS REVIEW", or "FAKE"
          nlp_confidence  : int 0-100 (model confidence in its label)
          real_prob       : float (raw probability of REAL)
          fake_prob       : float (raw probability of FAKE)
          inference_ms    : float (latency)
        """
        t0 = time.time()
        cleaned = clean_text(text)   # same function as in training

        # Tokenization must use the same max_length as training so the classifier
        # sees inputs with the same truncation behavior it learned from.
        inputs = self.tokenizer(
            cleaned,
            return_tensors="pt",
            truncation=True,
            max_length=self.max_length,
            padding=True,
        ).to(self.device)

        # Forward pass returns raw logits. Softmax turns them into class
        # probabilities before the project-specific calibration step runs.
        outputs       = self.model(**inputs)
        probs         = torch.softmax(outputs.logits, dim=-1).cpu().numpy()[0]
        # The training label map assumes index 0 is FAKE and index 1 is REAL. The
        # raw values are kept in the response so debugging can separate model output
        # from post-processing/calibration.
        raw_fake_prob = float(probs[0])
        raw_real_prob = float(probs[1]) if len(probs) > 1 else float(1 - probs[0])
        fake_prob, real_prob, calibration_notes = self._calibrate_probs(text, raw_fake_prob, raw_real_prob)

        label, confidence = self._classify(fake_prob, real_prob)
        latency = (time.time() - t0) * 1000

        return {
            "label":          label,
            "nlp_confidence": round(confidence * 100),
            "real_prob":      real_prob,
            "fake_prob":      fake_prob,
            "raw_real_prob":  raw_real_prob,
            "raw_fake_prob":  raw_fake_prob,
            "calibration":    calibration_notes,
            "inference_ms":   round(latency, 2),
        }

    def batch_predict(self, texts: list, batch_size: int = 32) -> list:
        """Run inference on a list of texts efficiently.

        This path is intended for offline scripts or evaluation jobs. It skips the
        single-claim calibration/Groq pipeline and returns compact per-text labels.
        """
        results = []
        for i in range(0, len(texts), batch_size):
            batch = texts[i:i + batch_size]
            cleaned = [clean_text(t) for t in batch]
            # Batch tokenization pads all examples to the longest sequence in this
            # batch, which is faster than running predict() in a Python loop.
            inputs  = self.tokenizer(
                cleaned,
                return_tensors="pt",
                truncation=True,
                max_length=self.max_length,
                padding=True,
            ).to(self.device)
            with torch.no_grad():
                outputs = self.model(**inputs)
            probs = torch.softmax(outputs.logits, dim=-1).cpu().numpy()
            for j, p in enumerate(probs):
                fake_prob = float(p[0])
                if fake_prob >= self.fake_threshold:
                    label = "FAKE"
                    conf = fake_prob
                else:
                    label = "REAL"
                    conf = float(p[1]) if len(p) > 1 else 1 - fake_prob
                results.append({
                    "text":           batch[j][:80],
                    "label":          label,
                    "nlp_confidence": round(conf * 100),
                })
        return results
