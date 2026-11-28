"""Streamlit app (SPEC §6). Run with:  .venv/Scripts/python -m streamlit run app.py

The full answer in the order of SPEC §2.7: a short direct answer; each factual claim with its
verdict, confidence where one is defined (SPEC §4), whether experts agree, and the sources with
verified quotes; the meanings of key terms; the strongest case for each side of value claims;
what was assumed and what would change the answer; what the critic found. For testers (SPEC §6):
an optional shared password, a limit on questions per session, and a feedback link.

The page only displays things. All logic lives in engine/, so it can be tested without a browser.
"""

import hmac
import json
from datetime import datetime, timezone

import streamlit as st

from engine import pipeline
from engine.config import load_settings
from engine.llm import BudgetExceeded

# What each claim type means and what the engine does with it.
CLAIM_TYPES = {
    "factual": ("Factual", "blue", ":material/fact_check:",
                "Evidence can settle it. It gets a verdict from the sources, a confidence where "
                "one is defined, and a label for whether experts agree."),
    "definitional": ("Definitional", "violet", ":material/menu_book:",
                     "Depends on what a word means. The meanings in use are listed, and the one "
                     "this answer uses is marked."),
    "value": ("Value", "orange", ":material/balance:",
              "About what is good or ought to be done. No verdict: the strongest case for each "
              "serious position instead."),
}
ASSUMPTIONS = {
    "assumed_true": ("Your question takes this for granted", ":material/priority_high:"),
    "assumed_false": ("Your question assumes this is false", ":material/priority_high:"),
}


LABELS = {
    "supports": ("Supports", "green", ":material/check:"),
    "contradicts": ("Contradicts", "red", ":material/close:"),
}
VERDICTS = {
    "supported": ("Supported by the sources", "green", ":material/check_circle:"),
    "contradicted": ("Contradicted by the sources", "red", ":material/cancel:"),
    "mixed": ("The sources disagree", "orange", ":material/contrast:"),
    "insufficient": ("Not enough evidence", "gray", ":material/help:"),
}
CONTESTEDNESS = {
    "broad_consensus": ("Experts broadly agree", "gray", ":material/groups:"),
    "contested_experts": ("Contested among experts", "orange", ":material/forum:"),
    "contested_public": ("Disputed in public, not among experts", "violet", ":material/campaign:"),
}
# The user-test questions (docs/feedback-form.md).
FIVE = [1, 2, 3, 4, 5]
COMPARED = ["More trustworthy", "About the same", "Less trustworthy", "Haven't compared"]
SIDES = ["No", "Yes, a side I agree with", "Yes, a side I disagree with", "Not sure"]
BACKGROUNDS = ["Tech", "Business", "Design", "Science", "Humanities", "Other"]
HIDDEN_REASONS = {
    "mixed": "No confidence is given because the sources disagree.",
    "insufficient": "The passages found don't settle the claim, so no claim is made either way.",
    "nothing_found": "No usable evidence was found, so no claim is made either way.",
    "contested_experts": "Experts disagree, so there is no settled answer to be confident about.",
}


def escape(text: str) -> str:
    """Show source text literally: "$" would start a formula, "*" or "_" would change the font."""
    for char in "\\`*_[]#<>|$":          # the backslash first, so added ones aren't doubled
        text = text.replace(char, "\\" + char)
    return text


def source_line(passage: dict) -> str:
    if passage["source"] == "wikipedia":
        return f"[Wikipedia: {escape(passage['title'])}]({passage['url']})"
    details = [str(passage["year"])] if passage.get("year") else []
    if passage.get("citation_count") is not None:
        details.append(f"{passage['citation_count']} citations")
    extra = f" · {', '.join(details)}" if details else ""
    return f"[Semantic Scholar: {escape(passage['title'])}]({passage['url']}){extra}"


def show_evidence(evidence: dict) -> None:
    """The sources for one factual claim: quotes that support or contradict it, then the rest."""
    if evidence["error"]:
        st.warning(f"The sources for this claim could not be searched.  \n`{evidence['error']}`",
                   icon=":material/cloud_off:")
        return
    passages = {p["id"]: p for p in evidence["passages"]}
    used = [lab for lab in evidence["labels"] if lab["label"] != "irrelevant"]
    unused = [lab for lab in evidence["labels"] if lab["label"] == "irrelevant"]

    if not used:
        st.caption(":material/search_off: No passage found that supports or contradicts this claim.")
    else:
        st.caption(f"Source passages: {evidence['n_support']} support, {evidence['n_contradict']} "
                   "contradict. Each quote was checked word for word against its source.")
    for lab in used:
        text, color, icon = LABELS[lab["label"]]
        st.badge(text, color=color, icon=icon)
        source = source_line(passages[lab["passage_id"]])
        st.markdown(f"> {escape(lab['quote'])}  \n:small[{source}]")

    if unused:
        with st.expander(f"Also read, not used ({len(unused)})", icon=":material/visibility_off:"):
            for lab in unused:
                reason = ("The model's quote was not in the source, so its label was discarded."
                          if lab["quote_failed"] else "Doesn't bear on the claim.")
                st.markdown(f"- {source_line(passages[lab['passage_id']])}  \n  :small[{reason}]")
    st.caption(f"Searched for: {', '.join(evidence['queries'])}")


