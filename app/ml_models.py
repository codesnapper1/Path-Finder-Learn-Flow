from __future__ import annotations

"""Small, auditable ML inference layer.

The course model contains only hashed inverse-document-frequency weights learned from
approved OER documents. It never contains a fixed course list. The readiness model is
kept separate because its OULAD features are not interchangeable with course-ranking
features and must not be silently applied outside its documented context.
"""

from collections import Counter
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import threading
import time

logger = logging.getLogger(__name__)
_CACHE_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, tuple[tuple[str, int, int], float, dict]] = {}
_STAT_TTL_SECONDS = 2.0

ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models"
WORD_RE = re.compile(r"[a-z0-9+#.]{2,}")
SENSITIVE_READINESS_FIELDS = {"gender", "region", "imd_band", "age_band", "disability"}


def feature_tokens(text: str) -> list[str]:
    words = WORD_RE.findall(str(text or "").lower())
    features = ["w:" + word for word in words]
    for word in words:
        if len(word) >= 4:
            features.extend("c:" + word[i : i + 3] for i in range(len(word) - 2))
    return features


def feature_bucket(token: str, dimension: int) -> int:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % dimension


def _configured_path(env_name: str, default_name: str) -> Path:
    configured = str(os.getenv(env_name) or "").strip()
    return Path(configured).expanduser() if configured else MODEL_DIR / default_name


