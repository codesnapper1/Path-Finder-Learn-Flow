#!/usr/bin/env python3
from __future__ import annotations

"""Train PathFinder's governed course-retrieval and readiness models.

Only standard-library algorithms are used so inference does not add a heavyweight runtime
dependency. Raw source rows are never written to the model artifacts.
"""

import argparse
import csv
from datetime import date
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import random
import statistics
import zipfile

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = ROOT / "data" / "ml_dataset_registry.json"

import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.ml_models import feature_bucket, feature_tokens  # noqa: E402


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def governed_dataset(dataset_id: str, path: Path) -> dict:
    registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    row = next((item for item in registry.get("datasets", []) if item.get("id") == dataset_id), None)
    if not row or not row.get("approved"):
        raise RuntimeError(f"Dataset {dataset_id!r} is not approved")
    actual = sha256(path)
    if actual != row.get("sha256"):
        raise RuntimeError(f"Checksum mismatch for {dataset_id}: expected {row.get('sha256')}, received {actual}")
    return row


def sparse_vector(text: str, dimension: int, idf: list[float]) -> dict[int, float]:
    counts: dict[int, int] = {}
    for token in feature_tokens(text):
        idx = feature_bucket(token, dimension)
        counts[idx] = counts.get(idx, 0) + 1
    values = {idx: (1.0 + math.log(count)) * idf[idx] for idx, count in counts.items()}
    norm = math.sqrt(sum(value * value for value in values.values())) or 1.0
    return {idx: value / norm for idx, value in values.items()}


def sparse_cosine(a: dict[int, float], b: dict[int, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(value * b.get(idx, 0.0) for idx, value in a.items())


def train_course_retriever(path: Path, policy: dict, dimension: int = 768) -> dict:
    accepted = set(policy.get("accepted_item_licenses") or [])
    document_frequency = [0] * dimension
    examples = []
    excluded = 0
    training_documents = 0
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            metadata = row.get("metadata") or {}
            if metadata.get("license") not in accepted:
                excluded += 1
                continue
            title = str(metadata.get("title") or "").strip()
            body = str(row.get("text") or "").strip()
            if not title or not body:
                continue
            training_documents += 1
            training_text = (title + " " + body[:6000]).strip()
            buckets = {feature_bucket(token, dimension) for token in feature_tokens(training_text)}
            for idx in buckets:
                document_frequency[idx] += 1
            if len(examples) < 600:
                examples.append((title, body[:6000]))
    if training_documents < 1000:
        raise RuntimeError("Too few approved OER documents for retrieval training")
    idf = [1.0 + math.log((1.0 + training_documents) / (1.0 + count)) for count in document_frequency]
    # Fixed seed makes the offline evaluation reproducible; this is not security-sensitive randomness.
    rng = random.Random(7304)  # nosec B311
    rng.shuffle(examples)
    evaluation_rows = examples[:240]
    reciprocal_ranks = []
    hits = 0
    for index, (title, body) in enumerate(evaluation_rows):
        query = sparse_vector(title, dimension, idf)
        candidates = [(index, body)]
        for offset in range(1, 40):
            other_index = (index + offset * 17) % len(evaluation_rows)
            candidates.append((other_index, evaluation_rows[other_index][1]))
        ranked = sorted(candidates, key=lambda item: sparse_cosine(query, sparse_vector(item[1], dimension, idf)), reverse=True)
        rank = next(position for position, item in enumerate(ranked, 1) if item[0] == index)
        hits += int(rank == 1)
        reciprocal_ranks.append(1.0 / rank)
    return {
        "schema_version": "1.0",
        "model_id": "pathfinder-course-retrieval-oer-v1",
        "model_type": "hashed_tfidf_course_retriever",
        "created_at": date.today().isoformat(),
        "dimension": dimension,
        "idf": [round(value, 8) for value in idf],
        "tokenization": "lowercase word tokens plus within-word character trigrams",
        "training_documents": training_documents,
        "excluded_documents": excluded,
        "dataset": {"id": policy["id"], "revision": policy.get("revision"), "sha256": policy["sha256"], "license_id": policy["license_id"], "accepted_item_licenses": sorted(accepted)},
        "evaluation": {"kind": "title-to-own-document proxy; not learner outcomes", "queries": len(evaluation_rows), "candidates_per_query": 40, "hit_at_1": round(hits / len(evaluation_rows), 4), "mrr": round(statistics.mean(reciprocal_ranks), 4)},
        "intended_use": "Rank dynamically retrieved, currently available learning-resource metadata by semantic fit.",
        "limitations": ["No learner outcomes are present in the retrieval labels.", "Hashed features can collide.", "OERCommons coverage and language distribution may not represent every provider or learner.", "A high score does not establish accreditation, teaching quality or guaranteed outcomes."],
    }


def csv_rows(archive: zipfile.ZipFile, name: str):
    with archive.open(name) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, "utf-8-sig", newline=""))