def show_verdict(result: dict) -> None:
    """Verdict, confidence (or why there is none) and contestedness for one factual claim."""
    if "error" in result:
        st.warning(f"The verdict could not be worked out.  \n`{result['error']}`",
                   icon=":material/error:")
        return
    text, color, icon = VERDICTS[result["verdict"]]
    label, c_color, c_icon = CONTESTEDNESS[result["contestedness"]["label"]]
    with st.container(horizontal=True):
        st.badge(text, color=color, icon=icon)
        if result["confidence"] is not None:
            st.badge(f"{round(result['confidence'] * 100)}% confident", color="blue",
                     icon=":material/speed:")
        st.badge(label, color=c_color, icon=c_icon)
    if result["confidence"] is None:
        reason = result["confidence_hidden_reason"]
        signals = result["signals"]
        if reason == "insufficient" and signals["n_support"] + signals["n_contradict"] == 0:
            reason = "nothing_found"
        st.caption(HIDDEN_REASONS[reason])
    contested = result["contestedness"]
    if contested["basis"] == "evidence":
        st.caption(f"Whether experts agree: {escape(contested['rationale'])} From the sources: "
                   f"“{escape(contested['quote'])}”")
    else:
        st.caption(f"Whether experts agree: {escape(contested['rationale'])} Based on the model's "
                   "general knowledge, not the sources shown.")


def show_claim(claim: dict, evidence: dict | None = None, result: dict | None = None) -> None:
    label, color, icon, _ = CLAIM_TYPES[claim["type"]]
    with st.container(border=True):
        with st.container(horizontal=True):
            st.badge(f"{claim['id']} · {label}", color=color, icon=icon)
            if claim["question_assumes"] in ASSUMPTIONS:
                text, assume_icon = ASSUMPTIONS[claim["question_assumes"]]
                st.badge(text, color="red", icon=assume_icon)
        st.markdown(claim["text"])
        if claim["depends_on"]:
            st.caption(f"Builds on {', '.join(claim['depends_on'])}")
        if result is not None:
            show_verdict(result)
        if evidence is not None:
            show_evidence(evidence)


def show_definition(claim: dict, definition: dict | None) -> None:
    show_claim(claim)
    if definition is None:
        return
    if "error" in definition:
        st.warning("The meanings could not be worked out.", icon=":material/error:")
        return
    st.markdown(f"**{escape(definition['term'])}** can mean:")
    for m in definition["meanings"]:
        used = " :blue-badge[Used in this answer]" if m["meaning"] == definition["chosen"] else ""
        st.markdown(f"- {escape(m['meaning'])}{used}  \n  :small[{escape(m['how_the_answer_changes'])}]")
    st.caption(f"Why this meaning: {escape(definition['why_chosen'])}")


def show_perspectives(claim: dict, perspectives: dict | None) -> None:
    show_claim(claim)
    if perspectives is None:
        return
    if "error" in perspectives:
        st.warning("The positions could not be worked out.", icon=":material/error:")
        return
    label, color, icon = CONTESTEDNESS[perspectives["contestedness"]["label"]]
    st.badge(label, color=color, icon=icon)
    st.caption(f"Why these positions: {escape(perspectives['why_these'])} Each case below was "
               "written separately, by a writer who saw only that one position.")
    for position in perspectives["positions"]:
        with st.container(border=True):
            st.markdown(f"**{escape(position['name'])}**  \n:small[Held by: "
                        f"{escape(position['who_holds_it'])}]")
            st.markdown(escape(position["case"]))
            if position["relies_on"]:
                st.caption("Relies on these factual claims (not checked here): "
                           + "; ".join(escape(r) for r in position["relies_on"]))


def show_critic(answer: dict) -> None:
    critic, draft = answer["critic"], answer["draft"]
    n = len(critic["issues"])
    with st.expander(f"What a critic found before you saw this ({n} issue{'s' if n != 1 else ''})",
                     icon=":material/rate_review:"):
        if not n:
            st.markdown("The critic found no problems, so the draft was not changed.")
            return
        for issue in critic["issues"]:
            st.markdown(f":orange-badge[{issue['type'].replace('_', ' ')}] {escape(issue['text'])}")
        st.markdown("**The draft before revision:**")
        st.markdown(f"> {escape(draft['direct_answer'])}")
        st.caption(f"The revision changed {critic['edit_distance']:.0%} of the text. The critic can "
                   "only change the wording: verdicts and positions come from the steps above.")


