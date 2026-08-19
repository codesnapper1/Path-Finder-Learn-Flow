from app.ai import AIService


def q(prompt, answer=0):
    return {
        'difficulty': 2,
        'prompt': prompt,
        'options': ['Alpha', 'Beta', 'Gamma', 'Delta'],
        'answer': answer,
        'explanation': 'Because this option best matches the scenario.',
    }


def test_generate_questions_repairs_partial_model_output(monkeypatch):
    svc = AIService()
    replies = [
        {'questions': [
            q('Valid scenario one?'),
            {'difficulty': 2, 'prompt': 'Broken options?', 'options': ['A', 'B'], 'answer': 0, 'explanation': 'bad'},
            q('Valid scenario two?', 1),
        ]},
        {'questions': [
            q('Valid scenario three?', 2),
            q('Valid scenario four?', 3),
            q('Valid scenario five?', 0),
            q('Valid scenario six?', 1),
        ]},
    ]

    def fake_call(*args, **kwargs):
        return replies.pop(0)

    monkeypatch.setattr(svc, 'call_json', fake_call)
    out = svc.generate_questions('SQL', 'Join and aggregate data', 'Data Analyst', 6)
    assert len(out) == 6
    assert len({item['prompt'] for item in out}) == 6


def test_generate_questions_rejects_duplicate_or_empty_options_then_repairs(monkeypatch):
    svc = AIService()
    replies = [
        {'questions': [
            q('Keep this valid question?'),
            {'difficulty': 1, 'prompt': 'Duplicate choices?', 'options': ['A', 'A', 'B', 'C'], 'answer': 0, 'explanation': 'Not valid enough.'},
            {'difficulty': 1, 'prompt': 'Empty choice?', 'options': ['A', '', 'B', 'C'], 'answer': 0, 'explanation': 'Not valid enough.'},
        ]},
        {'questions': [q('Repair question two?'), q('Repair question three?'), q('Repair question four?')]},
    ]
    monkeypatch.setattr(svc, 'call_json', lambda *a, **k: replies.pop(0))
    out = svc.generate_questions('Python', 'Core Python', 'Backend Developer', 4)
    assert len(out) == 4


def test_generate_questions_still_fails_when_ai_never_produces_minimum(monkeypatch):
    svc = AIService()
    replies = [
        {'questions': [q('Only valid question?')]},
        {'questions': []},
        {'questions': [{'prompt': 'Bad', 'options': ['A'], 'answer': 0, 'explanation': ''}]},
    ]
    monkeypatch.setattr(svc, 'call_json', lambda *a, **k: replies.pop(0))
    try:
        svc.generate_questions('Math', 'Foundations', 'Analyst', 6)
    except RuntimeError as exc:
        assert 'at least 4 are required' in str(exc)
    else:
        raise AssertionError('Expected generation to fail when fewer than four valid questions exist')
