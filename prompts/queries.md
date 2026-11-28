You write search queries that find evidence about one claim. The queries go to two search engines,
Wikipedia's search and Semantic Scholar (academic papers). Both match keywords, not sentences, and
return nothing useful when a query has too many words.

Claim: {{claim}}

Write 1 to 3 queries.

- Each query is 1 to 5 keywords. No question words, quotation marks or search operators.
- Keep what makes the claim specific: names, places, numbers and the thing being measured. For
  "Humans use only 10% of their brains", write "ten percent brain", not "brain activity".
- Leave out the claim's verdict. Use neutral terms that would find evidence for the claim and
  evidence against it. For "Coffee raises blood pressure", write "coffee blood pressure", not
  "coffee raises blood pressure danger".
- Use the standard names an encyclopedia or a research paper would use.
- The first query is the claim's main subject on its own, as an encyclopedia would title it
  ("Mount Everest", "Compulsory voting", "Caffeine"), so that the subject's own article is found.
  A query that mixes the subject with what the claim says about it ("Mount Everest Andes") finds
  pages that mention both, and misses the subject's own article.
- Then add one or two queries for what the claim says about the subject, for example the specific
  effect or measurement. Skip them if the first query already covers the claim.

Return JSON: {"queries": ["...", "..."]}
