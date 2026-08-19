from fastapi.testclient import TestClient
from app.main import app
from app import db


def _select_data_analyst(client, uid, *, completed_courses=None, objectives=None, experience='mixed', formats=None):
    completed_courses = completed_courses or []
    objectives = objectives or []
    formats = formats or ['interactive', 'project', 'practice']
    disc = client.post('/api/careers/discover', json={
        'statement': 'I want to become a data analyst and enjoy using data to answer business questions.',
        'interests': ['data', 'business'],
        'completed_courses': completed_courses,
        'learning_objectives': objectives,
        'experience_level': experience,
        'preferred_formats': formats,
        'preferred_session_minutes': 45,
        'pace_preference': 'steady',
        'weekly_hours': 6,
        'deadline_weeks': 20,
        'use_ai': False,
    })
    assert disc.status_code == 200
    data = disc.json()
    career = next(x for x in data['recommendations'] if x['label'] == 'Data Analyst')
    selected = client.post('/api/careers/select', json={
        'user_id': uid, 'name': 'Challenge Learner', 'career_id': career['id'], 'career': career,
        'statement': 'I want to become a data analyst and enjoy using data to answer business questions.',
        'profile': data['profile'], 'answers': {}, 'weekly_hours': 6, 'deadline_weeks': 20,
        'preferred_formats': formats, 'experience_level': experience,
        'completed_courses': completed_courses, 'learning_objectives': objectives,
        'preferred_session_minutes': 45, 'pace_preference': 'steady', 'shortlist': data['recommendations'],
    })
    assert selected.status_code == 200
    return data, career


def test_challenge_profile_captures_history_objectives_and_preferences(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'profile.db')
    with TestClient(app) as client:
        uid = 'challenge-profile'
        disc, _ = _select_data_analyst(client, uid, completed_courses=['Intro to SQL'], objectives=['Build a portfolio dashboard'], experience='intermediate')
        assert disc['profile']['completed_courses'] == ['Intro to SQL']
        assert disc['profile']['learning_objectives'] == ['Build a portfolio dashboard']
        profile = client.get(f'/api/profile/{uid}').json()
        ctx = profile['learner_context']
        assert ctx['experience_level'] == 'intermediate'
        assert ctx['completed_courses'] == ['Intro to SQL']
        assert ctx['learning_objectives'] == ['Build a portfolio dashboard']
        assert ctx['preferred_session_minutes'] == 45
        # Completed learning is imported as a low-confidence claim, never automatic mastery.
        assert profile['skills']['SQL']['evidence_count'] >= 1
        assert profile['skills']['SQL']['state'] != 'verified'


def test_recommendation_bundle_has_learning_practice_project_and_assessment(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'bundle.db')
    with TestClient(app) as client:
        uid = 'challenge-bundle'
        _select_data_analyst(client, uid)
        rec = client.get(f'/api/recommendations/{uid}').json()['bundle']
        types = {x['type'] for x in rec['items']}
        assert 'interactive' in types
        assert 'practice' in types
        assert 'project' in types
        assert rec['assessment']['type'] == 'assessment'
        assert all(x.get('recommendation_reason') for x in rec['items'])


def test_resource_feedback_is_used_by_future_ranking(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'feedback.db')
    with TestClient(app) as client:
        uid = 'challenge-feedback'
        _select_data_analyst(client, uid)
        before = client.get(f'/api/recommendations/{uid}').json()
        resource = before['bundle']['items'][0]
        r = client.post(f"/api/feedback/{resource['id']}", json={'user_id': uid, 'difficulty': 'too_hard', 'useful': False})
        assert r.status_code == 200 and r.json()['adapted'] is True
        after = client.get(f'/api/recommendations/{uid}').json()
        assert after['learning_pattern']['feedback_signals'] == 1
        assert any('previous resource feedback' in x['recommendation_reason'] for x in after['bundle']['items'])


def test_dashboard_and_analytics_expose_milestones_and_learning_patterns(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', tmp_path / 'dashboard.db')
    with TestClient(app) as client:
        uid = 'challenge-dashboard'
        _select_data_analyst(client, uid)
        dash = client.get(f'/api/dashboard/{uid}').json()
        analytics = client.get(f'/api/analytics/{uid}').json()
        assert dash['milestones'] and all('progress' in x for x in dash['milestones'])
        assert 'learning_pattern' in dash
        assert analytics['milestones'] and 'learning_pattern' in analytics
        assert dash['recommendations']['assessment']['type'] == 'assessment'
