from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
JS=(ROOT/'app/static/app.js').read_text(encoding='utf-8')
HTML=(ROOT/'app/static/app.html').read_text(encoding='utf-8')
CSS=(ROOT/'app/static/styles.css').read_text(encoding='utf-8')


def test_account_controls_and_profile_analytics_exist():
    assert 'id="accountBtn"' in HTML
    assert 'id="sideSignOut"' in HTML
    assert "'/api/auth/login'" in JS
    assert "'/api/auth/signup'" in JS
    assert 'Analytics' in JS and 'analytics-dashboard-v3' in JS


def test_learning_separates_reading_from_checkpoint_and_coach():
    assert 'Open checkpoint' in JS
    assert 'toolCheckpoint' in JS
    assert 'toolCoach' in JS
    assert 'toolNotes' in JS
    assert "setRoute('learn')" in JS
    assert 'Complete lesson to unlock test' in JS


def test_discover_and_quick_test_v3_styles_present():
    assert 'discover-command' in JS and '.discover-command' in CSS
    assert 'test-command-v3' in JS and '.test-command-v3' in CSS


def test_auth_gate_uses_full_app_width_when_sidebar_hidden():
    # Regression: hiding the sidebar must not leave the auth page auto-placed
    # inside the old fixed 232px grid column.
    assert 'body.auth-mode .app-shell{display:block!important' in CSS
    assert 'body.auth-mode .main-area{display:block!important' in CSS
    assert 'width:100%!important' in CSS
    assert '.auth-card{width:100%;max-width:520px' in CSS


def test_auth_flow_never_exposes_old_workspace_before_session_resolution():
    assert '<body class="app-body auth-pending">' in HTML
    assert 'id="authOverlay"' in HTML
    assert 'body.auth-pending .app-shell' in CSS
    assert 'visibility:hidden!important' in CSS
    assert "showAuthBoot();" in JS


def test_find_route_intent_survives_authentication():
    landing=(ROOT/'app/static/landing.html').read_text(encoding='utf-8')
    assert '/app?intent=find-route#discover' in landing
    assert "sessionStorage.setItem('pf_post_auth_route','discover')" in JS
    assert 'requestedPostAuthRoute()' in JS
    assert 'consumePostAuthRoute()' in JS


def test_logout_locks_old_page_and_clears_stale_navigation():
    assert "showAuthBoot('Signing you out'" in JS
    assert "sessionStorage.removeItem('pf_last_route')" in JS
    assert "sessionStorage.removeItem('pf_post_auth_route')" in JS
    assert "history.replaceState({},'',location.pathname+'#discover')" in JS
    assert 'body.auth-mode .app-shell{visibility:hidden!important' in CSS


def test_profile_v33_has_complete_desktop_style_layer():
    required = [
        '.profile-screen-v33', '.profile-tabs-v3', '.profile-hero-v3',
        '.profile-identity-v3', '.analytics-kpis-v3', '.profile-facts-v3',
        '.analytics-main-grid-v3', '.analytics-panel-v3', '.profile-preferences-v3',
        '.account-card-v3', '.profile-page-wide-v33'
    ]
    for selector in required:
        assert selector in CSS, selector


def test_learning_v3_has_complete_style_layer_and_resource_modal():
    required = [
        '.focus-learning-shell-v3', '.lesson-topbar-v3', '.lesson-progress-strip-v3',
        '.learning-studio-v3', '.course-map-v3', '.course-button-v3',
        '.learning-stage-v3', '.lesson-tools-v3', '.tool-button-v3',
        '.lesson-article-v3', '.checkpoint-workspace-v3', '.coach-workspace-v3',
        '.notes-workspace-v3', '.resource-detail-v33', '.resource-modal-v33'
    ]
    for selector in required:
        assert selector in CSS, selector
    assert "classList.add('resource-modal-v33')" in JS


def test_ai_buffers_rotate_all_three_rings():
    assert '<div class="buffer-orbit"><div class="buffer-core">AI</div><i></i><i></i><i></i></div>' in JS
    assert '<div class="workspace-buffer-mark"><i></i><i></i><i></i><span>PF</span></div>' in JS
    assert '@keyframes pfRingZ' in CSS
    assert '@keyframes pfRingX' in CSS
    assert '@keyframes pfRingY' in CSS
    assert '@keyframes pfWorkspaceY' in CSS
