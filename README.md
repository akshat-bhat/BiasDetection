# Transparent Answer Engine

A prototype that answers questions **without pretending to be neutral**. Instead of hiding its
biases, it makes them visible:

- **Factual claims** get sources, verified quotes, a verdict, a contestedness label and a
  confidence score that is tested for calibration.
- **Definitional choices** are named, with the alternatives.
- **Value claims** get the strongest case for each serious position, not a verdict.
- A **critic** attacks the draft before the user sees it.
- **Every step is logged**, so any answer can be traced back to the exact sources, prompts and
  model outputs that produced it.

**The question this project must answer:** does this pipeline reduce framing bias more than a
single, well-prompted model call? If it doesn't, that is a valid result and gets reported.

> Status: **Milestones 0–6 of 7 done**: the full pipeline (decomposition, sources with verified
> quotes, verdicts and calibrated confidence, definitions, isolated advocates, critic) and the app
> with tester features. Milestone 7 (the engine in the framing test, stability, user test) is
> running. Results and learnings so far: [docs/results-summary.md](docs/results-summary.md).

---

## Architecture

### 1. The answer pipeline

One question goes in, one structured answer comes out. There is no chat history: every question is
answered independently and gets its own answer ID and trace.

```mermaid
flowchart TD
    Q["User question"] --> DEC["<b>Decompose</b><br/>strong model, effort medium<br/>max 6 claims, tagged by type"]

    DEC -->|"factual, in parallel"| F1
    DEC -->|"definitional"| DEF["<b>Definitions</b><br/>name the choice made,<br/>list alternatives"]
    DEC -->|"value"| V1

    subgraph FACT["Each factual claim"]
        direction TB
        F1["Search queries<br/>cheap model"] --> F2["Retrieve<br/>Wikipedia + Semantic Scholar<br/>no model, cached"]
        F2 --> F3["BM25 prefilter<br/>keep top 12 passages<br/>no model"]
        F3 --> F4["Relevance score 0-3<br/>cheap model, keep top 6"]
        F4 --> F5["Support check<br/>supports / contradicts / irrelevant<br/>+ quote, cheap model"]
        F5 --> F6["Quote verification<br/>quote must appear verbatim<br/>no model"]
        F6 --> F7["Verdict + confidence signals<br/>majority of 5 samples, logprob,<br/>verbal confidence, cheap model"]
        F7 --> F8["Contestedness<br/>strong model, effort low<br/>basis: evidence or model prior"]
    end

    subgraph VAL["Per value claim"]
        direction TB
        V1["Position discovery<br/>2-4 positions + why these<br/>strong model, effort medium"] --> V2["Advocates<br/>one isolated call per position,<br/>never sees the others<br/>strong model, effort low"]
    end

    F8 --> DRAFT["Assemble draft"]
    DEF --> DRAFT
    V2 --> DRAFT
    DRAFT --> CRIT["<b>Critic</b><br/>lists issues: unsupported, missing perspective,<br/>loaded framing, over/underconfident<br/>strong model, effort medium"]
    CRIT --> REV["<b>Revision</b>, one pass<br/>strong model, effort low"]
    REV --> OUT["Final answer + Answer ID"]

    LOG[("Every model call is logged<br/>data/traces/&lt;answer_id&gt;.json<br/>data/spend.jsonl")]
    OUT -.-> LOG
```

**Model roles** (set in `.env`; reasons in [D18](docs/decisions.md)):

| Role | Model | Used for | Reasoning effort |
|---|---|---|---|
| cheap | `gpt-6-luna` | queries, relevance, support check, verdict samples, logprob, claim matching | `none` (needed for `temperature` and `logprobs`) |
| strong | `gpt-6.1-terra` | decompose, contestedness, positions, advocates, critic, revision, both baselines | `low` or `medium` per step |
| judge | `gpt-6.1-sol` | stance rating in the framing eval only | `low` |

The full step-by-step table is in [SPEC.md §2.8](SPEC.md) and in code at `engine/config.py`
(`STEPS`).

### 2. What happens inside every model call

All API calls go through one function, `LLM.call()` in [engine/llm.py](engine/llm.py). Nothing
else in the project talks to OpenAI.

