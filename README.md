# PathFinder V7.4 — Dynamic Sources + Governed ML Ranking

V7.4 is an end-to-end career discovery and learning system with governed external-source discovery, trained explainable course retrieval, a separately governed learner-readiness research model, evidence-first course credibility, dynamic skill-to-catalog matching, a faster consolidated workspace API, and a readable zoomable competency graph. It retains accounts, MongoDB deployment, adaptive learning, AI assessments, multi-provider AI routing, and course-scoped prompt-injection defenses.

Production uses dynamic knowledge mode: bundled catalogs and demo paths cannot act as source truth. Runtime candidates are refreshed from approved, checksummed sources, and the trained retrieval artifact ranks those current candidates without storing a fixed course list.

## V7.4 governed ML

- `pathfinder-course-retrieval-oer-v1` was trained on 8,462 Public Domain/CC BY OERCommons documents. It stores only aggregate hashed TF-IDF weights, not lesson text or a course catalog.
- `pathfinder-oulad-readiness-v1` was trained on 25,722 OULAD learner-module rows. Sensitive demographic/deprivation fields were excluded, and the model cannot control paths or make high-stakes decisions.
- `/api/ml/status` exposes model version, dataset/license provenance, evaluation and limitations without exposing raw rows or parameters.
- Every ranked resource contains inspectable ML evidence and automatically falls back to deterministic retrieval when the artifact is unavailable.
- `data/ml_dataset_registry.json`, `models/model_manifest.json`, `models/MODEL_CARD.md` and `validation_ml.json` make acquisition, training and evaluation auditable.

See `V7_4_ML_RELEASE_NOTES.md` for the exact training and runtime workflow.

## V7.3 foundation retained in V7.4

- **Governed sources:** `data/source_registry.json` records authority, access mode, official domains, reuse rights, attribution, terms, freshness policy and verification method for open datasets, APIs and link-only providers.
- **Licensed metadata:** the catalog now includes a curated SkillsCommons TAACCCT metadata subset (CC BY 4.0, with item-level exceptions) and link-only OpenStax resources with item-specific noncommercial terms. Restricted platforms are never scraped.
- **Evidence-first credibility:** the UI/API shows provider verification, official-domain checks, license integrity, freshness, confidence, limitations and hard score caps. A source score is explicitly not accreditation or guaranteed outcomes.
- **Better external recommendations:** conservative aliases and token overlap map arbitrary route vocabulary to real catalog skills. When a verified course is unavailable, official provider searches are shown as discovery links rather than invented course records.
- **Direct-career integrity:** explicit targets are searched directly in ESCO, direct matches sort before adjacent options, and the API says when the available sources could not verify a direct option.
- **Faster pages:** Today, Path and Learn each load through one consolidated workspace request; identity and AI status fetches begin in parallel.
- **Usable graph and forms:** milestone-based landscape layout, pan, drag, pinch zoom, double-click zoom, keyboard `+`/`-`/`0`, visible scale, 44–48 px controls, larger text and styled native selects.
- **Safer ingestion:** dataset imports require a source URL and either a declared license or explicit link-only mode, reject unsafe URLs, record checks and emit an input SHA-256 digest.

See `V7_3_RELEASE_NOTES.md` and `DATASET_SOURCES_AND_LICENSES.md` for the implemented architecture and source-by-source usage rules.

## What changed in V7

