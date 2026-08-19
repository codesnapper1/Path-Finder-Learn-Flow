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


def _boot(c, uid):
    r=c.post('/api/session/bootstrap',json={'legacy_user_id':uid})
    assert r.status_code==200
    return r.json()


def test_signup_login_logout_preserves_learner_identity(monkeypatch):
    _strict(monkeypatch)
    uid='auth-v63-owner'
    email='owner-v63@example.com'
    db.clear_user(uid)
    with db.conn() as conn:
        conn.execute('DELETE FROM user_accounts WHERE email=? OR user_id=?',(email,uid))

    with TestClient(app) as c:
        boot=_boot(c,uid)
        csrf=boot['csrf_token']
        assert c.post(f'/api/demo/reset/{uid}',headers={'X-PathFinder-CSRF':csrf}).status_code==200
        signup=c.post('/api/auth/signup',json={'email':email,'password':'StrongPass123!','name':'Owner'},headers={'X-PathFinder-CSRF':csrf})
        assert signup.status_code==200, signup.text
        assert signup.json()['authenticated'] is True
        me=c.get('/api/auth/me').json()
        assert me['authenticated'] is True and me['user_id']==uid and me['email']==email
        stored=db.get_user_account_by_email(email)
        assert stored and stored['password_hash']!='StrongPass123!'
        assert c.post('/api/session/logout',headers={'X-PathFinder-CSRF':csrf}).status_code==200

    with TestClient(app) as c2:
        guest=_boot(c2,'auth-v63-guest')
        bad=c2.post('/api/auth/login',json={'email':email,'password':'WrongPass123!'},headers={'X-PathFinder-CSRF':guest['csrf_token']})
        assert bad.status_code==401
        good=c2.post('/api/auth/login',json={'email':email,'password':'StrongPass123!'},headers={'X-PathFinder-CSRF':guest['csrf_token']})
        assert good.status_code==200, good.text
        data=good.json()
        assert data['user_id']==uid and data['authenticated'] is True and data['csrf_token']
        profile=c2.get(f'/api/profile/{uid}')
        assert profile.status_code==200


def test_duplicate_account_is_rejected(monkeypatch):
    _strict(monkeypatch)
    email='duplicate-v63@example.com'
    with db.conn() as conn:
        conn.execute('DELETE FROM user_accounts WHERE email=?',(email,))
    with TestClient(app) as c1:
        a=_boot(c1,'auth-v63-a')
        r=c1.post('/api/auth/signup',json={'email':email,'password':'Password123!','name':'A'},headers={'X-PathFinder-CSRF':a['csrf_token']})
        assert r.status_code==200
    with TestClient(app) as c2:
        b=_boot(c2,'auth-v63-b')
        r=c2.post('/api/auth/signup',json={'email':email,'password':'Password123!','name':'B'},headers={'X-PathFinder-CSRF':b['csrf_token']})
        assert r.status_code==409
