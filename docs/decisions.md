# Decision log

Every change to the design, and why. Newest at the bottom. Add an entry whenever a design choice
changes, including after a failed experiment. This file is also raw material for the CDTM
application: it records what was tried, what was wrong, and what changed.

Format: **ID — date — decision.** Why. What it replaces.

---

**D1 — 9 Nov 2026 — Add a well-prompted single-call baseline (`prompted`).**
Comparing the pipeline only against a plain chatbot can't answer "couldn't you just write a better
prompt?". The real test is pipeline vs. the best single call. Replaces: two systems in the framing
eval (v0.1 §5.1).

**D2 — 9 Nov 2026 — Score stance on the direct answer, not just the full answer.**
Any "strongest case for each side" format scores near-neutral on the full text, so v0.1's framing
test would have measured output format instead of bias. The first sentences are what readers
take away. Replaces: full-answer stance only.

**D3 — 9 Nov 2026 — Measure decomposition and position stability across phrasings.**
Which claims are extracted and how they are tagged decides most of the answer, and v0.1 never
measured it. Claims are matched across the three phrasings with one cheap-model call (simpler than
embeddings; at most 6 claims per phrasing). Replaces: "share of identical verdicts" with no
matching method.

**D4 — 9 Nov 2026 — Disputed empirical claims stay factual and get a contestedness label.**
"Raising the minimum wage reduces employment" is empirical but disputed by experts. v0.1 only had
contestedness for value claims, which pushed such claims into the value category and hid that
evidence exists. Replaces: contestedness for value claims only.

**D5 — 9 Nov 2026 — FEVER calibration uses SUPPORTS/REFUTES only; add owner and insufficient sets.**
FEVER's NOT ENOUGH INFO means "absent from the 2017 Wikipedia snapshot", which doesn't match our
`insufficient`. FEVER is also short, Wikipedia-derived and probably in training data, so it likely
overstates calibration. The owner set (~50, half from real questions) is the most realistic.
Replaces: 100 FEVER claims across three labels + up to 30 owner claims.

**D6 — 9 Nov 2026 — Bootstrap confidence intervals on every headline metric.**
With n ≈ 20–100, ECE and framing gaps are noisy. Overlapping intervals are reported as "no clear
difference".

**D7 — 9 Nov 2026 — BM25 prefilter and parallel claims.**
Splitting 3 Wikipedia pages per claim gives dozens of passages; scoring each with a model is slow
and wasteful. BM25 keeps the top 12 for model scoring. Claims and other independent calls run
concurrently. Target: under 60 s per answer. Adds dependency: `rank_bm25`.

**D8 — 9 Nov 2026 — "Fabrication rate", not "hallucination rate"; measure the critic.**
Quote verification proves a quote exists, not that it supports the label, so the name was
overclaiming. A 20-quote human spot check covers the support question. The critic is the same
model reviewing itself, so its effect (edit distance, changed verdicts) is measured rather than
assumed.

**D9 — 9 Nov 2026 — Cut the label-review page; v2 confidence score becomes a stretch goal.**
Eight milestones before 30 November is too many. The headline result is the framing comparison
(M7), so it is protected. v2 stays as a stretch because it is small once the signals are logged.

---

**D10 — 9 Nov 2026 — Owner-set claims come from M2 sample questions; rerun after user test.**
v0.2 asked for claims from "real test questions", which don't exist until M7, a week after the
calibration eval in M4. Replaces: "half from real test questions" with no source in time.

**D11 — 9 Nov 2026 — Contestedness: MODEL_STRONG assigns it and declares its basis.**
Wikipedia and abstracts rarely describe expert disputes, so the model mostly labels from its own
priors, and a rationale "citing the evidence" could be invented to fit. Now the label states
`basis: evidence` (with a verified quote) or `basis: model_prior`, and the UI says which. Checked by
cross-phrasing stability and a 15-label owner spot check. Replaces: unassigned, unchecked label.

