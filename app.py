"""Streamlit app (SPEC §6). Run with:  .venv/Scripts/python -m streamlit run app.py

Milestone 4 version: the question is split into claims (which type each claim has, what the
question takes for granted). Every factual claim shows a verdict, a confidence where one is
defined (SPEC §4), whether experts agree, and the sources with verified quotes. Perspectives on
value claims and the written answer arrive in Milestone 5; password, session limit and feedback
link in Milestone 6.

The page only displays things. All logic lives in engine/, so it can be tested without a browser.
"""

import streamlit as st

from engine import pipeline
from engine.config import load_settings
from engine.llm import BudgetExceeded

# What each claim type means and what later milestones will do with it.
CLAIM_TYPES = {
    "factual": ("Factual", "blue", ":material/fact_check:",
                "Evidence can settle it. It gets a verdict from the sources, a confidence where "
                "one is defined, and a label for whether experts agree."),
    "definitional": ("Definitional", "violet", ":material/menu_book:",
                     "Depends on what a word means. Later: the meaning chosen and the alternatives."),
    "value": ("Value", "orange", ":material/balance:",
              "About what is good or ought to be done. Later: the strongest case for each side, "
              "no verdict."),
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
HIDDEN_REASONS = {
    "mixed": "No confidence is given because the sources disagree.",
    "insufficient": "No usable evidence was found, so no claim is made either way.",
    "contested_experts": "Experts disagree, so there is no settled answer to be confident about.",
}


@st.cache_resource
def get_settings():
    return load_settings()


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
        st.caption(HIDDEN_REASONS[result["confidence_hidden_reason"]])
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


def show_result(trace: dict) -> None:
    """Render one finished run. `trace` is the trace as a plain dict."""
    decomposition = trace["final_answer"]["decomposition"]
    claims = decomposition["claims"]
    evidence = {e["claim_id"]: e for e in trace["final_answer"].get("evidence", [])}
    results = {r["claim_id"]: r for r in trace["final_answer"].get("factual_results", [])}

    if not claims:
        st.info("This doesn't look like a question about the world, so there is nothing to check. "
                "Try something like: Is nuclear power safer than coal?",
                title="No claims found", icon=":material/help:")
    else:
        neutral = decomposition["neutral_question"]
        if neutral and neutral != trace["question"]:
            st.subheader("Your question without its slant")
            st.markdown(neutral)
            st.caption("The claims below are the ones this neutral version depends on, so the "
                       "wording of your question doesn't decide what gets checked.")

        st.subheader(f"The answer depends on {len(claims)} claim{'s' if len(claims) != 1 else ''}")
        for claim in claims:
            show_claim(claim, evidence.get(claim["id"]), results.get(claim["id"]))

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

    st.caption(f"Answer ID {trace['answer_id']} · ${trace['total_usd']:.4f} · "
               f"{trace['total_ms'] / 1000:.0f} s")
    with st.expander("Show full trace", icon=":material/data_object:"):
        st.caption("Everything that produced this result: the prompt sent, the model's raw output, "
                   "tokens, cost and time.")
        st.json(trace, expanded=1)


st.set_page_config(page_title="Transparent Answer Engine", page_icon=":material/fact_check:")

st.title("Transparent Answer Engine")
st.markdown("Ask a question. Instead of answering straight away, the engine first shows **what the "
            "answer depends on**: the separate claims behind it, anything your question takes for "
            "granted, and what Wikipedia and research papers say about each factual claim.")
st.caption("Preview: the strongest case for each side of value claims, and a written answer, are "
           "still being built.")

with st.form("ask", border=False):
    question = st.text_area(
        "Your question", key="question", max_chars=pipeline.MAX_QUESTION_CHARS, height=100,
        placeholder="For example: Why are electric cars worse for the environment than petrol cars?")
    submitted = st.form_submit_button("Check the claims", type="primary",
                                      icon=":material/fact_check:")
st.caption("Your question is sent to OpenAI and stored in a log so answers can be checked later. "
           "Don't enter anything personal.")

if submitted:
    if not question.strip():
        st.warning("Type a question first.")
    else:
        st.session_state.pop("result", None)
        status = st.status("Working on it", expanded=True)
        if not get_settings().wikipedia_contact:
            status.write("WIKIPEDIA_CONTACT is not set in .env, so Wikipedia allows only 10 "
                         "requests a minute. This will take several minutes.")
        try:
            trace = pipeline.run_pipeline(question, get_settings(), on_step=status.write)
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

if "result" in st.session_state:
    show_result(st.session_state["result"])
