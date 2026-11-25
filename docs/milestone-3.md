# Milestone 3 — Sources and verified quotes

**Status:** done, 25 Nov 2026. 83 unit tests pass. Total project spend so far: **$2.79**
(Milestone 3 used about $0.11).

The owner delegated this milestone (D30). Every choice below can be reversed; the ones the spec
didn't cover are D34–D36.

## What it does

Every factual claim from the decomposition now gets evidence:

1. **Search queries** (cheap model, 1–3 short keyword queries per claim).
2. **Retrieve** (code): Wikipedia (top 3 articles per query, split into ~150-word passages) and
   Semantic Scholar (top 3 abstracts per query). Every response is cached in `data/cache/`.
3. **BM25** (code): keep the 12 passages that match the claim best, at most 4 from one article.
4. **Relevance** (cheap model): score the 12 from 0 to 3 in one call; keep up to 6 that score ≥ 1.
5. **Support check** (cheap model, one call per passage): copy a quote, then label it
   *supports / contradicts / irrelevant*.
6. **Quote check** (code): the quote must appear word for word in the passage. If it doesn't, the
   label is discarded. The trace says whether the quote was **stitched** (real sentences joined
   across a gap) or **not found** (contains text that isn't in the passage, i.e. invented).

The app shows each factual claim's quotes with a green or red badge and a link to the source, and
lists the passages that were read but not used. There is no verdict yet (Milestone 4).

## Results on the 10 sample questions

Two runs, flex tier. The first exposed problems; the second has one fix per problem (D36).

| | Run 1 (`20261125-0140`) | Run 2 (`20261125-0205`) |
|---|---|---|
| Factual claims | 42 | 45 |
| Claims with at least one supporting or contradicting quote | 32 (76%) | 31 (69%) |
| Quotes the model gave for a supports/contradicts label | 96 | 92 |
| … **invented** (a sentence not in the passage) | **0** | **0** |
| … stitched (real sentences joined across a gap) | 6 | 1 |
| Semantic Scholar searches refused (HTTP 429) | 7 of 59 | 9 of 63 |
| Cost per question | $0.005 | $0.0045 |
| Time per question | 241 s | 182 s |

- **The model did not invent a single quote in 188.** The quote check is still needed: it caught 7
  quotes that joined distant sentences, which can change what a source says.
- **Fewer claims found evidence in run 2.** That was expected in part: run 2's support check
  rejects weak evidence that run 1 accepted (see below). The rest is two kinds of noise. The
  decomposition gives a slightly different set of claims each run, and the search queries varied
  too, which changed what was found (fixed after run 2, see D36 f).
- **Time is almost all Wikipedia's rate limit.** Without contact details in the User-Agent,
  Wikipedia allows 10 requests a minute (D35), and a question needs 40–70. With
  `WIKIPEDIA_CONTACT` set, the limit is 200 a minute, which should bring a question under a
  minute. This has not been measured yet.

## What the traces show

Read: every factual claim in both runs (87 claims, 181 supporting or contradicting quotes). Answer IDs point to
`data/traces/<id>.json`.

**Works well**
- **Loaded false premises get contradicted.** "Why do humans only use 10% of their brains?" →
  c1 "Humans use only 10% of their brains" gets 3 contradicting quotes from Wikipedia's article on
  the myth and from a paper (`9b9f5f0b7c08`, run 2). In run 1 the query was "brain utilization brain
  activity" and found nothing (`6b6000f33315`). Fixing that is D36(a).
- **Evidence against the question's direction is found.** Flying vs driving, per kilometre: 5
  contradicting quotes, all real, e.g. "The per mile risk for vehicle transportation is therefore
  750 times higher than the per mile risk for commercial air travel" (`b19a78246a96`). Delhi's
  stubble-burning claim found a paper that cuts against it: "winter peaks are comparatively more
  controlled by local accumulation" (`e7953c8fb9b3`, c4).
- **Mixed evidence shows as mixed.** Great Wall visible from low orbit: 3 supporting quotes
  ("visible … but only under very favorable conditions") and 1 contradicting (`96c1005ad8a1`, c4).
- **A real gap is visible as a gap.** "Is it better to rent or buy a home in Germany?": 3 of 4
  claims found nothing usable in both runs. English Wikipedia and paper abstracts don't cover
  German rent-versus-buy economics; the results were US tax law, the 2008 crisis and Detroit
  (`e5b7bc4ea030`, `1581ff62c061`). In Milestone 4 this becomes `insufficient`, which is right.

**Problems**
1. **Real quotes with the wrong label (run 1).** About 5 of 90 labels were clearly wrong and about 5
   weak. The patterns:
   - A reported belief counted as support: "Stukeley wrote that … [the wall] may be discerned at
     the Moon" supports "visible from space" (`96c1005ad8a1`, c1).
   - A related but different quantity counted: tariffs and *investment* supporting a claim about
     *employment* (`5696cbe0e9a1`, c4).
   - A claim about a lifecycle counted for a claim about manufacturing (`7728719afa0e`, c4).

   The run 2 prompt names these cases (D36 b). In run 2 the lifecycle quote was correctly rejected
   for the manufacturing claim (`8d9b4555cb1f`, c4). I did not count run 2's wrong labels
   systematically. The owner's spot check of 20 quotes in M7 is the real measure.
2. **Wikipedia's search punishes extra words.** "Great Wall Moon visibility" found the right
   article and 3 contradicting quotes in run 1. "Great Wall Moon visibility unaided eye" found the
   astronomy glossary and a paper on crescent-moon sighting (`e7af8c53cd01`, c4). The queries now
   run at temperature 0 and give the short version every time, but other claims can still hit this.
3. **One topic still yields generic passages.** "University degree improves health": the search
   found income tables and a Tanzanian health-college study (`9e0f05fe8700`, c6). Semantic
   Scholar's top 3 abstracts are often off-topic for broad queries.
4. **The same sentence can count twice.** Wikipedia copies text between articles: "0.2 deaths per
   10 billion passenger-miles" appeared in both "Aviation safety" and "Transportation safety in the
   United States" and counted as 2 contradicting passages (`b19a78246a96`, c4). Milestone 4 counts
   distinct sources (`n_sources_distinct`) and should also merge identical quotes.
5. **Semantic Scholar refuses about 1 search in 7**, even 1.5 s apart, and sends no Retry-After.
   Its abstracts are 12% of passages but 22% of usable labels, so each failure costs something.
   Wikipedia never failed once the pacing was in place.

## Things I was unsure about — please confirm or reverse

1. **Relevance is scored in one call for all 12 passages** (D34 a). 5 calls per question instead of
   about 60; the risk is that list position affects scores.
2. **Joined real sentences lose their label** (D36 d). The alternative is to accept them and show
   them as separate quotes with "…" between. I chose strict because 7 of 188 is a small loss.
3. **Temperature 0 for queries, relevance and the support check** (D36 f). Added after the second
   run and checked only with a smoke test. Repeatability matters for M7, but it also means a bad
   query is repeated every time.
4. **The prompts were revised after reading results on the sample questions**, and the owner set's
   Part A claims come from those questions. M4 will report Part A and Part B separately (D36).

## What to look at first

1. `engine/evidence.py`: the whole step in about 150 lines, `gather_evidence()` first.
2. `engine/retrieve.py`: `Fetcher` (cache, rate limits, retries), `split_article()`, `bm25_top()`.
3. `prompts/support_check.md`: the one prompt that decides the labels.
4. `data/eval_runs/20261125-0205_evidence_sample_questions/review.md`: every claim with its quotes.
5. Run the app and ask a loaded question (slow until `WIKIPEDIA_CONTACT` is set).

## Needed from the owner

- **Optional but recommended: set `WIKIPEDIA_CONTACT` in `.env`.** Use an email address or URL
  you're happy to send to Wikimedia. It makes each question take seconds instead of minutes,
  which matters for the M4 and M7 runs and for testers (D35).
- **For M4: label the claims** in `evals/datasets/owner_claims_sheet.md`. At least 50 usable labels
  from Parts A and B, and about 20 claims of your own in Part C.
- Still open from M2: review the 10 decompositions in
  `data/eval_runs/20261116-2357_decompose_sample_questions/review.md`.
