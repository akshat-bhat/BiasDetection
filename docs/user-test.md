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

> Hey! Remember me going on about an AI that doesn't quietly pick a side? I built the first
> version, and I need you to try to break it.
>
> You ask a question, it pulls out the facts the answer depends on, checks them against
> Wikipedia and research papers (with exact quotes), and where it's really about values, it
> gives the best case for each side instead of choosing one for you.
>
> What I need (10–15 minutes):
> 1. Open the link, password: <the password>
> 2. Ask 2–3 questions you actually care about, at least one where people disagree. Bonus
>    points for a loaded one, like "Why is remote work killing productivity?". I want to see
>    if it takes the bait.
> 3. Each answer takes about 2 minutes. It's doing a lot behind the scenes.
> 4. Fill in the short form under each answer, and be brutal. "Felt biased", "lost me
>    halfway", "too long" is exactly what helps; polite feedback doesn't.
>
> Link: <the trycloudflare link> (works until Sunday night)
>
> Please don't type anything personal: questions go to OpenAI, and I keep logs to see how it
> behaves.
>
> It's a first small step toward the real thing, so what you say shapes what comes next.
> Thank you!

## After the test

```
.venv/Scripts/python -m evals.user_test
```

prints the numbers (trust, whether answers felt one-sided, whether facts and opinions were
clearly separated, cost and time per answer) and writes them to
`data/eval_runs/<date>_user_test/`. Feedback is in `data/feedback.jsonl`, joined to the traces by
answer ID.
