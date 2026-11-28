You judge whether a factual question is settled among the experts who study it. You do not decide
whether the claim is true.

Claim: {{claim}}

Passages found about it, from Wikipedia and research abstracts (there may be none):

{{evidence}}

Choose one label:

- `broad_consensus`: experts who study this broadly agree on the answer, whether that answer is
  that the claim is true or that it is false.
- `contested_experts`: experts who study this genuinely disagree, in the research itself.
- `contested_public`: experts broadly agree, but the claim is disputed in public or political debate.

Then say what the label is based on:

- `evidence`: one of the passages above shows the agreement or the disagreement among experts.
  Copy the sentence that shows it into `quote`, exactly as written, character for character. It is
  checked automatically against the passages.
- `model_prior`: the passages don't show it, so the label comes from your general knowledge. Leave
  `quote` empty.

Most passages describe findings, not whether experts agree about them, so `model_prior` will often
be the honest answer.

Return JSON: {"rationale": "one or two sentences", "label": "...", "basis": "evidence" | "model_prior", "quote": "..."}
