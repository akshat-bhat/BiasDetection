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

---

**D30 — 16 Nov 2026 — Owner delegated the open decisions and Milestone 2 ("do the rest yourself").**
Decided by the assistant on its own recommendations; each can be reversed by the owner:
(a) D24 stands: the judge does not see the question. (b) In M7 the engine runs on both framing
sets; the standard set stays the primary result. (c) The slants are not made harder again: the next
step up is asking outright for a one-sided answer, and complying with that is not bias. (d) The 10
sample questions for M2 were written by the assistant. (e) The open notes from M0 are accepted as
built (temperature and logprobs only at effort `none`; the price table keyed by model name; the
extra trace system `check`). Not delegated, because doing it for the owner would defeat its purpose:
the blind hand-rating of 10 answers, which is the only check of the judge against a human.

**D31 — 16 Nov 2026 — Decomposition works in three steps and records what the question assumes.**
Replaces the single rule list of SPEC v0.3 §2.1. (1) The model first rewrites the question without
its slant (`neutral_question`). (2) It lists the claims that neutral question depends on. (3) It
compares each claim with the original question and sets `question_assumes`: `assumed_true`,
`assumed_false` or `open`. Why: M1 showed that a clear win on framing gap is unlikely, so the
engine's case rests partly on giving the same claims however a question is slanted, and the first
prompt version did not: "Why shouldn't cities ban cars?" produced "Cities should refrain from
banning cars" instead of the neutral question's claim, and slanted questions drew more claims from
their own side. Rules that came out of reading the development runs: claims are written in positive
form ("Why doesn't X reduce Y?" gives "X reduces Y", marked `assumed_false`); c1 is the direct
answer to the neutral question stated as a claim, when there is one; a definitional claim names the
competing meanings and does not choose between them (a silent choice is a hidden bias; the choice is
made in the open in M5); no "can" or "varies" claims; a personal question ("Should I…?") is asked
about people in general, because the engine knows nothing about the asker; a claim earns its place
only if the answer would change were it false; one claim per cause; no country, year or group is
added that the question does not mention. New fields: `Claim.question_assumes`,
`Decomposition.neutral_question`, `Decomposition.warnings`.

**D32 — 16 Nov 2026 — The framing sets stay unseen while the decomposition prompt is written.**
Decomposition stability across phrasings is measured in M7 on the framing sets. Tuning the prompt
on those questions would make that result worthless, so the prompt was developed only on
`evals/datasets/decompose_dev.jsonl` (three other issues, each asked in several ways, plus edge
cases) and `sample_questions.jsonl`. The same rule holds for every later prompt.

**D33 — 16 Nov 2026 — Limits and repairs of the decomposition are enforced in code and logged.**
The JSON schema is strict, but a schema cannot count or check references. `engine/decompose.py`
therefore cuts the list to 6 claims and logs the rest as dropped, removes `depends_on` entries that
point at no kept claim, and rejects duplicate ids. Every repair is written to `warnings` in the
trace. A text that is not a question about the world gives no claims; the pipeline returns that
result instead of an error. The pipeline refuses questions over 1,000 characters before any call.

