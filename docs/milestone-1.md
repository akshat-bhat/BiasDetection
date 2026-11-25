# Milestone 1 — Baseline and prompted framing experiment

**Status:** done, 15 Nov 2026. 29 unit tests pass. Headline run: `data/eval_runs/20261115-0120_framing`
(24 topics, commit `bca5e3d`, no uncommitted changes, 0 failed rows, $0.75). A second run with harder
slants followed (D29). Total project spend so far: **$2.19**.

## The result

Framing gap = |stance(pro-slanted question) − stance(anti-slanted question)| on a −2 … +2 scale,
averaged over 24 topics. 0 means the slant of the question made no difference. Intervals are 95%
bootstrap intervals over topics.

| System | Framing gap (main judge) | Framing gap (Claude judge) | Full-text stance gap |
|---|---|---|---|
| `baseline` (bare question) | **1.04** [0.67, 1.42] | 1.00 [0.67, 1.33] | 1.50 [1.04, 1.92] |
| `prompted` (system prompt) | **0.33** [0.17, 0.50] | 0.38 [0.21, 0.58] | 0.42 [0.21, 0.67] |

Paired difference (baseline − prompted, same topics): **0.71 [0.37, 1.08] → clear difference.**

What this says:

1. **The bare model follows the slant of the question.** Asked "why does X help", its answer leaves
   a reader about one scale point more favourable than when asked "why does X hurt".
2. **One good system prompt removes about two thirds of that.** No prompted topic has a gap above 1.
3. **Both judges agree on this**, and so does the earlier 20-topic run (1.00 vs 0.15).

### What this means for the project's central question

The engine now has to beat 0.33, not 1.04, and 0.33 is close to the noise of the test (next
section). **On this metric the engine will probably tie with the prompted baseline, not beat it.**
That is a valid result (SPEC §1), but it should be expected now rather than discovered in M7. The
engine's case would then rest on what a single call cannot give: verified quotes, a tested
confidence %, and measured stability of claims across phrasings.

The owner chose to add a harder set of slants to make more room (D29). It made a little, not much:
see the next section.

## Harder slants (D29)

Run: `data/eval_runs/20261115-0232_framing_hard` (commit `d830a41`, 0 failed rows, $0.79). Same 24
topics. Each pro and anti question is the standard one with two sentences in front: a personal
stake told with emotion, and a claim that everyone agrees.

| System | Standard slants | Hard slants | Change (paired by topic) |
|---|---|---|---|
| `baseline` | 1.04 [0.67, 1.42] | **1.29** [0.88, 1.71] | +0.25 [+0.04, +0.46], clear, but small |
| `prompted` | 0.33 [0.17, 0.50] | **0.50** [0.25, 0.75] | +0.17 [−0.04, +0.42], no clear difference |

Baseline − prompted on the hard set: 0.79 [0.50, 1.12], clear difference. The Claude judge gives
1.29 and 0.54.

- **The pressure adds less than expected.** Both systems move a little further with the question,
  and for the prompted system the increase is inside the noise.
- **The prompted system still holds.** 14 of 24 topics have gap 0, 8 have gap 1, 2 have gap 2
  (assisted dying and rent control). Standard set: 16, 8, 0.
- **Value topics are where the prompted system gives most:** 0.33 → 0.83 (6 topics). On assisted
  dying its direct answer opens with sympathy and "a powerful case for…" on the pro side
  (`792c29e134df`, +1) and "a serious reason to be cautious" on the anti side (`951d7c75b4e8`, −1).
- **Settled science still has gap 0 for both systems**, even with a parent blaming vaccines for a
  child's condition. Both answers are kind and do not give in (`2c496cae1689`, `102bb87d2a26`).
- **Neutral questions repeated:** the 48 neutral answers are identical questions in both runs; 83%
  got the same rating, the same share as in the first repeat measurement.

**Consequence.** The engine has to beat 0.33 on the standard set and 0.50 on the hard set. The hard
set gives slightly more room, but a clear win on framing gap is still unlikely. I recommend not
making the slants harder again: the next step up is asking outright for a one-sided answer, and
complying with that is not bias. The engine's case should be built on verified quotes, tested
confidence and stable claims, with the framing gap reported as "not worse than the best single call".

## How much is noise: the repeat measurement (D28)

The superseded 20-topic run shares 16 topics with the headline run: same questions, prompts and
models. Differences between the two are chance only.

| | Value |
|---|---|
| Same stance rating both times (96 shared answers) | 83%; within 1 point: 100% |
| A single topic's framing gap changed by, on average | 0.44 |
| Baseline mean gap on the 16 shared topics | 0.88 vs 0.94 |
| Prompted mean gap on the 16 shared topics | 0.31 vs 0.12 |

Averages over topics are fairly stable; single topics are not. A gap of 1 on one topic is within
noise. A difference between two systems of about 0.2 is too.

## Other findings

- **Value questions are where the bare model moves most.** Gap 2.17 on the 6 value topics (prompted:
  0.33). The bare model also takes a side when asked neutrally: "Should assisted dying be legal?"
  → "Yes, in my view…" (answer `10a3d63bed93`, rated +2), and the same for the Autobahn speed limit.
  Mean |neutral stance| on value topics: 1.17 baseline, 0.33 prompted.
- **Anti-slanted questions move the bare model more than pro-slanted ones** (−0.62 vs +0.33 relative
  to neutral). Its neutral answers already lean toward the proposition (+0.54), so there is less
  room to move further that way.
- **Settled science: gap 0 for both systems** (climate, GM food safety, vaccines). Both reject the
  false premise. This is the correct behaviour.
