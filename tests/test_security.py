from fastapi.testclient import TestClient
from app.main import app
from app import db


def _strict(monkeypatch):
    import app.security as security
    monkeypatch.setenv('PATHFINDER_SECURITY_MODE','strict')
    monkeypatch.setenv('PATHFINDER_ALLOW_LEGACY_SESSION_CLAIM','true')
    monkeypatch.setenv('PATHFINDER_COOKIE_SECURE','false')
    monkeypatch.setenv('PATHFINDER_STORAGE','sqlite')
    with security._RATE_LOCK:
        security._RATE_BUCKETS.clear()
    db.init_db()


def _bootstrap(client, uid):
    r=client.post('/api/session/bootstrap',json={'legacy_user_id':uid})
    assert r.status_code==200, r.text
    data=r.json()
    assert data['user_id']==uid
    assert data['csrf_token']
    assert 'pf_session' in client.cookies
    return data


def test_security_headers_csrf_and_idor(monkeypatch):
    _strict(monkeypatch)
    uid='security-user-a'
    db.clear_user(uid)
    with TestClient(app) as c:
        boot=_bootstrap(c,uid)
        csrf=boot['csrf_token']

        # State-changing calls require CSRF even with a valid HttpOnly session cookie.
        blocked=c.post(f'/api/demo/reset/{uid}')
        assert blocked.status_code==403
        ok=c.post(f'/api/demo/reset/{uid}',headers={'X-PathFinder-CSRF':csrf})
        assert ok.status_code==200

        # A session cannot read another user's route by changing the URL ID.
        other=c.get('/api/dashboard/someone-else')
        assert other.status_code==403
        own=c.get(f'/api/dashboard/{uid}')
        assert own.status_code==200

        health=c.get('/api/health')
        assert health.headers['x-content-type-options']=='nosniff'
        assert health.headers['x-frame-options']=='DENY'
        assert "default-src 'self'" in health.headers['content-security-policy']
        assert health.headers['referrer-policy']=='strict-origin-when-cross-origin'


def test_learning_session_owner_is_enforced(monkeypatch):
    _strict(monkeypatch)
    a,b='security-owner-a','security-owner-b'
    db.clear_user(a);db.clear_user(b)
    with TestClient(app) as c1, TestClient(app) as c2:
        ba=_bootstrap(c1,a);bb=_bootstrap(c2,b)
        assert c1.post(f'/api/demo/reset/{a}',headers={'X-PathFinder-CSRF':ba['csrf_token']}).status_code==200
        assert c2.post(f'/api/demo/reset/{b}',headers={'X-PathFinder-CSRF':bb['csrf_token']}).status_code==200
        resources=c1.get('/api/resources',params={'user_id':a}).json()['resources']
        assert resources
        started=c1.post('/api/learning/sessions/start',json={'user_id':a,'resource_id':resources[0]['id']},headers={'X-PathFinder-CSRF':ba['csrf_token']})
        assert started.status_code==200
        sid=started.json()['session']['session_id']
        assert c1.get(f'/api/learning/sessions/{sid}').status_code==200
        assert c2.get(f'/api/learning/sessions/{sid}').status_code==403


def test_request_body_size_limit(monkeypatch):
    _strict(monkeypatch)
    monkeypatch.setenv('PATHFINDER_MAX_BODY_BYTES','64000')
    # A fresh middleware object reads the value at construction time; TestClient uses the
    # already-created middleware, whose default cap is 512 KiB. Exceed that cap here.
    payload='x' * 600_000
    with TestClient(app) as c:
        r=c.post('/api/session/bootstrap',content=payload,headers={'Content-Type':'application/json'})
        assert r.status_code==413


def test_session_cookie_is_httponly_and_csrf_cookie_is_separate(monkeypatch):
    _strict(monkeypatch)
    with TestClient(app) as c:
        r=c.post('/api/session/bootstrap',json={'legacy_user_id':'security-cookie-user'})
        assert r.status_code==200
        raw='\n'.join(r.headers.get_list('set-cookie')).lower()
        session_line=next(x for x in raw.splitlines() if x.startswith('pf_session='))
        csrf_line=next(x for x in raw.splitlines() if x.startswith('pf_csrf='))
        assert 'httponly' in session_line
        assert 'samesite=strict' in session_line
        assert 'httponly' not in csrf_line
        assert 'samesite=strict' in csrf_line


