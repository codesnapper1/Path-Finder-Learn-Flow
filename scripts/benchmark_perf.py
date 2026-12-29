#!/usr/bin/env python3
"""End-to-end FastAPI TestClient latency & SQLite query-count benchmark.

Uses an isolated temporary SQLite database and never modifies data/pathfinder.db.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from app import db, engine, main, ml_models, security  # noqa: E402


def main_bench() -> None:
    tmpdir = Path(tempfile.mkdtemp(prefix="pf_bench_"))
    db.close_db()
    db.DB_PATH = tmpdir / "bench.db"
    db.init_db()
    security._RATE_BUCKETS.clear()

    orig_connect = sqlite3.connect
    stmts: list[str] = []
    conns = 0

    class CountingConn(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            stmts.append(" ".join(str(sql).strip().split())[:60])
            return super().execute(sql, *args, **kwargs)

    def wrap_connect(*args, **kwargs):
        nonlocal conns
        conns += 1
        kwargs.setdefault("factory", CountingConn)
        return orig_connect(*args, **kwargs)

    sqlite3.connect = wrap_connect
    try:
        client = TestClient(main.app)
        boot = client.post("/api/session/bootstrap", json={}).json()
        uid, csrf = boot["user_id"], boot["csrf_token"]
        hdrs = {"X-PathFinder-CSRF": csrf}
        db.upsert_user(uid, "Bench", "ml_engineer", 7.0, 18, ["interactive", "project"])
        for s, v in {"Programming Fundamentals": 0.9, "Python": 0.88, "NumPy": 0.82, "Pandas": 0.82}.items():
            engine.seed_claim(uid, s, v)
            for _ in range(3):
                engine.apply_evidence(uid, s, 1.0, 1.5)
        db.save_career_profile(
            uid,
            raw_statement="I like data, AI, and building technical systems with Python and Pandas.",
            claimed_skills={"Python": 0.88, "Pandas": 0.82},
            interests=["ai", "data", "automation"],
            work_preferences=["building", "systems"],
            goals=["technical_depth"],
        )
        for i in range(5):
            sid = f"ls_b_{i}"
            db.create_learning_session(sid, uid, f"res-{i}", "Statistics")
            db.update_learning_session(sid, elapsed_seconds=1800)
            db.complete_learning_session(sid, confidence_after=4, reflection="ok")

        rm = ml_models.readiness_model()
        sample_feats = {k: 1.0 for k in rm["features"]} if rm else {}

        endpoints = [
            ("GET /api/workspace/{u}?section=today", lambda: client.get(f"/api/workspace/{uid}?section=today")),
            ("GET /api/workspace/{u}?section=path", lambda: client.get(f"/api/workspace/{uid}?section=path")),
            ("GET /api/workspace/{u}?section=learn", lambda: client.get(f"/api/workspace/{uid}?section=learn")),
            ("GET /api/dashboard/{u}", lambda: client.get(f"/api/dashboard/{uid}")),
            ("GET /api/roadmap/{u}", lambda: client.get(f"/api/roadmap/{uid}")),
            ("POST /api/ml/readiness/predict", lambda: client.post("/api/ml/readiness/predict", headers=hdrs, json={"features": sample_feats})),
        ]

        out = {"course_model_available": bool(ml_models.course_model()), "readiness_model_available": bool(rm), "endpoints": {}}
        for name, fn in endpoints:
            # Warm once so connection pool and JSON/LRU caches reflect steady state.
            r = fn()
            assert r.status_code == 200, (name, r.status_code, r.text)
            times = []
            stmts.clear()
            conns = 0
            for i in range(5):
                t0 = time.perf_counter()
                r = fn()
                times.append((time.perf_counter() - t0) * 1000.0)
                assert r.status_code == 200
                if i == 0:
                    first_sql = len(stmts)
                    first_conns = conns
            times.sort()
            out["endpoints"][name] = {
                "p50_ms": round(times[len(times) // 2], 1),
                "p95_ms": round(times[-1], 1),
                "sql_stmts": first_sql,
                "new_conns": first_conns,
            }
        print(json.dumps(out, indent=2))
    finally:
        sqlite3.connect = orig_connect
        db.close_db()
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    main_bench()
