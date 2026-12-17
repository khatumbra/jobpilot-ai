"""Agent Workflow page: runs the LangGraph pipeline and handles its checkpoints."""
import streamlit as st

from app.frontend.components.application_review import approval_boxes, review_answers, review_documents
from app.frontend.components.widgets import client, fetch, need_resume, run

st.title("Agent Workflow")
st.caption("Resume → search → analyse → match → rank → you choose → documents → you review → "
           "you approve → apply → track → report")
if not need_resume():
    st.stop()

search_live = st.checkbox("Search the job sources (untick to use only saved jobs)", True)
if st.button("Start new run", type="primary"):
    with st.spinner("Running agents..."):
        if result := run(lambda: client().post("/workflow/start", {"run_search": search_live})):
            st.session_state["run_id"] = result["run_id"]

run_id = st.text_input("Run ID (paste one to continue an earlier run)", st.session_state.get("run_id", ""))
if not run_id:
    st.stop()
st.session_state["run_id"] = run_id
current = fetch(f"/workflow/{run_id}")
state = current["state"]

with st.expander("Workflow log", expanded=True):
    st.text("\n".join(state.get("logs", [])) or "No steps yet")
    for message in state.get("errors", []):
        st.warning(message)


def decide(value: dict) -> None:
    with st.spinner("Continuing..."):
        if run(lambda: client().post(f"/workflow/{run_id}/resume", {"value": value})):
            st.rerun()


pending = current["pending"]
if current["status"] == "error":
    st.error(current["error"] or "A step failed.")
    if st.button("Retry from the failed step"):
        if run(lambda: client().post(f"/workflow/{run_id}/retry")):
            st.rerun()
elif current["status"] == "completed":
    st.success(f"Finished: {state.get('outcome', '')}")
    st.text(state.get("report", ""))
elif pending["type"] == "select_job":
    st.subheader("Choose a job to prepare")
    options = {o["job_id"]: o for o in pending["options"]}
    choice = st.radio("Recommended jobs", list(options), format_func=lambda i: (
        f"{options[i]['score']}% - {options[i]['title']} at {options[i]['company']}"))
    left, right = st.columns(2)
    if left.button("Prepare this job"):
        decide({"job_id": choice})
    if right.button("None of these"):
        decide({"job_id": None})
elif pending["type"] == "review_materials":
    st.subheader("Review the generated documents")
    materials = {m["id"]: m for m in fetch("/materials", job_id=pending["job_id"])}
    for kind, material_id in pending["material_ids"].items():
        st.markdown(f"**{kind.replace('_', ' ').title()}**")
        material = materials.get(material_id)
        if material is None:
            st.warning("This document no longer exists (its resume or job was deleted). "
                       "Reject it and start a new run.")
            continue
        for warning in material["warnings"]:
            st.warning(warning)
        st.text(material["content"])
    st.info("To change anything, edit it on Application Materials, then come back and approve. "
            "The newest version is used.")
    left, right = st.columns(2)
    if left.button("Documents are good"):
        decide({"approve": True})
    if right.button("Reject"):
        decide({"approve": False})
elif pending["type"] == "approve_application":
    st.subheader("Approve the application")
    application = fetch(f"/applications/{pending['application_id']}")
    if pending["error"]:
        st.error(pending["error"])
    review_documents(application)
    review_answers(application)
    confirmations = approval_boxes(application["id"])
    mode = st.radio("How to apply", ["manual", "browser"], horizontal=True)
    left, right = st.columns(2)
    if left.button("Approve", disabled=not all(confirmations.values())):
        decide({"approve": True, "confirmations": confirmations, "mode": mode})
    if right.button("Do not apply"):
        decide({"approve": False})
elif pending["type"] == "confirm_submission":
    st.subheader("Did you submit the application?")
    st.info(pending["message"])
    if pending.get("apply_url"):
        st.link_button("Open official application page", pending["apply_url"])
    left, right = st.columns(2)
    if left.button("Yes, I submitted it"):
        decide({"submitted": True})
    if right.button("Not yet"):
        decide({"submitted": False})
