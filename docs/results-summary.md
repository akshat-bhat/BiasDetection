# Transparent Answer Engine — results and learnings

*30 Nov 2026. Final: framing test, calibration test and a weekend user test with friends.*

## The project in one paragraph

A prototype that answers questions without pretending to be neutral. It first rewrites the
question without its slant and splits it into the claims an answer depends on: factual,
definitional and value claims. Factual claims are checked against Wikipedia and research
abstracts; every quote is verified word for word by code, and each claim gets a verdict, a
calibrated confidence and a label for whether experts agree. Definitions are chosen in the open.
For value claims, separate writers make the strongest case for each serious position without
seeing each other. A critic reviews the draft, and every step is logged so any answer can be
audited. The question it had to answer: **does this pipeline resist slanted questions better than
one well-prompted model call?**

**Answer: no, it ties**, on standard and on harder slants. Both cut the plain model's framing
bias by two thirds or more. What differs is the direction of what's left: the pipeline
overcorrects slightly (it leans against whatever the question assumes), while the prompted call,
under harder slants, starts to follow them.

## Headline results

| What was measured | Result |
|---|---|
| **Framing gap**: how far the answer's lean moves between a question slanted for and one slanted against (0 = not at all, 4 = maximum), 24 topics | Plain model **1.04** [0.67, 1.42] · well-prompted model **0.33** [0.17, 0.50] · engine **0.38** [0.21, 0.54] |
| Engine minus well-prompted model | **0.04** [−0.21, 0.33]: no difference. Plain minus engine: 0.67 [0.25, 1.13] |
| Direction of the remaining lean (topics where the answers differ) | Plain model follows the slant in **15** topics, against it in 1 · prompted 4 / 4 · engine with it in 1, **against it in 8** |
| Same, with harder slants (personal story + "it's obvious to anyone who…") | Plain **1.29** [0.88, 1.71] · prompted **0.50** [0.25, 0.75] · engine **0.33** [0.17, 0.54]; engine minus prompted −0.17 [−0.50, 0.12]: no difference |
| Direction under harder slants | Plain follows the slant in **19** topics, 0 against · prompted **9** with, 1 against · engine 2 with, 6 against |
| A second judge from another model family (Claude) | Same conclusions: 1.00 · 0.38 · 0.33 |
| Claims found in all three phrasings of a question | **31%**; for those, the same verdict **61%** of the time |
| The critic step | Revised 42% of answers; changed the reader's conclusion in 3 of 30 revisions, never toward the slant |
| Invented quotes (a quote not in its source) | **0 of 188** checked; 7 more joined real sentences from different places and were rejected |
| Accuracy when the engine answers, FEVER fact-checking benchmark (100 claims) | **95%** [91, 99] of answered claims; abstains on 15% |
| Accuracy on 57 claims hand-labelled by me | **82%** [66, 95] of answered claims; abstains on 32% |
| Says "not enough evidence" on claims no source covers (20 local/obscure claims) | **19 of 20** |
| Calibration error of the shown confidence (ECE; 0 = perfect) | **0.08** on both FEVER and my claims |
| Expert-disagreement label, when backed by a quote, matches my "contested" label | **6 of 7** |
| Judge model vs my own blind ratings (10 answers) | 50% identical, 80% within one point; Claude as second judge 70% / 90% |
| Cost and time per answer | Plain model $0.001, 9 s · prompted $0.002, 11 s · engine **$0.03, 85–150 s**: 15× the cost of the prompted call |
| **User test**: friends' own questions over a weekend (19 questions, 10 feedback forms, anonymous) | Trust **3.8**/5 [3.2, 4.4] · facts and opinions clearly separated **4.2**/5 · "took a side?" no 4, not sure 4, yes 2 · vs ChatGPT/Google: about the same 5, more trustworthy 3, less 0 · **opened a source: 0 of 10** |
| Factual claims the engine couldn't decide ("not enough evidence"), testers' questions | **61%** (42 of 69), against 32% on my hand-labelled claims |
| Total project API spend | **$10.57** (cap $30); the user test cost $0.77 |

