from pathlib import Path


def test_learning_session_clears_existing_timer_before_rerender():
    js = (Path(__file__).resolve().parents[1] / "app" / "static" / "app.js").read_text(encoding="utf-8")
    marker = "async function renderLearningSession(){"
    start = js.index(marker)
    head = js[start:start + 420]
    assert "if(studyTimer){clearInterval(studyTimer);studyTimer=null}" in head