- **Data-driven knowledge layer:** the core skill taxonomy, prerequisite edges, resource catalog and retrieval index live under `data/` instead of being embedded in Python recommendation logic.
- **Real resource metadata:** the starter catalog contains 40+ external resources from established universities, government-funded education collections, platforms and official project documentation. Only metadata and links are stored; PathFinder does not copy restricted lesson content.
- **Extensible ingestion:** `scripts/ingest_resources.py` accepts licensed CSV/JSON metadata with an explicit source/license gate so the catalog can grow without changing application code.
- **Retrieval layer:** resource selection uses precomputed local 384-dimensional retrieval vectors plus lexical/skill matching. `requirements-ml.txt` and `scripts/build_retrieval_index.py --model ...` optionally support SentenceTransformers for a stronger offline index. The bundled index does **not** claim to be MiniLM-trained.
- **Glass-box ranking:** every recommendation exposes coverage, level fit, preference fit, quality, semantic similarity, credibility, time fit, session fit and prior-feedback fit.
- **Route-level set cover:** a greedy weighted set-cover step reduces redundant course choices across unresolved route skills.
- **Credibility/provenance:** external resources show provider/source, credibility basis and recommendation score; PathFinder-generated companions are explicitly labelled as generated and are never presented as accredited courses.
- **Prerequisite safety:** authored edges drive the route; human-promoted evidence edges may drive it; AI-proposed edges remain display-only unless a separate verifier independently confirms them above the configured threshold. Structural validation still enforces a DAG.
- **Evidence pipeline:** scripts can mine aggregate learner-order evidence from permitted sequence datasets and merge it into prerequisite provenance. Novel mined edges are candidates only until human promotion.
- **Measured evaluation:** `scripts/evaluate_recommendations.py` reports retrieval metrics and, when imported evidence exists, prerequisite-evidence coverage. The bundled 8-case fixture currently scores P@1=1.0, Hit@3=1.0 and MRR=1.0; this is an internal regression benchmark, **not a claim of real-world educational effectiveness**.

## Important evidence boundary

V7 does **not** bundle Coursera review datasets, Stack Overflow raw learner histories, or copyrighted course content, and it does not claim that the model was trained on them. `data/prerequisite_evidence.json` starts empty. Use the included offline import/mining scripts only with data you are permitted to process. Until real learner-sequence evidence is imported, the UI/API must not claim that an edge is confirmed by real learners.

## Recommendation score

For an eligible resource, the current inspectable score is:

```text
0.22 coverage
+ 0.12 level fit
+ 0.09 preference fit
+ 0.09 quality
+ 0.16 semantic similarity
+ 0.18 credibility
+ 0.06 time fit
+ 0.04 session fit
+ 0.04 feedback fit
```

Completed resources are down-weighted so the recommender does not keep presenting the same item. Hard route prerequisites are enforced separately rather than hidden inside this score.

## Run

```bash
py -m pip install -r requirements.txt
py -m uvicorn app.main:app --reload
```

Optional stronger offline embeddings:

```bash
py -m pip install -r requirements-ml.txt
py scripts/build_retrieval_index.py --model sentence-transformers/all-MiniLM-L6-v2
```

Useful V7 checks:

```bash
py scripts/evaluate_recommendations.py
py scripts/security_audit.py
py scripts/check_resource_links.py
```

See `V7_ARCHITECTURE_UPGRADE.md` for the architecture, provenance policy and data workflows.

---

# V6.3 — Accounts + UI/UX + MongoDB deployment

This build keeps the MongoDB/security foundation and adds a full account layer plus a major product UX revision. It includes **email/password sign-up, sign-in and sign-out**, cross-device learner identity, a redesigned career-discovery screen, a readable full-screen learning studio with separate Lesson / Checkpoint / Coach / Notes modes, a stronger Quick Test workspace, stable navigation, and a Profile analytics dashboard.

Passwords use salted `scrypt` hashes; browser sessions stay `HttpOnly` + CSRF protected. MongoDB Atlas remains the recommended production database, with SQLite for local development/tests.

Deployment setup: see `DEPLOYMENT.md`. Security findings/tests: see `SECURITY_AUDIT_V6_2.md` plus the V6.3 auth regression tests in `tests/test_auth_v63.py`.

Quick production configuration:

```env
PATHFINDER_ENV=production
PATHFINDER_STORAGE=mongodb
MONGODB_URI=mongodb+srv://...
MONGODB_DB=pathfinder
PATHFINDER_ALLOWED_HOSTS=your-public-host.example
PATHFINDER_COOKIE_SECURE=true
```

The frontend now bootstraps a server-side `HttpOnly` session and sends a CSRF token on state-changing API calls. In production, browser-supplied legacy localStorage IDs are not allowed to claim another user's data.


## V6.3.4 — Course-only AI guard

The guided learning AI Coach is now strictly limited to the active course. It uses deterministic prompt-injection detection and course-scope checks before contacting an AI provider, sends only minimal lesson context to the model, blocks hidden-prompt/secret disclosure attempts, and hardens free-text assessment evaluation against grading-command injection. See `AI_GUARDRAILS_V6_3_4.md`.

