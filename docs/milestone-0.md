# Milestone 0 — Setup

**Status:** done, 9 Nov 2026. 16 unit tests pass. A real capability check ran against the API and
was logged with tokens and cost. Spend so far: **$0.0002**.

## What was built

| File | What it does |
|---|---|
| `engine/config.py` | Reads `.env`. Holds the `STEPS` table: for each pipeline step, the model role (strong/cheap/judge) and reasoning effort (SPEC §2.8). |
| `engine/llm.py` | **The only place the API is called.** Prompt loading, spend caps, concurrency limit, retries, cost, logging. Read this first. |
| `engine/pricing.py` | Price per 1M tokens for each model; computes the cost of a call. |
| `engine/prompts.py` | Loads `prompts/<name>.md`, fills `{{variables}}`, hashes the file for the trace. |
| `engine/schemas.py` | `Trace` and `TraceStep`. Other schemas arrive with the milestone that uses them. |
| `engine/trace.py` | Writes `data/traces/<answer_id>.json` and appends to `data/traces/index.jsonl`. |
| `engine/check_models.py` | The capability check below. Run: `.venv/Scripts/python -m engine.check_models` |
| `tests/` | Unit tests with a fake OpenAI client, so they cost nothing. Run: `.venv/Scripts/python -m pytest` |
| `.gitignore`, `requirements.txt`, `pytest.ini`, `.venv/` | Setup. `.gitignore` was written before `git init`; `.env` and `data/` are ignored (checked). |

## What one call does (`LLM.call`, in order)

1. Look up model and effort for the step. If the step asks for `temperature` or `logprobs` at an
   effort other than `none`, refuse before calling.
2. Load the prompt file(s), record their hash in the trace.
3. **Budget check before the call**, using the worst case (pessimistic token estimate, every allowed
   output token used). Refuse if it could exceed `MAX_USD_PER_RUN` for this run or `MAX_USD_TOTAL`
   across the whole project (`data/spend.jsonl`). Calls already in flight reserve their worst case,
   so 8 parallel threads can't all pass the check together and overshoot.
4. Wait for a free slot (at most `MAX_CONCURRENCY` calls at once, across all threads).
5. Send. On rate limit / timeout / connection / server error: wait 1, 2, 4, 8 s (+ random jitter)
   and retry, up to 5 attempts. The SDK's own hidden retries are switched off so every retry is
   counted in the trace (`attempts`).
6. Compute the real cost from the returned token counts, billed at the tier the API says it used.
7. Log the step to the trace and append the cost to `data/spend.jsonl`. Failed calls are logged too.
8. If the output was cut off (`finish_reason == "length"`), raise *after* logging.

## Capability check results (`data/checks/model_capabilities.json`)

| Check | Result |
|---|---|
| Luna, effort `none`, plain | works |
| Luna, effort `none`, `temperature=1.0` + `logprobs` | works, logprobs returned |
| Luna, flex tier | works, billed as flex. **Took 28 s for a 4-token answer** (standard: ~1–2 s) |
| Terra, effort `medium` | works; reasoning tokens reported (0 on a trivial question, 10 on a small puzzle) |
| Sol, effort `low` | works |
| Terra, effort `low` + `temperature` | **accepted by the API**, although OpenAI's docs say it should be rejected |

## Things I was unsure about — please decide or confirm

1. **`top_logprobs` returns fewer alternatives than asked.** I asked for 5. On uncertain claims the
   API returned only tokens with meaningful probability, e.g. `no 0.93, No 0.06`. Low-probability
   alternatives are left out. So `p_true` can't always read P("yes") directly when the model
   answers "no". Proposal for M4: P(yes) = sum over yes-variants returned ("yes", "Yes", " yes"),
   and if none is returned, 1 − sum of the no-variants; log which case applied. Also worth noting:
   Luna answered "no" (0.93) to "Raising the minimum wage reduces employment." That is exactly the
   kind of contested claim the contestedness label exists for.
2. **Temperature at effort `low` was accepted.** It might be silently ignored rather than applied;
   I can't tell from one call. I kept the guard (temperature/logprobs only at `none`), because it
   follows the docs and the pipeline never needs temperature on other steps. Tell me if you'd rather
   loosen it.
3. **Flex is slow.** 28 s for a trivial call. Fine for evals, which run in parallel, but a full
   engine eval on flex could take a long time. If M7 turns out too slow, the fix is running evals on
   the default tier at double cost. No change for now.
4. **Model names appear in `engine/pricing.py`.** CLAUDE.md says model names are never hard-coded.
   I read that as "never choose a model in code"; a price table keyed by model name is data. If you
   change a model in `.env`, its price must be added there, otherwise every call fails with a clear
   error rather than spending untracked money.
5. **Chat Completions, not the Responses API** (D21). Both support everything we need. Chat
   Completions has a flatter request and response, which makes each call easier to read and
   explain.
6. **The trace `system` field has a fourth value, `check`**, used only by the capability check, so
   these runs don't get mixed into baseline/prompted/engine results.
7. **Untracked spend:** two direct calls I made while investigating (check 6 and one reasoning-token
   test) bypassed the wrapper. Together about $0.0002, not in `spend.jsonl`. Everything else is.

## What to look at first when reading the code

1. `engine/llm.py`, `LLM.call()` and `_send()`: the whole lifecycle of a call.
2. `engine/config.py`, `STEPS`: which model and effort each step uses.
3. `tests/test_llm.py`: each test is one rule the wrapper must keep (caps block *before* calling,
   retries are counted, truncated output is logged, flex is billed at half).
4. Open `data/traces/aedc7d2538e5.json` to see what a trace looks like.

## Notes

- The installed `openai` SDK is v3.46, which uses `httpx2` instead of `httpx`. Only the test
  fixtures touch it.
- Nothing has been committed yet. The repo is initialised and ready for a first commit.

## Next: Milestone 1 (target 12 Nov)

Needs from you first: the OpenAI top-up, `evals/datasets/framing.jsonl` (20 topics × 3 phrasings),
and `prompts/prompted_baseline.md`.
