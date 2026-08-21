from __future__ import annotations

"""Small, auditable ML inference layer.

The course model contains only hashed inverse-document-frequency weights learned from
approved OER documents. It never contains a fixed course list. The readiness model is
kept separate because its OULAD features are not interchangeable with course-ranking
features and must not be silently applied outside its documented context.
"""

from collections import Counter
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import re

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


@lru_cache(maxsize=1)
def model_manifest() -> dict:
    configured=str(os.getenv('PATHFINDER_MODEL_MANIFEST_PATH') or '').strip()
    path=Path(configured).expanduser() if configured else MODEL_DIR/'model_manifest.json'
    return _load_json(path)


def _integrity_verified(path: Path, model: dict) -> bool:
    row=next((x for x in model_manifest().get('artifacts',[]) if x.get('model_id')==model.get('model_id')),None)
    return bool(row and row.get('sha256') and _sha256(path)==row['sha256'])


@lru_cache(maxsize=1)
def course_model() -> dict:
    path=_configured_path("PATHFINDER_COURSE_MODEL_PATH", "course_retrieval_v1.json")
    model = _load_json(path)
    if model.get("model_type") != "hashed_tfidf_course_retriever":
        return {}
    dimension = int(model.get("dimension") or 0)
    idf = model.get("idf") or []
    if dimension < 64 or dimension > 8192 or len(idf) != dimension:
        return {}
    if not _integrity_verified(path,model):return {}
    return model


@lru_cache(maxsize=1)
def readiness_model() -> dict:
    path=_configured_path("PATHFINDER_READINESS_MODEL_PATH", "oulad_readiness_v1.json")
    model = _load_json(path)
    if model.get("model_type") != "standardized_logistic_regression":
        return {}
    features = model.get("features") or []
    if not features or len(model.get("weights") or []) != len(features):
        return {}
    if SENSITIVE_READINESS_FIELDS.intersection(features):
        return {}
    if not _integrity_verified(path,model):return {}
    return model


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
    for i, name in enumerate(names):
        value = float(features[name])
        z = (value - float(means[i])) / max(float(scales[i]), 1e-9)
        contribution = float(weights[i]) * z
        logit += contribution
        contributions.append({"feature": name, "contribution": round(contribution, 4)})
    probability = 1.0 / (1.0 + math.exp(-max(-35.0, min(35.0, logit))))
    contributions.sort(key=lambda row: abs(row["contribution"]), reverse=True)
    return {
        "available": True,
        "probability": round(probability, 4),
        "band": "higher" if probability >= .72 else "uncertain" if probability >= .45 else "lower",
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


def reset_models() -> None:
    course_model.cache_clear()
    readiness_model.cache_clear()
    model_manifest.cache_clear()
