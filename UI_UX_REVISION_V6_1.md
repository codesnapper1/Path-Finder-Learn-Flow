# PathFinder V6.1 — UI/UX revision

This release keeps the V6.0.2 backend, AI routing, evidence, recommendation, lesson and assessment logic and focuses on the production frontend.

## Main changes

- Rebuilt Today as a decision-first command center with one dominant next action, route health, upcoming sequence and evidence trail.
- Rebuilt Learn as an adaptive learning studio with a visible Learn → Practice → Project → Verify sequence and a two-column resource library instead of one long list.
- Guided lessons now use the complete browser/app workspace. The normal sidebar/topbar disappear during focus sessions.
- Guided lessons use a multi-pane layout: lesson material, AI-validated application/checkpoint, lesson map and contextual coach are visible as a workspace rather than one long vertical document.
- Added browser full-screen control to guided lessons while preserving Save & Exit.
- Increased lesson and coach text sizes and reduced low-contrast microcopy.
- Renamed the assessment UI to Quick Test for clearer language.
- Rebuilt Quick Test as a full assessment workspace with progress navigation, large answer cards, answer explanation state and route-aware completion result.
- Skill tests are visually disabled when no live AI provider is available instead of implying a static questionnaire will replace them.
- Cleaned up text hierarchy, card spacing, responsive behavior, theme contrast and several overly small text treatments across older screens.
- Polished the existing landing page without replacing it with a separate concept frontend.

## Backend compatibility

No API contract was changed. V6.0.2's assessment repair/retry logic and V6.0.1 startup fix remain included.