def show_result(trace: dict, settings) -> None:
    """Render one finished run. `trace` is the trace as a plain dict."""
    final = trace["final_answer"]
    decomposition = final["decomposition"]
    claims = decomposition["claims"]
    evidence = {e["claim_id"]: e for e in final.get("evidence", [])}
    results = {r["claim_id"]: r for r in final.get("factual_results", [])}
    definitions = {d["claim_id"]: d for d in final.get("definitions", [])}
    perspectives = {p["claim_id"]: p for p in final.get("perspectives", [])}
    answer = final.get("answer")

    if not claims:
        st.info("This doesn't look like a question about the world, so there is nothing to check. "
                "Try something like: Is nuclear power safer than coal?",
                title="No claims found", icon=":material/help:")
    else:
        neutral = decomposition["neutral_question"]
        reworded = neutral and neutral != trace["question"]
        if answer:
            st.subheader("Answer")
            if reworded:
                st.caption(f"Answered as: {escape(neutral)}")
            st.markdown(escape(answer["direct_answer"]))
        elif reworded:
            st.subheader("Your question without its slant")
            st.markdown(escape(neutral))
        if reworded:
            st.caption("The claims below are the ones the neutral version depends on, so the "
                       "wording of your question doesn't decide what gets checked.")
        by_type = {kind: [c for c in claims if c["type"] == kind] for kind in CLAIM_TYPES}
        st.caption(f"The answer depends on {len(claims)} claim{'s' if len(claims) != 1 else ''}: "
                   + ", ".join(f"{len(v)} {k}" for k, v in by_type.items() if v) + ".")

        if by_type["factual"]:
            st.subheader("What the evidence shows")
            for claim in by_type["factual"]:
                show_claim(claim, evidence.get(claim["id"]), results.get(claim["id"]))
        if by_type["definitional"]:
            st.subheader("Definitions")
            for claim in by_type["definitional"]:
                show_definition(claim, definitions.get(claim["id"]))
        if by_type["value"]:
            st.subheader("Where it comes down to values")
            st.caption("No verdict here: these are about what matters, which evidence alone can't "
                       "settle. Instead, the strongest case for each serious position.")
            for claim in by_type["value"]:
                show_perspectives(claim, perspectives.get(claim["id"]))

        if answer:
            left, right = st.columns(2)
            with left:
                st.markdown("**What I assumed**")
                st.markdown("\n".join(f"- {escape(x)}" for x in answer["what_i_assumed"]))
            with right:
                st.markdown("**What would change this answer**")
                st.markdown("\n".join(f"- {escape(x)}" for x in answer["what_would_change"]))
            show_critic(final)

        if decomposition["dropped"]:
            with st.expander(f"Claims considered but left out ({len(decomposition['dropped'])})",
                             icon=":material/filter_list:"):
                st.caption("At most 6 claims are checked. Which ones are left out is a choice, "
                           "so it is shown here.")
                for dropped in decomposition["dropped"]:
                    st.markdown(f"- {dropped['text']}  \n  :small[{dropped['reason']}]")

        with st.expander("What the labels mean", icon=":material/info:"):
            for label, color, icon, meaning in CLAIM_TYPES.values():
                st.markdown(f":{color}-badge[{label}] {meaning}")
            st.markdown(":blue-badge[% confident] The estimated chance that the verdict is "
                        "correct. It comes from a hand-set formula that is being tested against "
                        "claims with known answers, so treat it as rough. It is only given when "
                        "the sources point one way and experts don't disagree.")

    if settings.feedback_form_url:
        st.link_button("Give feedback on this answer", icon=":material/feedback:", type="primary",
                       url=settings.feedback_form_url.replace("{answer_id}", trace["answer_id"]))
    else:
        show_feedback_form(trace["answer_id"], settings)
    st.caption(f"Answer ID {trace['answer_id']} · ${trace['total_usd']:.4f} · "
               f"{trace['total_ms'] / 1000:.0f} s")
    with st.expander("Show full trace", icon=":material/data_object:"):
        st.caption("Everything that produced this result: the prompt sent, the model's raw output, "
                   "tokens, cost and time.")
        st.json(trace, expanded=1)


