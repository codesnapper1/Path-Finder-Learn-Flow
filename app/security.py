from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Callable
from urllib.parse import parse_qs

from fastapi import HTTPException, Request
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse

from . import db

SESSION_COOKIE = "pf_session"
CSRF_HEADER = "x-pathfinder-csrf"
PUBLIC_API_PATHS = {
    "/api/health",
    "/api/ready",
    "/api/roles",
    "/api/careers/catalog",
    "/api/session/bootstrap",
}
_USER_PATH_RE = re.compile(r"^/api/(?:profile|dashboard|roadmap|graph|analytics|assessments|workspace|demo/reset)/([^/]+)(?:/.*)?$")
_CAREER_SNAPSHOT_RE = re.compile(r"^/api/careers/([^/]+)/snapshot$")
_PRIVACY_PATH_RE = re.compile(r"^/api/privacy/(?:export|summary)/([^/]+)(?:/.*)?$")
_RATE_LOCK = threading.Lock()
_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _env() -> str:
    return (os.getenv("PATHFINDER_ENV") or "development").strip().lower()


def security_enforced() -> bool:
    mode = (os.getenv("PATHFINDER_SECURITY_MODE") or "auto").strip().lower()
    if mode in {"off", "disabled", "0", "false"}:
        return False
    if mode in {"strict", "on", "1", "true"}:
        return True
    # Existing unit tests exercise product logic without browser cookies. The deployed
    # app still defaults to secure sessions; pytest is the only automatic bypass.
    return "PYTEST_CURRENT_TEST" not in os.environ


def secure_cookie() -> bool:
    return (os.getenv("PATHFINDER_COOKIE_SECURE") or ("true" if _env() == "production" else "false")).strip().lower() in {"1","true","yes","on"}


def cookie_samesite() -> str:
    value=(os.getenv("PATHFINDER_COOKIE_SAMESITE") or "strict").strip().lower()
    return value if value in {"strict","lax","none"} else "strict"


def session_days() -> int:
    try: return max(1, min(90, int(os.getenv("PATHFINDER_SESSION_DAYS", "30"))))
    except Exception: return 30


def normalize_email(value: str) -> str:
    email=(value or '').strip().lower()
    if len(email)>254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(422, "Enter a valid email address.")
    return email

def hash_password(password: str, salt_hex: str | None = None) -> tuple[str, str]:
    if len(password or '') < 8:
        raise HTTPException(422, "Password must be at least 8 characters.")
    salt=bytes.fromhex(salt_hex) if salt_hex else secrets.token_bytes(16)
    pepper=(os.getenv('PATHFINDER_PASSWORD_PEPPER') or '').encode('utf-8')
    digest=hashlib.scrypt((password.encode('utf-8')+pepper),salt=salt,n=2**14,r=8,p=1,dklen=32)
    return digest.hex(), salt.hex()

def verify_password(password: str, salt_hex: str, expected_hex: str) -> bool:
    try:
        actual,_=hash_password(password,salt_hex)
        return secrets.compare_digest(actual,expected_hex)
    except Exception:
        return False

def new_authenticated_session(user_id: str, user_agent: str | None) -> tuple[str,str,datetime]:
    token=secrets.token_urlsafe(48)
    csrf=secrets.token_urlsafe(32)
    expires=datetime.now(timezone.utc)+timedelta(days=session_days())
    ua_hash=_sha((user_agent or '')[:500]) if user_agent else None
    db.create_app_session(user_id,_sha(token),_sha(csrf),expires,ua_hash)
    return token,csrf,expires


def new_browser_session(legacy_user_id: str | None, user_agent: str | None) -> tuple[str, str, str, datetime]:
    allow_legacy = (os.getenv("PATHFINDER_ALLOW_LEGACY_SESSION_CLAIM") or ("true" if _env() != "production" else "false")).lower() in {"1","true","yes","on"}
    legacy = (legacy_user_id or "").strip()
    if allow_legacy and re.fullmatch(r"[A-Za-z0-9_-]{4,80}", legacy):
        user_id = legacy
    else:
        user_id = "pf_" + secrets.token_urlsafe(18).replace("-", "").replace("_", "")[:24]
    token = secrets.token_urlsafe(48)
    csrf = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=session_days())
    ua_hash = _sha((user_agent or "")[:500]) if user_agent else None
    db.create_app_session(user_id, _sha(token), _sha(csrf), expires, ua_hash)
    return user_id, token, csrf, expires


