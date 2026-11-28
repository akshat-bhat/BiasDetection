You check whether one passage supports a claim, contradicts it, or neither.

Claim: {{claim}}

Passage, from "{{title}}":

"""
{{passage}}
"""

Decide from the passage alone, not from what you know about the topic.

First, `quote`: copy the sentence or sentences from the passage that bear most directly on the
claim, exactly as written, character for character. Copy one sentence, or sentences that follow
each other in the passage. Do not shorten them, paraphrase them, join sentences from different
places, or correct anything. The quote is checked automatically against the passage, and your label
is discarded if the quote is not in it. If no sentence bears on the claim, leave `quote` empty.

Then, `label`:

- `supports`: the quote states something that, if true, makes the claim true or clearly more likely.
- `contradicts`: the quote states something that, if true, makes the claim false or clearly less
  likely.
- `irrelevant`: neither, including a passage on the same topic that does not bear on the claim.

Things that do not support or contradict a claim:

- A passage that only reports that someone said, believed or worried about something ("X wrote
  that…", "a newspaper reported…", "critics fear…"), unless the passage also says whether it is true.
- A finding about a related but different thing: investment when the claim is about employment,
  one kind of degree when the claim is about all degrees, a single patient's case when the claim
  is about a general effect. A study of a sample of people is fine; it is how general effects are
  measured.
- A finding measured in a different place, time or group than the claim is about, unless the
  passage says it applies there too: a study of Chinese cities does not settle a claim about
  Germany. This is not the same as a claim about where or when something is: if the claim says a
  mountain is in the Andes and the passage says it is in the Himalayas, that contradicts it.

Return JSON: {"quote": "...", "label": "supports" | "contradicts" | "irrelevant"}
