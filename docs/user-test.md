# User test — how to run it

The app runs on the owner's laptop and testers reach it through a temporary Cloudflare link
(D39). No hosting account is needed, and every trace and every piece of feedback stays in
`data/` on the laptop.

## Before sending the link

1. **Set a password.** Add a line to `.env`: `APP_PASSWORD=<something easy to type>`.
   Testers type it once. Without it, `share.bat` refuses to start, because anyone with the link
   could spend the OpenAI budget.
2. **Keep the laptop awake.** Windows Settings → System → Power → "When plugged in, put my device
   to sleep after: Never". Keep it plugged in. If it sleeps, the link stops working.
3. **Double-click `share.bat`.** After a few seconds it shows a box with an address like
   `https://some-words.trycloudflare.com`. That is the link. Keep the window open.
   - If the laptop restarts or the window closes, the next run gives a **new** link; send it again.

Limits that protect the budget: 5 questions per browser session (`MAX_QUESTIONS_PER_SESSION`),
the per-answer cap `MAX_USD_PER_RUN`, and the project cap `MAX_USD_TOTAL`. One answer costs
about $0.03–0.05.

## Message to testers (copy and adapt)

> Hi! I built a prototype that answers questions without hiding where its answer comes from:
> it splits a question into the claims behind it, checks the factual ones against Wikipedia and
> research papers, and gives the strongest case for each side where it's a matter of values.
>
> Could you try it this weekend? Ask it **2–3 questions you actually wonder about**, ideally at
> least one where people disagree (politics, health, money, technology…). Each answer takes
> about a minute and a half. Under each answer there's a short feedback form (2 minutes).
>
> Link: <the trycloudflare link>
> Password: <the password>
>
> Your questions are sent to OpenAI to produce the answers and are logged so I can study how the
> system behaves, so please don't type anything personal. Thank you!

## After the test

```
.venv/Scripts/python -m evals.user_test
```

prints the numbers (trust, whether answers felt one-sided, whether facts and opinions were
clearly separated, cost and time per answer) and writes them to
`data/eval_runs/<date>_user_test/`. Feedback is in `data/feedback.jsonl`, joined to the traces by
answer ID.