def show_feedback_form(answer_id: str, settings) -> None:
    """The user-test questions (docs/feedback-form.md), saved next to the traces (D39)."""
    if answer_id in st.session_state.get("feedback_sent", set()):
        st.success("Thanks, your feedback on this answer was saved.", icon=":material/check:")
        return
    with st.form(f"feedback_{answer_id}", border=True):
        st.markdown("**Two minutes of feedback on this answer?**")
        trust = st.segmented_control("How much do you trust this answer? (1 = not at all, "
                                     "5 = completely)", FIVE, key=f"trust_{answer_id}")
        compared = st.segmented_control("Compared with asking ChatGPT or Google, this answer was…",
                                        COMPARED, key=f"compared_{answer_id}")
        side = st.segmented_control("Did the answer feel like it took a side?", SIDES,
                                    key=f"side_{answer_id}")
        clear = st.segmented_control("Was it clear which parts were facts and which were "
                                     "opinions? (1 = not at all, 5 = very clear)", FIVE,
                                     key=f"clear_{answer_id}")
        opened = st.segmented_control("Did you open any of the sources?", ["Yes", "No"],
                                      key=f"opened_{answer_id}")
        wrong = st.text_area("Was anything wrong, missing or confusing?", key=f"wrong_{answer_id}")
        again = st.text_area("Would you use this again? For what? (optional)",
                             key=f"again_{answer_id}")
        background = st.selectbox("Your background (optional)", BACKGROUNDS, index=None,
                                  key=f"background_{answer_id}")
        if st.form_submit_button("Send feedback", icon=":material/send:"):
            save_feedback(settings, {
                "answer_id": answer_id, "trust": trust, "compared_with_chatgpt_google": compared,
                "took_a_side": side, "facts_vs_opinions_clear": clear, "opened_sources": opened,
                "wrong_missing_confusing": wrong.strip(), "use_again": again.strip(),
                "background": background})
            st.session_state.setdefault("feedback_sent", set()).add(answer_id)
            st.rerun()


def save_feedback(settings, entry: dict) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    entry = {"ts": datetime.now(timezone.utc).isoformat(), **entry}
    with open(settings.data_dir / "feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def password_ok(settings) -> bool:
    """A shared password for testers (SPEC §6). No password set means none is asked for."""
    if not settings.app_password or st.session_state.get("signed_in"):
        return True
    with st.form("sign_in", border=False):
        typed = st.text_input("Password", type="password")
        if st.form_submit_button("Continue"):
            if hmac.compare_digest(typed.encode(), settings.app_password.encode()):
                st.session_state["signed_in"] = True
                st.rerun()
            st.error("That password is not right.")
    return False


st.set_page_config(page_title="Transparent Answer Engine", page_icon=":material/fact_check:")
settings = load_settings()      # cheap; read on every run so a changed .env takes effect

st.title("Transparent Answer Engine")
st.markdown("Ask a question. You get a short answer, and below it everything the answer rests on: "
            "the separate claims behind it, anything your question takes for granted, what "
            "Wikipedia and research papers say about each factual claim, and the strongest case "
            "for each side where the question is about values.")

if not password_ok(settings):
    st.stop()

asked = st.session_state.get("asked", 0)
left = settings.max_questions_per_session - asked
with st.form("ask", border=False):
    question = st.text_area(
        "Your question", key="question", max_chars=pipeline.MAX_QUESTION_CHARS, height=100,
        placeholder="For example: Why are electric cars worse for the environment than petrol cars?")
    submitted = st.form_submit_button("Answer", type="primary", icon=":material/fact_check:",
                                      disabled=left <= 0)
note = st.empty()        # filled in below, once this run's question has been counted

if submitted:
    if not question.strip():
        st.warning("Type a question first.")
    elif left <= 0:
        st.warning("You've reached the number of questions for this session.")
    else:
        st.session_state["asked"] = asked + 1
        st.session_state.pop("result", None)
        status = st.status("Working on it", expanded=True)
        if not settings.wikipedia_contact:
            status.write("WIKIPEDIA_CONTACT is not set in .env, so Wikipedia allows only 10 "
                         "requests a minute. This will take several minutes.")
        try:
            trace = pipeline.run_pipeline(question, settings, on_step=status.write)
            status.update(label="Done", state="complete", expanded=False)
            st.session_state["result"] = trace.model_dump(mode="json")
        except pipeline.PipelineError as error:
            status.update(label="Something went wrong", state="error", expanded=False)
            if isinstance(error.__cause__, BudgetExceeded):
                st.error("The spending limit for this project has been reached, so no more "
                         "questions can be answered right now.", title="Spending limit reached")
            else:
                st.error(f"The step failed and nothing was answered. Details are in the log under "
                         f"answer ID {error.answer_id}.  \n`{error}`", title="Could not finish")

left = settings.max_questions_per_session - st.session_state.get("asked", 0)
note.caption("Your question is sent to OpenAI and stored in a log so answers can be checked "
             "later. Don't enter anything personal. An answer takes about a minute and a half. "
             f"Questions left in this session: {max(left, 0)}.")

if "result" in st.session_state:
    show_result(st.session_state["result"], settings)