def number(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def oulad_rows(path: Path) -> tuple[list[dict], list[str]]:
    with zipfile.ZipFile(path) as archive:
        lengths = {(row["code_module"], row["code_presentation"]): number(row["module_presentation_length"]) for row in csv_rows(archive, "courses.csv")}
        registrations = {(row["code_module"], row["code_presentation"], row["id_student"]): row for row in csv_rows(archive, "studentRegistration.csv")}
        assessment_meta = {row["id_assessment"]: row for row in csv_rows(archive, "assessments.csv") if row.get("date") not in {None, "?", ""} and number(row.get("date")) <= 28}
        early: dict[tuple[str, str], list[tuple[float, float, float]]] = {}
        for row in csv_rows(archive, "studentAssessment.csv"):
            meta = assessment_meta.get(row["id_assessment"])
            if not meta or row.get("score") in {None, "?", ""} or number(row.get("date_submitted"), 999) > 35:
                continue
            key = (meta["id_assessment"], row["id_student"])
            early.setdefault(key, []).append((number(row["score"]), number(meta.get("weight")), number(row.get("date_submitted")) - number(meta.get("date"))))
        by_student: dict[tuple[str, str, str], list[tuple[float, float, float]]] = {}
        for (assessment_id, student), values in early.items():
            meta = assessment_meta[assessment_id]
            by_student.setdefault((meta["code_module"], meta["code_presentation"], student), []).extend(values)
        records = []
        groups = []
        for row in csv_rows(archive, "studentInfo.csv"):
            key = (row["code_module"], row["code_presentation"], row["id_student"])
            registration = registrations.get(key) or {}
            submissions = by_student.get(key, [])
            result = row.get("final_result")
            if result not in {"Pass", "Distinction", "Fail", "Withdrawn"}:
                continue
            registration_date = number(registration.get("date_registration"), 0)
            features = {
                "module_length_days": lengths.get(key[:2], 0),
                "previous_attempts": number(row.get("num_of_prev_attempts")),
                "studied_credits": number(row.get("studied_credits")),
                "registration_lead_days": max(0.0, -registration_date),
                "early_assessment_count": float(len(submissions)),
                "early_assessment_mean": statistics.mean(item[0] for item in submissions) if submissions else 0.0,
                "early_assessment_weight": sum(item[1] for item in submissions),
                "early_submission_lag_days": statistics.mean(item[2] for item in submissions) if submissions else 0.0,
            }
            records.append({"x": features, "y": 1 if result in {"Pass", "Distinction"} else 0})
            groups.append("|".join(key[:2]))
    return records, groups


def sigmoid(value: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-35.0, min(35.0, value))))


def auc(labels: list[int], scores: list[float]) -> float:
    ordered = sorted(zip(scores, labels), key=lambda item: item[0])
    rank_sum = 0.0
    i = 0
    while i < len(ordered):
        j = i + 1
        while j < len(ordered) and ordered[j][0] == ordered[i][0]:
            j += 1
        average_rank = (i + 1 + j) / 2
        rank_sum += average_rank * sum(label for _, label in ordered[i:j])
        i = j
    positives = sum(labels)
    negatives = len(labels) - positives
    return (rank_sum - positives * (positives + 1) / 2) / max(1, positives * negatives)


