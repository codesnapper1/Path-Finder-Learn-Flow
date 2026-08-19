# PathFinder V6.3 — account + navigation + learning UX revision

## User-visible fixes
- Added sign-up, sign-in and sign-out with cross-device learner identity.
- Added a guest mode for demos without hiding the account option.
- Rebuilt Discover so the natural-language goal is the dominant interaction and profile controls no longer create a giant sparse form.
- Learning now shows one readable surface at a time: Lesson, Checkpoint, AI Coach or Notes.
- Each concept requires an explicit **Open checkpoint** action after reading.
- Course steps are buttons; completed concepts can be reopened, unresolved prerequisites stay locked.
- The final course test is locked until guided learning is complete. Learners who already know a skill can still use Quick Test directly.
- Save & Exit returns to Learn instead of unexpectedly bouncing to Today.
- Unknown/missing hashes preserve the last valid page instead of defaulting to Today.
- Rebuilt Quick Test landing UI around evidence, skill states and test history.
- Profile now contains Overview, Analytics and Preferences tabs with skill-state, focus, assessment, milestone and activity visualizations.

## Security
- Salted scrypt password hashing.
- Same generic invalid-credentials message for login failures.
- Separate auth rate limiting.
- Existing HttpOnly session cookies, CSRF, IDOR protection, host validation and CSP remain enabled.