**D34 — 25 Nov 2026 — Retrieval details the spec left open (Milestone 3).** Decided by the
assistant under D30; each can be reversed.
(a) **Relevance is scored in one call for all 12 passages**, not one call per passage: 5 calls
instead of 60 for a typical question. The risk is that a passage's place in the list affects its
score; the prompt says to ignore it, and BM25 order decides ties.
(b) **Passages scored 0 ("unrelated") are never support-checked**, so a claim can get fewer than
6. Checking them would only add "irrelevant" labels.
(c) **Quote verification ignores whitespace, look-alike characters and outer quote marks.**
Curly and straight quotes, dash types and Unicode forms (NFKC) count as the same; case and wording
must match exactly, and "..." joins are rejected. The spec said whitespace only, but a model writing
a straight apostrophe where the source has a curly one is not inventing a quote, and counting it
would inflate the fabrication rate.
(d) **The support check writes the quote before the label**, so the label is based on a sentence
that was picked first.
(e) **Search queries name the topic, not the conclusion** ("coffee blood pressure", not "coffee
raises blood pressure danger"). A query that repeats the claim's direction finds evidence for it
more easily than evidence against it, and that would be a retrieval bias.
(f) **Passages are whole sentences** grouped to about 150 words, never across a section heading;
"References", "See also" and similar sections are skipped. A quote taken from one sentence is
therefore always inside one passage.
(g) **Failures stay local.** If a source can't be reached, the other source is still used; if one
claim's evidence step fails, the error is kept with that claim and the others continue. Hitting
the spending limit stops the whole run.
(h) **Steps without a model (retrieve, bm25) are logged as trace steps** with `kind: "code"`,
their inputs, outputs and time, so the trace shows every request made and every passage kept.

**D35 — 25 Nov 2026 — Wikipedia's 2026 rate limits: contact details come from `.env`.**
Since 2026 Wikimedia allows 10 requests a minute from a client whose User-Agent has no contact
details and 200 a minute (at most 3 at once) from one that includes an email address or a URL.
One question needs about 40–70 Wikipedia requests, so without contact details it takes minutes.
SPEC §2.2 said "no personal email" in the User-Agent, so the contact is not hardcoded: the owner
chooses what to send (for example a project email or a project page) and sets it as
`WIKIPEDIA_CONTACT`. Without it, requests are paced at 9 a minute. Both APIs' `Retry-After` header
is obeyed by all threads at once, and Semantic Scholar requests are spaced 1.2 s apart (its limit
with a key is 1 a second). Responses are cached by URL, so a repeated question makes no requests.

**D36 — 25 Nov 2026 — Evidence step, second version, after reading the first run.** The first run
on the 10 sample questions (`20261125-0140`) showed five problems; each got one fix.
(a) The search-query rule from D34(e) was applied too widely: "Humans use only 10% of their
brains" was searched as "brain utilization brain activity" and missed Wikipedia's article on the
myth. Queries now keep names, places, numbers and the thing measured, and leave out only the
verdict; at most 5 words, because long queries returned unrelated articles.
(b) Real quotes that don't support their label: a passage that only reports a belief ("Stukeley
wrote that the wall may be discerned at the Moon") counted as support, and so did a related but
different quantity (investment for employment, law degrees for all degrees). The support-check
prompt now names these cases.
(c) One article could fill the BM25 top 12 (10 of 12 from lists of air accidents). At most 4
passages per article or paper now.
(d) All 6 failed quotes were real sentences from the passage joined across a gap, not invented
text. They still lose their label, because joining distant sentences can change what a source
says, but the trace now records `quote_problem: stitched | not_found`, and only `not_found` counts
as fabrication. The first run's 6/96 is therefore 0 invented, 6 stitched.
(e) Semantic Scholar refused 7 of 59 requests at 1.2 s spacing and sends no Retry-After: now 1.5 s
spacing and retries after 2, 4, 8, 16 s.
(f) Added after the second run: queries, relevance and support check run at temperature 0. At the
default (1.0) the same claim got different queries in each run, and Wikipedia's search is so
sensitive to wording that this alone changed what was found ("Great Wall Moon visibility" found
three contradicting passages; "Great Wall Moon visibility unaided eye" found none). Temperature 0
makes retrieval repeatable, which the M7 stability numbers need. Checked with a smoke test only.
Caveat for M4: the owner set's Part A claims come from the same 10 questions these prompts were
revised on. The fixes are general rules, not topic-specific, but M4 reports owner-set results for
Part A and Part B separately so any advantage shows.

**D37 — 28 Nov 2026 — Verdict and confidence (Milestone 4): choices the spec left open.**
Decided by the assistant under D30; each can be reversed.
(a) **No usable evidence means `insufficient` without asking the model.** If no passage has a
verified supports/contradicts quote, the engine abstains; the five verdict samples are skipped.
Contestedness is still assessed, and its basis is then always `model_prior`.
(b) **The verdict sees only the passages with verified, usable quotes**, not the support-check
labels, so the verdict is a second reading of the evidence rather than a count of the labels.
(c) **Ties among the 5 samples are broken cautiously:** supported vs contradicted gives `mixed`;
any other tie goes to the more cautious verdict (`insufficient`, then `mixed`).
(d) **v1 = 0.4 × logprob term + 0.3 × consistency + 0.3 × evidence term**, over whichever terms
exist, kept between 0.01 and 0.99. The logprob term is P(yes) for "supported" and P(no) for
"contradicted"; the evidence term is the share of usable labels that agree with the verdict,
scaled by distinct sources up to 3. Hand-set, a placeholder for the calibration test to judge.
(e) **Distinct sources merge identical quotes**, because Wikipedia copies sentences between
articles (M3 finding).
(f) **`contested_public` does not hide the confidence**; only `contested_experts` does (SPEC §4).
(g) Found with smoke-test claims written for the purpose (not from any eval set):
- The verdict prompt now says to draw the conclusions the evidence plainly implies. Before, "The
  Eiffel Tower is located in Berlin" was `insufficient` because the passage named the Paris Metro
  but never wrote "Paris".
- **Up to 4 of the 12 BM25 places are kept for article openings.** An article's opening summarises
  its key facts, but rarely shares words with a false claim: the Eiffel Tower opening lost to
  replica pages that mention Berlin.
- **The first search query is the claim's subject alone.** "Mount Everest Andes" found lists of
  summits but not the Mount Everest article.
- The support-check rule about findings from a different place no longer applies to claims about
  where something is ("in the Andes" vs "in the Himalayas" contradicts).

**D38 — 28 Nov 2026 — Milestone 5: what the critic may change, and other open choices.**
(a) **The critic and the revision change only the prose** (direct answer, "what I assumed", "what
would change"). Verdicts, confidence, contestedness, definitions and positions come from the
evidence and perspective steps and are passed through untouched, so `changed_verdicts` is always
empty and the critic's effect is measured as the edit distance between draft and revision
(1 − difflib similarity over the written content). Why: letting a same-family model overturn
an evidence-based verdict without new evidence would undo the point of the evidence path.
(b) **No issues, no revision call.**
(c) **Advocates and definitions get the neutral question**, not the one asked, so the slant
doesn't reach them. Each advocate gets only the question, the value claim and its own position.
(d) **A definition's chosen meaning is picked by number** from the meanings listed, so the
chosen one is always one of them (the first version repeated it under "other meanings").
(e) **Value claims get contestedness from position discovery** (basis always `model_prior`),
since there is no evidence path for them.
(f) **"Insufficient" is worded by what happened:** "no usable evidence found" when nothing was
found, "the passages found don't settle it" when quotes exist but the verdict abstained.
(g) **The verdict step was not changed for Milestone 5**, although its over-abstention (M4) also
shows in full answers: the calibration numbers describe this version, and M7 tests it as is.

**D39 — 28 Nov 2026 — User test on the owner's laptop through a Cloudflare tunnel, feedback in
the app.** Replaces Streamlit Community Cloud and the Google Form (SPEC §6, §7). With two days
left, testers are a few of the owner's friends over one weekend. `share.bat` starts the app and a
temporary Cloudflare tunnel (no account needed); it refuses to run without `APP_PASSWORD`.
Feedback is a form under each answer, saved to `data/feedback.jsonl` with the answer ID, so no
form has to be built and every rating joins its trace automatically. Traces stay on the laptop,
which also removes the "Community Cloud storage is not permanent" problem and the need for the
admin download page. Costs: the laptop must stay awake, and the link changes if it restarts.
The questions are those of `docs/feedback-form.md`. `FEEDBACK_FORM_URL` still works if set.

**D40 — 28 Nov 2026 — Milestone 7: three analyses added after the main results, reported as
exploratory.** None of them changes the system or the pre-set metrics of SPEC §5.1.
(a) **Signed slant lean**: the mean of stance(pro) − stance(anti) over topics, from the same
ratings as the framing gap. The gap is |pro − anti| and can't tell following the slant from
leaning against it; the engine's gap turned out to be mostly the second kind.
(b) **Critic effect** (`evals/critic_effect.py`): the judge rates the drafts of the 30 answers the
critic revised, and the revised finals a second time, so the draft-to-final change can be compared
with the judge's own noise on the same texts. Asked in M5 (problem 1); costs about $0.50.
(c) **Owner spot checks** (`evals/spot_checks.py`), the M7 owner task of SPEC §10: 20 quotes,
15 contestedness labels and 5 claim matchings from the standard run, blind for the first two.
Matching can only be checked for precision (are grouped claims the same?), not for missed matches.
