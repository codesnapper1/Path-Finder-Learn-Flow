# PathFinder V6.0.2 — AI Assessment Reliability

This patch fixes AI-generated check-ins failing with "AI did not return enough valid questions".

## What changed

- AI assessment generation now keeps valid questions from imperfect model responses.
- Missing/malformed questions are automatically regenerated in up to three AI-only repair rounds.
- Validation rejects empty/duplicate options, bad answer indexes, empty explanations, duplicate prompts, and malformed question objects.
- Retries now count the complete persisted AI question cache, not only the latest generation batch.
- A questionnaire becomes ready once at least four validated AI questions exist.
- Static/curated questions are still never used for course check-ins.
- Error UI now explains validation failure and offers "Regenerate with AI".
- V6.0.1 startup-health fix remains included.

## Validation

- 41 automated tests passed.
- Added tests for partial AI output repair, malformed option repair, minimum-question enforcement, and combining partial cached AI batches across retries.
