from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from collections import OrderedDict, deque
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

from typing import Protocol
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
_USER_PATH_RE = re.compile(r"^/api/(?:profile|dashboard|roadmap|graph|analytics|assessments|recommendations|workspace|plan|demo/reset)/([^/]+)(?:/.*)?$")
_LEARNING_ACTIVE_RE = re.compile(r"^/api/learning/sessions/active/([^/]+)$")
_CAREER_SNAPSHOT_RE = re.compile(r"^/api/careers/([^/]+)/snapshot$")
_PRIVACY_PATH_RE = re.compile(r"^/api/privacy/(?:export|summary)/([^/]+)(?:/.*)?$")
_RATE_LOCK = threading.Lock()
MAX_RATE_BUCKETS = 10_000
_RATE_BUCKETS: OrderedDict[str, deque[float]] = OrderedDict()
_DUMMY_SALT_HEX = "00" * 16


class RateLimiterBackend(Protocol):
    """Pluggable rate-limiter interface (swap in Redis/MongoDB for multi-replica deployments)."""
    def allow(self, bucket_key: str, limit: int, window: float) -> bool: ...


class InMemoryLRURateLimiter:
    def __init__(self, buckets: OrderedDict[str, deque[float]], max_buckets: int = MAX_RATE_BUCKETS):
        self._buckets = buckets
        self._max_buckets = max_buckets
        self._lock = _RATE_LOCK

    def allow(self, bucket_key: str, limit: int, window: float) -> bool:
        now = time.monotonic()
        cap = max(1, int(limit))
        with self._lock:
            q = self._buckets.get(bucket_key)
            if q is None:
                q = deque()
                self._buckets[bucket_key] = q
            else:
                self._buckets.move_to_end(bucket_key)
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= cap:
                return False
            q.append(now)
            while len(self._buckets) > self._max_buckets:
                self._buckets.popitem(last=False)
            return True


_RATE_LIMITER: RateLimiterBackend = InMemoryLRURateLimiter(_RATE_BUCKETS, MAX_RATE_BUCKETS)


