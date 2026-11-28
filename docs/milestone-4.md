# Milestone 4 — Verdicts, confidence and the calibration test

**Status:** done, 28 Nov 2026. 122 unit tests pass. Total project spend so far: **$3.07**
(Milestone 4 used about $0.28, of which the calibration run was $0.25 for 177 claims).

Built by the assistant under D30. The choices the spec left open are D37.

## What it does

Every factual claim now ends with:

1. **A verdict:** *supported / contradicted / mixed / insufficient*. It is the majority of 5
   samples from the cheap model at temperature 1.0, and the samples see only passages whose
   quotes were verified. With no usable passage the engine abstains (*insufficient*) without
   asking the model.
2. **Raw signals, always logged:**
   - evidence counts and distinct sources (identical quotes merged);
   - consistency (share of the 5 samples that agree);
   - **P(yes)** from the token probabilities of a one-word "is it true?" answer;
   - the model's own 0–100 confidence (a baseline only).
3. **A v1 score:** a hand-set mix of those signals (D37 d).
4. **Contestedness:** *broad consensus / contested among experts / contested in public*, from the
   strong model, marked as based on a verified quote or on the model's general knowledge.
5. **A shown confidence only where SPEC §4 allows it:** supported or contradicted, and not
   contested among experts. Otherwise the app says why there is no number.

The app shows all of this per claim. `engine.pipeline.check_claim()` runs one claim without a
question, for the eval.

## Calibration results

Run `20261128-0207_calibration`, flex tier. 9 claims hit "flex has no capacity" and were re-run
on the default tier (`--retry-failed`). Numbers below are from `summary_complete.json`; 95%
intervals resample independent units (Part A claims grouped by their source question).

| | FEVER (100) | Owner, all (57) | Owner Part A (34) | Owner Part B (23) | Insufficient (20) |
|---|---|---|---|---|---|
| Correct, of claims answered | **95%** [91, 99] | **82%** [66, 95] | 67% [40, 91] | 100% | — |
| Abstained (*insufficient*) | 15% | **32%** | 38% | 22% | **95% (correct)** |
| A % shown (coverage) | 84% | 56% | 56% | 57% | 5% |
| ECE of v1 on shown claims | 0.08 [0.06, 0.12] | 0.08 [0.04, 0.20] | 0.15 | 0.11 | — |
| ECE of P(yes) | 0.03 [0.00, 0.06] | 0.13 [0.03, 0.25] | 0.21 | 0.00 | — |
| ECE of consistency | 0.03 | 0.14 | 0.24 | 0.00 | — |
| ECE of the model's own % | 0.04 | 0.13 | 0.23 | 0.01 | — |

Chart: `reliability_complete.png` in the run folder.

**What the numbers say**
- **When the engine answers, it is mostly right.** On FEVER, 81 of 85 answers were correct, and
  2 of the 4 errors carried a low shown confidence (39% and 40%).
- **The confidence numbers are roughly calibrated, but have little range.** Almost every shown %
  sits between 90 and 100, so a reader learns little from the difference between 92% and 97%.
- **No method is clearly best.** On FEVER the single signals have a lower ECE than v1, because v1
  is *under*-confident there (it penalises claims with fewer than 3 distinct sources). On the
  owner set v1 is the least overconfident. All the intervals overlap heavily, so the honest
  summary is "no clear difference" between methods with this many claims.
- **The model's own stated % is the most overconfident on hard claims:** on Part A, 18 claims
  at 90–100% were right only 72% of the time. That is the expected result, and the reason it is
  only a baseline.
- **Part A is harder than Part B, not easier.** The evidence prompts were revised on the same 10
  questions Part A comes from (D36). Part A still scored worse (67% vs 100% of answered claims),
  because its claims are narrower and more conditional. The contamination worry did not show up
  as an advantage.
- **The engine admits ignorance:** 19 of 20 Part C claims got *insufficient*. The one exception
  is discussed below.

**Contestedness** (owner set). The owner labelled 11 claims *contested*; the engine labelled 8
*contested among experts*; 5 were both. Overall agreement is 84%, but that is mostly the many
claims both call settled. When the label rested on a verified quote it agreed with the owner 6
of 7 times (B03 alcohol and heart disease, B10 minimum wage, B13 bilingual advantage, B16
daylight saving: all *mixed* and *contested among experts*, from quotes describing the dispute).
From the model's general knowledge alone it found only 1 of the owner's other 6 contested claims.

