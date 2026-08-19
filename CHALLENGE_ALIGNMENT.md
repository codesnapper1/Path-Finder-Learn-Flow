# PathFinder V6.0 — Challenge Alignment

## Supplied challenge requirements

1. **Conversational natural-language interface — implemented**
   - “Talk to PathFinder” accepts unrestricted goals in natural language.
   - AI extracts intent, skills, interests and target domain.
   - Structured follow-up questions refine close/ambiguous routes.

2. **Learner profiling engine — implemented**
   - Interests and preferred work.
   - Experience level.
   - Claimed skills / evidence state.
   - Completed courses / previous learning history.
   - Learning objectives.
   - Study hours and deadline.
   - Preferred formats.
   - Ideal focus-session length and pace preference.
   - Observed focus-session behavior and explicit resource feedback.

3. **Recommendation engine — implemented**
   - Relevance-filtered career direction.
   - Skill/prerequisite-aware resource ranking.
   - Explicit Course/Lab → Practice → Project → Assessment bundle.
   - Ranking considers evidence, difficulty, format preference, study budget, session length, experience, progress and user feedback.
   - Every top resource includes a human-readable recommendation reason.

4. **Personalized learning path with prerequisites and milestones — implemented**
   - Dynamic competency DAG.
   - Cycle validation and topological ordering.
   - Milestones, weekly route, remaining-time range and feasibility.
   - Next Best Action based on prerequisites, evidence and downstream impact.

5. **AI assistant that explains recommendations — implemented**
   - Mentor is grounded in learner route/evidence.
   - Today explains “Why now?”.
   - Career compare explains fit and transfer.
   - Resource cards explain “Why this fits you”.
   - In-lesson coach explains concepts and gives hints/examples.

6. **Dashboard for progress, skills, milestones and next action — implemented**
   - Today: single next best action + this week + recent evidence.
   - Path: ordered route + interactive dependency graph + milestones.
   - Progress: verified/developing skills, milestone progress, focus history, assessments and learning-pattern adaptation.

7. **Adapts to user feedback and progress — implemented**
   - Difficulty/usefulness feedback changes future resource ranking.
   - Completed learning is weak evidence; assessments are stronger evidence.
   - Evidence can remove learning, insert remediation, block downstream skills and change the next action.
   - Observed focus sessions cautiously tune time estimates after enough history exists.

## Features beyond the base brief

- Dynamic career discovery rather than assuming a career is already chosen.
- Career comparison with transition distance and transferable skills.
- AI-generated careers not bounded by a fixed role list.
- ESCO taxonomy enrichment + offline resilience catalog.
- AI-generated competency models and prerequisite graphs.
- AI-authored readable micro-courses.
- Open-response lesson checkpoints with rubric-based AI validation.
- Server-side progression gating so the UI cannot simply skip learning checks.
- AI-generated final skill assessments.
- Evidence-state learner model: Verified / Developing / Needs evidence / Not started.
- Prior-course import as low-confidence evidence rather than automatic mastery.
- Adaptive learning-pattern model from focus time + explicit preferences + feedback.
- Multi-provider AI router: Gemini, Groq, OpenRouter, Ollama and OpenAI-compatible endpoints.
- Multiple key/model fallback and route testing.
- Persistent learner state, lessons, assessments, evidence and activity history through MongoDB in deployment (SQLite remains available locally).
- Interactive competency graph.
- Focus timer, notes, pause/resume and cached lesson generation.
- Multiple themes and responsive learning UI.

## Validation in this build

- 37 automated tests pass.
- 60 synthetic learner profiles evaluated.
- Prerequisite violation rate: 0%.
- Route-backed resource rate: 100%.
- Adaptive failure/rerouting scenario: pass.
- Completely novel career pipeline: pass.
- Career-discovery benchmark top-3 family hit rate: 100% on the bundled benchmark cases.

These are engineering/behavioral validation checks for the prototype, not claims of real-world educational effectiveness.