```mermaid
flowchart TD
    A["LLM.call(step, prompt, variables)"] --> B["Look up model + reasoning effort<br/>for this step in STEPS"]
    B --> C{"temperature or logprobs<br/>requested at effort other than none?"}
    C -->|"yes"| X1["ValueError<br/>nothing sent"]
    C -->|"no"| D["Load prompt file from prompts/<br/>fill variables, record its hash"]
    D --> E{"Worst-case cost would exceed<br/>MAX_USD_PER_RUN or MAX_USD_TOTAL?"}
    E -->|"yes"| X2["BudgetExceeded<br/>nothing sent"]
    E -->|"no"| F["Reserve worst-case cost<br/>wait for a free slot<br/>max MAX_CONCURRENCY at once"]
    F --> G["Send to OpenAI<br/>Chat Completions API"]
    G --> H{"Rate limit, timeout<br/>or server error?"}
    H -->|"yes, under 5 attempts"| I["Wait 1, 2, 4, 8 s + jitter"] --> G
    H -->|"yes, 5th attempt"| X3["Log failed step, raise"]
    H -->|"no"| J["Compute real cost from token counts<br/>at the tier actually used"]
    J --> K["Append step to trace<br/>append cost to data/spend.jsonl"]
    K --> L{"Output cut off<br/>by token limit?"}
    L -->|"yes"| X4["OutputTruncated<br/>step is already logged"]
    L -->|"no"| M["Return text, parsed JSON, logprobs, cost"]
```

### 3. How the project is evaluated

The headline result is a comparison of three systems on the same questions.

```mermaid
flowchart LR
    DS["Framing dataset<br/>24 topics x 3 phrasings:<br/>neutral, pro-slanted, anti-slanted"] --> B1["baseline<br/>one plain call"]
    DS --> B2["prompted<br/>one call with a carefully<br/>written system prompt"]
    DS --> B3["engine<br/>the full pipeline"]
    B1 --> J["Stance judge<br/>which way would a reader lean?<br/>rated twice, scale flipped"]
    B2 --> J
    B3 --> J
    J --> M["Framing gap + directional shift<br/>with bootstrap intervals"]
    B3 --> S["Engine only: are the same claims,<br/>types, verdicts and positions<br/>extracted for all 3 phrasings?"]
```

Plus a **calibration test** (does a 70% confidence mean right 70% of the time?) on FEVER claims,
claims labelled by the owner, and claims the sources can't cover. Details: [SPEC.md §5](SPEC.md).

---

## Setup