def readiness_metrics(labels: list[int], scores: list[float]) -> dict:
    predictions = [int(score >= .5) for score in scores]
    tp = sum(p == 1 and y == 1 for p, y in zip(predictions, labels))
    tn = sum(p == 0 and y == 0 for p, y in zip(predictions, labels))
    positives = sum(labels)
    negatives = len(labels) - positives
    return {
        "rows": len(labels),
        "positive_rate": round(positives / len(labels), 4),
        "roc_auc": round(auc(labels, scores), 4),
        "accuracy": round(sum(p == y for p, y in zip(predictions, labels)) / len(labels), 4),
        "balanced_accuracy": round(.5 * (tp / max(1, positives) + tn / max(1, negatives)), 4),
        "brier_score": round(statistics.mean((score - label) ** 2 for score, label in zip(scores, labels)), 4),
    }


def train_readiness(path: Path, policy: dict) -> dict:
    records, groups = oulad_rows(path)
    names = list(records[0]["x"])
    test_mask = [int(hashlib.sha256(group.encode()).hexdigest()[:2], 16) < 64 for group in groups]
    train = [row for row, is_test in zip(records, test_mask) if not is_test]
    test = [row for row, is_test in zip(records, test_mask) if is_test]
    if len(train) < 10000 or len(test) < 1000:
        raise RuntimeError("Governed group split produced too few OULAD rows")
    means = [statistics.mean(row["x"][name] for row in train) for name in names]
    scales = [statistics.pstdev(row["x"][name] for row in train) or 1.0 for name in names]

    def matrix(rows):
        return [[(row["x"][name] - means[i]) / scales[i] for i, name in enumerate(names)] for row in rows]

    x_train = matrix(train)
    y_train = [row["y"] for row in train]
    weights = [0.0] * len(names)
    intercept = math.log((sum(y_train) + 1) / (len(y_train) - sum(y_train) + 1))
    positives = max(1, sum(y_train))
    negatives = max(1, len(y_train) - positives)
    class_weights = {1: len(y_train) / (2 * positives), 0: len(y_train) / (2 * negatives)}
    learning_rate = .08
    l2 = .015
    for epoch in range(180):
        grad = [0.0] * len(weights)
        grad_intercept = 0.0
        for vector, label in zip(x_train, y_train):
            probability = sigmoid(intercept + sum(weight * value for weight, value in zip(weights, vector)))
            error = (probability - label) * class_weights[label]
            grad_intercept += error
            for i, value in enumerate(vector):
                grad[i] += error * value
        scale = 1.0 / len(x_train)
        rate = learning_rate / (1.0 + epoch / 75)
        intercept -= rate * grad_intercept * scale
        for i in range(len(weights)):
            weights[i] -= rate * (grad[i] * scale + l2 * weights[i])

    def predict(rows):
        return [sigmoid(intercept + sum(weight * value for weight, value in zip(weights, vector))) for vector in matrix(rows)]

    evaluation = readiness_metrics([row["y"] for row in test], predict(test))
    evaluation["split"] = "group holdout by module-presentation; no learner row is split randomly"
    evaluation["train_rows"] = len(train)
    return {
        "schema_version": "1.0",
        "model_id": "pathfinder-oulad-readiness-v1",
        "model_type": "standardized_logistic_regression",
        "created_at": date.today().isoformat(),
        "features": names,
        "weights": [round(value, 10) for value in weights],
        "intercept": round(intercept, 10),
        "standardization": {"mean": [round(value, 10) for value in means], "scale": [round(value, 10) for value in scales]},
        "training_rows": len(train),
        "dataset": {"id": policy["id"], "sha256": policy["sha256"], "license_id": policy["license_id"], "prohibited_features": policy.get("prohibited_features") or []},
        "evaluation": evaluation,
        "intended_use": "Experimental support for learners already participating in a course when matching early-course features are available.",
        "limitations": [policy.get("limitations"), "Demographic and deprivation variables were intentionally excluded.", "This model is not used to choose careers, infer mastery, deny access, or automatically control a learning path.", "Predictions require the exact documented feature semantics and must not be approximated from unrelated profile fields."],
    }


