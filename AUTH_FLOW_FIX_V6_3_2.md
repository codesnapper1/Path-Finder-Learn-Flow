# PathFinder V6.3.2 — Auth + Route Flow Fix

- Prevents the default Learner / No route app shell from flashing before session resolution.
- Landing Find Route CTAs explicitly preserve the Discover destination through authentication.
- Successful sign-in consumes the pending destination instead of jumping through Today.
- Signup keeps the current guest discovery state; login clears another account's local shortlist.
- Sign-out immediately covers the old workspace with a secure auth overlay.
- In-flight async renders can no longer become visible after logout because the app shell stays locked behind the overlay.
- Sign-out clears stale route/session state and returns to a clean `#discover` auth entry.
