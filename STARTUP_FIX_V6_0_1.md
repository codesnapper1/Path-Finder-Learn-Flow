# PathFinder V6.0.1 Startup Fix

Fixes a launcher health-check mismatch introduced in V6.0.

The API health endpoint returns `product: Career PathFinder + Personalized Learning`, while the old launcher required the exact string `Career PathFinder`. The launcher now trusts the explicit `ok: true` health flag and verifies the product prefix, so product subtitles can change without breaking startup.
