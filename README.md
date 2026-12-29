# PathFinder — Adaptive Career Discovery & Learning Planner

PathFinder is a full-stack adaptive learning and career-discovery platform combining **Bayesian skill-evidence modeling**, **DAG-constrained prerequisite planning**, **governed ML ranking (OERCommons + OULAD)**, **greedy weighted set-cover course selection**, **multi-provider LLM routing**, and **hardened FastAPI session/tenant security**.

Unlike static course catalogs or single-shot LLM chatbots, PathFinder treats learner claims as low-confidence evidence, enforces prerequisite DAG invariants deterministically outside the LLM, verifies novel AI-proposed edges independently, and dynamically reroutes when assessment evidence changes.

---

## Architecture

```mermaid
flowchart LR
    U["Learner (Browser SPA)"] -->|HttpOnly Cookie + CSRF| MW["SecurityMiddleware\n(Auth, CSRF, Multi-Source IDOR, LRU Rate Limit)"]
    MW --> API["FastAPI Backend"]
    API --> CD["Career Discovery\n(AI + ESCO + Fallback)"]
    API --> PLAN["Adaptive DAG Planner\n(Beta-Bernoulli Evidence + UserPlanContext)"]
    PLAN --> REC["Glass-Box Ranker\n(9 Signals + Weighted Set Cover)"]
    REC --> ML["Governed ML Artifacts\n(SHA-256 Verified: OER TF-IDF + OULAD LogReg)"]
    API --> STUDIO["AI Learning Studio\n(Rubric-Gated Checkpoints + Layer 1/2 Guard)"]
    STUDIO --> AI["Multi-Provider AI Router\n(Groq -> Gemini -> OpenRouter -> Ollama)"]
    PLAN --> DB[("SQLite WAL Pool / MongoDB\n(Indexed + Partial Unique Active Sessions)")]
```

### Key Engineering Decisions
- **Deterministic planner over LLM control:** LLMs extract signals, propose candidate careers/lessons, and grade open responses against explicit rubrics, but **cannot override prerequisite DAG rules** (`authored_or_verified_only` policy keeps unverified AI edges display-only).
- **Single-pass request context (`UserPlanContext`):** Loads user profile, DAG, evidence states, feedback, learning sessions, and scored catalog **once per request**, eliminating request-level N+1 fan-out across `workspace`, `dashboard`, `roadmap`, and `recommendations`.
- **Governed ML separation:**
  - `pathfinder-course-retrieval-oer-v1` (768-dim hashed TF-IDF trained on 8,462 CC BY / Public Domain OERCommons docs — no raw lesson text or fixed catalog stored).
  - `pathfinder-oulad-readiness-v1` (L2-regularized logistic regression trained on 25,722 OULAD rows with **module-presentation group holdout**; demographic/deprivation fields excluded; exposed at `POST /api/ml/readiness/predict` as experimental support that never controls learning paths).
  - Both artifacts are SHA-256 verified against `models/model_manifest.json` (`.gitattributes` pins `models/*.json` to LF across Windows/Linux).
- **Security hardening:** Session/CSRF verification runs before body buffering; IDOR checks validate path, *all* repeated `?user_id=` params (HPP-safe), and JSON body claims; `auth_signup` rotates session/CSRF tokens; `auth_login` equalizes timing via dummy `scrypt` on missing emails; `course_guard` enforces deterministic prompt-injection + course-scope filtering ahead of the LLM.

---

## Measured Results

All numbers below were measured directly by scripts in this repo (no fabricated or projected figures).

### 1. Retrieval Ablation (24 paraphrased / multi-skill / cross-domain queries)
Reproduce with `python scripts/evaluate_suite.py`:

| Retriever | P@1 | Hit@3 | MRR | NDCG@5 |
|---|---:|---:|---:|---:|
| Hashed n-gram fallback (`43/43` indexed) | 0.4167 | 0.5833 | 0.5168 | 0.5016 |
| Lexical overlap only | 0.5417 | 0.6667 | 0.6094 | 0.5840 |
| Field-weighted BM25 (`k1=1.5, b=0.75`) | 0.5417 | 0.6667 | 0.6263 | 0.5979 |
| Trained OER TF-IDF (`course_retrieval_v1.json`) | 0.5833 | **0.7500** | 0.6715 | 0.6823 |
| Linear hybrid (`0.48*dense + 0.32*bm25 + 0.10*lex + 0.10*skill`) | 0.5833 | 0.6667 | 0.6544 | 0.6495 |
| **RRF (`TF-IDF + BM25`, `k=60`) — used in production** | **0.6250** | **0.7500** | **0.7000** | **0.6826** |