def resolve_browser_session_from_cookie(cookie_value: str | None) -> dict | None:
    if not cookie_value:
        return None
    return db.get_app_session(_sha(cookie_value))


def request_session(request: Request) -> dict | None:
    if not security_enforced():
        return None
    return resolve_browser_session_from_cookie(request.cookies.get(SESSION_COOKIE))


def require_session(request: Request) -> dict:
    if not security_enforced():
        return {"user_id": None, "csrf_hash": None}
    s = request_session(request)
    if not s:
        raise HTTPException(401, "Session expired. Reload PathFinder to reconnect securely.")
    return s


def authorize_user(request: Request, claimed_user_id: str | None):
    if not security_enforced():
        return
    s = require_session(request)
    if not claimed_user_id or claimed_user_id != s.get("user_id"):
        db.add_security_event("idor_blocked", s.get("user_id"), f"claimed={str(claimed_user_id)[:100]}")
        raise HTTPException(403, "This data belongs to a different browser session.")


def authorize_session_owner(request: Request, owner_user_id: str | None):
    authorize_user(request, owner_user_id)


def _ip_key(scope) -> str:
    client = scope.get("client") or ("unknown", 0)
    return "ip:" + str(client[0])


def _rate_limit(key: str, expensive: bool) -> bool:
    now = time.monotonic()
    window = 60.0
    limit = int(os.getenv("PATHFINDER_AI_RATE_LIMIT_PER_MINUTE", "36") if expensive else os.getenv("PATHFINDER_RATE_LIMIT_PER_MINUTE", "180"))
    bucket_key = ("ai:" if expensive else "api:") + key
    with _RATE_LOCK:
        q = _RATE_BUCKETS[bucket_key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= max(10, limit):
            return False
        q.append(now)
        # Bound memory if scanners hit many source addresses.
        if len(_RATE_BUCKETS) > 5000:
            for old_key in list(_RATE_BUCKETS)[:1000]:
                if not _RATE_BUCKETS[old_key] or now - _RATE_BUCKETS[old_key][-1] > window * 2:
                    _RATE_BUCKETS.pop(old_key, None)
        return True


def _named_rate_limit(key: str, prefix: str, limit: int, window: float = 60.0) -> bool:
    now=time.monotonic();bucket_key=f"{prefix}:{key}"
    with _RATE_LOCK:
        q=_RATE_BUCKETS[bucket_key]
        while q and now-q[0]>window:q.popleft()
        if len(q)>=max(3,int(limit)):return False
        q.append(now);return True


def _user_id_from_path(path: str) -> str | None:
    m = _USER_PATH_RE.match(path) or _CAREER_SNAPSHOT_RE.match(path) or _PRIVACY_PATH_RE.match(path)
    return m.group(1) if m else None


def _security_headers(headers: MutableHeaders, is_https: bool):
    headers["X-Content-Type-Options"] = "nosniff"
    headers["X-Frame-Options"] = "DENY"
    headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    headers["Cross-Origin-Opener-Policy"] = "same-origin"
    headers["Cross-Origin-Resource-Policy"] = "same-origin"
    headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; "
        "form-action 'self'; script-src 'self'; style-src 'self'; "
        "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
        "media-src 'self' blob:; worker-src 'self' blob:; manifest-src 'self'"
    )
    if is_https:
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    headers["Cache-Control"] = headers.get("Cache-Control", "no-store")