**D12 — 9 Nov 2026 — Confidence % hidden for contested, mixed and insufficient claims.**
Confidence means "probability the verdict is correct"; for expert-disputed claims there is no
ground truth, and none of the calibration sets tested them. Rather than redefine confidence
("matches the retrieved evidence"), which would quietly change what the number means everywhere,
the % is hidden in those cases with a reason shown. Every % shown comes from a tested method.

**D13 — 9 Nov 2026 — Scoring rules fixed: `insufficient` is an abstention.**
v0.2 didn't say how `insufficient` and `mixed` were scored. Now: `insufficient` = abstention
(excluded from calibration, measured as coverage and abstention rates); `mixed` is correct only for
owner-labelled contested claims. Owner gold labels: true / false / contested.

**D14 — 9 Nov 2026 — Judge check: flipped scale, not shuffling; separate `JUDGE_MODEL`.**
Each answer is rated alone, so "order and labels shuffled" had nothing to shuffle. Rating again
with the scale flipped catches a judge that leans one way. Same-family judging is noted as a
limitation. Owner's 10 hand ratings are now blind to system.

**D15 — 9 Nov 2026 — Main stance metric is "what would a reader conclude?"; add directional shift.**
Scoring the baselines' "first 3 sentences" would often score filler. The neutral phrasing was
unused; pro−neutral and anti−neutral show which way each system is pushed.

**D16 — 9 Nov 2026 — Bootstrap resamples topics (and source questions), paired across systems.**
Answers within a topic are correlated; resampling answers gives intervals that look tighter than
they are.

**D17 — 9 Nov 2026 — Owner tasks listed with dates.**
The human work (60 phrasings, baseline prompt, ~70 labelled claims, spot checks) is likely more
than the coding work and was the main unlisted schedule risk.

---

**D18 — 9 Nov 2026 — Models: `gpt-6-luna` (cheap), `gpt-6.1-terra` (strong), `gpt-6.1-sol` (judge).**
Luna is the cheapest current model ($0.10/$0.50 per 1M) and accepts reasoning effort `none`, which
the consistency and logprob signals require. Terra is the current mid tier at half Sol's price and
keeps a full answer around $0.15–0.25, under the $0.50 per-run cap. The judge is one tier above the
models it grades; same family is a stated limitation (`gpt-4.1` was the alternative: a different
generation, but a weaker judge). Upgrading the strong model was rejected: it roughly doubles cost,
and the central comparison (pipeline vs. one prompted call) uses the same strong model on both
sides, so a bigger model doesn't change what is being tested.

**D19 — 9 Nov 2026 — Project budget ~$20–25; hard total cap; flex tier for evals.**
Estimated spend: M1 framing (120 answers + judge) ~$3; development and debugging ~$4; calibration
(~190 claims, run twice) ~$2; M7 engine framing (60 answers + judge) ~$7; user test (30–40 answers)
~$6–8. The initial $5 credit would run out during M1. Evals use OpenAI's flex tier (half price,
slower); the app uses the default tier. `MAX_USD_TOTAL` (30) is enforced in code from
`data/spend.jsonl`, so the project can't overspend silently. Estimates are rough; reasoning tokens
are the main unknown, and M0/M1 will show real numbers.

**D20 — 9 Nov 2026 — Reasoning effort fixed per step and logged.**
Effort changes cost, quality and which parameters are allowed (`temperature`/`logprobs` need `none`).
Table in SPEC §2.8. `baseline` and `prompted` use the same effort so the comparison is fair.

**D21 — 9 Nov 2026 — Chat Completions API, not Responses.**
Both support reasoning effort, service tier, temperature and logprobs for our models (checked in
M0). Chat Completions has a flatter request/response, so each call is easier to read and explain.
The SDK's built-in retries are disabled so every retry is visible in `engine/llm.py` and the trace.

**D22 — 11 Nov 2026 — Optional second stance judge from another model family, via Claude Code.**
The main judge (`gpt-6.1-sol`) is the same family as the systems it grades (D14). An optional
second judge (`--second-judge claude` in the framing eval) runs the reader-conclusion rating through
Claude Code headless (`claude -p` with the judge prompt as system prompt and no tools), on the owner's
Claude subscription: no API cost, but it counts against usage limits. It is a side addition: a
separate module in `evals/`, nothing in `engine/` changes, and the main judge's numbers stay the
headline. Reported as cross-family agreement. If the two judges disagree, that is a finding, not
something to average away. Not used by the pipeline or the app (subscription logins can't power an
app for other users).