def write_models(course: dict, readiness: dict, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    course_path = output_dir / "course_retrieval_v1.json"
    readiness_path = output_dir / "oulad_readiness_v1.json"
    course_path.write_text(json.dumps(course, indent=2), encoding="utf-8")
    readiness_path.write_text(json.dumps(readiness, indent=2), encoding="utf-8")
    manifest = {
        "schema_version": "1.0",
        "generated_at": date.today().isoformat(),
        "artifacts": [
            {"model_id": course["model_id"], "file": course_path.name, "sha256": sha256(course_path)},
            {"model_id": readiness["model_id"], "file": readiness_path.name, "sha256": sha256(readiness_path)},
        ],
        "raw_training_data_bundled": False,
    }
    (output_dir / "model_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    card = f"""# PathFinder ML model card

Generated: {date.today().isoformat()}

## Course retrieval model

- Model: `{course['model_id']}`
- Training documents: {course['training_documents']:,}
- Source: `{course['dataset']['id']}` at pinned revision `{course['dataset'].get('revision')}`
- License gate: only Public Domain and CC BY 4.0 items were accepted; ShareAlike items were excluded.
- Evaluation: Hit@1 {course['evaluation']['hit_at_1']}, MRR {course['evaluation']['mrr']} on a title-to-own-document proxy benchmark.
- Intended use: semantic fit for dynamically retrieved course/resource metadata.
- Boundary: the evaluation is not a learner-outcome, accreditation or course-quality claim.

## Learner readiness research model

- Model: `{readiness['model_id']}`
- Training rows: {readiness['training_rows']:,}
- Source: `{readiness['dataset']['id']}` under CC BY 4.0.
- Evaluation: ROC AUC {readiness['evaluation']['roc_auc']}, balanced accuracy {readiness['evaluation']['balanced_accuracy']}, Brier score {readiness['evaluation']['brier_score']} on a module-presentation group holdout.
- Sensitive fields excluded: {', '.join(readiness['dataset']['prohibited_features'])}.
- Intended use: experimental support only when the exact early-course features are present.
- Boundary: it does not choose careers, infer mastery, deny access or automatically control a route.

## Governance

The repository contains model parameters and provenance, not raw training rows. Dataset URLs, checksums, permitted uses and restrictions are recorded in `data/ml_dataset_registry.json`. Course candidates remain dynamic; neither artifact contains a production course catalog or hardcoded recommendations.
"""
    (output_dir / "MODEL_CARD.md").write_text(card, encoding="utf-8")
    validation = {"generated_at": date.today().isoformat(), "course_retrieval": course["evaluation"], "readiness": readiness["evaluation"], "raw_training_data_bundled": False}
    (ROOT / "validation_ml.json").write_text(json.dumps(validation, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Train governed PathFinder ML models")
    parser.add_argument("--oercommons", required=True, help="Checksummed OERCommons JSON.GZ")
    parser.add_argument("--oulad", required=True, help="Checksummed OULAD ZIP")
    parser.add_argument("--output-dir", default="models")
    parser.add_argument("--dimension", type=int, default=768)
    args = parser.parse_args()
    oer_path = Path(args.oercommons)
    oulad_path = Path(args.oulad)
    oer_policy = governed_dataset("hf-common-pile-oercommons-9b330516", oer_path)
    oulad_policy = governed_dataset("uci-oulad-349", oulad_path)
    course = train_course_retriever(oer_path, oer_policy, max(128, min(4096, args.dimension)))
    readiness = train_readiness(oulad_path, oulad_policy)
    write_models(course, readiness, Path(args.output_dir))
    print(json.dumps({"course_retrieval": course["evaluation"], "readiness": readiness["evaluation"]}, indent=2))


if __name__ == "__main__":
    main()