## What the traces show

Read: all 12 wrong answers, all 33 abstentions, and the contestedness of all 57 owner claims;
reasons and quotes in the traces below.

1. **The verdict step abstains too often. This is the main weakness, not retrieval.** 26 of the 33
   abstentions had usable, verified evidence, and the five samples still said *insufficient*.
   They read the evidence too literally:
   - "Winter PM2.5 concentrations in Delhi exceed health-based guidelines" was abstained on
     because no passage states the PM2.5 guideline value, although it reports readings of 449
     (`8eb3ea4c06c7`).
   - "Vitamin D supplementation reduces the risk of osteomalacia" was abstained on because the
     sources say supplements "prevent and treat" it rather than "reduce the risk"
     (`7ba4402c16d2`).
   - "Winter's Tale is a novella" had 4 contradicting passages (a play, a novel, a film), but the
     samples abstained because no single work was called "Winter's Tale" exactly
     (`d7c49da05896`).

   The yes/no probability was decisive in 22 of these 26. It matched the gold label 13 times and
   contradicted it 6 times, so the caution is not wasted, but it costs a lot of coverage. A fix
   (letting the verdict use plain background facts, or using P(yes) to break the tie) would have
   to be tested on new claims, not on these sets; tuning on them would make these numbers
   meaningless (D32).
2. **Some FEVER "errors" are FEVER's.** "Rupert Murdoch is the Chairman of News Corporation" is
   SUPPORTS in FEVER's 2017 snapshot; today's Wikipedia says he stepped down in 2023, so the
   engine answered *contradicted* (`5bc45e5f981a`). "Tripartite Alliance is a part of the South
   African Communist Party" is SUPPORTS in FEVER, but the evidence says the reverse, that the
   party is part of the alliance (`7144e4887124`). Both count as wrong, as the rules say.
3. **The one Part C miss found a real source.** "One of the pillars on the platform at Moosach
   is wrapped in fake ivy" got *contradicted* (80%) because Wikipedia's Munich-Moosach article
   says "The station has no pillars" (`40e054171a1a`). That sentence is about the U-Bahn
   station; if the claim meant the S-Bahn platform, the verdict is wrong for a subtler reason.
   It is scored as wrong.
4. **Four of the 7 owner-set errors are on labels the assistant flagged before the run** as
   possibly misread: A31 and A32 (compulsory voting), A04 (Great Wall from orbit) and A02
   (flying per journey). The labels were used exactly as written. If the owner revises any,
   `--rescore` recomputes everything without new API calls.
5. **Low confidence was shown where it should be.** Two FEVER errors had P(yes) of 0.03 and 0.02
   against a *supported* majority, and v1 showed 39% and 40% (`90c5eab3d76e`, `5f376b270818`).
   The signals disagreeing is the warning, and v1 passed it on.
6. **The quote check still matters:** 3 quotes across 177 claims failed it.

## Things I was unsure about — please confirm or reverse

1. **Abstain without a model call when no quote is usable** (D37 a). It saves cost and is honest,
   but it means some claims never get a verdict that P(yes) alone might have gotten right.
2. **The v1 weights** (D37 d) are a guess, and the result says they make v1 underconfident on
   easy claims. A fitted v2 (SPEC §4) is the stretch goal; with about 120 shown claims it would be
   fitting noise, so I did not attempt it.
3. **`contested_public` keeps the % visible** (D37 f), as SPEC §4 says.
4. **Retried claims ran on the default tier.** Same models and prompts, but a different tier from
   the rest of the run; this is recorded per claim (`retried_tier`).

## What to look at first

1. `engine/verdict.py`, `judge_claim()`: the whole step.
2. `engine/confidence.py`: v1 and when a % is shown, about 80 lines with no model calls.
3. `evals/calibration_metrics.py`: the scoring table from SPEC §5.2, as code.
4. `data/eval_runs/20261128-0207_calibration/reliability_complete.png` and
   `summary_complete.json`.

## Needed from the owner

- **Look again at A31, A32, B06, A02, B19 and A04** in your sheet. Change any label you now think
  is wrong; leave the rest. Then run
  `.venv/Scripts/python -m evals.calibration_test --rescore data/eval_runs/20261128-0207_calibration`.
- **Decide what to cut for the last two days** (see the plan in the conversation).
