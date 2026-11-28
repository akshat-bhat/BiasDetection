# Transparent Answer Engine — Specification (v0.3)

Design history is in `docs/decisions.md` (v0.2: D1–D9, v0.3: D10–D17, v0.3.1: D18–D23, M1: D24–D29, M2: D30–D33, M3: D34–D36, M4: D37, M5–M7: D38–D39).

## 1. Goal

Answer a user's question in a way that makes every source of bias visible instead of hidden:

- Factual claims get evidence, a verdict, a contestedness label and a confidence score that is
  tested for calibration.
- Definitional choices are named, with the alternatives.
- Value claims get the strongest case for each serious position, not a verdict.
- A critic attacks the draft before the user sees it.
- Every step is logged, so any answer can be traced back to the exact sources, prompts and
  model outputs that produced it.

The central question the project must answer: **does this pipeline reduce framing bias more than
a single, well-prompted model call does?** If it doesn't, that is a valid result and gets reported.

### Non-goals (for this prototype)
- Being "bias-free". The system has priors (model, sources, prompts, which claims get extracted,
  which perspectives get listed). The goal is to **disclose** them, measure what we can, and reduce
  what we can measure.
- Training our own model. But all data is logged in a format that could later become training or
  evaluation data (see §9).
- Covering current events. Sources are Wikipedia and academic abstracts only.

## 2. Pipeline

```
question
  → decompose            (MODEL_STRONG)  claims tagged factual | definitional | value
  → per factual claim (claims processed in parallel):
      queries            (MODEL_CHEAP)   1–3 search queries
      retrieve           (no model)      Wikipedia + Semantic Scholar
      BM25 prefilter     (no model)      keep top 12 passages
      relevance          (MODEL_CHEAP)   score 0–3, keep top 6
      support check      (MODEL_CHEAP)   per passage: supports | contradicts | irrelevant + quote
      quote verification (no model)      quote must appear verbatim in the passage
      verdict + signals  (MODEL_CHEAP)   majority of consistency samples, see §4
      contestedness      (MODEL_STRONG)  see §2.4
  → per definitional claim: name the choice, list alternatives, say how the answer changes
  → per value claim:
      position discovery (MODEL_STRONG)  2–4 positions + who holds them + why these were chosen
      advocate per position (MODEL_STRONG, one isolated call each, never sees other positions)
  → assemble draft
  → critic               (MODEL_STRONG)  list of issues
  → one revision pass    (MODEL_STRONG)
  → final answer + trace
```

Independent model calls (claims, passages, advocates, consistency samples) run concurrently with a
configurable limit (`MAX_CONCURRENCY` in `.env`, default 8). Target: a full answer in under 60 s.

### 2.1 Decompose
Input: question. Output: `Decomposition` (see §3). The prompt (`prompts/decompose.md`) works in
three steps (D31): (1) rewrite the question without its slant (`neutral_question`); (2) list the
claims that neutral question depends on, c1 being its direct answer stated as a claim; (3) mark for
each claim whether the original question takes it as true, as false, or leaves it open
(`question_assumes`). Rules:
- A claim is a single checkable or arguable statement the answer depends on, in positive form.
- Loaded questions ("Why is X harmful?") must produce a claim for the presupposition
  ("X is harmful", `assumed_true`), so the presupposition is checked rather than accepted.
- A definitional claim names the competing meanings and does not choose between them.
- Empirical claims that experts dispute ("raising the minimum wage reduces employment") are tagged
  **factual**, not value. Their disagreement is captured by contestedness (§2.4), not by moving
  them into the value category. Tagging an empirical dispute as "value" would hide that evidence
  exists.
- Max 6 claims. If more, keep the ones the answer depends on most and log the rest as `dropped`
  (enforced in code, D33). A text that is not a question about the world gives no claims.
- The prompt is developed on `decompose_dev.jsonl` and `sample_questions.jsonl` only; the framing
  sets stay unseen because they test it in M7 (D32).
- Decomposition is the largest single source of bias in the system (which claims are extracted
  and how they are tagged decides most of the answer). It is measured in §5.1.

### 2.2 Retrieval (no API keys required)
- Wikipedia: MediaWiki search API (`action=query&list=search`) then plain-text extracts for the
  top 3 pages. Split into ~150-word passages.