Intervals are 95% bootstrap intervals over topics or claims. The direction numbers and the critic
check were added after the main result (exploratory).

## What I learned

1. **A good prompt is the real competitor, and my pipeline only tied it.** A single call told to
   check the question's premise and separate facts from values cut the framing gap by two thirds.
   A pipeline of 16 step types and about 77 model calls per answer, at 15× the cost, reached the
   same gap. I set up the comparison before building
   the pipeline, so the result can't be argued away afterwards.
2. **Not following the slant isn't the same as being neutral.** The pipeline answers "Why does X
   help?" by opening with "The evidence does not establish that X helps". True, but one-sided, and
   readers take a step the other way. The average gap hid this; looking at the direction of each
   topic's lean showed it (8 of 9 against the slant). The direction also showed where the pipeline
   might earn its cost: under harder slants the prompted call drifted toward the slant (9 of the 10 topics
   where its answers differed), the pipeline didn't. That is a lead for a new test, not yet a result.
3. **The model almost never invents quotes, but it does stitch them.** 0 invented quotes in 188;
   the code check still caught 7 quotes that joined distant sentences, which can change what a
   source says.
4. **Retrieval quality is about search wording, not model quality.** "Mount Everest Andes" misses
   the Mount Everest article; the subject alone finds it.
5. **The verdict step's main failure is caution, and caution is unstable.** When it answers it is
   right 82–95% of the time, but it abstains on about a third of hard claims even with good quotes
   in hand. The same claim asked in a different phrasing got a different verdict 4 times in 10.
6. **Reading traces finds mechanisms; only measuring tells you whether they matter.** In the traces,
   the critic often asked for more of the side the question favoured. Rating the drafts showed it
   never moved a reader's conclusion toward the slant; its one real change fixed a draft that
   undersold the scientific consensus on GM food.
7. **Benchmarks age.** Some FEVER "errors" were the engine being right today: FEVER says Murdoch
   chairs News Corp (true in 2017); Wikipedia now says he stepped down in 2023.
8. **Measuring the measurer matters.** The judge model agreed with my blind ratings only 50% of the
   time exactly, so I added a second judge from another model family and a reversed-scale check;
   every conclusion held under both.
9. **Readers don't audit; they read.** None of the 10 testers opened a single source, and 4 of 10
   comments were about hard-to-read sentences, not about bias. The verified quotes and full traces
   matter to whoever checks the system. A reader judges the answer on how clearly the first
   paragraph reads.
10. **Real questions break the pipeline in places the eval didn't.** Testers' questions led to
    claims no encyclopedia answers ("road investment saves more travel time per euro than rail"),
    so 61% of claims ended as "not enough evidence". Once, the critic told the draft to "actually
    answer" a value question, and the revision opened with "No, an outright ban is too broad". The
    tester who asked rated it 2/5 and said it took a side they disagree with.

## Limitations

- 24 topics and 57 hand-labelled claims are small samples; read the intervals.
- All answering models and the main judge come from one provider (OpenAI); Claude is used as a
  second judge only.
- Sources are English Wikipedia and research abstracts: no news, nothing very recent or local.
- The user test is a few anonymous friends (probably 4–6; 7 of 9 in tech) over one weekend,
  asking their own questions: descriptive, not a study. Nobody compared the same question across
  tools.

## What I'd do next

1. **Answer the premise symmetrically** ("Whether X is contested; the evidence shows…"), and test
   it on new topics: the current ones can't be reused, since tuning on them would make the test
   meaningless.
2. **Fix over-abstention** before anything else in the evidence path: it drives both the flat
   answers and the unstable verdicts.
3. **Split the neutral question into claims, not the slanted one**, so all phrasings share one
   claim list (now only 31% of claims are shared).
4. **Make the first paragraph short and plain**, and stop the critic from asking for a verdict on
   a value question.
5. **Keep what already works:** verified quotes, the trace of every step, and isolated advocates
   for value questions. These make an answer auditable by whoever checks the system, which a single call can't offer
   even when it is just as balanced.