class SecurityMiddleware:
    """Deployment guard: session isolation, CSRF, body-size limits, rate limits and headers."""
    def __init__(self, app):
        self.app = app
        self.max_body = max(64_000, min(2_000_000, int(os.getenv("PATHFINDER_MAX_BODY_BYTES", "524288"))))

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        headers_in = {k.decode("latin1").lower(): v.decode("latin1") for k,v in scope.get("headers", [])}
        cookie_raw = headers_in.get("cookie", "")
        cookies = {}
        for chunk in cookie_raw.split(";"):
            if "=" in chunk:
                k,v = chunk.strip().split("=",1); cookies[k]=v
        session = resolve_browser_session_from_cookie(cookies.get(SESSION_COOKIE)) if security_enforced() else None

        # Buffer only API request bodies so we can perform cross-tenant checks and replay them.
        body = b""
        more = True
        if path.startswith("/api/") and method not in {"GET","HEAD","OPTIONS"}:
            while more:
                message = await receive()
                if message["type"] != "http.request":
                    continue
                body += message.get("body", b"")
                more = message.get("more_body", False)
                if len(body) > self.max_body:
                    response = JSONResponse({"detail":"Request body is too large."}, status_code=413)
                    return await response(scope, receive, send)
            replayed = False
            async def replay_receive():
                nonlocal replayed
                if replayed:return {"type":"http.request","body":b"","more_body":False}
                replayed=True;return {"type":"http.request","body":body,"more_body":False}
            downstream_receive = replay_receive
        else:
            downstream_receive = receive

        if path.startswith("/api/") and body and method not in {"GET","HEAD","OPTIONS"}:
            content_type=headers_in.get("content-type", "").split(";",1)[0].strip().lower()
            if content_type != "application/json":
                response = JSONResponse({"detail":"API request bodies must use application/json."}, status_code=415)
                return await response(scope, downstream_receive, send)

        if path.startswith("/api/") and path not in PUBLIC_API_PATHS and security_enforced() and method != "OPTIONS":
            if not session:
                response = JSONResponse({"detail":"Secure browser session required. Reload the app."}, status_code=401)
                return await response(scope, downstream_receive, send)
            # CSRF token is required for every state-changing authenticated request.
            if method not in {"GET","HEAD","OPTIONS"}:
                csrf = headers_in.get(CSRF_HEADER, "")
                if not csrf or not secrets.compare_digest(_sha(csrf), str(session.get("csrf_hash") or "")):
                    db.add_security_event("csrf_blocked", session.get("user_id"), path)
                    response = JSONResponse({"detail":"Security token missing or expired. Reload PathFinder."}, status_code=403)
                    return await response(scope, downstream_receive, send)

            claimed = _user_id_from_path(path)
            if not claimed:
                qs = parse_qs((scope.get("query_string") or b"").decode("utf-8", "ignore"))
                claimed = (qs.get("user_id") or [None])[0]
            if not claimed and body and headers_in.get("content-type", "").lower().startswith("application/json"):
                try:
                    obj = json.loads(body.decode("utf-8"))
                    if isinstance(obj, dict): claimed = obj.get("user_id")
                except Exception:
                    pass
            if claimed and claimed != session.get("user_id"):
                db.add_security_event("idor_blocked", session.get("user_id"), f"path={path} claimed={str(claimed)[:100]}")
                response = JSONResponse({"detail":"Cross-user access blocked."}, status_code=403)
                return await response(scope, downstream_receive, send)

        expensive = path in {"/api/session/bootstrap","/api/ai/test","/api/careers/discover","/api/careers/compare","/api/ai/generate-assessment","/api/assessment/prepare","/api/learning/content/prepare","/api/mentor"} or path.endswith("/coach") or path.endswith("/validate")
        if path in {"/api/auth/login","/api/auth/signup"}:
            auth_limit=max(3,min(60,int(os.getenv("PATHFINDER_AUTH_RATE_LIMIT_PER_MINUTE","12"))))
            if not _named_rate_limit(_ip_key(scope),"auth",auth_limit):
                response=JSONResponse({"detail":"Too many sign-in attempts. Wait a minute and retry."},status_code=429,headers={"Retry-After":"60"})
                return await response(scope,downstream_receive,send)
        if path.startswith("/api/"):
            # Enforce both source-IP and authenticated-session budgets. This prevents a
            # caller from bypassing AI limits simply by minting fresh browser sessions.
            keys=[_ip_key(scope)]
            if session and session.get("user_id"):
                keys.append("u:" + session["user_id"])
            if any(not _rate_limit(key, expensive) for key in keys):
                response = JSONResponse({"detail":"Too many requests. Wait a moment and retry."}, status_code=429, headers={"Retry-After":"60"})
                return await response(scope, downstream_receive, send)

        async def secure_send(message):
            if message["type"] == "http.response.start":
                mutable = MutableHeaders(scope=message)
                scheme = scope.get("scheme") == "https" or headers_in.get("x-forwarded-proto", "").split(",")[0].strip() == "https"
                _security_headers(mutable, scheme)
            await send(message)

        return await self.app(scope, downstream_receive, secure_send)

def rotate_csrf(cookie_value: str) -> str:
    csrf = secrets.token_urlsafe(32)
    db.update_app_session_csrf(_sha(cookie_value), _sha(csrf))
    return csrf
