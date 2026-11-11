# Project: Transparent Answer Engine

## What this is
A prototype that answers questions without pretending to be neutral. It splits a question into
factual, definitional and value claims, answers factual claims with sources, a contestedness label
and a calibrated confidence score, presents value claims as the strongest case for each serious
position, runs a critic over the draft, and logs every step so the reasoning can be audited.
The central question: does this pipeline reduce framing bias more than one well-prompted model call?

Full design: `SPEC.md`. Read it before starting any milestone. Design history: `docs/decisions.md`.

## Who you are working with
The owner makes the architectural decisions and needs to understand every part of the code well
enough to explain it in an interview. That shapes how you work:

- Build one milestone at a time (see `SPEC.md` → Milestones). Stop at the end of each one.
- At the end of each milestone, write a short `docs/milestone-N.md`: what you built, the key design
  choices, anything you were unsure about, and what to look at first when reading the code.
- From Milestone 2 on, before writing that report, read 10–20 full traces from the milestone's runs
  and add a "What the traces show" section: concrete failures with answer IDs (bad decomposition,
  real quote that doesn't support its label, weak advocate, etc.). This is qualitative review, not
  labelling: the owner's hand labels stay the owner's.
- If the spec is ambiguous or a design choice is not covered, ask. Do not silently decide.
- When a design choice changes, add an entry to `docs/decisions.md` (format is in the file).
- Prefer plain, readable code over clever code. No frameworks beyond those listed below
  (no LangChain, no LlamaIndex) — the owner should be able to see every API call.
- Every prompt sent to a model lives in `prompts/` as its own file, never inline in Python.

## Hard rules
- Never commit secrets. The OpenAI key lives in `.env` (gitignored). Load it with `python-dotenv`.
- Model names come from `.env` (`MODEL_STRONG`, `MODEL_CHEAP`), never hardcoded.
- Every pipeline run writes a complete trace to `data/traces/` (schema in `SPEC.md`). If a step
  isn't logged, it isn't done.
- Raw confidence signals are always logged separately from the final score. The final scoring
  formula will change; the raw signals must survive that.
- Respect the spend caps: track token usage per run and stop with a clear error if
  `MAX_USD_PER_RUN` would be exceeded, or if cumulative spend in `data/spend.jsonl` would exceed
  `MAX_USD_TOTAL`. Eval scripts use `EVAL_SERVICE_TIER` (flex); the app uses the default tier.
- Don't "fix" eval results. If a test shows the system doing badly, report it plainly.

## Stack
Python 3.11+, `openai`, `streamlit`, `requests`, `python-dotenv`, `pydantic`, `pandas`,
`rank_bm25`, `scikit-learn` (calibration only), `matplotlib` (eval plots), `pytest`.

## Commands
Always use the project venv (`.venv/`); the system Python doesn't have the dependencies.
- Run app: `.venv/Scripts/python -m streamlit run app.py`
- Run unit tests: `.venv/Scripts/python -m pytest`
- Check models in `.env`: `.venv/Scripts/python -m engine.check_models`
- Run evals: see `.claude/skills/run-evals/SKILL.md`
- Setup and architecture overview for humans: `README.md`