# PathFinder — Career Discovery + Adaptive Learning SaaS

PathFinder V6.0 is a working prototype for an **AI-Powered Personalized Learning Path Recommender**, with career discovery as an additional layer.

It does not assume that the learner already knows the career they want. The normal product flow is:

**Describe yourself → discover career routes → compare transition distance → choose a direction → verify skills → learn → create evidence → route adapts**

The explicit demo is separate (`/app?demo=1`). The normal product does not depend on demo data.


## Challenge requirement cross-check — V6.0

Every item in the supplied problem statement is implemented as a working product path:

- **Conversational natural-language goal intake:** “Talk to PathFinder” accepts free-form goals and uses AI + structured follow-up questions to refine intent.
- **Learner profiling engine:** interests, work preferences, experience level, completed courses / previous learning, learning objectives, study budget, deadline, preferred formats, ideal focus-session length and pace preference.
- **Recommendation engine:** ranks learning resources using skill evidence, prerequisites, format preference, available time, observed pace and explicit difficulty/usefulness feedback.
- **Courses + projects + practice + assessments:** the Learn page exposes an adaptive bundle for the next skill rather than a single course card.
- **Personalized roadmap:** prerequisite DAG, milestones, weekly route, feasibility and next best action.
- **Explainability:** career cards, Today, resource cards and the Mentor explain why a recommendation exists.
- **Adaptive feedback loop:** resource feedback changes future ranking; assessment evidence can remove, insert or block learning steps; observed focus sessions cautiously adjust time estimates.
- **Dashboard:** Today + Path + Progress visualize next action, milestone completion, competency evidence, focus history, assessments and learning patterns.

Additional differentiators beyond the base brief include dynamic career discovery, career comparison, multi-provider AI fallback, AI-authored lessons, rubric-gated open-response tutoring, evidence-state modelling, AI-generated skill checks, interactive competency graphs, prior-learning import and route rerouting.

## What is actually implemented

### 1. Dynamic career discovery
- Natural-language learner profile: current skills, interests, preferred work, goals, time budget and horizon.
- Multi-model AI extracts arbitrary learner signals and can generate career candidates + competency definitions.
- Optional **ESCO** occupation-taxonomy enrichment provides another live career source.
- An offline JSON catalog is only a resilience/fallback source; it is **not the product's career boundary**.
- A completely new career returned by AI/ESCO can be selected even if it has never existed in the repository.
- Career results show source, skill reuse, biggest gaps and estimated transition effort instead of an unexplained “perfect match” score.

### 2. Career comparison
Compare several directions side by side:
- current skill overlap;
- interest/work alignment;
- missing competencies;
- estimated learning distance;
- what would transfer if the learner switched direction.

The exact discovered shortlist is persisted when a career is selected, so future comparisons do not silently collapse back to fallback roles.

### 3. Dynamic competency route
Selecting any valid career creates a real saved learning model:
- career competencies;
- prerequisite DAG;
- milestones;
- time ranges;
- learner interests.

When live AI is available it builds a richer role-specific DAG. Without AI, the validated competencies from the selected career still become a conservative working route.

### 4. Evidence-based learning
The learner does not receive a giant course list.

**Today** shows one next action. The planner distinguishes:
- `Verified`
- `Developing`
- `Needs evidence`
- `Not started`

A claimed skill is low-confidence evidence, not mastery.

### 5. AI-guided teaching sessions
Starting a learning activity now opens a real teaching workflow rather than a progress form.

For each selected resource, a configured AI provider generates and caches a compact micro-course containing:
- 3–5 ordered, readable concept lessons;
- multiple short explanatory paragraphs per concept;
- key points and worked examples;
- an open-response understanding checkpoint for every concept;
- an application task;
- a teach-back task.

The learner cannot simply type text and press “complete.” Each response is sent to a separate AI-evaluation prompt with an explicit rubric. The evaluator returns a score, what was correct, missing/incorrect ideas and a retry hint. The next concept is locked until the current checkpoint is accepted.

Also implemented:
- background lesson pre-generation and caching;
- an animated loading/buffer state while course material is being built;
- persistent private notes;
- focus timer and pause/resume;
- route-aware AI coach that can explain and hint but cannot mark a checkpoint as passed;
- server-side gating so direct API calls cannot bypass required learning checkpoints;
- completion history.

