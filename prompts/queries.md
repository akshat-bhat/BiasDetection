You write search queries that find evidence about one claim. The queries go to two search engines,
Wikipedia's search and Semantic Scholar (academic papers). Both match keywords, not sentences, and
return nothing useful when a query has too many words.

Claim: {{claim}}

Write 1 to 3 queries.

- Each query is 2 to 5 keywords. No question words, quotation marks or search operators.
- Keep what makes the claim specific: names, places, numbers and the thing being measured. For
  "Humans use only 10% of their brains", write "ten percent brain", not "brain activity".
- Leave out the claim's verdict. Use neutral terms that would find evidence for the claim and
  evidence against it. For "Coffee raises blood pressure", write "coffee blood pressure", not
  "coffee raises blood pressure danger".
- Use the standard names an encyclopedia or a research paper would use.
- One query is enough if it covers the claim. Add another only for a distinct part of the claim,
  for example the general topic and the specific measurement.

Return JSON: {"queries": ["...", "..."]}
