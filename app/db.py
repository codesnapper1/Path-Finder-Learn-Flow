from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "pathfinder.db"
_MONGO_CLIENT = None
_MONGO_DB = None
_MONGO_LOCK = threading.Lock()
_SQLITE_TLS = threading.local()
_SQLITE_CONNS_LOCK = threading.Lock()
_SQLITE_CONNS: set[sqlite3.Connection] = set()
_SQLITE_WAL_INITIALIZED_PATH: Path | None = None


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mongo_uri() -> str:
    return (os.getenv("MONGODB_URI") or os.getenv("PATHFINDER_MONGODB_URI") or "").strip()


def using_mongo() -> bool:
    mode = (os.getenv("PATHFINDER_STORAGE") or "auto").strip().lower()
    if mode == "sqlite":
        return False
    if mode == "mongodb":
        return True
    return bool(_mongo_uri())


def storage_info() -> dict[str, Any]:
    return {
        "backend": "mongodb" if using_mongo() else "sqlite",
        "database": os.getenv("MONGODB_DB", "pathfinder") if using_mongo() else str(DB_PATH.name),
        "persistent": True,
    }


def _mongo_database():
    global _MONGO_CLIENT, _MONGO_DB
    if not using_mongo():
        raise RuntimeError("MongoDB storage is not enabled")
    if _MONGO_DB is not None:
        return _MONGO_DB
    with _MONGO_LOCK:
        if _MONGO_DB is not None:
            return _MONGO_DB
        uri = _mongo_uri()
        if not uri:
            raise RuntimeError("PATHFINDER_STORAGE=mongodb requires MONGODB_URI")
        try:
            from pymongo import MongoClient
            from pymongo.server_api import ServerApi
        except ImportError as e:
            raise RuntimeError("MongoDB mode requires pymongo. Install requirements.txt.") from e
        kwargs: dict[str, Any] = {
            "serverSelectionTimeoutMS": int(os.getenv("MONGODB_SERVER_SELECTION_TIMEOUT_MS", "5000")),
            "connectTimeoutMS": int(os.getenv("MONGODB_CONNECT_TIMEOUT_MS", "5000")),
            "retryWrites": True,
            "server_api": ServerApi("1"),
            "appname": "PathFinder",
        }
        _MONGO_CLIENT = MongoClient(uri, **kwargs)
        _MONGO_CLIENT.admin.command("ping")
        _MONGO_DB = _MONGO_CLIENT[os.getenv("MONGODB_DB", "pathfinder")]
        return _MONGO_DB


def _close_sqlite_thread_conn():
    c = getattr(_SQLITE_TLS, "conn", None)
    if c is not None:
        with _SQLITE_CONNS_LOCK:
            _SQLITE_CONNS.discard(c)
        try:
            c.close()
        except Exception:
            pass
        _SQLITE_TLS.conn = None
        _SQLITE_TLS.path = None
        _SQLITE_TLS.depth = 0


def close_db():
    global _MONGO_CLIENT, _MONGO_DB, _SQLITE_WAL_INITIALIZED_PATH
    if _MONGO_CLIENT is not None:
        try:
            _MONGO_CLIENT.close()
        finally:
            _MONGO_CLIENT = None
            _MONGO_DB = None
    _close_sqlite_thread_conn()
    with _SQLITE_CONNS_LOCK:
        conns = list(_SQLITE_CONNS)
        _SQLITE_CONNS.clear()
    for c in conns:
        try:
            c.close()
        except Exception:
            pass
    _SQLITE_WAL_INITIALIZED_PATH = None


def check_ready() -> bool:
    """Verify that the configured persistence backend can serve requests.

    This is intentionally separate from the cheap liveness endpoint. Deployment
    platforms can use it as a readiness probe before sending user traffic.
    """
    if using_mongo():
        _mongo_database().command("ping")
        return True
    with conn() as c:
        c.execute("SELECT 1").fetchone()
    return True