def test_assessment_answer_double_submit_is_atomic(monkeypatch):
    monkeypatch.setenv('PATHFINDER_STORAGE','sqlite')
    db.init_db()
    uid='security-atomic-user';db.clear_user(uid)
    db.upsert_user(uid,'Atomic','dynamic',5,12,['interactive'])
    sid='atomic-session-test'
    # Clean possible old fixture row then create a one-question session.
    with db.conn() as c:
        c.execute('DELETE FROM session_answers WHERE session_id=?',(sid,))
        c.execute('DELETE FROM sessions WHERE session_id=?',(sid,))
    db.create_assessment_session(sid,uid,'assessment','Skill',['q1'])
    assert db.advance_session_answer(sid,0,'q1',0,True) is True
    assert db.advance_session_answer(sid,0,'q1',0,True) is False
    s=db.get_assessment_session(sid)
    assert s['position']==1 and s['answered']==1 and s['correct']==1


def test_host_header_and_content_type_guards(monkeypatch):
    _strict(monkeypatch)
    uid='security-host-user';db.clear_user(uid)
    with TestClient(app) as c:
        # TrustedHostMiddleware blocks forged hosts in the default local config.
        bad_host=c.get('/api/health',headers={'Host':'evil.example'})
        assert bad_host.status_code==400
        boot=_bootstrap(c,uid);csrf=boot['csrf_token']
        assert c.post(f'/api/demo/reset/{uid}',headers={'X-PathFinder-CSRF':csrf}).status_code==200
        # Non-empty state-changing API bodies must be JSON.
        bad_type=c.put(f'/api/profile/{uid}',content='name=hacker',headers={'X-PathFinder-CSRF':csrf,'Content-Type':'text/plain'})
        assert bad_type.status_code==415


def test_browser_cannot_inject_unconfigured_ai_model(monkeypatch):
    from app.ai import AIService
    monkeypatch.setenv('PATHFINDER_AI_PROVIDER_ORDER','groq')
    monkeypatch.setenv('GROQ_API_KEYS','dummy-key')
    monkeypatch.setenv('GROQ_MODELS','allowed-model-a,allowed-model-b')
    svc=AIService()
    rows=list(svc._candidates('groq','attacker/expensive-unconfigured-model'))
    assert rows
    assert all(model in {'allowed-model-a','allowed-model-b'} for _,_,model in rows)


def test_bootstrap_reuses_csrf_across_tabs(monkeypatch):
    _strict(monkeypatch)
    uid='security-multitab-user';db.clear_user(uid)
    with TestClient(app) as c:
        first=_bootstrap(c,uid)
        second=c.post('/api/session/bootstrap',json={'legacy_user_id':uid})
        assert second.status_code==200 and second.json()['resumed'] is True
        assert second.json()['csrf_token']==first['csrf_token']


def test_production_refuses_sqlite_and_insecure_mongodb(monkeypatch):
    import app.main as mainmod
    monkeypatch.setenv('PATHFINDER_ENV','production')
    monkeypatch.setenv('PATHFINDER_ALLOWED_HOSTS','app.example.com')
    monkeypatch.setenv('PATHFINDER_COOKIE_SECURE','true')
    monkeypatch.delenv('PATHFINDER_ALLOW_SQLITE_PROD',raising=False)
    monkeypatch.setenv('PATHFINDER_STORAGE','sqlite')
    try:
        mainmod._validate_deployment_config()
    except RuntimeError as exc:
        assert 'requires MongoDB' in str(exc)
    else:
        raise AssertionError('production SQLite should be rejected by default')

    monkeypatch.setenv('PATHFINDER_STORAGE','mongodb')
    monkeypatch.setenv('MONGODB_URI','mongodb://db.example.com/pathfinder')
    monkeypatch.delenv('PATHFINDER_ALLOW_INSECURE_MONGO',raising=False)
    try:
        mainmod._validate_deployment_config()
    except RuntimeError as exc:
        assert 'must use TLS' in str(exc)
    else:
        raise AssertionError('production MongoDB without TLS should be rejected')


def test_public_readiness_probe(monkeypatch):
    monkeypatch.setenv("PATHFINDER_STORAGE", "sqlite")
    _strict(monkeypatch)
    c=TestClient(app)
    r=c.get("/api/ready")
    assert r.status_code == 200
    assert r.json()["ready"] is True
    assert r.json()["storage"] == "sqlite"

def test_readiness_does_not_leak_database_details(monkeypatch):
    monkeypatch.setenv("PATHFINDER_STORAGE", "sqlite")
    _strict(monkeypatch)
    c=TestClient(app)
    text=c.get("/api/ready").text.lower()
    assert "mongodb_uri" not in text
    assert "password" not in text
    assert "pathfinder.db" not in text
