# Security policy

Do not commit real API keys, MongoDB credentials, `.env`, or production logs.

Before deployment run:

```bash
pytest -q
python scripts/security_audit.py
python scripts/check_deployment.py
```

For a discovered security issue, rotate affected secrets first, preserve minimal logs needed for diagnosis, and patch before publishing exploit details. The application records limited CSRF/IDOR security events without storing session tokens or API keys.


## V6.3 account authentication

- Email/password accounts map to existing learner IDs, preserving guest progress on sign-up.
- Passwords are stored only as salted `scrypt` hashes; plaintext passwords are never persisted.
- Login errors do not reveal whether an email exists.
- Sign-in creates a fresh secure browser session.
- Auth endpoints have a separate per-IP rate limit (`PATHFINDER_AUTH_RATE_LIMIT_PER_MINUTE`, default 12/min).
- Optional `PATHFINDER_PASSWORD_PEPPER` can be stored as a deployment secret.
- Sign-out deletes the active server session and both browser security cookies.