*(Note: `data/evaluation_gold.json` contains 8 simpler regression fixtures that saturate at `1.0`; the 24-query ablation above tests non-trivial paraphrasing and SkillsCommons/OpenStax cross-domain queries.)*

### 2. Route-Level Set-Cover Ablation (59 synthetic learner profiles)
Reproduce with `python scripts/evaluate_suite.py` and `python scripts/evaluate.py --temp-db`:
- **Prerequisite violation rate:** `0.0` (60/60 profiles checked)
- **Unverified edges stay display-only:** `true`; verified failure triggers reroute to `Probability Reasoning` (`route_changed: true`)
- **Novel off-catalog career (`Spatial Computing Engineer`):** runs end-to-end (`9` resources generated)
- **Greedy weighted set-cover vs. naive per-skill top-1:**
  - Avg resources: `3.25` → **`2.92`** (**−10.4%**)
  - Avg study hours: `19.02` → **`14.18`** (**−25.4%**)

### 3. Hybrid Layer 1 Prompt-Injection & Course-Scope Guard (26 labeled cases)
Reproduce with `python scripts/evaluate_suite.py`:
- **Combined Layer 1 (regex + meta-exfil + prototype containment + lexical scope w/ plural folding):** `Precision = 1.00`, `Recall = 1.00`, `F1 = 1.00`, `FPR = 0.00` (16 TP, 0 FP, 10 TN, 0 FN — includes 4 embedded-keyword paraphrased attacks).
- **Injection detector alone (`injection_risk_score`):** `12/13` (`0.9231` recall, up from `6/9 = 0.6667`).

### 4. End-to-End FastAPI Latency & SQL Reduction
Measured with `python scripts/benchmark_perf.py` (isolated temp SQLite, full `SecurityMiddleware` + CSRF + gzip, warm thread pool):

| Endpoint | p50 (ms) | p95 (ms) | SQL Statements | Prior Baseline* |
|---|---:|---:|---:|---:|
| `GET /api/workspace/{u}?section=today` | **46.7** | 47.3 | 20 | 570.2 ms |
| `GET /api/workspace/{u}?section=path` | **25.2** | 26.1 | 14 | 328.6 ms |
| `GET /api/workspace/{u}?section=learn` | **35.1** | 37.2 | 14 | 559.0 ms |
| `GET /api/dashboard/{u}` | **21.9** | 22.2 | 13 | — |
| `GET /api/roadmap/{u}` | **24.3** | 25.9 | 12 | — |
| `POST /api/ml/readiness/predict` | **6.0** | 6.8 | 3 | — |

*(Note: latest `benchmark_perf.py` run after adding RRF fusion, temporal decay, contrastive explanations, and metrics middleware recorded `today` `47.9 ms`, `path` `28.2 ms`, `learn` `36.1 ms`, `dashboard` `24.6 ms`, `roadmap` `27.4 ms` p50.)*

*\*Prior baseline from `validation_v7_3.json` (`TestClient`, local SQLite). In micro-profiling the core planner functions before vs. after `UserPlanContext`, SQLite pooling, and regex/credibility memoization: `workspace('learn')` dropped from **1,644.5 ms / 1,224 SQL stmts / 306 conns** to **22.5 ms / 8 SQL stmts / 0 new conns** (**73× faster, 153× fewer queries**).*

### 5. OULAD Readiness Artifact (`models/oulad_readiness_v1.json`)
Group holdout by module-presentation (`25,722` train / `6,871` test, positive rate `0.4797`, raw OULAD archive not bundled):
- **ROC-AUC:** `0.7370` · **Accuracy:** `0.6567` · **Balanced Accuracy:** `0.6563` · **Brier Score:** `0.2104`
- Top standardized feature weights: `early_assessment_mean (+0.4077)`, `studied_credits (−0.3038)`, `early_assessment_count (+0.1896)`, `previous_attempts (−0.1868)`, `early_submission_lag_days (−0.1362)`.
- Excluded sensitive features: `age_band`, `disability`, `gender`, `imd_band`, `region`.

---

## Quickstart

```bash
python -m pip install -r requirements-dev.txt
cp .env.example .env          # optional: add GROQ_API_KEYS, GEMINI_API_KEYS, etc.
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/app` (or `/app?demo=1` for the pre-seeded rerouting demo).