Passing guided lesson checkpoints still creates only weak supporting evidence. Final competency verification remains separate.

### 6. Assessments
- **Course/final skill checks are AI-generated only** and are prepared in the background for speed.
- Route diagnostics may use the repository's validated deterministic bank for fast baseline evidence.
- Arbitrary competencies introduced by dynamic careers are supported because configured AI providers generate goal-specific questions.
- Generated questions are schema-validated before use and persisted through the configured storage backend (MongoDB in production, SQLite locally).
- Answers update skill evidence and can genuinely reroute prerequisites.

PathFinder does **not** manufacture a fake offline course score when live AI is unavailable. It keeps saved learning state and tells the learner that verification is unavailable.

### 7. Adaptive path
The planner enforces prerequisite ordering independently of the LLM.

New evidence can:
- remove unnecessary learning;
- insert remediation;
- block downstream skills;
- change the next action;
- recalculate remaining time;
- update career comparisons as the learner proves new skills.

### 8. Multi-provider AI
Supported providers:
- Google Gemini
- OpenRouter
- Groq
- Ollama
- generic OpenAI-compatible endpoints

Features:
- multiple API keys per provider;
- multiple models per provider;
- key rotation;
- model fallback;
- provider fallback;
- live model catalog refresh;
- provider/model selector in the UI;
- “Test AI route” button;
- secrets remain on the backend.

Current built-in model pool is only a startup fallback. Provider model catalogs can change, so PathFinder refreshes configured provider catalogs when possible.

### 9. Product UX
Main navigation is intentionally simple:

**Discover → Compare → Today → Path → Learn → Check-in → Progress → Mentor**

Additional features:
- interactive skill graph with drag/pan/zoom/hover dependency focus;
- interactive 3D landing hero using local assets;
- persistent profile;
- light/dark switch;
- Obsidian, Paper, Aurora, Forest and Sand themes;
- career alternatives visible after selection;
- AI mentor grounded in the learner's current route.

## Career sources — no fixed role universe

Normal discovery composes candidates from available sources:

1. **Live AI candidate generation** — arbitrary career titles and competencies.
2. **ESCO live occupation taxonomy** — used in `auto` mode when AI has not already produced a candidate set.
3. **Offline fallback catalog** — resilience when external services are unavailable.

The fallback catalog lives in `data/career_catalog.json`, not in Python recommender logic. The repository includes an automated test that selects **Spatial Computing Engineer**, a career absent from that catalog, and runs it through the same graph/resources/planner pipeline.

## Configure AI

Copy `.env.example` to `.env` and add any providers you want.

```env
PATHFINDER_AI_PROVIDER_ORDER=gemini,openrouter,groq,ollama

GEMINI_API_KEYS=your_key_1,your_key_2
OPENROUTER_API_KEYS=your_key_1,your_key_2
GROQ_API_KEYS=your_key_1,your_key_2

# Optional live taxonomy mode: auto | always | off
PATHFINDER_ESCO_MODE=auto
```

You do not need to fill every provider.

OpenRouter can use:

```env
OPENROUTER_MODELS=openrouter/free
```

Ollama works locally without a cloud API key if a compatible local model is installed.

## Windows startup

### Normal
Double-click:

```text
start_windows.bat
```

The launcher now:
- acquires a **single-instance lock before doing any work**;
- refuses rapid duplicate launches;
- opens the browser only once after the health endpoint responds;
- uses the existing Python installation immediately when FastAPI/Uvicorn/Pydantic are already available;
- otherwise creates `.venv` only once;
- installs requirements only when `requirements.txt` changes;
- does not use `--reload` in normal mode.

So repeated clicks no longer create stacked servers/browser tabs.

### Development with reload

```text
start_dev_windows.bat
```

### Ollama-first

```text
start_windows_with_ollama.bat
```

## Manual start

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app
```

Open `http://127.0.0.1:8000`.

## Storage

The configured persistence backend stores:
- user profile and learner context (experience, completed courses, objectives, session/pace preferences);
- career discovery profile;
- selected direction;
- discovered career shortlist;
- dynamic learning model;
- skill evidence;
- assessment sessions/questions;
- resource progress;
- guided learning sessions;
- AI-generated lesson content;
- per-topic learner answers and AI validation feedback;
- notes/reflections/focus time;
- activity and AI events.

