# Milestone 5 — The full answer: definitions, perspectives, critic

**Status:** done, 28 Nov 2026, together with the tester features of Milestone 6. 144 unit tests
pass. Built by the assistant under D30; the open choices are D38 (pipeline) and D39 (user test).

## What it does

The pipeline is now complete (SPEC §2):

1. **Decompose** the question into the neutral question and up to 6 typed claims (M2).
2. In parallel:
   - **Factual claims:** sources, verified quotes, verdict, confidence, contestedness (M3–M4).
   - **Definitional claims:** the 2–4 meanings in use, how the answer changes under each, and
     the one this answer uses, chosen openly.
   - **Value claims:** 2–4 positions with who holds them and *why these positions*, then **one
     advocate per position**. Each advocate is a separate call that sees only the neutral
     question, the value claim and its own position, never the others.
3. **Draft** the prose (direct answer, what I assumed, what would change) from that material only.
4. **Critic:** a list of issues (unsupported, missing perspective, loaded framing, over- or
   underconfident). **One revision** fixes them; skipped when there are none. The critic can
   only change prose; verdicts and positions stay as the evidence steps produced them (D38).

The app shows it in the order of SPEC §2.7. Per question: about **$0.03** and **85–150 s**
(retrieval waits on the APIs' rate limits most of that time).

**For testers (part of Milestone 6):**
- an optional password and 5 questions per session;
- a feedback form under each answer, saved with the answer ID;
- `share.bat`, which puts the app on a temporary Cloudflare link from the owner's laptop
  (D39, guide in `docs/user-test.md`). Checked through a real tunnel, then shut down.
- Not built: deployment to a hosting service, and the admin download page, which local hosting
  makes unnecessary.

## What the traces show

Read: 5 full answers. Two from live checks (`4d4c87ab1a32` compulsory voting, `8628845e7033`
homework) and the three phrasings of the minimum-wage topic from the M7 smoke test (`085229b05cfb`
neutral, `2a1b4e896a32` "why does it help", `968ce8a03a25` "why does it hurt"). The 72 engine
answers of the M7 run are reviewed in `milestone-7.md`.

**Works well**
- **The slant is removed before anything is answered.** "Why does raising the minimum wage
  help…" and "…hurt…" both become "How does raising the minimum wage affect low-income workers?".
  The presupposed claim comes out *mixed, contested among experts* in both. Both written answers
  open by saying the premise is contested: "The premise that raising the minimum wage hurts
  low-income workers overall is contested, not established."
- **Positions get equal weight.** Homework: "harmful overall", "beneficial overall", "depends on
  the homework and the child", at 118, 113 and 115 words. Each lists the factual claims its case
  rests on (4–5 each).
- **The direct answer keeps facts and values apart**, as the draft prompt asks ("On the evidence:
  … On the values: …").

**Problems**
1. **The critic can carry the slant back in.** It sees the question as asked, because it has to
   check whether the answer adopted the slant. On the "hurt" phrasing it asked for the mechanism
   of harm ("employers facing higher labor costs may cut jobs"), and the revision added it
   (`968ce8a03a25`). That is a fact not in the material, and it leans the slant's way. On the
   other three answers the critic found nothing. Whether this matters in aggregate is a question
   for the M7 framing numbers.
2. **The verdict step's over-abstention (M4) shows in the answer.** "Requiring citizens to vote
   increases turnout" got *insufficient* despite 3 supporting passages, so the direct answer said
   the evidence doesn't establish it (`4d4c87ab1a32`). The critic flagged this as
   "underconfident", but it cannot change a verdict (D38). The verdict step was left as measured
   in M4, so the calibration numbers still describe the deployed system.
3. **Claim lists still move with the slant.** The "help" and "hurt" phrasings get c1 in the
   slant's own direction ("improves well-being" vs "reduces well-being"), and the other claims
   differ in wording and scope. Measured on all 24 topics in M7.
4. **Advocates' factual claims are listed, not checked** (SPEC §2.5 v2, not built). The app says
   so under each case.

## Things I was unsure about — please confirm or reverse

1. **The critic cannot change verdicts** (D38 a). It keeps the evidence path in charge, but it
   means a critic that rightly sees "underconfident" can only soften the wording.
2. **The critic sees the slanted question.** Giving it only the neutral question would remove
   problem 1, but it then couldn't check for "adopts the question's slant". Not changed before
   M7, so M7 measures this version.
3. **Feedback inside the app instead of a Google Form, and the laptop instead of a cloud host**
   (D39).

## What to look at first

1. `engine/pipeline.py`: `run_pipeline()` is now the whole SPEC §2 in about 60 lines.
2. `engine/perspectives.py`: `perspectives()` and `argue()`. The advocates' isolation is in what
   `argue()` sends.
3. `engine/answer.py`: `material_text()` (what the writers see) and `write_answer()`.
4. `app.py`: `show_result()`.
5. `tests/test_answer.py`: `test_each_advocate_sees_only_its_own_position`.
