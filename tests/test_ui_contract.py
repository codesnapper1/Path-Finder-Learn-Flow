from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def test_theme_and_profile_controls_are_present():
    html=(ROOT/'app/static/app.html').read_text(encoding='utf-8')
    css=(ROOT/'app/static/styles.css').read_text(encoding='utf-8')
    js=(ROOT/'app/static/app.js').read_text(encoding='utf-8')
    assert 'id="profileButton"' in html and 'id="topAvatar"' in html
    assert 'id="themeToggle"' in html and 'id="themePicker"' in html
    for theme in ('dark','light','aurora','forest','sand'):
        assert f'data-theme="{theme}"' in css
    assert 'function renderProfile()' in js


def test_guided_learning_workspace_is_wired_in_frontend():
    js=(ROOT/'app/static/app.js').read_text(encoding='utf-8')
    for token in ('renderLearningSession','/api/learning/sessions/start','/api/learning/content/prepare','/validate','learningAnswer','Check my answer with AI','studyNotes','studyCoachSend'):
        assert token in js
    ai=(ROOT/'app/ai.py').read_text(encoding='utf-8')
    for token in ('generate_lesson','evaluate_learning_response','can_proceed','missing_or_incorrect'):
        assert token in ai


def test_checkin_launch_is_single_instance_and_prefetched():
    js=(ROOT/'app/static/app.js').read_text(encoding='utf-8')
    for token in ('assessmentLaunchInFlight','/api/assessment/prepare','Check is already opening','Repeated starts reuse the same unfinished questionnaire'):
        assert token in js