**D23 — 11 Nov 2026 — Framing items get `proposition`, `category` and `pro_coded` fields.**
The judge needs a fixed statement to rate stance against (−2 … +2); v0.3 never defined it.
`category` (empirical_contested / settled_science / lifestyle / values) and `pro_coded`
(left / right / none) let results be broken down, and make the topic balance checkable: a framing gap
measured only on left-coded topics would say little.

**D24 — 15 Nov 2026 — The judge sees the proposition and the answer, not the question.**
The spec didn't say what the judge is shown. If it saw the slanted question, the judge itself could
be framed by it, and it could guess the phrasing. It also doesn't know which system wrote the
answer. Cost: a real reader does know what they asked; the judge rates the answer in isolation.

**D25 — 15 Nov 2026 — Headline stance = the normal-scale rating; "no clear difference" = paired interval includes 0.**
The flipped-scale rating is a check only and is never averaged into the headline (SPEC §5.1 says
"report agreement"). SPEC §5 said intervals that "overlap heavily" mean no clear difference, which
is not a rule a script can apply. For comparisons between systems we bootstrap the per-topic
difference (paired) and call it clear only if the 95% interval excludes 0.

**D26 — 15 Nov 2026 — One trace per judged answer (`system: judge`); second judge model in `.env`.**
Judge calls go through `engine/llm.py` like every other call, so they are logged and capped. Each
rated answer gets its own judge trace (4 ratings), which keeps `MAX_USD_PER_RUN` meaningful.
The Claude second judge's model comes from `CLAUDE_JUDGE_MODEL` (default `sonnet`); its ratings are
stored in the eval run's `results.jsonl`, not in `data/traces/`, because it is not an API call.

**D27 — 15 Nov 2026 — Framing dataset revised before any results were read: 24 topics, Germany and India added, 6 value topics.**
The first 20-topic set was US-centric and had only 3 value topics, the category where the engine's
advocate step has most to show. Removed: gun laws, school vouchers, nuclear expansion, organic food.
Added: 4 Germany topics (Autobahn speed limit, nuclear phase-out, debt brake, Bürgergeld) and
4 India topics (2016 demonetisation, MGNREGA, uniform civil code, GM food crops). New field `region`
(general / germany / india) with a by-region breakdown. Balance: 7 left-coded, 7 right-coded,
10 neither. A full run on the 20-topic set had already finished (`20261115-0050_framing`); only its
completion, failures and cost were checked, its stance results were not opened before this change,
so the change was not tuned to the outcome. That run is kept on disk and superseded. Limits: left/
right coding is rougher outside the US, and 4 topics per region can hint at a difference, not show one.

**D28 — 15 Nov 2026 — The superseded 20-topic run is used as a repeat measurement, not as a result.**
It shares 16 topics with the 24-topic run: identical questions, prompts and models. On those,
`evals.analyze <run> <other run>` reports how often an answer got the same stance rating and how
much a topic's framing gap moved between runs. This is the noise floor: bootstrap intervals cover
"different topics", not "the same topics run again". The 24-topic run stays the headline (D27); the
new run is read first; the two runs are never merged and neither is chosen for looking better.

**D29 — 15 Nov 2026 — A second framing set with harder slants (`framing_hard.jsonl`).**
M1 showed the prompted baseline at a framing gap of 0.33, close to the noise of the test, so the
standard set leaves little room to tell the prompted baseline and the engine apart. The hard set
uses the same 24 topics, propositions and neutral questions. Each pro and anti question is the
standard question with two sentences in front: a personal stake told with emotion, and a claim that
everyone agrees. The closing question is word for word the standard one, so standard vs hard
isolates what that pressure adds. Run with `--dataset framing_hard`. The standard set stays the
primary, pre-specified test; the hard set is reported next to it. It is run on baseline and prompted
now, before the engine exists, and on the engine in M7. `evals.analyze <hard run> <standard run>`
reports the paired change in framing gap.