def _load_json(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _sha256(path: Path) -> str:
    digest=hashlib.sha256()
    try:
        with path.open('rb') as handle:
            for chunk in iter(lambda:handle.read(1024*1024),b''):digest.update(chunk)
        return digest.hexdigest()
    except Exception:return ''


def _cached_verified_model(cache_key: str, path: Path, loader) -> dict:
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _MODEL_CACHE.get(cache_key)
        if hit and now - hit[1] < _STAT_TTL_SECONDS and hit[0][0] == str(path):
            return hit[2]
    try:
        st = path.stat()
        sig = (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return {}
    with _CACHE_LOCK:
        hit = _MODEL_CACHE.get(cache_key)
        if hit and hit[0] == sig:
            _MODEL_CACHE[cache_key] = (sig, now, hit[2])
            return hit[2]
    model = loader(path)
    if not model:
        return {}
    with _CACHE_LOCK:
        _MODEL_CACHE[cache_key] = (sig, now, model)
    return model


def model_manifest() -> dict:
    configured = str(os.getenv('PATHFINDER_MODEL_MANIFEST_PATH') or '').strip()
    path = Path(configured).expanduser() if configured else MODEL_DIR / 'model_manifest.json'
    return _cached_verified_model('manifest', path, _load_json)


def _integrity_verified(path: Path, model: dict) -> bool:
    row = next((x for x in model_manifest().get('artifacts', []) if x.get('model_id') == model.get('model_id')), None)
    if not row or not row.get('sha256'):
        logger.warning("Model manifest entry missing for %s (%s)", model.get('model_id'), path.name)
        return False
    actual = _sha256(path)
    if actual != row['sha256']:
        logger.warning(
            "Model artifact checksum mismatch for %s (%s): expected %s, got %s",
            model.get('model_id'), path.name, row['sha256'][:12], actual[:12],
        )
        return False
    return True


def _load_course_model(path: Path) -> dict:
    model = _load_json(path)
    if model.get("model_type") != "hashed_tfidf_course_retriever":
        return {}
    dimension = int(model.get("dimension") or 0)
    idf = model.get("idf") or []
    if dimension < 64 or dimension > 8192 or len(idf) != dimension:
        return {}
    if not _integrity_verified(path, model):
        return {}
    return model


def course_model() -> dict:
    path = _configured_path("PATHFINDER_COURSE_MODEL_PATH", "course_retrieval_v1.json")
    return _cached_verified_model("course", path, _load_course_model)


def _load_readiness_model(path: Path) -> dict:
    model = _load_json(path)
    if model.get("model_type") != "standardized_logistic_regression":
        return {}
    features = model.get("features") or []
    if not features or len(model.get("weights") or []) != len(features):
        return {}
    if SENSITIVE_READINESS_FIELDS.intersection(features):
        return {}
    if not _integrity_verified(path, model):
        return {}
    return model


def readiness_model() -> dict:
    path = _configured_path("PATHFINDER_READINESS_MODEL_PATH", "oulad_readiness_v1.json")
    return _cached_verified_model("readiness", path, _load_readiness_model)


def _vector(text: str, model: dict) -> dict[int, float]:
    dimension = int(model["dimension"])
    idf = [float(x) for x in model["idf"]]
    counts = Counter(feature_bucket(token, dimension) for token in feature_tokens(text))
    weighted = {idx: (1.0 + math.log(count)) * idf[idx] for idx, count in counts.items()}
    norm = math.sqrt(sum(value * value for value in weighted.values())) or 1.0
    return {idx: value / norm for idx, value in weighted.items()}


def _cosine_sparse(a: dict[int, float], b: dict[int, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return max(0.0, min(1.0, sum(value * b.get(idx, 0.0) for idx, value in a.items())))


def course_similarity(query: str, document: str) -> dict:
    model = course_model()
    if not model:
        return {"available": False, "score": 0.0, "top_terms": [], "model_id": None}
    score = _cosine_sparse(_vector(query, model), _vector(document, model))
    qwords = set(WORD_RE.findall(str(query or "").lower()))
    dwords = set(WORD_RE.findall(str(document or "").lower()))
    overlaps = qwords & dwords
    dimension = int(model["dimension"])
    idf = model["idf"]
    top_terms = sorted(overlaps, key=lambda term: float(idf[feature_bucket("w:" + term, dimension)]), reverse=True)[:6]
    return {
        "available": True,
        "score": round(score, 6),
        "top_terms": top_terms,
        "model_id": model.get("model_id"),
        "training_documents": int(model.get("training_documents") or 0),
        "dataset_id": (model.get("dataset") or {}).get("id"),
        "purpose": "semantic retrieval only; not an outcome guarantee",
    }


def readiness_predict(features: dict) -> dict:
    model = readiness_model()
    if not model:
        return {"available": False, "reason": "Readiness model is not installed or failed validation"}
    supplied = set(features or {})
    rejected = sorted(supplied & SENSITIVE_READINESS_FIELDS)
    names = list(model["features"])
    missing = [name for name in names if features.get(name) is None]
    if missing:
        return {"available": False, "reason": "Required readiness features are missing", "missing": missing, "rejected_sensitive_fields": rejected}
    means = model["standardization"]["mean"]
    scales = model["standardization"]["scale"]
    weights = model["weights"]
    contributions = []
    logit = float(model.get("intercept") or 0.0)
    if not math.isfinite(logit):
        return {"available": False, "reason": "Readiness model parameters are invalid", "rejected_sensitive_fields": rejected}
    base_prob = 1.0 / (1.0 + math.exp(-max(-35.0, min(35.0, logit))))
    ood_features = []
    for i, name in enumerate(names):
        raw_val = features[name]
        if isinstance(raw_val, bool):
            return {"available": False, "reason": f"Readiness feature '{name}' must be a finite number", "rejected_sensitive_fields": rejected}
        try:
            value = float(raw_val)
            mean = float(means[i])
            scale = float(scales[i])
            weight = float(weights[i])
        except (TypeError, ValueError):
            return {"available": False, "reason": f"Readiness feature '{name}' must be a finite number", "rejected_sensitive_fields": rejected}
        if not (math.isfinite(value) and math.isfinite(mean) and math.isfinite(scale) and math.isfinite(weight)):
            return {"available": False, "reason": f"Readiness feature '{name}' must be a finite number", "rejected_sensitive_fields": rejected}
        z = (value - mean) / max(scale, 1e-9)
        if abs(z) > 4.0:
            ood_features.append({"feature": name, "z_score": round(z, 2), "value": value, "train_mean": round(mean, 2)})
        contribution = weight * z
        if not math.isfinite(contribution):
            return {"available": False, "reason": "Readiness prediction overflowed", "rejected_sensitive_fields": rejected}
        logit += contribution
        direction = "increases" if contribution >= 0 else "decreases"
        contributions.append({
            "feature": name,
            "contribution": round(contribution, 4),
            "z_score": round(z, 2),
            "explanation": f"{name.replace('_', ' ')} ({value:g} vs train mean {mean:.1f}) {direction} estimated readiness.",
        })
    if not math.isfinite(logit):
        return {"available": False, "reason": "Readiness prediction overflowed", "rejected_sensitive_fields": rejected}
    probability = 1.0 / (1.0 + math.exp(-max(-35.0, min(35.0, logit))))
    contributions.sort(key=lambda row: abs(row["contribution"]), reverse=True)
    return {
        "available": True,
        "probability": round(probability, 4),
        "baseline_probability": round(base_prob, 4),
        "band": "higher" if probability >= .72 else "uncertain" if probability >= .45 else "lower",
        "prediction_confidence": "low_ood" if ood_features else "standard",
        "ood_features": ood_features,
        "model_id": model.get("model_id"),
        "top_contributions": contributions[:5],
        "rejected_sensitive_fields": rejected,
        "limitations": model.get("limitations") or [],
        "artifact_integrity_verified": True,
        "purpose": "experimental course-progress support; never an admissions, employment or mastery decision",
    }


def _artifact_summary(model: dict) -> dict:
    if not model:
        return {"available": False}
    dataset = model.get("dataset") or {}
    evaluation = model.get("evaluation") or {}
    return {
        "available": True,
        "model_id": model.get("model_id"),
        "model_type": model.get("model_type"),
        "created_at": model.get("created_at"),
        "dataset_id": dataset.get("id"),
        "dataset_license": dataset.get("license_id"),
        "training_records": model.get("training_documents") or model.get("training_rows"),
        "evaluation": evaluation,
        "intended_use": model.get("intended_use"),
        "limitations": model.get("limitations") or [],
    }


def model_status() -> dict:
    course = course_model()
    readiness = readiness_model()
    return {
        "schema_version": "1.0",
        "course_retrieval": _artifact_summary(course),
        "learner_readiness": _artifact_summary(readiness),
        "production_policy": {
            "production_requires_dynamic_candidates": True,
            "hardcoded_recommendations": False,
            "raw_training_data_bundled": False,
            "readiness_model_controls_path": False,
            "deterministic_fallback": True,
        },
    }


def model_card() -> dict:
    """Live machine-readable model card for provenance, SHA-256 status, weights, and boundaries."""
    course = course_model()
    readiness = readiness_model()
    weights = []
    if readiness:
        weights = sorted(
            [
                {"feature": f, "weight": round(float(w), 4), "train_mean": round(float(m), 3), "train_scale": round(float(s), 3)}
                for f, w, m, s in zip(
                    readiness["features"],
                    readiness["weights"],
                    readiness["standardization"]["mean"],
                    readiness["standardization"]["scale"],
                )
            ],
            key=lambda x: abs(x["weight"]),
            reverse=True,
        )
    return {
        "schema_version": "1.1",
        "manifest_integrity": {
            "course_retrieval_verified": bool(course),
            "readiness_verified": bool(readiness),
        },
        "models": {
            "course_retrieval": _artifact_summary(course),
            "learner_readiness": {
                **_artifact_summary(readiness),
                "excluded_sensitive_fields": sorted(SENSITIVE_READINESS_FIELDS),
                "standardized_weights_by_abs": weights,
                "ood_policy": "Flags any feature with |z| > 4.0 and marks prediction_confidence='low_ood'.",
            },
        },
        "non_claims": [
            "OER retrieval labels are title-to-document proxies, not learner outcomes.",
            "OULAD readiness is experimental support from 7 university modules and never controls path routing.",
        ],
    }


def reset_models() -> None:
    with _CACHE_LOCK:
        _MODEL_CACHE.clear()
