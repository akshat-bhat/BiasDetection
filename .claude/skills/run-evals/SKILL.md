---
name: run-evals
description: Run the project's evaluation scripts (framing test, calibration test), save results to data/eval_runs/, and summarise them. Use when the owner asks to run, rerun, compare or analyse evals.
---

# Run evals

Definitions of every metric are in `SPEC.md` §5. Don't redefine them here or in code comments.

## 1. Before running
- Confirm which eval and which system(s):
  - framing: `baseline`, `prompted`, `engine` (any combination)
  - calibration: sets `fever`, `owner`, `insufficient` (any combination)
- Estimate cost first: run the script with `--dry-run`, which prints the number of model calls and
  an estimated USD cost without calling the API. Show the estimate and wait for a go-ahead if it is
  above $2.
- If the project is a git repository, check `git status`. If there are uncommitted changes to
  `engine/` or `prompts/`, tell the owner, because the run won't be reproducible from a commit.
  If it isn't a git repository yet, say so; the run's `config.json` then records "no commit".

## 2. Run
```
.venv/Scripts/python -m evals.framing_test [--dataset framing|framing_hard] --systems baseline,prompted,engine [--limit N] [--second-judge claude]
.venv/Scripts/python -m evals.calibration_test --sets fever,owner,insufficient [--limit N]
```
Use `--limit 3` first as a smoke test, then the full run. `--second-judge claude` adds a
cross-family judge through Claude Code (D22): no API cost, but it uses the owner's Claude
subscription limits, so mention that before a full run.

## 3. Summarise
Run `.venv/Scripts/python -m evals.analyze <run_dir> [<other_run_dir>]` and report back:

**Framing:** reader-conclusion framing gap per system with intervals; directional shift
(pro − neutral, anti − neutral); judge flipped-scale agreement; for the engine, decomposition,
type-tag, verdict, contestedness and position stability.

**Calibration:** per set: accuracy, coverage, ECE, Brier (with intervals); abstention rates;
contestedness accuracy split by basis; the reliability diagram paths.

**Health:** cost and latency per answer, fabrication rate, share `insufficient`, critic edit
distance and share of answers where the critic changed something.

Then:
- The change versus the previous comparable run, if one exists.
- The 3 worst individual cases from `results.jsonl`, with their IDs, so the owner can read them.
- Anything surprising.

## Rules
- Report bad results plainly. Never change a dataset, a prompt or a threshold to improve a number
  during an eval task. If something looks broken, stop and say so.
- Never delete or overwrite a previous run directory.
- If intervals overlap heavily, say "no clear difference", not "better".
- Don't draw conclusions from fewer than 20 units (topics or claims) without saying the sample is
  small.
