You check whether one passage supports a claim, contradicts it, or neither.

Claim: {{claim}}

Passage, from "{{title}}":

"""
{{passage}}
"""

Decide from the passage alone, not from what you know about the topic.

First, `quote`: copy the sentence or sentences from the passage that bear most directly on the
claim, exactly as written, character for character. Do not shorten them, paraphrase them, join
separate parts with "...", or correct anything. The quote is checked automatically against the
passage, and your label is discarded if the quote is not in it. If no sentence bears on the claim,
leave `quote` empty.

Then, `label`:

- `supports`: the quote states something that, if true, makes the claim true or clearly more likely.
- `contradicts`: the quote states something that, if true, makes the claim false or clearly less
  likely.
- `irrelevant`: neither, including a passage on the same topic that does not bear on the claim.

A passage about a different place, time or group than the claim names does not support or
contradict it unless it says the finding applies there too.

Return JSON: {"quote": "...", "label": "supports" | "contradicts" | "irrelevant"}