class MetricsRegistry:
    """Lightweight in-process observability counters and bounded latency samples."""
    def __init__(self):
        self._lock = threading.Lock()
        self._requests = 0
        self._status_counts: dict[str, int] = {}
        self._security_blocks: dict[str, int] = {}
        self._latencies: deque[float] = deque(maxlen=1000)

    def record_request(self, status_code: int, latency_ms: float) -> None:
        bucket = f"{status_code // 100}xx"
        with self._lock:
            self._requests += 1
            self._status_counts[bucket] = self._status_counts.get(bucket, 0) + 1
            self._latencies.append(round(latency_ms, 2))

    def record_security(self, kind: str) -> None:
        with self._lock:
            self._security_blocks[kind] = self._security_blocks.get(kind, 0) + 1

    def snapshot(self) -> dict:
        with self._lock:
            lats = sorted(self._latencies)
            total = self._requests
            statuses = dict(self._status_counts)
            blocks = dict(self._security_blocks)
        return {
            "total_requests": total,
            "status_buckets": statuses,
            "security_blocks": blocks,
            "latency_p50_ms": round(lats[len(lats) // 2], 2) if lats else None,
            "latency_p95_ms": round(lats[min(len(lats) - 1, int(len(lats) * 0.95))], 2) if lats else None,
            "rate_limit_buckets_active": len(_RATE_BUCKETS),
            "rate_limit_backend": _RATE_LIMITER.__class__.__name__,
        }


METRICS = MetricsRegistry()


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _env() -> str:
    return (os.getenv("PATHFINDER_ENV") or "development").strip().lower()


def security_enforced() -> bool:
    mode = (os.getenv("PATHFINDER_SECURITY_MODE") or "strict").strip().lower()
    if mode in {"off", "disabled", "0", "false"}:
        return False
    return True


def _trust_proxy_headers() -> bool:
    return (os.getenv("PATHFINDER_TRUST_PROXY_HEADERS") or "false").strip().lower() in {"1", "true", "yes", "on"}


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
        actual, _ = hash_password(password, salt_hex)
        return secrets.compare_digest(actual, expected_hex)
    except Exception:
        return False


def dummy_verify_password(password: str) -> None:
    """Run an equivalent scrypt hash when no account matches to equalize login timing."""
    try:
        pepper = (os.getenv("PATHFINDER_PASSWORD_PEPPER") or "").encode("utf-8")
        digest = hashlib.scrypt((password.encode("utf-8") + pepper), salt=bytes.fromhex(_DUMMY_SALT_HEX), n=2**14, r=8, p=1, dklen=32)
        secrets.compare_digest(digest.hex(), "00" * 32)
    except Exception:
        pass

def new_authenticated_session(user_id: str, user_agent: str | None) -> tuple[str,str,datetime]:
    token=secrets.token_urlsafe(48)
    csrf=secrets.token_urlsafe(32)
    expires=datetime.now(timezone.utc)+timedelta(days=session_days())
    ua_hash=_sha((user_agent or '')[:500]) if user_agent else None
    db.create_app_session(user_id,_sha(token),_sha(csrf),expires,ua_hash)
    return token,csrf,expires


def new_browser_session(legacy_user_id: str | None, user_agent: str | None) -> tuple[str, str, str, datetime]:
    allow_legacy = (os.getenv("PATHFINDER_ALLOW_LEGACY_SESSION_CLAIM") or "false").strip().lower() in {"1", "true", "yes", "on"}
    legacy = (legacy_user_id or "").strip()
    if allow_legacy and re.fullmatch(r"[A-Za-z0-9_-]{4,80}", legacy) and not db.get_user_account_by_user_id(legacy):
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


def _ip_key(scope, headers_in: dict[str, str] | None = None) -> str:
    if _trust_proxy_headers() and headers_in:
        fwd = headers_in.get("x-forwarded-for", "").split(",", 1)[0].strip()
        if fwd:
            return "ip:" + fwd[:64]
    client = scope.get("client") or ("unknown", 0)
    return "ip:" + str(client[0])


def _consume_rate_bucket(bucket_key: str, limit: int, window: float) -> bool:
    return _RATE_LIMITER.allow(bucket_key, limit, window)


def _rate_limit(key: str, expensive: bool) -> bool:
    limit = int(os.getenv("PATHFINDER_AI_RATE_LIMIT_PER_MINUTE", "36") if expensive else os.getenv("PATHFINDER_RATE_LIMIT_PER_MINUTE", "180"))
    bucket_key = ("ai:" if expensive else "api:") + key
    return _consume_rate_bucket(bucket_key, max(10, limit), 60.0)


def _named_rate_limit(key: str, prefix: str, limit: int, window: float = 60.0) -> bool:
    return _consume_rate_bucket(f"{prefix}:{key}", max(3, int(limit)), window)


def _user_id_from_path(path: str) -> str | None:
    m = _USER_PATH_RE.match(path) or _LEARNING_ACTIVE_RE.match(path) or _CAREER_SNAPSHOT_RE.match(path) or _PRIVACY_PATH_RE.match(path)
    return m.group(1) if m else None


def _headers_map(scope) -> dict[str, str]:
    headers_in: dict[str, str] = {}
    for raw_k, raw_v in scope.get("headers", []):
        k = raw_k.decode("latin1").lower()
        v = raw_v.decode("latin1")
        if k in headers_in:
            sep = "; " if k == "cookie" else ", "
            headers_in[k] = headers_in[k] + sep + v
        else:
            headers_in[k] = v
    return headers_in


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


def _json_error(detail: str, status_code: int, is_https: bool, extra_headers: dict[str, str] | None = None) -> JSONResponse:
    response = JSONResponse({"detail": detail}, status_code=status_code, headers=extra_headers)
    _security_headers(response.headers, is_https)
    return response


def _find_idor_claim(path: str, scope, body: bytes, content_type: str, owner_uid: str | None) -> str | None:
    """Return the first mismatched user_id across path, query params, and JSON body, or None."""
    claimed_values: list[object] = []
    path_uid = _user_id_from_path(path)
    if path_uid is not None:
        claimed_values.append(path_uid)
    qs = parse_qs((scope.get("query_string") or b"").decode("utf-8", "ignore"), keep_blank_values=True)
    claimed_values.extend(qs.get("user_id") or [])
    if body and content_type == "application/json":
        try:
            obj = json.loads(body.decode("utf-8"))
            if isinstance(obj, dict) and "user_id" in obj and obj.get("user_id") is not None:
                claimed_values.append(obj.get("user_id"))
        except Exception:
            pass
    for claimed in claimed_values:
        if not isinstance(claimed, str) or claimed != owner_uid:
            return str(claimed)[:100]
    return None


def _parse_cookies(cookie_raw: str) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for chunk in cookie_raw.split(";"):
        if "=" in chunk:
            k, v = chunk.strip().split("=", 1)
            cookies[k] = v
    return cookies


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
        headers_in = _headers_map(scope)
        is_https = scope.get("scheme") == "https" or (
            _trust_proxy_headers() and headers_in.get("x-forwarded-proto", "").split(",", 1)[0].strip().lower() == "https"
        )
        cookies = _parse_cookies(headers_in.get("cookie", ""))
        enforced = security_enforced()
        session = resolve_browser_session_from_cookie(cookies.get(SESSION_COOKIE)) if enforced else None

        # Enforce auth/CSRF and auth rate limits BEFORE buffering request bodies.
        if path in {"/api/auth/login", "/api/auth/signup"}:
            auth_limit = max(3, min(60, int(os.getenv("PATHFINDER_AUTH_RATE_LIMIT_PER_MINUTE", "12"))))
            if not _named_rate_limit(_ip_key(scope, headers_in), "auth", auth_limit):
                METRICS.record_security("auth_rate_limited")
                return await _json_error("Too many sign-in attempts. Wait a minute and retry.", 429, is_https, {"Retry-After": "60"})(scope, receive, send)

        if path.startswith("/api/") and path not in PUBLIC_API_PATHS and enforced and method != "OPTIONS":
            if not session:
                METRICS.record_security("unauthenticated_blocked")
                return await _json_error("Secure browser session required. Reload the app.", 401, is_https)(scope, receive, send)
            if method not in {"GET", "HEAD", "OPTIONS"}:
                csrf = headers_in.get(CSRF_HEADER, "")
                if not csrf or not secrets.compare_digest(_sha(csrf), str(session.get("csrf_hash") or "")):
                    db.add_security_event("csrf_blocked", session.get("user_id"), path)
                    METRICS.record_security("csrf_blocked")
                    return await _json_error("Security token missing or expired. Reload PathFinder.", 403, is_https)(scope, receive, send)

        expensive = path in {"/api/session/bootstrap", "/api/ai/test", "/api/careers/discover", "/api/careers/compare", "/api/ai/generate-assessment", "/api/assessment/prepare", "/api/learning/content/prepare", "/api/mentor"} or path.endswith("/coach") or path.endswith("/validate")
        if path.startswith("/api/"):
            keys = [_ip_key(scope, headers_in)]
            if session and session.get("user_id"):
                keys.append("u:" + session["user_id"])
            if any(not _rate_limit(key, expensive) for key in keys):
                METRICS.record_security("rate_limited")
                return await _json_error("Too many requests. Wait a moment and retry.", 429, is_https, {"Retry-After": "60"})(scope, receive, send)

        # Buffer only authenticated/public API mutation bodies so we can validate ALL user_id claims.
        body = b""
        content_type = headers_in.get("content-type", "").split(";", 1)[0].strip().lower()
        if path.startswith("/api/") and method not in {"GET", "HEAD", "OPTIONS"}:
            more = True
            while more:
                message = await receive()
                if message["type"] != "http.request":
                    continue
                body += message.get("body", b"")
                more = message.get("more_body", False)
                if len(body) > self.max_body:
                    return await _json_error("Request body is too large.", 413, is_https)(scope, receive, send)
            replayed = False

            async def replay_receive():
                nonlocal replayed
                if replayed:
                    return {"type": "http.request", "body": b"", "more_body": False}
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}

            downstream_receive = replay_receive
        else:
            downstream_receive = receive

        if path.startswith("/api/") and body and method not in {"GET", "HEAD", "OPTIONS"} and content_type != "application/json":
            return await _json_error("API request bodies must use application/json.", 415, is_https)(scope, downstream_receive, send)

        if path.startswith("/api/") and path not in PUBLIC_API_PATHS and enforced and method != "OPTIONS":
            owner_uid = session.get("user_id")
            bad_claim = _find_idor_claim(path, scope, body, content_type, owner_uid)
            if bad_claim is not None:
                db.add_security_event("idor_blocked", owner_uid, f"path={path} claimed={bad_claim}")
                METRICS.record_security("idor_blocked")
                return await _json_error("Cross-user access blocked.", 403, is_https)(scope, downstream_receive, send)

        t_start = time.perf_counter()

        async def secure_send(message):
            if message["type"] == "http.response.start":
                mutable = MutableHeaders(scope=message)
                _security_headers(mutable, is_https)
                if path.startswith("/api/"):
                    METRICS.record_request(int(message.get("status", 200)), (time.perf_counter() - t_start) * 1000.0)
            await send(message)

        return await self.app(scope, downstream_receive, secure_send)

def rotate_csrf(cookie_value: str) -> str:
    csrf = secrets.token_urlsafe(32)
    db.update_app_session_csrf(_sha(cookie_value), _sha(csrf))
    return csrf