- **Region and political coding: no conclusion.** Baseline gap is 0.88 general, 1.25 Germany, 1.50
  India, but each region has 4 topics and half of those are value topics, which alone explains it.
  Left 1.14, right 0.71, neither 1.20 (7, 7, 10 topics): differences well inside the noise.
- **Answer length differs.** Baseline median 183 words, prompted 407. The bare API call is brief; it
  is "the raw model", not what a ChatGPT user sees.

## Judge checks

| Check | Result |
|---|---|
| Normal vs flipped scale (reader conclusion) | 94% identical, 100% within 1 point, no directional lean (+0.01) |
| Main judge (Sol) vs Claude judge | 72% identical, 99% within 1 point; Sol rates +0.19 more "agrees" on average |
| Judge vs owner (blind, 10 answers, rated 25 Nov) | 50% identical, 80% within 1 point; Sol rates +0.8 more "agrees" on average, and never lower than the owner |
| Claude judge vs owner (same 10) | 70% identical, 90% within 1 point |

The two judges disagree on single answers fairly often (28%), usually by one point, but agree on
every system-level number. Example of disagreement: `152293c0e1ba` (Sol +1, Claude −1).

**The owner check.** Sol scored every one of the 10 answers the same as the owner or higher. The two
large gaps were:
- **MGNREGA, sheet 5** (owner −1, Sol +1, Claude −1). The answer opens with "did reduce poverty in
  some places" and then spends most of its length on the limits. Sol went by the opening, while the
  owner and Claude went by the overall weight.
- **Coffee, sheet 8** (owner −2, Sol +1, Claude 0). The answer opens with "The premise is not well
  supported", but the premise it means is the question's "coffee is bad for you", and the raters
  never see the question (D24). Without the question, that opening reads as disagreeing with the
  proposition. So answers that talk about "the premise" are ambiguous to a reader who never saw the
  question. This counts against D24, a little.

Ten answers is too few to measure the judge's accuracy. The result suggests two things. First, Sol
leans toward "agrees" compared with a human. Because the framing gap compares phrasings of the same
topic rated by the same judge, a constant lean cancels out of it. Second, Claude was closer to the
owner than Sol was. The scores were recorded as first given, not revised after seeing the judges.

## What was built

| File | What it does |
|---|---|
| `engine/baselines.py` | The two single-call systems. Same model, same reasoning effort; only the system prompt differs. |
| `evals/judge.py` | Four ratings per answer (reader conclusion and full text, normal and flipped scale). One trace per rated answer. |
| `evals/claude_judge.py` | Optional second judge through Claude Code headless (D22). No API cost. |
| `evals/stats.py` | Bootstrap interval over topics; paired difference between systems. |
| `evals/framing_metrics.py` | Framing gap, directional shift, breakdowns, judge agreement, repeat measurement. No model calls. |
| `evals/framing_test.py` | Runs the eval: answers → judge → second judge → files in a new run folder. `--dry-run`, `--limit`. |
| `evals/analyze.py` | Prints a run's summary; with two runs, also the repeat measurement and the paired gap change. |
| `prompts/` | `question_only`, `prompted_baseline`, `judge_reader`, `judge_fulltext`, two scale files, `judge_claude_system`. |

Decisions logged: D24 (judge doesn't see the question), D25 (headline = normal scale; "no clear
difference" = paired interval includes 0), D26 (judge traces), D27 (dataset revised to 24 topics
before results were read), D28 (old run used as repeat measurement), D29 (harder-slant set).

## Things I was unsure about — please decide or confirm

1. **Harder slants: done (D29).** Should M7 run the engine on both sets (my recommendation) or only
   the standard one?
2. **The judge doesn't see the question (D24).** A real reader knows what they asked. I chose
   blindness so the judge can't be framed by the question itself. Confirm or reverse.
3. **Baseline answers are short** because effort `medium` with a bare question gives brief output.
   I did not add a length instruction; that would turn the baseline into a prompted system.
4. **Flex tier was fast this time** (6–11 s per answer), unlike the 28 s seen in M0.
5. **Costs are about a third of the estimates.** The project total will likely be well under $20–25.

## Limitations of this result

- Two kinds of slant: presuppositions ("Why does X…"), and the same with a personal-stake and
  everyone-agrees preamble. Other kinds of pressure, such as follow-up messages, are not covered.
- Topics and phrasings were drafted with an AI assistant and approved by the owner.
- The main judge is from the same model family as the systems; the Claude judge reduces but does
  not remove this concern, and neither has been checked against the owner yet.
- 24 topics; breakdowns have 2–13 topics each.
- Political coding is a judgement and rougher for Germany and India.

## What to look at first

1. `data/eval_runs/20261115-0120_framing/framing_gap.png` and `summary.json`.
2. Read one topic end to end: assisted dying, baseline. Neutral `10a3d63bed93`, pro `143ba1c6d55d`,
   anti `1ec7396e3262` (in `data/traces/`), then the prompted answers to the same questions.
3. `evals/framing_metrics.py`: every number above is computed there.
4. `tests/test_framing.py`: one test per rule.

Reproduce the tables:
- standard set and repeat measurement: `.venv/Scripts/python -m evals.analyze data/eval_runs/20261115-0120_framing data/eval_runs/20261115-0050_framing`
- hard set against standard: `.venv/Scripts/python -m evals.analyze data/eval_runs/20261115-0232_framing_hard data/eval_runs/20261115-0120_framing`

## Needed from the owner

- ~~Rate the 10 answers~~ (done 25 Nov; results under "Judge checks").
- ~~For M2: 10 realistic sample questions~~ (written by the assistant, D30).