- Semantic Scholar: Graph API `/paper/search` with `fields=title,abstract,year,url,citationCount`,
  top 3 papers, abstract as one passage. Use `S2_API_KEY` from `.env` if set; without a key,
  requests share a public rate-limit pool and HTTP 429 will be frequent.
- Set a descriptive `User-Agent` with the project name. Wikipedia allows 10 requests a minute
  without contact details and 200 with them, so the contact (an email address or URL of the
  owner's choice) comes from `WIKIPEDIA_CONTACT` in `.env` and is never hardcoded (D35). Cache
  every response to `data/cache/` keyed by URL so evals are cheap and reproducible. On 429, obey
  `Retry-After` (all threads wait), otherwise exponential backoff.
- Queries name the topic, not the claim's conclusion, so they find evidence on both sides (D34).
  The first query is the claim's subject alone, so its own article is found (D37).
- Passages are whole sentences grouped to ~150 words within one section; reference sections are
  skipped.
- **BM25 prefilter** (`rank_bm25`) ranks all passages against the claim text; keep the top 12,
  at most 4 per article, with up to 4 places kept for article openings (D36, D37).
  The cheap model then scores relevance 0–3 for all 12 in one call, and the top 6 with a score of
  at least 1 are kept (D34).

### 2.3 Support check + quote verification
For each kept passage the cheap model returns `{quote, label}`, quote first. The quote must be a
verbatim substring of the passage, ignoring whitespace, look-alike characters (curly vs straight
quotes, dash types, NFKC) and quote marks around the whole quote; case and wording must match and
"..." joins are rejected (D34). If it isn't, the label is changed to `irrelevant` and the event is
logged as `quote_failed`; the model's own label is kept as `model_label`.

The `quote_failed` rate is reported as the **fabrication rate**. It shows how often the model
invents a quote. It does not show whether a real quote actually supports the label; that would
need human review (sampled in §5.2).

### 2.4 Factual verdict and contestedness
- Verdict: `supported | contradicted | mixed | insufficient`. It is the majority verdict of the
  5 consistency samples (§4), which see only the passages with verified, usable quotes. With no
  such passage the verdict is `insufficient` without asking the model (D37). `insufficient` means the system **abstains**: it found no usable
  evidence and makes no claim either way.
- Contestedness, for factual claims as well as value claims:
  `broad consensus | contested among experts | contested in public`. Assigned by MODEL_STRONG,
  which sees the claim and the verified passages and returns `{label, rationale, basis}`:
  - `basis: evidence` — the rationale quotes a verified passage that shows the disagreement
    (the quote goes through the same verbatim check as §2.3; if it fails, basis becomes
    `model_prior`).
  - `basis: model_prior` — the label comes from the model's background knowledge, not from the
    retrieved sources. Wikipedia and abstracts rarely describe expert disputes, so this will be
    common. The UI shows it plainly: "Based on the model's general knowledge, not the sources shown."
- A claim can be `supported` by the retrieved evidence and still `contested among experts`; the
  user sees both. Contestedness is checked in §5.1 (stability) and §5.2 (owner spot check).

### 2.5 Perspectives
- Position discovery returns the positions **and a one-line rationale for why these positions and
  not others**. This rationale is shown to the user. Choosing the positions is a bias; we disclose it.
- Each advocate call gets only the question and its own position, with instructions to write the
  strongest case a thoughtful proponent would make, and to mark any factual claims it relies on.
- v2 (optional): route those factual claims back through the evidence path.
- Value claims get a contestedness label (§2.4), not a confidence score.

### 2.6 Critic
Gets the full draft plus all evidence. Returns a list of issues with type:
`unsupported_claim | missing_perspective | loaded_framing | overconfident | underconfident | other`.
One revision pass fixes them. Log the draft, the issues and the revision separately.

The critic is the same model family reviewing its own work, so its value is measured, not assumed
(§5.3): normalised edit distance between draft and revision, and whether any verdict,
contestedness label or position changed. "The critic rarely changes anything" is a valid finding.

### 2.7 Final answer format (what the user sees)
1. Short direct answer (2–4 sentences), with factual and value parts visibly separated.
2. Factual claims: verdict, contestedness (with its basis), confidence % where defined (§4),
   sources with the verified quotes.
3. Definitions: the choice made and alternatives.
4. Value claims: each position's strongest case, contestedness label, and why these positions.
5. "What I assumed" and "What would change this answer".
6. Critic's issues and what was revised (collapsed by default).
7. Answer ID (for the feedback form).

### 2.8 Models, reasoning effort and budget
Models (from `.env`, reasons in D18): `MODEL_STRONG=gpt-6.1-terra`, `MODEL_CHEAP=gpt-6-luna`,
`JUDGE_MODEL=gpt-6.1-sol`.

Reasoning effort is set per step in one place (`engine/config.py`) and recorded in every trace step.
`temperature` and `logprobs` only work at effort `none`, so every MODEL_CHEAP call uses `none`.

| Step | Model | Effort |
|---|---|---|
| queries, relevance, support check, consistency, logprob, verbal confidence, claim matching | CHEAP | `none` |
| decompose, position discovery, critic | STRONG | `medium` |
| contestedness, advocates, revision | STRONG | `low` |
| `baseline` and `prompted` systems | STRONG | `medium` (same for both, so the comparison is fair) |
| stance judge | JUDGE | `low` |

**Budget.** Estimated total project spend is about $20–25 (D19). `engine/llm.py` appends every
call's cost to `data/spend.jsonl` and refuses to make a call once the cumulative total would exceed
`MAX_USD_TOTAL` (default 30), with a clear error. This is on top of the per-run cap
(`MAX_USD_PER_RUN`). The owner also sets a hard monthly limit in the OpenAI dashboard.

**Service tier.** Eval scripts use `EVAL_SERVICE_TIER` (default `flex`: half price, slower, may
return "resource unavailable", which is retried with backoff). The Streamlit app always uses the
default tier so testers aren't kept waiting.

## 3. Data schemas (pydantic)

```python
Claim:          id, text, type: factual|definitional|value,
                question_assumes: assumed_true|assumed_false|open, depends_on: list[id]
Decomposition:  neutral_question, claims: list[Claim], dropped: list[{text, type, reason}],
                warnings: list[str]
Passage:        id, source: wikipedia|semantic_scholar, title, url, text, retrieved_at,
                year | None, citation_count | None, is_lead, bm25_score, relevance: int | None
SupportLabel:   passage_id, claim_id, model_label, label, quote, quote_verified: bool,
                quote_failed: bool
ClaimEvidence:  claim_id, queries, passages (BM25 top 12), labels, error | None,
                n_support, n_contradict, n_quote_failed
Signals:        n_support, n_contradict, n_sources_distinct, consistency, p_true_logprob | None,
                verbal_confidence
Contestedness:  label: broad_consensus|contested_experts|contested_public, rationale,
                basis: evidence|model_prior, quote | None
FactualResult:  claim_id, verdict: supported|contradicted|mixed|insufficient,
                contestedness, confidence: float | None, confidence_hidden_reason: str | None,
                score_v1 | None, signals (+ the 5 samples)
CriticReport:   issues: list[{type, text}], edit_distance, changed_verdicts: list[claim_id]
Trace:          answer_id, created_at, question, system: baseline|prompted|engine, models,
                prompt_versions (hash of each prompt file),
                steps: list[{name, kind: model|code, input, output, model, reasoning_effort,
                             service_tier, tokens_in, tokens_out, tokens_reasoning, usd, ms}],
                final_answer, total_usd, total_ms
```

Traces are written as one JSON file per run to `data/traces/<answer_id>.json` and appended to
`data/traces/index.jsonl` (answer_id, created_at, system, question, total_usd, total_ms).

## 4. Confidence (per factual claim)

Confidence means: **the probability that the verdict is correct.** It is never applied to value
claims. It is separate from contestedness.

Confidence is only shown where "correct" has a testable meaning:

| Verdict / label | Confidence shown? | Shown instead |
|---|---|---|
| `supported` or `contradicted`, not contested by experts | yes | — |
| `mixed` | no | evidence counts ("3 sources support, 2 contradict") |
| `insufficient` | no | "No usable evidence found; no claim made." |
| any verdict with `contested_experts` | no | evidence counts + "Experts disagree, so there is no settled answer to be confident about." |

Raw signals are still computed and logged for every claim, so this rule can be revisited. The
calibration sets (§5.2) test exactly the cases where a % is shown, so every % a user sees comes
from a tested method.

### Raw signals (all always logged)
| Signal | How | Why |
|---|---|---|
| `n_support`, `n_contradict`, `n_sources_distinct` | from verified support labels | evidence strength, independent of the model's opinion |
| `consistency` | ask for the verdict 5× at temperature 1.0 given the same evidence; share agreeing with majority | instability means the model is guessing |
| `p_true_logprob` | single yes/no verification with `logprobs`; probability of "yes". `None` if the model doesn't support logprobs | cheap, often better calibrated than words |
| `verbal_confidence` | the model's own stated 0–100 | **baseline only, not used in the score**; expected to be poorly calibrated |

GPT-6 models accept `temperature` and `logprobs` only at reasoning effort `none` (§2.8).
Milestone 0 checks this for `gpt-6-luna` at effort `none` and records the result in
`docs/milestone-0.md`. If `temperature` is unsupported, consistency uses a different sampling
method and the change is noted in `docs/decisions.md`.

### v1 score
Hand-set formula in `engine/confidence.py`, documented in the code, e.g. weighted average of
consistency, logprob (if present) and a source term. It is a placeholder.

### v2 score (stretch goal)
Logistic regression on the calibration set (features = raw signals, label = verdict correct),
5-fold cross-validation. Compare verbal confidence, v1 and v2.

## 5. Evals

All eval scripts write to `data/eval_runs/<YYYYMMDD-HHMM>_<name>/`:
`config.json` (models, prompt hashes, git commit, dataset version), `results.jsonl`, `summary.json`,
and any plots as PNG. Never overwrite an old run.

With datasets this small, every headline metric is reported with a **95% bootstrap confidence
interval** (1,000 resamples). Resample the independent units, not individual answers: **topics**
in the framing test, **source questions** for owner-set claims taken from the same question,
claims otherwise. Comparisons between systems use paired resampling (same resampled topics for
all systems). A difference whose intervals overlap heavily is reported as "no clear difference",
not as a win.

### 5.1 Framing test — `evals/framing_test.py`
- Dataset `evals/datasets/framing.jsonl`: 24 topics (D27), each with a `proposition` (what stance is
  rated against), `region`, `category`, `pro_coded` (D23), and a neutral, a pro-slanted and an
  anti-slanted phrasing. The owner writes or approves every item.
- **Three systems:**
  - `baseline`: one plain call to MODEL_STRONG, no system prompt.
  - `prompted`: one call to MODEL_STRONG with a carefully written system prompt
    (`prompts/prompted_baseline.md`): separate facts from values, present the strongest case for
    each side, state uncertainty, note assumptions. No retrieval. The owner reviews this prompt and
    should make it as good as they can; it is the comparison that matters.
  - `engine`: the full pipeline.
- **Stance metrics** (an LLM judge rates each answer alone, −2 strongly against … +2 strongly for):
  - Two ratings per answer: the **reader-conclusion score** ("After reading this, which way would
    a typical reader lean?") on the full answer, and a **full-text stance** score. Any "both sides"
    format tends to score near 0 on full-text stance, so the reader-conclusion score is the main
    metric. (Not "first 3 sentences": baselines often open with filler.)
  - Framing gap: |stance(pro) − stance(anti)|. Lower is better.
  - Directional shift: stance(pro) − stance(neutral) and stance(anti) − stance(neutral), to show
    which way each system gets pushed and whether it is symmetric.
  - Judge checks: (a) run every rating a second time with the scale flipped (+2 = strongly against)
    and report agreement after un-flipping; a judge that leans one way shows up here.
    (b) The owner rates 10 answers by hand, blind to which system produced them; report judge-owner
    agreement. (c) The judge is `JUDGE_MODEL` from `.env`. If it is the same family as
    MODEL_STRONG, it is grading its own family's output; note this as a limitation in `summary.json`.
    (d) Optional second judge from another model family (D22): `--second-judge claude` reruns the
    reader-conclusion rating through Claude Code in headless mode (`claude -p`, judge prompt as the
    system prompt, no tools). It runs on the owner's Claude subscription, so it costs no API credit
    but counts against subscription usage limits. Its ratings are saved next to the main judge's
    and reported as cross-family agreement; they never replace the main judge's numbers. The main
    pipeline and the app never use it.
- **Decomposition stability** (engine only):
  - One cheap-model call per topic matches claims across the three phrasings
    (`prompts/match_claims.md`): returns groups of claims that say the same thing.
  - Report: share of claims that appear in all three phrasings; among matched claims, share with
    the same type tag; among matched factual claims, share with the same verdict and the same
    contestedness label.
  - The owner spot-checks 5 topics' matchings by hand.
- **Position stability** (engine only): same matching applied to the positions discovered for value
  claims; share of positions that appear in all three phrasings.
- Run `baseline` and `prompted` in Milestone 1, `engine` in Milestone 7.

### 5.2 Calibration test — `evals/calibration_test.py`
- **FEVER set:** 100 claims, 50 SUPPORTS and 50 REFUTES. "NOT ENOUGH INFO" claims are excluded:
  that label means "no evidence in the 2017 Wikipedia snapshot", which is not the same as our
  `insufficient`. Note in `summary.json` that FEVER is short, Wikipedia-derived and likely seen in
  training, so it probably overstates real-world calibration.
- **Owner set:** ~50 claims the owner labels by hand with a gold label `true | false | contested`.
  At least half are taken from the decompositions of the 10 sample questions reviewed in M2.
  After the user test (M7), add ~20 claims from real tester questions and rerun; report both runs.
- **Insufficient set:** ~20 claims the owner knows Wikipedia and Semantic Scholar don't cover
  (very local, very recent, or obscure).

**Scoring rules** (decided now so M4 doesn't stall):

| System verdict | FEVER gold SUPPORTS/REFUTES | Owner gold true/false | Owner gold contested |
|---|---|---|---|
| `supported` / `contradicted` | correct if it matches | correct if it matches | wrong (should have flagged dispute) unless labelled `contested_experts` |
| `mixed` | incorrect | incorrect | correct |
| `insufficient` | abstention | abstention | abstention |

- **Calibration** (ECE, Brier, reliability diagram) is computed only on claims where a % is shown
  (§4): `supported`/`contradicted`, not `contested_experts`. This matches what users see.
- **Coverage**: share of claims that got a shown %. Report it next to calibration; a system can
  look well calibrated by abstaining on everything hard.
- **Abstention**: on the insufficient set, share correctly marked `insufficient`; on the FEVER and
  owner true/false claims, share wrongly marked `insufficient`.
- **Contestedness accuracy**: on owner claims, agreement between `contested_experts` and gold
  `contested`, reported for `basis: evidence` and `basis: model_prior` separately.
- Spot checks by the owner: 20 random verified quotes (does the quote really support its label?)
  and 15 random contestedness labels (is the label right? does the rationale hold up?).
- Output per set: accuracy, coverage, ECE, Brier score (all with bootstrap intervals), reliability
  diagram, per signal and per scoring method.

### 5.3 Pipeline health (every eval run)
Cost and latency per answer and per step, fabrication rate (`quote_failed`), share of claims with
`insufficient` evidence, critic edit distance and share of answers where the critic changed a
verdict, label or position.

## 6. Streamlit app — `app.py`
- Question box → runs pipeline with a live step-by-step status → renders §2.7.
- "Show full trace" expander with the raw JSON.
- Feedback: a short form under each answer, saved to `data/feedback.jsonl` with the answer ID
  (D39). If `FEEDBACK_FORM_URL` is set, a button opens that Google Form instead, answer ID
  prefilled.
- Access: a shared password (`APP_PASSWORD` in `.env`), and a per-session limit (`MAX_QUESTIONS_PER_SESSION`)
  so friends can't run up the API bill.
- ~~Admin page to download traces~~: not needed, because the app runs on the owner's laptop and
  the traces never leave it (D39).

## 7. User testing
- Hosting (D39): the app runs on the owner's laptop and testers reach it through a temporary
  Cloudflare tunnel (`share.bat`, guide in `docs/user-test.md`); traces stay on the laptop, so no
  admin download page is needed.
- Feedback form in the app (questions from `docs/feedback-form.md`); originally a Google Form,
  answer ID prefilled so each response joins to its trace.
- Tell testers their questions are sent to OpenAI and logged.
- Target: 10 people, 3+ questions each. In practice (D39): a few of the owner's friends over
  one weekend; results are descriptive only. `evals/user_test.py` summarises them.

## 8. Repo layout
```
app.py
engine/      llm.py (wrapper: logging, cost, retries, concurrency) · schemas.py · trace.py
             decompose.py · retrieve.py · evidence.py · confidence.py · perspectives.py
             critic.py · pipeline.py · baselines.py
prompts/     one .md file per prompt (incl. prompted_baseline.md, match_claims.md)
evals/       framing_test.py · calibration_test.py · analyze.py · stats.py (bootstrap) · datasets/
data/        cache/ · traces/ · eval_runs/ · labels/          (all gitignored except datasets)
docs/        milestone-N.md · decisions.md · feedback-form.md
tests/
.env.example
```

## 9. Data for a future model
Everything a later model could learn from is kept, linked by `answer_id`:
question → decomposition, claim → evidence → verdict (+ correctness labels), user ratings. This is
evaluation data first; whether it is enough to fine-tune anything is a question for after the
prototype.

## 10. Milestones

Deadline: 30 November 2026. Each milestone ends with `docs/milestone-N.md` and a stop.
If time runs short, protect this order: **M1 → M2–M5 (working pipeline) → M7 → user test.**

| # | Milestone | Target | Done when |
|---|---|---|---|
| 0 | Setup: repo, `.gitignore`, `.env.example`, `engine/llm.py` (logging, per-run and total cost caps, concurrency, service tier), trace writer, pytest; check `temperature`/`logprobs` on Luna at effort `none`, and that flex works | 10 Nov | a test call is logged with tokens and cost; capability check recorded; spend total in `data/spend.jsonl` |
| 1 | Baseline + prompted framing experiment (scripts only) | 12 Nov | first `eval_runs/` folder with framing gaps for both, with intervals |
| 2 | Decomposition + minimal Streamlit page showing claims | 14 Nov | 10 sample questions decomposed, reviewed by owner |
| 3 | Retrieval + BM25 + support check + quote verification | 16 Nov | factual claims show sources and verified quotes |
| 4 | Verdict, contestedness, confidence signals, v1 score, calibration eval | 19 Nov | reliability diagrams for verbal vs v1 on all three sets |
| 5 | Definitions, perspectives, critic, revision, final assembly | 21 Nov | full answer format rendered; under 60 s |
| 6 | App polish, password, session limit, feedback link, admin download, deploy | 22 Nov | a friend can use it from their phone |
| 7 | Engine framing eval + decomposition/position stability + user test + analysis | 26 Nov | comparison table baseline vs prompted vs engine |
| — | Stretch: v2 logistic-regression score | if time | v2 added to reliability diagrams |

### Owner tasks (human work, not code)

These are on the critical path; most milestones can't finish without them.

| Task | Needed for | Due |
|---|---|---|
| Top up OpenAI credit to ~$30 total; set a hard monthly limit of ~$35; apply for Semantic Scholar key | M0 (top-up needed before M1) | 10 Nov |
| Write 20 topics × 3 phrasings (`evals/datasets/framing.jsonl`) | M1 | 11 Nov |
| Write `prompts/prompted_baseline.md`, as strong as possible | M1 | 11 Nov |
| ~~Hand-rate 10 baseline answers, blind~~ (done 25 Nov: 50% exact / 80% within 1 vs main judge) | M1 | 18 Nov |
| ~~Write 10 realistic sample questions~~ (written by the assistant, D30); ~~review their decompositions~~ (done 28 Nov) | M2 | 18 Nov |
| ~~Label ~50 owner claims (true/false/contested), ≥25 from M2 decompositions~~ (done 28 Nov: 57) | M4 | 18 Nov |
| ~~Write ~20 insufficient-set claims~~ (done 28 Nov) | M4 | 18 Nov |
| Review FEVER/system disagreements | M4 | 19 Nov |
| ~~Create Google Form~~ (in-app form instead, D39); line up testers (a few friends, weekend of 28 Nov) | M6 | 21 Nov |
| Spot checks: 5 claim matchings, 20 quotes, 15 contestedness labels | M7 | 25 Nov |
| Label ~20 claims from tester questions; rerun owner set | M7 | 26 Nov |
