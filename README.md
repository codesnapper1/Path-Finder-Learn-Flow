# PathFinder

An AI-powered career discovery and adaptive learning app. PathFinder helps a learner turn an open-ended goal into a practical career route, identify transferable skills and gaps, then work through an evidence-based learning plan.

## What it does

- Discovers career directions from a learner profile, with AI, ESCO, and local catalog fallbacks.
- Compares potential paths by skill overlap, learning distance, and missing competencies.
- Builds a prerequisite-aware roadmap with milestones and a focused next action.
- Provides guided lessons, checkpoints, notes, a focus timer, and an AI coach.
- Uses learner evidence and assessment results to adapt the route over time.
- Supports email/password accounts, secure browser sessions, SQLite locally, and MongoDB for production.

## Tech

- Python, FastAPI, Pydantic, and Uvicorn
- Vanilla HTML, CSS, and JavaScript
- SQLite for local development; MongoDB Atlas for production
- Optional AI providers: Gemini, OpenRouter, Groq, Ollama, or any OpenAI-compatible endpoint

## Run locally

Prerequisites: Python 3.11 or newer.

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS/Linux
source .venv/bin/activate

pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The local default uses SQLite and does not require an AI key.

## Optional AI configuration

Copy the example environment file and configure one or more providers:

```bash
copy .env.example .env
```

```env
PATHFINDER_AI_PROVIDER_ORDER=gemini,openrouter,groq,ollama
GEMINI_API_KEYS=your_key
OPENROUTER_API_KEYS=your_key
GROQ_API_KEYS=your_key
PATHFINDER_ESCO_MODE=auto
```

Provider keys stay on the server; they are never sent to the browser.

## Production

For production, configure MongoDB and secure cookies:

```env
PATHFINDER_ENV=production
PATHFINDER_STORAGE=mongodb
MONGODB_URI=mongodb+srv://...
MONGODB_DB=pathfinder
PATHFINDER_ALLOWED_HOSTS=your-domain.example
PATHFINDER_COOKIE_SECURE=true
```

Start the service with:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The app exposes `/api/health` and `/api/ready` for hosting-platform health checks.

## Project layout

```text
app/     FastAPI application and browser client
data/    Career catalog and discovery data
```

## Security notes

The app uses password hashing, `HttpOnly` session cookies, CSRF protection, and production host validation. Keep `.env` private and use managed secrets in deployed environments.

## License

No license has been specified yet. Add one before distributing or accepting outside contributions.