Database: `data/pathfinder.db`.

## Testing

```powershell
pip install -r requirements-dev.txt
pytest -q
```

Current suite covers:
- normal career discovery/selection;
- dynamic career not present in fallback data;
- dynamic shortlist persistence;
- evidence preservation when switching careers;
- planner prerequisite invariants;
- AI-generated teaching content, response validation and server-side progression gating;
- guided learning persistence;
- assessment evidence updates;
- AI router/model configuration;
- single-instance launcher lock;
- frontend contract checks.

Structural evaluation:

```powershell
$env:PYTHONPATH="."
python scripts/evaluate.py
```

The evaluation reports engineering invariants only. It does **not** claim scientifically validated career-fit accuracy or educational outcome improvement.

## Demo vs normal product

`/app?demo=1` is a deliberately seeded judge demo for quickly showing rerouting.

`/app` is the real flow and begins at **Career Discover**. It does not require the learner to choose from a hard-coded list.

## Recommended judge walkthrough

1. Use normal `/app`, not demo.
2. Describe a mixed profile in natural language.
3. Show career routes from AI/ESCO/fallback and their source labels.
4. Compare 2–3 paths and learning distance.
5. Select one direction.
6. Show the generated competency graph.
7. Start the current learning session and use the contextual AI coach.
8. Complete a check-in and show evidence change.
9. Show route recalculation and updated career alternatives.
10. Then optionally use `?demo=1` only for a guaranteed fast failure/reroute showcase.

## Check-in launch behavior

Course/skill **Start Check** is single-instance and AI-generated. Static question banks are never used for course checks. Opening a resource or guided session starts a background pre-generation job; Start Check displays a live buffer screen (route → generation → validation → ready) and automatically opens the questionnaire when the generated set is ready. Repeated clicks reuse the same unfinished assessment session.


## Speed-first built-in model pools

When model environment variables are omitted, PathFinder starts with these model pools and can refresh the provider catalog at runtime:

- Gemini: `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.6-flash`, `gemini-3.7-flash`, `gemini-2.5-flash-lite`, `gemini-2.5-flash`
- Groq: `openai/gpt-oss-20b`, `openai/gpt-oss-120b`, `groq/compound-mini`, `groq/compound`
- OpenRouter: `openrouter/free` plus discovered free model IDs when a key is configured
- Ollama: installed local models discovered from `/api/tags`

The default provider order is Groq → Gemini → OpenRouter → Ollama → compatible endpoint, unless `PATHFINDER_AI_PROVIDER_ORDER` overrides it. Multiple configured keys and models are rotated, with automatic fallback on provider/model/key failure.

## Windows launcher behavior

`start_windows_multi_ai.bat` now starts the FastAPI server as a detached background process, shows visible startup progress, waits for `/api/health`, opens `/app` once, and then closes the launcher window. The server keeps running in the background. Re-running the launcher while the app is already healthy simply opens the existing app instead of spawning another server. Runtime logs are written to `logs/server.log`.


## V5.4 launcher/health fix

The health endpoint is now deliberately network-free. Earlier builds called the AI status router from `/api/health`; when Ollama was not running, that probe could exceed the launcher's health-request timeout and make a healthy Uvicorn server look dead. `/api/health` now checks only the local FastAPI application state. AI provider status remains available separately at `/api/ai/status`.

If startup really fails, the launcher now prints the last lines of `logs/server.log` directly in the window.

## V5.5 focus-timer fix

The guided learning workspace now clears any existing session interval before a phase re-render. Previously, switching directly between Understand / Practice / Explain / Verify could create multiple `setInterval` clocks that alternated different elapsed values in the same UI. Only one focus clock can now update the session at a time.

## V5.7 — Career intent gate + learning UX

- Explicit career intent is now a relevance gate before transition time is considered.
- Healthy live AI shortlists are no longer padded with unrelated offline seed careers.
- Results distinguish Direct matches from Adjacent options.
- Learning UI now emphasizes one concept at a time: read → answer → AI feedback → continue → final verify.
- Lesson body, feedback, mentor, and in-course coach typography were increased for readability.
- Coach answers preserve paragraph/newline formatting.