def _sqlite_conn() -> sqlite3.Connection:
    global _SQLITE_WAL_INITIALIZED_PATH
    c = getattr(_SQLITE_TLS, "conn", None)
    cached_path = getattr(_SQLITE_TLS, "path", None)
    if c is None or cached_path != DB_PATH:
        _close_sqlite_thread_conn()
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(DB_PATH, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=5000")
        if _SQLITE_WAL_INITIALIZED_PATH != DB_PATH:
            c.execute("PRAGMA journal_mode=WAL")
            _SQLITE_WAL_INITIALIZED_PATH = DB_PATH
        with _SQLITE_CONNS_LOCK:
            _SQLITE_CONNS.add(c)
        _SQLITE_TLS.conn = c
        _SQLITE_TLS.path = DB_PATH
        _SQLITE_TLS.depth = 0
    return c


@contextmanager
def conn():
    """Thread-local pooled SQLite connection context.

    Avoids per-query connect/close/mkdir/WAL-PRAGMA overhead while preserving
    commit/rollback semantics and safe DB_PATH switching in tests.
    """
    if using_mongo():
        raise RuntimeError("Direct SQL connection is unavailable in MongoDB mode")
    c = _sqlite_conn()
    depth = getattr(_SQLITE_TLS, "depth", 0)
    _SQLITE_TLS.depth = depth + 1
    try:
        yield c
        if depth == 0 and c.in_transaction:
            c.commit()
    except sqlite3.OperationalError:
        if depth == 0:
            try:
                if c.in_transaction:
                    c.rollback()
            except Exception:
                pass
            _close_sqlite_thread_conn()
        raise
    except Exception:
        if depth == 0 and c.in_transaction:
            c.rollback()
        raise
    finally:
        if getattr(_SQLITE_TLS, "conn", None) is c:
            _SQLITE_TLS.depth = depth


def _clean(doc: dict | None) -> dict | None:
    if not doc:
        return None
    out = dict(doc)
    out.pop("_id", None)
    for k, v in list(out.items()):
        if isinstance(v, datetime):
            out[k] = v.astimezone(timezone.utc).isoformat()
    return out


def init_db():
    if using_mongo():
        db = _mongo_database()
        # Unique compound indexes enforce the same invariants as SQLite primary keys.
        db.users.create_index("user_id", unique=True)
        db.skill_state.create_index([("user_id", 1), ("skill", 1)], unique=True)
        db.resource_progress.create_index([("user_id", 1), ("resource_id", 1)], unique=True)
        db.activity.create_index([("user_id", 1), ("created_at", -1)])
        db.sessions.create_index("session_id", unique=True)
        db.sessions.create_index([("user_id", 1), ("mode", 1), ("target_skill", 1), ("finished", 1), ("started_at", -1)])
        db.sessions.create_index([("user_id", 1), ("finished", 1), ("finished_at", -1)])
        db.session_answers.create_index([("session_id", 1), ("question_id", 1)], unique=True)
        db.learning_models.create_index("user_id", unique=True)
        db.generated_questions.create_index("question_id", unique=True)
        db.generated_questions.create_index([("user_id", 1), ("skill", 1), ("created_at", -1)])
        db.ai_events.create_index([("user_id", 1), ("created_at", -1)])
        db.feedback.create_index([("user_id", 1), ("created_at", -1)])
        db.learner_context.create_index("user_id", unique=True)
        db.career_profiles.create_index("user_id", unique=True)
        db.learning_content.create_index([("user_id", 1), ("resource_id", 1)], unique=True)
        db.learning_sessions.create_index("session_id", unique=True)
        db.learning_sessions.create_index([("user_id", 1), ("status", 1), ("updated_at", -1)])
        db.learning_sessions.create_index([("user_id", 1), ("started_at", -1)])
        db.learning_sessions.create_index(
            [("user_id", 1), ("resource_id", 1)],
            unique=True,
            partialFilterExpression={"status": "active"},
        )
        db.learning_step_attempts.create_index([("session_id", 1), ("step_id", 1), ("created_at", -1)])
        db.learning_step_attempts.create_index([("session_id", 1), ("created_at", 1)])
        db.user_accounts.create_index("email", unique=True)
        db.user_accounts.create_index("user_id", unique=True)
        db.app_sessions.create_index("token_hash", unique=True)
        db.app_sessions.create_index("expires_at", expireAfterSeconds=0)
        db.security_events.create_index([("created_at", -1)])
        return

    with conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            user_id TEXT PRIMARY KEY, name TEXT NOT NULL, goal TEXT NOT NULL,
            weekly_hours REAL NOT NULL, deadline_weeks INTEGER NOT NULL,
            preferred_formats TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS skill_state (
            user_id TEXT NOT NULL, skill TEXT NOT NULL, alpha REAL NOT NULL, beta REAL NOT NULL,
            evidence_count INTEGER NOT NULL, confidence REAL NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, skill), FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS resource_progress (
            user_id TEXT NOT NULL, resource_id TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'not_started',
            progress REAL NOT NULL DEFAULT 0, started_at TEXT, completed_at TEXT,
            PRIMARY KEY (user_id, resource_id), FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, kind TEXT NOT NULL,
            title TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, mode TEXT NOT NULL, target_skill TEXT,
            queue TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0, correct INTEGER NOT NULL DEFAULT 0,
            answered INTEGER NOT NULL DEFAULT 0, finished INTEGER NOT NULL DEFAULT 0,
            started_at TEXT NOT NULL, finished_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS session_answers (
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, question_id TEXT NOT NULL,
            selected INTEGER NOT NULL, is_correct INTEGER NOT NULL, created_at TEXT NOT NULL,
            UNIQUE(session_id, question_id),
            FOREIGN KEY (session_id) REFERENCES sessions(session_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS learning_models (
            user_id TEXT PRIMARY KEY, goal_title TEXT NOT NULL, goal_text TEXT NOT NULL, domain TEXT NOT NULL,
            model_json TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS generated_questions (
            question_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, skill TEXT NOT NULL, difficulty INTEGER NOT NULL,
            prompt TEXT NOT NULL, options TEXT NOT NULL, answer INTEGER NOT NULL, explanation TEXT NOT NULL,
            source TEXT NOT NULL, created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS ai_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, kind TEXT NOT NULL, provider TEXT,
            detail TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, resource_id TEXT NOT NULL,
            difficulty TEXT, useful INTEGER, created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS learner_context (
            user_id TEXT PRIMARY KEY, experience_level TEXT NOT NULL DEFAULT 'mixed', completed_courses TEXT NOT NULL DEFAULT '[]',
            learning_objectives TEXT NOT NULL DEFAULT '[]', preferred_session_minutes INTEGER NOT NULL DEFAULT 45,
            pace_preference TEXT NOT NULL DEFAULT 'steady', updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS career_profiles (
            user_id TEXT PRIMARY KEY, raw_statement TEXT NOT NULL DEFAULT '', claimed_skills TEXT NOT NULL DEFAULT '{}',
            interests TEXT NOT NULL DEFAULT '[]', work_preferences TEXT NOT NULL DEFAULT '[]', goals TEXT NOT NULL DEFAULT '[]',
            answers TEXT NOT NULL DEFAULT '{}', selected_role TEXT, shortlist TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS learning_content (
            user_id TEXT NOT NULL, resource_id TEXT NOT NULL, content_json TEXT NOT NULL DEFAULT '{}', provider TEXT,
            model TEXT, status TEXT NOT NULL DEFAULT 'pending', error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, resource_id), FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS learning_sessions (
            session_id TEXT PRIMARY KEY, user_id TEXT NOT NULL, resource_id TEXT NOT NULL, skill TEXT NOT NULL,
            phase TEXT NOT NULL DEFAULT 'understand', notes TEXT NOT NULL DEFAULT '', reflection TEXT NOT NULL DEFAULT '',
            completed_steps TEXT NOT NULL DEFAULT '[]', elapsed_seconds INTEGER NOT NULL DEFAULT 0, confidence_after INTEGER,
            status TEXT NOT NULL DEFAULT 'active', started_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT,
            FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS learning_step_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, step_id TEXT NOT NULL, response TEXT NOT NULL,
            score REAL NOT NULL, can_proceed INTEGER NOT NULL, feedback_json TEXT NOT NULL, provider TEXT, model TEXT,
            created_at TEXT NOT NULL, FOREIGN KEY (session_id) REFERENCES learning_sessions(session_id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS user_accounts (
            email TEXT PRIMARY KEY, user_id TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, salt TEXT NOT NULL,
            created_at TEXT NOT NULL, last_login_at TEXT
        );
        CREATE TABLE IF NOT EXISTS app_sessions (
            token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, csrf_hash TEXT NOT NULL, user_agent_hash TEXT,
            created_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, expires_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS security_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, user_id TEXT, detail TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """)
        career_cols = {r[1] for r in c.execute("PRAGMA table_info(career_profiles)").fetchall()}
        if "shortlist" not in career_cols:
            c.execute("ALTER TABLE career_profiles ADD COLUMN shortlist TEXT NOT NULL DEFAULT '[]'")
        c.executescript("""
        CREATE INDEX IF NOT EXISTS idx_activity_user_id ON activity(user_id, id DESC);
        CREATE INDEX IF NOT EXISTS idx_sessions_user_finished ON sessions(user_id, finished, finished_at DESC);
        CREATE INDEX IF NOT EXISTS idx_sessions_lookup ON sessions(user_id, mode, target_skill, finished, started_at DESC);
        CREATE INDEX IF NOT EXISTS idx_genq_user_skill ON generated_questions(user_id, skill, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_ai_events_user ON ai_events(user_id, id DESC);
        CREATE INDEX IF NOT EXISTS idx_feedback_user_id ON feedback(user_id, id DESC);
        CREATE INDEX IF NOT EXISTS idx_lsess_user_status ON learning_sessions(user_id, status, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_lsess_user_started ON learning_sessions(user_id, started_at DESC);
        CREATE UNIQUE INDEX IF NOT EXISTS idx_lsess_unique_active
            ON learning_sessions(user_id, resource_id) WHERE status='active';
        CREATE INDEX IF NOT EXISTS idx_lattempts_sess ON learning_step_attempts(session_id, step_id, id DESC);
        CREATE INDEX IF NOT EXISTS idx_app_sessions_user ON app_sessions(user_id);
        """)


def row_user(user_id: str):
    if using_mongo():
        return _clean(_mongo_database().users.find_one({"user_id": user_id}))
    with conn() as c:
        row = c.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["preferred_formats"] = json.loads(d["preferred_formats"])
    return d


def upsert_user(user_id: str, name: str, goal: str, weekly_hours: float, deadline_weeks: int, preferred_formats: list[str]):
    t = now_iso()
    if using_mongo():
        _mongo_database().users.update_one(
            {"user_id": user_id},
            {"$set": {"name": name, "goal": goal, "weekly_hours": float(weekly_hours), "deadline_weeks": int(deadline_weeks),
                      "preferred_formats": list(preferred_formats), "updated_at": t}, "$setOnInsert": {"created_at": t}}, upsert=True,
        )
        return
    with conn() as c:
        c.execute("""INSERT INTO users(user_id,name,goal,weekly_hours,deadline_weeks,preferred_formats,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET name=excluded.name,goal=excluded.goal,
        weekly_hours=excluded.weekly_hours,deadline_weeks=excluded.deadline_weeks,preferred_formats=excluded.preferred_formats,
        updated_at=excluded.updated_at""", (user_id, name, goal, weekly_hours, deadline_weeks, json.dumps(preferred_formats), t, t))


def list_states(user_id: str):
    if using_mongo():
        return {r["skill"]: _clean(r) for r in _mongo_database().skill_state.find({"user_id": user_id})}
    with conn() as c:
        rows = c.execute("SELECT * FROM skill_state WHERE user_id=?", (user_id,)).fetchall()
    return {r["skill"]: dict(r) for r in rows}


def save_state(user_id: str, skill: str, alpha: float, beta: float, evidence_count: int, confidence: float):
    doc = {"user_id": user_id, "skill": skill, "alpha": float(alpha), "beta": float(beta), "evidence_count": int(evidence_count),
           "confidence": float(confidence), "updated_at": now_iso()}
    if using_mongo():
        _mongo_database().skill_state.update_one({"user_id": user_id, "skill": skill}, {"$set": doc}, upsert=True)
        return
    with conn() as c:
        c.execute("""INSERT INTO skill_state(user_id,skill,alpha,beta,evidence_count,confidence,updated_at) VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(user_id,skill) DO UPDATE SET alpha=excluded.alpha,beta=excluded.beta,evidence_count=excluded.evidence_count,
        confidence=excluded.confidence,updated_at=excluded.updated_at""", tuple(doc[k] for k in ("user_id","skill","alpha","beta","evidence_count","confidence","updated_at")))


def apply_state_evidence(user_id: str, skill: str, score: float, weight: float, confidence_fn):
    """Atomically apply Bayesian skill evidence without full-table reads or lost updates."""
    t = now_iso()
    if using_mongo():
        col = _mongo_database().skill_state
        for _ in range(8):
            old = col.find_one({"user_id": user_id, "skill": skill})
            if old is None:
                a = 1.0 + score * weight
                b = 1.0 + (1.0 - score) * weight
                count = 1
                conf = confidence_fn(a, b, count)
                doc = {"user_id": user_id, "skill": skill, "alpha": float(a), "beta": float(b),
                       "evidence_count": count, "confidence": float(conf), "updated_at": t}
                try:
                    col.insert_one(doc)
                    return {"skill": skill, "mastery": round(a / (a + b), 4), "confidence": conf, "evidence_count": count}
                except Exception as e:
                    if e.__class__.__name__ == "DuplicateKeyError":
                        continue
                    raise
            old_count = int(old.get("evidence_count") or 0)
            a = float(old.get("alpha", 1.0)) + score * weight
            b = float(old.get("beta", 1.0)) + (1.0 - score) * weight
            count = old_count + 1
            conf = confidence_fn(a, b, count)
            res = col.update_one(
                {"user_id": user_id, "skill": skill, "evidence_count": old_count},
                {"$set": {"alpha": float(a), "beta": float(b), "evidence_count": count, "confidence": float(conf), "updated_at": t}},
            )
            if res.modified_count == 1:
                return {"skill": skill, "mastery": round(a / (a + b), 4), "confidence": conf, "evidence_count": count}
        raise RuntimeError("Concurrent evidence update contention; please retry.")

    with conn() as c:
        if not c.in_transaction:
            c.execute("BEGIN IMMEDIATE")
        row = c.execute("SELECT alpha, beta, evidence_count FROM skill_state WHERE user_id=? AND skill=?", (user_id, skill)).fetchone()
        a = float(row["alpha"]) if row else 1.0
        b = float(row["beta"]) if row else 1.0
        count = int(row["evidence_count"]) if row else 0
        a += score * weight
        b += (1.0 - score) * weight
        count += 1
        conf = confidence_fn(a, b, count)
        c.execute("""INSERT INTO skill_state(user_id,skill,alpha,beta,evidence_count,confidence,updated_at) VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(user_id,skill) DO UPDATE SET alpha=excluded.alpha,beta=excluded.beta,evidence_count=excluded.evidence_count,
        confidence=excluded.confidence,updated_at=excluded.updated_at""",
                  (user_id, skill, float(a), float(b), count, float(conf), t))
        return {"skill": skill, "mastery": round(a / (a + b), 4), "confidence": conf, "evidence_count": count}


def add_activity(user_id: str, kind: str, title: str, detail: str):
    doc = {"user_id": user_id, "kind": kind, "title": title, "detail": detail, "created_at": now_iso()}
    if using_mongo():
        _mongo_database().activity.insert_one(doc); return
    with conn() as c:
        c.execute("INSERT INTO activity(user_id,kind,title,detail,created_at) VALUES(?,?,?,?,?)", tuple(doc.values()))


def get_activity(user_id: str, limit: int = 20):
    limit = max(1, min(100, int(limit)))
    if using_mongo():
        return [_clean(x) for x in _mongo_database().activity.find({"user_id": user_id}).sort("created_at", -1).limit(limit)]
    with conn() as c:
        rows = c.execute("SELECT * FROM activity WHERE user_id=? ORDER BY id DESC LIMIT ?", (user_id, limit)).fetchall()
    return [dict(r) for r in rows]


def progress_map(user_id: str):
    if using_mongo():
        return {r["resource_id"]: _clean(r) for r in _mongo_database().resource_progress.find({"user_id": user_id})}
    with conn() as c:
        rows = c.execute("SELECT * FROM resource_progress WHERE user_id=?", (user_id,)).fetchall()
    return {r["resource_id"]: dict(r) for r in rows}


def set_resource_progress(user_id: str, resource_id: str, status: str, progress: float) -> tuple[bool, bool]:
    """Upsert resource progress atomically. Returns (existed_before, transitioned_to_completed)."""
    t = now_iso()
    progress = max(0.0, min(1.0, float(progress)))
    if using_mongo():
        col = _mongo_database().resource_progress
        for _ in range(6):
            old = col.find_one({"user_id": user_id, "resource_id": resource_id})
            if old is None:
                doc = {"user_id": user_id, "resource_id": resource_id, "status": status, "progress": progress,
                       "started_at": t if progress > 0 else None, "completed_at": t if status == "completed" else None}
                try:
                    col.insert_one(doc)
                    return False, status == "completed"
                except Exception as e:
                    if e.__class__.__name__ == "DuplicateKeyError":
                        continue
                    raise
            old_status = old.get("status")
            started = old.get("started_at") or (t if progress > 0 else None)
            completed = t if status == "completed" else old.get("completed_at")
            res = col.update_one(
                {"user_id": user_id, "resource_id": resource_id, "status": old_status},
                {"$set": {"status": status, "progress": progress, "started_at": started, "completed_at": completed}},
            )
            if res.matched_count == 1:
                return True, (status == "completed" and old_status != "completed")
        raise RuntimeError("Concurrent resource progress update contention; please retry.")
    with conn() as c:
        if not c.in_transaction:
            c.execute("BEGIN IMMEDIATE")
        old = c.execute("SELECT status, started_at, completed_at FROM resource_progress WHERE user_id=? AND resource_id=?", (user_id, resource_id)).fetchone()
        existed = old is not None
        old_status = old["status"] if old else None
        started = old["started_at"] if old and old["started_at"] else (t if progress > 0 else None)
        completed = t if status == "completed" else (old["completed_at"] if old else None)
        c.execute("""INSERT INTO resource_progress(user_id,resource_id,status,progress,started_at,completed_at) VALUES(?,?,?,?,?,?)
        ON CONFLICT(user_id,resource_id) DO UPDATE SET status=excluded.status,progress=excluded.progress,
        started_at=COALESCE(resource_progress.started_at,excluded.started_at),completed_at=excluded.completed_at""",
                  (user_id, resource_id, status, progress, started, completed))
        return existed, (status == "completed" and old_status != "completed")


def clear_user(user_id: str):
    if using_mongo():
        db = _mongo_database()
        # Explicit cascade; MongoDB has no foreign-key cascade.
        session_ids = [x["session_id"] for x in db.learning_sessions.find({"user_id": user_id}, {"session_id": 1, "_id": 0})]
        assess_ids = [x["session_id"] for x in db.sessions.find({"user_id": user_id}, {"session_id": 1, "_id": 0})]
        if session_ids: db.learning_step_attempts.delete_many({"session_id": {"$in": session_ids}})
        if assess_ids: db.session_answers.delete_many({"session_id": {"$in": assess_ids}})
        for name in ("users","skill_state","resource_progress","activity","sessions","learning_models","generated_questions","ai_events","feedback",
                     "learner_context","career_profiles","learning_content","learning_sessions"):
            db[name].delete_many({"user_id": user_id})
        return
    with conn() as c:
        assessment_ids=[r[0] for r in c.execute("SELECT session_id FROM sessions WHERE user_id=?",(user_id,)).fetchall()]
        learning_ids=[r[0] for r in c.execute("SELECT session_id FROM learning_sessions WHERE user_id=?",(user_id,)).fetchall()]
        if assessment_ids:
            c.executemany("DELETE FROM session_answers WHERE session_id=?",[(x,) for x in assessment_ids])
        if learning_ids:
            c.executemany("DELETE FROM learning_step_attempts WHERE session_id=?",[(x,) for x in learning_ids])
        c.execute("DELETE FROM skill_state WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM resource_progress WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM activity WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM sessions WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM learning_models WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM generated_questions WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM ai_events WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM feedback WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM learner_context WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM career_profiles WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM learning_content WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM learning_sessions WHERE user_id=?",(user_id,))
        c.execute("DELETE FROM users WHERE user_id=?", (user_id,))


def save_learning_model(user_id: str, goal_title: str, goal_text: str, domain: str, model: dict, source: str):
    t = now_iso()
    if using_mongo():
        _mongo_database().learning_models.update_one({"user_id": user_id}, {"$set": {"goal_title": goal_title, "goal_text": goal_text,
            "domain": domain, "model": model, "source": source, "updated_at": t}, "$setOnInsert": {"user_id": user_id, "created_at": t}}, upsert=True); return
    with conn() as c:
        c.execute("""INSERT INTO learning_models(user_id,goal_title,goal_text,domain,model_json,source,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET goal_title=excluded.goal_title,goal_text=excluded.goal_text,domain=excluded.domain,
        model_json=excluded.model_json,source=excluded.source,updated_at=excluded.updated_at""", (user_id,goal_title,goal_text,domain,json.dumps(model),source,t,t))


def get_learning_model(user_id: str):
    if using_mongo():
        return _clean(_mongo_database().learning_models.find_one({"user_id": user_id}))
    with conn() as c:
        r = c.execute("SELECT * FROM learning_models WHERE user_id=?", (user_id,)).fetchone()
    if not r: return None
    d = dict(r); d["model"] = json.loads(d.pop("model_json")); return d


def save_generated_questions(user_id: str, skill: str, questions: list[dict], source: str = "ai"):
    import uuid
    ids=[]; t=now_iso()
    if using_mongo():
        docs=[]
        for q in questions:
            qid="aiq_"+uuid.uuid4().hex[:14]; ids.append(qid)
            docs.append({"question_id":qid,"user_id":user_id,"skill":skill,"difficulty":int(q["difficulty"]),"prompt":q["prompt"],
                         "options":list(q["options"]),"answer":int(q["answer"]),"explanation":q["explanation"],"source":source,"created_at":t})
        if docs: _mongo_database().generated_questions.insert_many(docs)
        return ids
    with conn() as c:
        for q in questions:
            qid="aiq_"+uuid.uuid4().hex[:14]; ids.append(qid)
            c.execute("INSERT INTO generated_questions(question_id,user_id,skill,difficulty,prompt,options,answer,explanation,source,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (qid,user_id,skill,int(q["difficulty"]),q["prompt"],json.dumps(q["options"]),int(q["answer"]),q["explanation"],source,t))
    return ids


def _question_out(doc: dict | None):
    d=_clean(doc)
    if not d:return None
    if isinstance(d.get("options"), str): d["options"]=json.loads(d["options"])
    d["id"]=d.pop("question_id")
    return d


def get_generated_question(question_id: str):
    if using_mongo(): return _question_out(_mongo_database().generated_questions.find_one({"question_id": question_id}))
    with conn() as c:r=c.execute("SELECT * FROM generated_questions WHERE question_id=?",(question_id,)).fetchone()
    return _question_out(dict(r) if r else None)


def list_generated_questions(user_id: str, skill: str|None=None):
    if using_mongo():
        q={"user_id":user_id};
        if skill:q["skill"]=skill
        return [_question_out(x) for x in _mongo_database().generated_questions.find(q).sort("created_at",-1)]
    with conn() as c:
        rows=c.execute("SELECT * FROM generated_questions WHERE user_id=?"+(" AND skill=?" if skill else "")+" ORDER BY created_at DESC", (user_id,skill) if skill else (user_id,)).fetchall()
    return [_question_out(dict(r)) for r in rows]


def add_ai_event(user_id: str|None, kind: str, provider: str|None, detail: str):
    doc={"user_id":user_id,"kind":kind,"provider":provider,"detail":detail,"created_at":now_iso()}
    if using_mongo():_mongo_database().ai_events.insert_one(doc);return
    with conn() as c:c.execute("INSERT INTO ai_events(user_id,kind,provider,detail,created_at) VALUES(?,?,?,?,?)",tuple(doc.values()))


def save_learning_interests(user_id: str, interests: list[str]):
    current=get_learning_model(user_id)
    if not current:return
    model=current["model"];model["interests"]=[str(x).strip() for x in interests if str(x).strip()][:12]
    save_learning_model(user_id,current["goal_title"],current["goal_text"],current["domain"],model,current["source"])


def create_learning_session(session_id: str, user_id: str, resource_id: str, skill: str):
    t=now_iso()
    if using_mongo():
        col=_mongo_database().learning_sessions
        old=col.find_one({"user_id":user_id,"resource_id":resource_id,"status":"active"},sort=[("started_at",-1)])
        if old:return _clean(old)
        doc={"session_id":session_id,"user_id":user_id,"resource_id":resource_id,"skill":skill,"phase":"understand","notes":"",
             "reflection":"","completed_steps":[],"elapsed_seconds":0,"confidence_after":None,"status":"active","started_at":t,"updated_at":t,"completed_at":None}
        try: col.insert_one(doc)
        except Exception:
            old=col.find_one({"user_id":user_id,"resource_id":resource_id,"status":"active"},sort=[("started_at",-1)])
            if old:return _clean(old)
            raise
        return _clean(doc)
    with conn() as c:
        old=c.execute("SELECT * FROM learning_sessions WHERE user_id=? AND resource_id=? AND status='active' ORDER BY started_at DESC LIMIT 1",(user_id,resource_id)).fetchone()
        if old:return _learning_session_out(dict(old))
        try:
            c.execute("""INSERT INTO learning_sessions(session_id,user_id,resource_id,skill,phase,notes,reflection,completed_steps,elapsed_seconds,status,started_at,updated_at)
                         VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",(session_id,user_id,resource_id,skill,"understand","","","[]",0,"active",t,t))
        except sqlite3.IntegrityError:
            old=c.execute("SELECT * FROM learning_sessions WHERE user_id=? AND resource_id=? AND status='active' ORDER BY started_at DESC LIMIT 1",(user_id,resource_id)).fetchone()
            if old:return _learning_session_out(dict(old))
            raise
    return get_learning_session(session_id)


def _learning_session_out(d: dict | None):
    d=_clean(d)
    if not d:return None
    if isinstance(d.get("completed_steps"),str):
        try:d["completed_steps"]=json.loads(d.get("completed_steps") or "[]")
        except Exception:d["completed_steps"]=[]
    return d


def get_learning_session(session_id: str):
    if using_mongo():return _learning_session_out(_mongo_database().learning_sessions.find_one({"session_id":session_id}))
    with conn() as c:r=c.execute("SELECT * FROM learning_sessions WHERE session_id=?",(session_id,)).fetchone()
    return _learning_session_out(dict(r) if r else None)


def active_learning_session(user_id: str):
    if using_mongo():return _learning_session_out(_mongo_database().learning_sessions.find_one({"user_id":user_id,"status":"active"},sort=[("updated_at",-1)]))
    with conn() as c:r=c.execute("SELECT * FROM learning_sessions WHERE user_id=? AND status='active' ORDER BY updated_at DESC LIMIT 1",(user_id,)).fetchone()
    return _learning_session_out(dict(r) if r else None)


def update_learning_session(session_id: str, *, notes=None, reflection=None, phase=None, elapsed_seconds=None, completed_steps=None):
    """Partial update touching only supplied columns so concurrent autosaves never clobber phase/steps."""
    fields: dict[str, Any] = {"updated_at": now_iso()}
    for col, val in (("notes", notes), ("reflection", reflection), ("phase", phase)):
        if val is not None:
            fields[col] = val
    if elapsed_seconds is not None:
        fields["elapsed_seconds"] = int(elapsed_seconds)
    if completed_steps is not None:
        fields["completed_steps"] = list(completed_steps)
    if using_mongo():
        _mongo_database().learning_sessions.update_one({"session_id": session_id}, {"$set": fields})
    else:
        sql_fields = {k: (json.dumps(v) if k == "completed_steps" else v) for k, v in fields.items()}
        cols = ", ".join(f"{k}=?" for k in sql_fields)
        with conn() as c:
            c.execute(f"UPDATE learning_sessions SET {cols} WHERE session_id=?", (*sql_fields.values(), session_id))
    return get_learning_session(session_id)


def complete_learning_session_once(session_id: str, confidence_after=None, reflection=None) -> tuple[dict | None, bool]:
    """Atomically mark a learning session completed. Returns (session_doc, transitioned)."""
    t = now_iso()
    fields: dict[str, Any] = {"status": "completed", "confidence_after": confidence_after, "completed_at": t, "updated_at": t}
    if reflection is not None:
        fields["reflection"] = reflection
    if using_mongo():
        res = _mongo_database().learning_sessions.update_one(
            {"session_id": session_id, "status": {"$ne": "completed"}}, {"$set": fields}
        )
        return get_learning_session(session_id), res.modified_count == 1
    cols = ", ".join(f"{k}=?" for k in fields)
    with conn() as c:
        cur = c.execute(f"UPDATE learning_sessions SET {cols} WHERE session_id=? AND status!='completed'", (*fields.values(), session_id))
    return get_learning_session(session_id), cur.rowcount == 1


def complete_learning_session(session_id: str, confidence_after=None, reflection=None):
    done, _ = complete_learning_session_once(session_id, confidence_after, reflection)
    return done


def learning_session_stats(user_id: str):
    if using_mongo():rows=[_learning_session_out(x) for x in _mongo_database().learning_sessions.find({"user_id":user_id}).sort("started_at",-1)]
    else:
        with conn() as c:r=c.execute("SELECT * FROM learning_sessions WHERE user_id=? ORDER BY started_at DESC",(user_id,)).fetchall()
        rows=[_learning_session_out(dict(x)) for x in r]
    total=sum(int(r.get("elapsed_seconds") or 0) for r in rows);completed=sum(1 for r in rows if r.get("status")=="completed");active=sum(1 for r in rows if r.get("status")=="active")
    return {"total_focus_seconds":total,"completed_sessions":completed,"active_sessions":active,"recent":rows[:8]}


def set_learning_content_state(user_id: str, resource_id: str, *, status: str, content: dict|None=None, provider: str|None=None, model: str|None=None, error: str|None=None, preserve_ready_content: bool=False):
    t=now_iso()
    if using_mongo():
        col=_mongo_database().learning_content
        if preserve_ready_content and status in {"pending","error"} and content is None:
            existing=col.find_one({"user_id":user_id,"resource_id":resource_id},{"status":1,"_id":0})
            if existing and existing.get("status")=="ready":
                col.update_one({"user_id":user_id,"resource_id":resource_id},{"$set":{"error":error,"updated_at":t}})
                return
        col.update_one({"user_id":user_id,"resource_id":resource_id},{"$set":{"content":content or {},"provider":provider,"model":model,
            "status":status,"error":error,"updated_at":t},"$setOnInsert":{"user_id":user_id,"resource_id":resource_id,"created_at":t}},upsert=True);return
    with conn() as c:
        if preserve_ready_content and status in {"pending","error"} and content is None:
            c.execute("""INSERT INTO learning_content(user_id,resource_id,content_json,provider,model,status,error,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(user_id,resource_id) DO UPDATE SET
                    content_json=CASE WHEN learning_content.status='ready' THEN learning_content.content_json ELSE excluded.content_json END,
                    provider=CASE WHEN learning_content.status='ready' THEN learning_content.provider ELSE excluded.provider END,
                    model=CASE WHEN learning_content.status='ready' THEN learning_content.model ELSE excluded.model END,
                    status=CASE WHEN learning_content.status='ready' THEN learning_content.status ELSE excluded.status END,
                    error=excluded.error,updated_at=excluded.updated_at""",
                (user_id,resource_id,"{}",provider,model,status,error,t,t))
            return
        c.execute("""INSERT INTO learning_content(user_id,resource_id,content_json,provider,model,status,error,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)
            ON CONFLICT(user_id,resource_id) DO UPDATE SET content_json=excluded.content_json,provider=excluded.provider,model=excluded.model,status=excluded.status,error=excluded.error,updated_at=excluded.updated_at""",
            (user_id,resource_id,json.dumps(content or {},ensure_ascii=False),provider,model,status,error,t,t))


def get_learning_content(user_id: str, resource_id: str):
    if using_mongo():return _clean(_mongo_database().learning_content.find_one({"user_id":user_id,"resource_id":resource_id}))
    with conn() as c:r=c.execute("SELECT * FROM learning_content WHERE user_id=? AND resource_id=?",(user_id,resource_id)).fetchone()
    if not r:return None
    d=dict(r)
    try:d["content"]=json.loads(d.get("content_json") or "{}")
    except Exception:d["content"]={}
    d.pop("content_json",None);return d


def save_learning_attempt(session_id: str, step_id: str, response: str, score: float, can_proceed: bool, feedback: dict, provider: str|None=None, model: str|None=None):
    doc={"session_id":session_id,"step_id":step_id,"response":response,"score":float(score),"can_proceed":bool(can_proceed),"feedback":feedback,
         "provider":provider,"model":model,"created_at":now_iso()}
    if using_mongo():_mongo_database().learning_step_attempts.insert_one(doc);return latest_learning_attempt(session_id,step_id)
    with conn() as c:c.execute("""INSERT INTO learning_step_attempts(session_id,step_id,response,score,can_proceed,feedback_json,provider,model,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
        (session_id,step_id,response,float(score),int(bool(can_proceed)),json.dumps(feedback,ensure_ascii=False),provider,model,doc["created_at"]))
    return latest_learning_attempt(session_id,step_id)


def _attempt_out(doc: dict|None):
    d=_clean(doc)
    if not d:return None
    if "feedback_json" in d:
        try:d["feedback"]=json.loads(d.get("feedback_json") or "{}")
        except Exception:d["feedback"]={}
        d.pop("feedback_json",None)
    d["can_proceed"]=bool(d.get("can_proceed"));return d


def latest_learning_attempt(session_id: str, step_id: str):
    if using_mongo():return _attempt_out(_mongo_database().learning_step_attempts.find_one({"session_id":session_id,"step_id":step_id},sort=[("created_at",-1)]))
    with conn() as c:r=c.execute("SELECT * FROM learning_step_attempts WHERE session_id=? AND step_id=? ORDER BY id DESC LIMIT 1",(session_id,step_id)).fetchone()
    return _attempt_out(dict(r) if r else None)


def learning_attempt_summary(session_id: str):
    if using_mongo():rows=[_attempt_out(x) for x in _mongo_database().learning_step_attempts.find({"session_id":session_id}).sort("created_at",1)]
    else:
        with conn() as c:r=c.execute("SELECT * FROM learning_step_attempts WHERE session_id=? ORDER BY id",(session_id,)).fetchall()
        rows=[_attempt_out(dict(x)) for x in r]
    latest={};counts={}
    for d in rows:latest[d["step_id"]]=d;counts[d["step_id"]]=counts.get(d["step_id"],0)+1
    return {"latest":latest,"attempt_counts":counts,"passed_steps":[k for k,v in latest.items() if v.get("can_proceed")]}


def save_learner_context(user_id: str, *, experience_level: str="mixed", completed_courses: list[str]|None=None, learning_objectives: list[str]|None=None, preferred_session_minutes: int=45, pace_preference: str="steady"):
    level=experience_level if experience_level in {"beginner","intermediate","advanced","mixed"} else "mixed";pace=pace_preference if pace_preference in {"steady","accelerated","deep"} else "steady";minutes=max(15,min(180,int(preferred_session_minutes or 45)))
    doc={"experience_level":level,"completed_courses":list(completed_courses or [])[:30],"learning_objectives":list(learning_objectives or [])[:20],"preferred_session_minutes":minutes,"pace_preference":pace,"updated_at":now_iso()}
    if using_mongo():_mongo_database().learner_context.update_one({"user_id":user_id},{"$set":doc,"$setOnInsert":{"user_id":user_id}},upsert=True);return
    with conn() as c:c.execute("""INSERT INTO learner_context(user_id,experience_level,completed_courses,learning_objectives,preferred_session_minutes,pace_preference,updated_at) VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET experience_level=excluded.experience_level,completed_courses=excluded.completed_courses,learning_objectives=excluded.learning_objectives,
        preferred_session_minutes=excluded.preferred_session_minutes,pace_preference=excluded.pace_preference,updated_at=excluded.updated_at""",
        (user_id,level,json.dumps(doc["completed_courses"]),json.dumps(doc["learning_objectives"]),minutes,pace,doc["updated_at"]))


def get_learner_context(user_id: str):
    default={"experience_level":"mixed","completed_courses":[],"learning_objectives":[],"preferred_session_minutes":45,"pace_preference":"steady"}
    if using_mongo():return _clean(_mongo_database().learner_context.find_one({"user_id":user_id})) or default
    with conn() as c:r=c.execute("SELECT * FROM learner_context WHERE user_id=?",(user_id,)).fetchone()
    if not r:return default
    d=dict(r)
    for k in ("completed_courses","learning_objectives"):
        try:d[k]=json.loads(d.get(k) or "[]")
        except Exception:d[k]=[]
    return d


def save_feedback(user_id: str, resource_id: str, difficulty: str|None, useful: bool|None):
    doc={"user_id":user_id,"resource_id":resource_id,"difficulty":difficulty,"useful":None if useful is None else bool(useful),"created_at":now_iso()}
    if using_mongo():_mongo_database().feedback.insert_one(doc);return
    with conn() as c:c.execute("INSERT INTO feedback(user_id,resource_id,difficulty,useful,created_at) VALUES(?,?,?,?,?)",(user_id,resource_id,difficulty,None if useful is None else int(useful),doc["created_at"]))


def feedback_rows(user_id: str):
    if using_mongo():return [_clean(x) for x in _mongo_database().feedback.find({"user_id":user_id}).sort("created_at",-1)]
    with conn() as c:rows=c.execute("SELECT * FROM feedback WHERE user_id=? ORDER BY id DESC",(user_id,)).fetchall()
    return [dict(r) for r in rows]


def save_career_profile(user_id:str, *, raw_statement:str="", claimed_skills:dict|None=None, interests:list|None=None, work_preferences:list|None=None, goals:list|None=None, answers:dict|None=None, selected_role:str|None=None, shortlist:list|None=None):
    t=now_iso();doc={"raw_statement":raw_statement,"claimed_skills":claimed_skills or {},"interests":interests or [],"work_preferences":work_preferences or [],"goals":goals or [],"answers":answers or {},"selected_role":selected_role,"shortlist":shortlist or [],"updated_at":t}
    if using_mongo():_mongo_database().career_profiles.update_one({"user_id":user_id},{"$set":doc,"$setOnInsert":{"user_id":user_id,"created_at":t}},upsert=True);return
    with conn() as c:c.execute("""INSERT INTO career_profiles(user_id,raw_statement,claimed_skills,interests,work_preferences,goals,answers,selected_role,shortlist,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET raw_statement=excluded.raw_statement,claimed_skills=excluded.claimed_skills,interests=excluded.interests,
        work_preferences=excluded.work_preferences,goals=excluded.goals,answers=excluded.answers,selected_role=excluded.selected_role,shortlist=excluded.shortlist,updated_at=excluded.updated_at""",
        (user_id,raw_statement,json.dumps(doc["claimed_skills"]),json.dumps(doc["interests"]),json.dumps(doc["work_preferences"]),json.dumps(doc["goals"]),json.dumps(doc["answers"]),selected_role,json.dumps(doc["shortlist"]),t,t))


def get_career_profile(user_id:str):
    if using_mongo():return _clean(_mongo_database().career_profiles.find_one({"user_id":user_id}))
    with conn() as c:r=c.execute("SELECT * FROM career_profiles WHERE user_id=?",(user_id,)).fetchone()
    if not r:return None
    d=dict(r)
    for k in ("claimed_skills","interests","work_preferences","goals","answers","shortlist"):
        d[k]=json.loads(d.get(k) or ("{}" if k in ("claimed_skills","answers") else "[]"))
    return d


# ---------- assessment persistence (backend-neutral) ----------
def find_open_session(user_id: str, mode: str, target_skill: str|None):
    if using_mongo():
        return _session_out(_mongo_database().sessions.find_one({"user_id":user_id,"mode":mode,"target_skill":target_skill,"finished":False},sort=[("started_at",-1)]))
    with conn() as c:
        if target_skill is None:r=c.execute("SELECT * FROM sessions WHERE user_id=? AND mode=? AND target_skill IS NULL AND finished=0 ORDER BY started_at DESC LIMIT 1",(user_id,mode)).fetchone()
        else:r=c.execute("SELECT * FROM sessions WHERE user_id=? AND mode=? AND target_skill=? AND finished=0 ORDER BY started_at DESC LIMIT 1",(user_id,mode,target_skill)).fetchone()
    return _session_out(dict(r) if r else None)


def _session_out(doc: dict|None):
    d=_clean(doc)
    if not d:return None
    if isinstance(d.get("queue"),str):d["queue"]=json.loads(d["queue"])
    d["finished"]=bool(d.get("finished"));return d


def create_assessment_session(session_id: str, user_id: str, mode: str, target_skill: str|None, queue: list[str]):
    doc={"session_id":session_id,"user_id":user_id,"mode":mode,"target_skill":target_skill,"queue":list(queue),"position":0,"correct":0,"answered":0,"finished":False,"started_at":now_iso(),"finished_at":None}
    if using_mongo():_mongo_database().sessions.insert_one(doc);return _clean(doc)
    with conn() as c:c.execute("INSERT INTO sessions(session_id,user_id,mode,target_skill,queue,started_at) VALUES(?,?,?,?,?,?)",(session_id,user_id,mode,target_skill,json.dumps(queue),doc["started_at"]))
    return get_assessment_session(session_id)


def get_assessment_session(session_id: str):
    if using_mongo():return _session_out(_mongo_database().sessions.find_one({"session_id":session_id}))
    with conn() as c:r=c.execute("SELECT * FROM sessions WHERE session_id=?",(session_id,)).fetchone()
    return _session_out(dict(r) if r else None)


def advance_session_answer(session_id: str, expected_position: int, question_id: str, selected: int, is_correct: bool) -> bool:
    """Atomically advance exactly one question. Prevents duplicate-click/double-submit races."""
    t=now_iso()
    if using_mongo():
        db=_mongo_database()
        # Claim answer uniqueness BEFORE mutating session counters, matching SQLite semantics.
        try:
            db.session_answers.insert_one({"session_id":session_id,"question_id":question_id,"selected":int(selected),"is_correct":bool(is_correct),"created_at":t})
        except Exception as e:
            if e.__class__.__name__ == "DuplicateKeyError":
                return False
            raise
        updated=db.sessions.find_one_and_update({"session_id":session_id,"position":int(expected_position),"finished":False},
            {"$inc":{"position":1,"answered":1,"correct":int(bool(is_correct))}})
        if not updated:
            db.session_answers.delete_one({"session_id":session_id,"question_id":question_id})
            return False
        return True
    with conn() as c:
        # Claim the answer first via the UNIQUE(session_id, question_id) constraint.
        # If a duplicate click arrives, no session counters are changed.
        try:
            c.execute("INSERT INTO session_answers(session_id,question_id,selected,is_correct,created_at) VALUES(?,?,?,?,?)",
                      (session_id,question_id,int(selected),int(bool(is_correct)),t))
        except sqlite3.IntegrityError:
            return False
        cur=c.execute("UPDATE sessions SET position=position+1,answered=answered+1,correct=correct+? WHERE session_id=? AND position=? AND finished=0",
                      (int(bool(is_correct)),session_id,int(expected_position)))
        if cur.rowcount!=1:
            c.execute("DELETE FROM session_answers WHERE session_id=? AND question_id=?",(session_id,question_id))
            return False
    return True


def finish_assessment_session(session_id: str):
    current=get_assessment_session(session_id)
    if not current:return None
    if not current.get("finished"):
        t=now_iso()
        if using_mongo():_mongo_database().sessions.update_one({"session_id":session_id,"finished":False},{"$set":{"finished":True,"finished_at":t}})
        else:
            with conn() as c:c.execute("UPDATE sessions SET finished=1,finished_at=? WHERE session_id=? AND finished=0",(t,session_id))
    return get_assessment_session(session_id)


def list_finished_sessions(user_id: str, limit: int=20, ascending: bool=False):
    limit=max(1,min(100,int(limit)))
    if using_mongo():return [_session_out(x) for x in _mongo_database().sessions.find({"user_id":user_id,"finished":True}).sort("finished_at",1 if ascending else -1).limit(limit)]
    with conn() as c:rows=c.execute(f"SELECT * FROM sessions WHERE user_id=? AND finished=1 ORDER BY finished_at {'ASC' if ascending else 'DESC'} LIMIT ?",(user_id,limit)).fetchall()
    return [_session_out(dict(r)) for r in rows]


# ---------- secure browser sessions ----------
def create_app_session(user_id: str, token_hash: str, csrf_hash: str, expires_at: datetime, user_agent_hash: str|None=None):
    t=now_iso()
    doc={"token_hash":token_hash,"user_id":user_id,"csrf_hash":csrf_hash,"user_agent_hash":user_agent_hash,"created_at":t,"last_seen_at":t,"expires_at":expires_at}
    if using_mongo():_mongo_database().app_sessions.insert_one(doc);return
    with conn() as c:c.execute("INSERT OR REPLACE INTO app_sessions(token_hash,user_id,csrf_hash,user_agent_hash,created_at,last_seen_at,expires_at) VALUES(?,?,?,?,?,?,?)",
        (token_hash,user_id,csrf_hash,user_agent_hash,t,t,expires_at.astimezone(timezone.utc).isoformat()))


def get_app_session(token_hash: str):
    now=datetime.now(timezone.utc)
    if using_mongo():
        d=_mongo_database().app_sessions.find_one({"token_hash":token_hash,"expires_at":{"$gt":now}})
        return _clean(d)
    with conn() as c:r=c.execute("SELECT * FROM app_sessions WHERE token_hash=?",(token_hash,)).fetchone()
    if not r:return None
    d=dict(r)
    try:
        if datetime.fromisoformat(d["expires_at"])<=now:return None
    except Exception:return None
    return d


def touch_app_session(token_hash: str):
    t=now_iso()
    if using_mongo():_mongo_database().app_sessions.update_one({"token_hash":token_hash},{"$set":{"last_seen_at":t}});return
    with conn() as c:c.execute("UPDATE app_sessions SET last_seen_at=? WHERE token_hash=?",(t,token_hash))


def delete_app_session(token_hash: str):
    if using_mongo():_mongo_database().app_sessions.delete_one({"token_hash":token_hash});return
    with conn() as c:c.execute("DELETE FROM app_sessions WHERE token_hash=?",(token_hash,))


def add_security_event(kind: str, user_id: str|None, detail: str):
    doc={"kind":kind,"user_id":user_id,"detail":detail[:500],"created_at":now_iso()}
    if using_mongo():_mongo_database().security_events.insert_one(doc);return
    with conn() as c:c.execute("INSERT INTO security_events(kind,user_id,detail,created_at) VALUES(?,?,?,?)",(kind,user_id,doc["detail"],doc["created_at"]))

def update_app_session_csrf(token_hash: str, csrf_hash: str):
    if using_mongo():
        _mongo_database().app_sessions.update_one({"token_hash": token_hash}, {"$set": {"csrf_hash": csrf_hash, "last_seen_at": now_iso()}})
        return
    with conn() as c:
        c.execute("UPDATE app_sessions SET csrf_hash=?,last_seen_at=? WHERE token_hash=?", (csrf_hash, now_iso(), token_hash))


# ---------- deployable user accounts ----------
def create_user_account(user_id: str, email: str, password_hash: str, salt: str) -> bool:
    email=(email or '').strip().lower()
    t=now_iso()
    if using_mongo():
        try:
            _mongo_database().user_accounts.insert_one({"email":email,"user_id":user_id,"password_hash":password_hash,"salt":salt,"created_at":t,"last_login_at":None})
            return True
        except Exception as e:
            if e.__class__.__name__ == 'DuplicateKeyError':
                return False
            raise
    try:
        with conn() as c:
            c.execute("INSERT INTO user_accounts(email,user_id,password_hash,salt,created_at,last_login_at) VALUES(?,?,?,?,?,NULL)",(email,user_id,password_hash,salt,t))
        return True
    except sqlite3.IntegrityError:
        return False

def get_user_account_by_email(email: str):
    email=(email or '').strip().lower()
    if using_mongo():
        return _clean(_mongo_database().user_accounts.find_one({"email":email}))
    with conn() as c:
        r=c.execute("SELECT * FROM user_accounts WHERE email=?",(email,)).fetchone()
    return dict(r) if r else None

def get_user_account_by_user_id(user_id: str):
    if using_mongo():
        return _clean(_mongo_database().user_accounts.find_one({"user_id":user_id}))
    with conn() as c:
        r=c.execute("SELECT * FROM user_accounts WHERE user_id=?",(user_id,)).fetchone()
    return dict(r) if r else None

def touch_user_account_login(user_id: str):
    t=now_iso()
    if using_mongo():
        _mongo_database().user_accounts.update_one({"user_id":user_id},{"$set":{"last_login_at":t}}); return
    with conn() as c:
        c.execute("UPDATE user_accounts SET last_login_at=? WHERE user_id=?",(t,user_id))

def delete_user_sessions(user_id: str):
    if using_mongo():
        _mongo_database().app_sessions.delete_many({"user_id":user_id}); return
    with conn() as c:
        c.execute("DELETE FROM app_sessions WHERE user_id=?",(user_id,))
