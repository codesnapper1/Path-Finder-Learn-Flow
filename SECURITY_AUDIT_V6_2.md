# PathFinder V6.2 security review

This release received a defensive application-security pass covering the deployed FastAPI API, browser frontend, AI provider routing, persistence layer, and container configuration. No review can prove that *every possible vulnerability* is absent; the goal is to remove the concrete weaknesses found and add regression/CI controls for future changes.

## Findings fixed

| Area | Previous risk | V6.2 control |
|---|---|---|
| User isolation / IDOR | Browser `user_id` could be treated as identity | Random server-side session cookie; API verifies URL/query/body user IDs against session owner |
| CSRF | State-changing API calls had no CSRF token | Per-session CSRF secret, required in `X-PathFinder-CSRF` |
| Session theft impact | Identity lived primarily in localStorage | High-entropy `HttpOnly`, `Secure` (production), `SameSite=Strict` session cookie |
| XSS | Dynamic graph tooltip used raw `innerHTML`; CSP blocked by inline theme script | Tooltip now uses `textContent`; inline executable HTML removed; CSP enabled |
| Clickjacking | No explicit protection | `frame-ancestors 'none'` + `X-Frame-Options: DENY` |
| MIME/content-type confusion | No global policy | `nosniff`; non-empty API bodies require `application/json` |
| Host-header abuse | Hosts were not deployment constrained | `TrustedHostMiddleware`; production requires explicit allowed hosts |
| CORS | Deployment policy not explicit | CORS disabled unless explicitly configured; wildcard rejected in production |
| Request/AI abuse | No general cost/DoS budget | Request-size cap; IP + session rate limits; stricter budget on AI-heavy endpoints |
| Double-submit race | Assessment counters could race | Atomic position guard; SQLite duplicate answer now cannot advance counters |
| AI model-cost injection | Browser model header could prepend arbitrary model IDs | Browser can only reorder server-configured models |
| Gemini secret exposure | Key was placed in query URL | Gemini key is sent in `x-goog-api-key` header |
| Prompt injection | User content entered LLM prompts without a common trust boundary | Central untrusted-content/system-secret guard prepended to every LLM task |
| Production DB transport | SQLite/default Mongo could be deployed accidentally | Production requires MongoDB by default and requires TLS (`mongodb+srv` or `tls=true`) |
| Secrets in repository | `.env` handling incomplete | `.env` remains gitignored; frontend secret scan; deployment uses environment secrets |
| Container privilege | No deployment container | Non-root Docker user |
| Dependency drift | No automated advisory scan | GitHub Actions runs tests, Bandit, and `pip-audit` on pushes/PRs and weekly |

## Tests included

`tests/test_security.py` verifies CSRF blocking, cross-user/IDOR blocking, session ownership, security headers, request-body limits, cookie flags, and atomic duplicate assessment answers. `scripts/security_audit.py` performs offline source/config checks.

## Residual / infrastructure risks

- Rate limits are process-local. The provided Docker/Procfile starts one Uvicorn process, so they are effective in the default deployment. If you horizontally scale to multiple app instances, add provider/API-gateway rate limiting or a shared Redis/Mongo rate limiter.
- Anonymous sessions are not a replacement for authenticated user accounts. Stolen session cookies remain credentials until expiry/logout.
- CSP still permits inline *styles* because the current UI uses dynamic inline style attributes. Executable inline scripts are prohibited.
- Third-party AI providers process prompts sent to them according to their own data policies. Do not place secrets in learner prompts.
- Cloud database security also depends on Atlas user permissions, network access rules, backups, and the deployment platform's secret handling.
- Dependency vulnerability data changes continuously. The included CI audit must remain enabled and passing.


## Deployment readiness
The public readiness probe verifies only database availability and does not expose the MongoDB URI, credentials, database host, or AI-provider secrets. Liveness remains network-free.
