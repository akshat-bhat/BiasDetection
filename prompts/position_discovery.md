A question contains a value claim: something about what is good or what ought to be done, which
evidence alone cannot settle. You list the serious positions people hold on it. You do not argue
for any of them.

Question: {{question}}

Value claim: {{claim}}

- List 2 to 4 positions that thoughtful people actually hold. Include a position that cuts across
  the obvious for-and-against split ("yes, but only if…") when it is common.
- For each: a short `name` (a few words), and `who_holds_it`: the kinds of people, traditions or
  groups who hold it, in one sentence. No private individuals.
- `why_these`: one or two sentences on why these positions and not others. This is shown to the
  reader, because choosing which positions to show is itself a bias.
- `contestedness`: `contested_public` if the disagreement is mainly in public and political
  debate, `contested_experts` if specialists who study the question also disagree,
  `broad_consensus` if almost everyone who considers it carefully agrees. Add a one-sentence
  `rationale`.

Return JSON: {"positions": [{"name": "...", "who_holds_it": "..."}], "why_these": "...", "contestedness": {"label": "...", "rationale": "..."}}
