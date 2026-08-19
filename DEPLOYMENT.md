# PathFinder V6.3 deployment

PathFinder now supports two persistence modes:

- `sqlite` — local development and tests.
- `mongodb` — deployment persistence. `auto` selects MongoDB whenever `MONGODB_URI` is present.

## 1. Create MongoDB Atlas

Create a cluster and database user, then copy the Atlas `mongodb+srv://...` connection string. Use a dedicated database user with only the permissions PathFinder needs. Restrict the Atlas network access list to your deployment provider's outbound addresses whenever the provider gives you stable egress IPs.

Set these secret environment variables on your host:

```env
PATHFINDER_ENV=production
PATHFINDER_STORAGE=mongodb
MONGODB_URI=mongodb+srv://USER:PASSWORD@CLUSTER.mongodb.net/?retryWrites=true&w=majority
MONGODB_DB=pathfinder
PATHFINDER_ALLOWED_HOSTS=YOUR_PUBLIC_HOSTNAME
PATHFINDER_COOKIE_SECURE=true
```

Same-origin deployments do not need CORS. If the frontend is on a different origin, explicitly list it:

```env
PATHFINDER_CORS_ORIGINS=https://frontend.example.com
```

Do not use `*` in production CORS/host configuration.

## 2. Add AI secrets

Add only the providers you use as host-managed secrets, e.g. `GEMINI_API_KEYS`, `GROQ_API_KEYS`, or `OPENROUTER_API_KEYS`. Do not place API keys in frontend JavaScript, Git, Docker images, screenshots, or public deployment settings.

## 3. Verify before launch

```bash
pip install -r requirements.txt
python scripts/check_deployment.py
pytest -q
python scripts/security_audit.py
```

The deployment checker opens the configured database and creates required MongoDB indexes. The `/api/health` endpoint reports the active storage backend without exposing credentials.

## 4. Deploy

A generic `Dockerfile` and `Procfile` are included. The container runs as a non-root user and starts:

```bash
uvicorn app.main:app --host 0.0.0.0 --port $PORT
```

Use the HTTPS URL from your platform. Production startup intentionally fails if MongoDB, secure cookies, allowed hosts, or database TLS are misconfigured.

## 5. Persistence/indexes

On MongoDB startup PathFinder creates indexes for user accounts, users, skill evidence, resource progress, assessments, generated questions, learning content, learning sessions, career profiles, browser sessions, and security events. Browser session records have an expiry/TTL index.

## Account authentication

V6.3 includes deployable email/password accounts in addition to guest sessions. Passwords are never stored directly: the backend stores salted `scrypt` hashes and can optionally mix in a server-side `PATHFINDER_PASSWORD_PEPPER`. Account records map to the same PathFinder `user_id`, so signing up from an existing guest session preserves that learner's route and evidence.

Recommended production settings:

```env
PATHFINDER_AUTH_RATE_LIMIT_PER_MINUTE=12
PATHFINDER_PASSWORD_PEPPER=GENERATE_A_LONG_RANDOM_SECRET
```

The session cookie remains `HttpOnly`, CSRF protection remains required for state-changing requests, and sign-in rotates to a new browser session. For a larger public product, social/OIDC login can be added later without changing the learner-data model.


## Health and readiness

- `/api/health` is a fast liveness probe and never calls MongoDB or an AI provider.
- `/api/ready` checks the configured database and returns HTTP 503 until persistence is reachable.
- The Docker image uses `/api/ready` for its HEALTHCHECK.
