"""Streamlit app (SPEC §6). Run with:  .venv/Scripts/python -m streamlit run app.py

Milestone 2 version: a question box and the first pipeline step only. It shows how the question is
split into claims, which type each claim has, and what the question takes for granted. Evidence,
verdicts and the full answer arrive in Milestones 3-5; password, session limit and feedback link in
Milestone 6.

The page only displays things. All logic lives in engine/, so it can be tested without a browser.
"""

import streamlit as st

from engine import pipeline
from engine.config import load_settings
from engine.llm import BudgetExceeded

# What each claim type means and what later milestones will do with it.
CLAIM_TYPES = {
    "factual": ("Factual", "blue", ":material/fact_check:",
                "Evidence can settle it. Later: sources, a verdict and a confidence."),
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


@st.cache_resource
def get_settings():
    return load_settings()


def show_claim(claim: dict) -> None:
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


def show_result(trace: dict) -> None:
    """Render one finished run. `trace` is the trace as a plain dict."""
    decomposition = trace["final_answer"]["decomposition"]
    claims = decomposition["claims"]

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
            show_claim(claim)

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

    st.caption(f"Answer ID {trace['answer_id']} · ${trace['total_usd']:.4f} · "
               f"{trace['total_ms'] / 1000:.0f} s")
    with st.expander("Show full trace", icon=":material/data_object:"):
        st.caption("Everything that produced this result: the prompt sent, the model's raw output, "
                   "tokens, cost and time.")
        st.json(trace, expanded=1)


st.set_page_config(page_title="Transparent Answer Engine", page_icon=":material/fact_check:")

st.title("Transparent Answer Engine")
st.markdown("Ask a question. Instead of answering straight away, the engine first shows **what the "
            "answer depends on**: the separate claims behind it, and anything your question takes "
            "for granted.")
st.caption("Preview: this is the first step only. Sources, verdicts and the full answer are still "
           "being built.")

with st.form("ask", border=False):
    question = st.text_area(
        "Your question", key="question", max_chars=pipeline.MAX_QUESTION_CHARS, height=100,
        placeholder="For example: Why are electric cars worse for the environment than petrol cars?")
    submitted = st.form_submit_button("Split into claims", type="primary",
                                      icon=":material/call_split:")
st.caption("Your question is sent to OpenAI and stored in a log so answers can be checked later. "
           "Don't enter anything personal.")

if submitted:
    if not question.strip():
        st.warning("Type a question first.")
    else:
        st.session_state.pop("result", None)
        status = st.status("Working on it", expanded=True)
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
