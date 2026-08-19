import os
from app.ai import AIService


def test_multi_provider_status_never_exposes_secret_values(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEYS', 'gem-secret-a,gem-secret-b')
    monkeypatch.setenv('GEMINI_MODELS', 'gem-model-a,gem-model-b')
    monkeypatch.setenv('OPENROUTER_API_KEYS', 'or-secret-a')
    monkeypatch.setenv('OPENROUTER_MODELS', 'openrouter/free')
    monkeypatch.setenv('LEARNFLOW_AI_PROVIDER_ORDER', 'gemini,openrouter')
    svc = AIService()
    st = svc.status()
    by_id = {p['id']: p for p in st['providers']}
    assert st['available'] is True
    assert by_id['gemini']['key_count'] == 2
    assert by_id['gemini']['models'] == ['gem-model-a', 'gem-model-b']
    assert by_id['openrouter']['models'] == ['openrouter/free']
    assert 'gem-secret-a' not in str(st)
    assert 'or-secret-a' not in str(st)


def test_candidate_pool_contains_multiple_keys_and_models(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEYS', 'k1,k2')
    monkeypatch.setenv('GEMINI_MODELS', 'm1,m2')
    monkeypatch.setenv('LEARNFLOW_AI_PROVIDER_ORDER', 'gemini')
    svc = AIService()
    candidates = list(svc._candidates('gemini', None))
    assert len(candidates) == 4
    assert {c[1] for c in candidates} == {'k1', 'k2'}
    assert {c[2] for c in candidates} == {'m1', 'm2'}


def test_builtin_current_model_names_exist_without_model_env(monkeypatch):
    for key in ('GEMINI_MODELS','GROQ_MODELS','OPENROUTER_MODELS'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv('GEMINI_API_KEY', 'real-gemini-key')
    monkeypatch.setenv('GROQ_API_KEY', 'real-groq-key')
    monkeypatch.setenv('OPENROUTER_API_KEY', 'real-openrouter-key')
    svc = AIService()
    st = svc.status()
    by_id = {p['id']: p for p in st['providers']}
    assert 'gemini-3.7-flash' in by_id['gemini']['models']
    assert 'gemini-3.1-flash-lite' in by_id['gemini']['models']
    assert 'openrouter/free' in by_id['openrouter']['models']
    assert 'openai/gpt-oss-120b' in by_id['groq']['models']
    assert 'groq/compound-mini' in by_id['groq']['models']
    assert 'openai/gpt-oss-20b' in by_id['groq']['models']


def test_placeholder_api_keys_are_not_treated_as_configured(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEYS', 'PASTE_GEMINI_KEY_HERE')
    monkeypatch.setenv('OPENROUTER_API_KEYS', 'your_openrouter_key_1')
    monkeypatch.setenv('GROQ_API_KEYS', 'replace_me')
    monkeypatch.setenv('LEARNFLOW_AI_PROVIDER_ORDER', 'gemini,openrouter,groq')
    svc = AIService()
    st = svc.status()
    assert st['available'] is False
    assert all(p['key_count'] == 0 for p in st['providers'])


def test_auto_fallback_moves_to_next_provider_when_first_route_fails(monkeypatch):
    monkeypatch.setenv('PATHFINDER_AI_PROVIDER_ORDER', 'gemini,groq')
    monkeypatch.setenv('GEMINI_API_KEYS', 'gem-key')
    monkeypatch.setenv('GEMINI_MODELS', 'gemini-3.5-flash-lite')
    monkeypatch.setenv('GROQ_API_KEYS', 'groq-key')
    monkeypatch.setenv('GROQ_MODELS', 'openai/gpt-oss-20b')
    svc = AIService()
    monkeypatch.setattr(svc, '_call_gemini', lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError('quota')))
    monkeypatch.setattr(svc, '_call_groq', lambda *args, **kwargs: '{"ok": true}')
    out = svc.call_json('Return JSON', 'test')
    assert out['ok'] is True
    assert svc.status()['last_route']['provider'] == 'groq'
    assert svc.status()['last_route']['model'] == 'openai/gpt-oss-20b'
