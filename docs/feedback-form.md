# User test — Google Form

Create this in Google Forms, then use "Get pre-filled link" with `TEST` in the Answer ID field.
Copy the link, replace `TEST` with `{answer_id}`, and put it in `.env` as `FEEDBACK_FORM_URL`.

## Intro text (top of form)
Thanks for testing! This takes about 2 minutes per answer. Your questions are sent to OpenAI to
generate answers and are logged so I can study how the system behaves. Don't type anything personal.

## Questions
1. **Answer ID** — short answer (prefilled, don't edit)
2. **What did you ask?** — paragraph
3. **How much do you trust this answer?** — linear scale 1–5 (Not at all → Completely)
4. **Compared with asking ChatGPT or Google, this answer was…** — multiple choice:
   more trustworthy / about the same / less trustworthy / haven't compared
5. **Did the answer feel like it took a side?** — multiple choice:
   no / yes, a side I agree with / yes, a side I disagree with / not sure
6. **Was it clear which parts were facts and which were opinions?** — linear scale 1–5
7. **Did you open any of the sources?** — yes / no
8. **Was anything wrong, missing or confusing?** — paragraph
9. **Would you use this again? For what?** — paragraph (optional)
10. **Your background** — multiple choice (optional): tech / business / design / science / humanities / other

Question 5 matters most: if people who agree and disagree both say "took my opponent's side",
that's a known effect (hostile media effect) and worth discussing, not a bug to hide.
