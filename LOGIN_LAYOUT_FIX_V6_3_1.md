# PathFinder V6.3.1 — Login layout fix

## Root cause
The V6.3 authentication gate hid the sidebar but left `.app-shell` as a two-column grid (`232px 1fr`). Once the sidebar became `display:none`, the remaining `.main-area` was auto-placed into the first 232px grid track. This squeezed the entire sign-in page into a narrow strip.

## Fix
- Authentication mode now switches `.app-shell` to a full-width block layout.
- `.main-area` and `.page` explicitly occupy 100% of the viewport.
- Desktop authentication layout uses a large story panel plus a ~520px form panel.
- Intermediate and mobile breakpoints reflow cleanly to a single centered form.
- Increased form control sizing, readable typography, spacing, and contrast.
- Added a regression test so the 232px-column bug cannot silently return.