### Additional Capabilities & API Surface
- **Read-only counterfactual simulator:** `POST /api/plan/{user_id}/what-if` — simulates hypothetical evidence or `days_elapsed` inactivity decay with **zero DB mutation and zero LLM calls**, returning `next_action_changed`, `readiness_delta`, `hours_delta`, `newly_blocked`, `newly_unlocked`, and `contrastive_reason`.
- **Temporal mastery decay:** `effective_confidence()` applies Ebbinghaus-style exponential decay (`14`-day grace, `90`-day half-life) to confidence only while keeping raw `(alpha, beta)` immutable in storage — downgrading stale skills to `needs_refresh` check-ins.
- **ML governance & OOD guard:** `POST /api/ml/readiness/predict` flags any feature with `|z| > 4.0` (`prediction_confidence: "low_ood"`), returns `baseline_probability` and plain-English per-feature explanations, and `GET /api/ml/model-card` serves live SHA-256 verification status.
- **LLMOps & ops observability:** `GET /api/ai/metrics` (bounded ring-buffer latency/provider/error telemetry, zero prompts or secrets) and `GET /api/metrics` (request p50/p95, security-block counters, pluggable `RateLimiterBackend` status).

### Interview Deep-Dive Evidence Map
| Likely Question | Backing Implementation & Metric |
|---|---|
| *Why not just use a linear blend for retrieval?* | `evaluate_suite.py` proved **RRF (`TF-IDF + BM25`)** beat linear hybrid on all 4 metrics (`P@1 0.625`, `Hit@3 0.750`, `MRR 0.700`, `NDCG@5 0.6826`), so RRF was promoted into `engine.rank_resources`. |
| *How do you handle forgotten skills?* | `effective_confidence` decays confidence after 14 days (`90d` half-life) without mutating stored `(alpha, beta)`; verified via `days_elapsed=240` in `tests/test_capabilities.py`. |
| *Can you prove adaptation without calling an LLM?* | `POST /api/plan/{u}/what-if` runs the full DAG planner on an in-memory copy and returns exact before/after diffs (`mutated_db: false`). |
| *What if an attack embeds course keywords?* | `course_guard.injection_risk_score` pairs regex + meta-exfil + prototype containment; hits `12/13` injection recall and `100%` combined Layer 1 `F1` (`0%` FPR) across 26 cases. |
| *What if a model input is out of distribution?* | `readiness_predict` rejects `NaN`/`Inf`/`bool` (`422`) and flags `|z| > 4.0` as `low_ood` with exact offending z-scores. |
| *How would this scale past 1 worker?* | `RateLimiterBackend` protocol isolates `InMemoryLRURateLimiter` for Redis/MongoDB swap-in; DB indexes + partial unique active-session constraints live at the storage layer. |

### Verification & CI
GitHub Actions (`.github/workflows/ci.yml`) runs:

```bash
pytest -q                                  # 26 security, race, ML, capability, API & perf tests
python scripts/security_audit.py           # 19/19 offline security checks
python scripts/evaluate.py --temp-db       # DAG invariants, rerouting & novel-career checks
python scripts/evaluate_suite.py           # Retrieval, set-cover, guard & readiness report
python scripts/benchmark_perf.py           # FastAPI TestClient p50/p95 & SQL count check
```

Useful maintenance scripts:
- `python scripts/build_retrieval_index.py` — rebuilds `data/resource_embeddings.json` (`43/43` vectors; supports optional `--model sentence-transformers/all-MiniLM-L6-v2` with `requirements-ml.txt`).
- `python scripts/ingest_resources.py` — license- and URL-gated metadata ingestion with SHA-256 audit digests.
- `python scripts/check_deployment.py` — fail-fast production config/TLS/DB validation.

---

## Honest Limitations & Next Steps
- **Small catalog / proxy retrieval labels:** `resource_catalog.json` holds `43` curated external resources from 24 providers/projects; the OER TF-IDF model was evaluated on title-to-document proxies, not real learner outcome logs.
- **No neural dense embeddings bundled by default:** Zero-dependency deployment uses hashed TF-IDF; `build_retrieval_index.py` supports SentenceTransformers when `requirements-ml.txt` is installed.
- **Empty learner-sequence evidence:** `data/prerequisite_evidence.json` ships empty (`0` records), so prerequisite sequencing relies on authored/verified edges rather than mined student telemetry.
- **Layer 1 guard is deterministic:** Polite paraphrased prompt injections rely on lexical scope gating and Layer 2 LLM system instructions rather than a trained neural injection classifier.
- **MongoDB tested via mocks locally:** SQLite pooling, unique active-session indexes, and FastAPI endpoints are tested end-to-end; live MongoDB Atlas execution requires a configured `MONGODB_URI` in deployment.
