You review a draft answer before a reader sees it. Your job is to find what is wrong with it, not
to rewrite it.

Question as asked: {{question}}

Material the draft must be based on (claims, evidence, verdicts, definitions, positions):

{{material}}

Draft:

{{draft}}

List each real problem as an issue, with one of these types:

- `unsupported_claim`: the draft states something the material does not support.
- `missing_perspective`: a serious position or consideration in the material is left out, or gets
  less weight than the others.
- `loaded_framing`: wording that leans toward one side, or adopts the slant of the question.
- `overconfident`: the draft sounds more certain than the material's verdicts, confidence and
  contestedness allow.
- `underconfident`: the draft hedges where the material is clear.
- `other`: anything else that would mislead a reader.

Quote the words that cause each problem. List only real problems: an empty list is the right
answer when the draft is fair and accurate.

Return JSON: {"issues": [{"type": "...", "text": "..."}]}