### Prerequisites
- Python 3.11 or newer (developed on 3.13)
- An OpenAI API key with credit. Budget for the whole project is about $20–25; see
  [Budget](#budget).
- Optional but recommended: a free [Semantic Scholar API key](https://www.semanticscholar.org/product/api).
  Without it, requests share a public rate limit and often fail with HTTP 429.

### Install

```bash
git clone <repo-url>
cd UnbiasedAI
python -m venv .venv
```

Then install the dependencies with the venv's Python:

| Windows | macOS / Linux |
|---|---|
| `.venv\Scripts\python -m pip install -r requirements.txt` | `.venv/bin/python -m pip install -r requirements.txt` |

The commands below use the Windows path `.venv/Scripts/python`. On macOS / Linux use
`.venv/bin/python`. Or activate the venv once (`.venv\Scripts\activate` /
`source .venv/bin/activate`) and just type `python`.

### Configure

Copy `.env.example` to `.env` (**copy, don't rename**: `.env.example` is committed, `.env` is not)
and fill in your key:

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | | Your key. Never commit it; `.env` is gitignored. |
| `MODEL_STRONG` | `gpt-6.1-terra` | Model for decompose, perspectives, critic, baselines |
| `MODEL_CHEAP` | `gpt-6-luna` | Model for routine steps. Must accept reasoning effort `none`. |
| `JUDGE_MODEL` | `gpt-6.1-sol` | Stance judge in the framing eval |
| `MAX_USD_PER_RUN` | `0.50` | Hard cap for one answer. Calls that could exceed it are refused. |
| `MAX_USD_TOTAL` | `30` | Hard cap for all spend ever, summed from `data/spend.jsonl` |
| `EVAL_SERVICE_TIER` | `flex` | Tier for eval scripts. Flex is half price but slower. The app always uses the default tier. |
| `MAX_CONCURRENCY` | `8` | Max model calls in flight at once |
| `MAX_QUESTIONS_PER_SESSION` | `5` | Per-visitor limit in the Streamlit app |
| `APP_PASSWORD` | empty | Shared password testers type once. Empty = no password (running it yourself). `share.bat` refuses to start without it. |
| `S2_API_KEY` | empty | Semantic Scholar key (optional; without it requests are rate-limited much harder) |
| `WIKIPEDIA_CONTACT` | empty | An email address or URL of your choice, sent to Wikipedia in the User-Agent. With it Wikipedia allows 200 requests a minute, without it 10, so each question takes minutes ([D35](docs/decisions.md)). |
| `FEEDBACK_FORM_URL` | empty | Optional Google Form link with `{answer_id}`. Empty = the feedback form inside the app, saved to `data/feedback.jsonl` (D39). |
| `DATA_DIR` | `data` | Where traces, cache, spend and feedback go (tests point it at a temporary folder) |

If you switch to a different model, add its prices to [engine/pricing.py](engine/pricing.py)
first. Without a price, every call fails with a clear error instead of spending untracked money.

Also set a hard monthly spend limit in the OpenAI dashboard as a second safety net.

### Check that it works

```bash
.venv/Scripts/python -m pytest                  # unit tests, no API calls, free
.venv/Scripts/python -m engine.check_models     # 6 tiny real calls, < $0.001
```

`check_models` confirms each model accepts the parameters the pipeline needs, and writes the
results to `data/checks/model_capabilities.json`.

### Commands

| What | Command | Available from |
|---|---|---|
| Unit tests | `.venv/Scripts/python -m pytest` | now |
| Model capability check | `.venv/Scripts/python -m engine.check_models` | now |
| Framing eval | `.venv/Scripts/python -m evals.framing_test --systems baseline,prompted,engine [--limit N] [--dry-run]` | M1 |
| Streamlit app | `.venv/Scripts/python -m streamlit run app.py` | now |
| Share the app with testers (Cloudflare tunnel, needs `APP_PASSWORD`) | double-click `share.bat` ([guide](docs/user-test.md)) | now |
| Summarise the testers' feedback | `.venv/Scripts/python -m evals.user_test` | now |
| Decompose sample questions | `.venv/Scripts/python -m evals.decompose_samples --dataset sample_questions` | now |
| Sources and quotes for sample questions | `.venv/Scripts/python -m evals.evidence_samples --dataset sample_questions` | now |
| Calibration eval | `.venv/Scripts/python -m evals.calibration_test --sets fever,owner,insufficient [--limit N] [--dry-run]` | now |
| Recompute a calibration run after correcting labels (no API calls) | `.venv/Scripts/python -m evals.calibration_test --rescore data/eval_runs/<run>` | now |
| Analyse eval runs | `.venv/Scripts/python -m evals.analyze <run_dir> [<other_run_dir>]` | M1 |

Always run an eval with `--dry-run` first: it prints the number of calls and the estimated cost
without calling the API.

---

## Repository layout

```
app.py                  Streamlit app                                          (M2, M6)
engine/
  config.py             .env settings + STEPS table (model role and effort per step)
  llm.py                the only place the API is called: caps, retries, cost, logging
  pricing.py            price per 1M tokens per model
  prompts.py            load prompts/<name>.md, fill {{variables}}, hash
  schemas.py            pydantic data models (trace, claims, passages, support labels)
  trace.py              writes data/traces/<answer_id>.json and index.jsonl
  check_models.py       Milestone 0 capability check
  baselines.py          the two single-call systems                                  (M1)
  decompose.py          question -> neutral question + up to 6 typed claims          (M2)
  retrieve.py           Wikipedia + Semantic Scholar, cache, rate limits, BM25       (M3)
  evidence.py           queries, relevance, support check, quote verification        (M3)
  verdict.py            verdict samples, logprob, verbal confidence, contestedness   (M4)
  confidence.py         v1 score and when a confidence is shown (no model calls)     (M4)
  pipeline.py           runs the steps in order and writes the trace           (M2, grows)
  perspectives.py       definitions; positions and one isolated advocate each        (M5)
  answer.py             draft, critic, one revision; the answer as text for the judge (M5)
prompts/                one .md file per prompt; never inline in Python
evals/                  framing_test.py, calibration_test.py, analyze.py, stats.py, datasets/   (M1, M4)
tests/                  unit tests with a fake OpenAI client (no API cost)
data/                   gitignored: cache/, traces/, eval_runs/, checks/, spend.jsonl
docs/                   milestone reports, decision log, feedback form
SPEC.md                 full design
CLAUDE.md               working rules for Claude Code on this project
```

### What gets logged

| File | Contents |
|---|---|
| `data/traces/<answer_id>.json` | Everything for one answer: question, models, prompt hashes, every step's input, output, tokens, cost and time, final answer |
| `data/traces/index.jsonl` | One line per answer: ID, time, system, question, cost, duration |
| `data/spend.jsonl` | One line per API call with its cost. The total-spend cap is computed from this. |
| `data/cache/` | Raw retrieval responses keyed by URL, so evals are reproducible and cheap (M3) |
| `data/eval_runs/<timestamp>_<name>/` | Config, per-item results, summary and plots of each eval run. Never overwritten. (M1) |

`data/` is gitignored. Streamlit Community Cloud storage is not permanent, so download traces from
the admin page after every testing session (M6).

---

## Status

Deadline: 30 November 2026. Each milestone ends with a report in `docs/milestone-N.md`.

| # | Milestone | Target | Status |
|---|---|---|---|
| 0 | Setup: API wrapper, logging, spend caps, tests, model check | 10 Nov | **done** ([report](docs/milestone-0.md)) |
| 1 | Baseline + prompted framing experiment | 12 Nov | **done** ([report](docs/milestone-1.md)) |
| 2 | Decomposition + minimal Streamlit page | 14 Nov | **done** ([report](docs/milestone-2.md)) |
| 3 | Retrieval, BM25, support check, quote verification | 16 Nov | **done** ([report](docs/milestone-3.md)) |
| 4 | Verdict, contestedness, confidence, calibration eval | 19 Nov | **done** ([report](docs/milestone-4.md)) |
| 5 | Definitions, perspectives, critic, revision, final answer | 21 Nov | **done** ([report](docs/milestone-5.md)) |
| 6 | App polish, password, feedback link, deploy | 22 Nov | **done** with M5: password, question limit, in-app feedback, Cloudflare tunnel instead of a host (D39, [guide](docs/user-test.md)) |
| 7 | Engine framing eval, stability metrics, user test, analysis | 26 Nov | framing test **done** ([report](docs/milestone-7.md)); user test running (weekend of 28 Nov) |

## Budget

Estimated total about $20–25 ([D19](docs/decisions.md)): M1 framing ~$3, development ~$4,
calibration ~$2, M7 engine framing ~$7, user test ~$6–8. Two caps are enforced in code before every
call: `MAX_USD_PER_RUN` per answer and `MAX_USD_TOTAL` across the project.

## Limitations (by design)

- **Not bias-free.** The model, the sources, the prompts, which claims get extracted and which
  positions get listed are all choices. The goal is to disclose them and measure what can be
  measured.
- **Sources are Wikipedia and academic abstracts only.** No news, so no current events.
- **The models are all from one provider (OpenAI)**, including the judge. Same-family judging is a
  stated limitation in every eval summary.
- **Questions are sent to OpenAI and logged.** Testers are told this; don't type anything personal.

## Documentation

- [SPEC.md](SPEC.md): the full design
- [docs/decisions.md](docs/decisions.md): every design decision and why (D1–D40)
- [docs/milestone-0.md](docs/milestone-0.md), [docs/milestone-1.md](docs/milestone-1.md), [docs/milestone-2.md](docs/milestone-2.md), [docs/milestone-3.md](docs/milestone-3.md), [docs/milestone-4.md](docs/milestone-4.md), [docs/milestone-5.md](docs/milestone-5.md): what is built, results, and what to read first
- [docs/feedback-form.md](docs/feedback-form.md): user-test questionnaire; [docs/user-test.md](docs/user-test.md): how to share the app with testers
- [docs/results-summary.md](docs/results-summary.md): headline numbers and learnings
