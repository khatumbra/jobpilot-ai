"""Review of answers and documents, plus the approval checkboxes.

Shared by the Apply Assistant and Agent Workflow pages so the human approval
step looks and behaves the same everywhere.
"""
from __future__ import annotations

import streamlit as st

from app.frontend.components.widgets import client, flash, run

CONFIRMATIONS = {
    "share_personal_info": "I agree to share the personal details shown above",
    "resume_selected": "This is the resume I want to send",
    "cover_letter_selected": "This is the cover letter I want to send",
    "answers_reviewed": "I have checked every answer and each one is true",
}


def review_answers(application: dict) -> None:
    """Editable screening answers, including questions copied from the form."""
    app_id = application["id"]
    st.markdown("#### Application answers")
    st.caption("Add questions from the real form. Salary, legal, work authorisation, relocation and "
               "consent questions are never filled in for you.")
    with st.form(f"answers_{app_id}"):
        updated = []
        for index, item in enumerate(application["answers"]):
            note = {"draft": " - AI/template draft, please check", "profile": " - from your resume"}
            label = item["question"] + (" (sensitive: your answer only)" if item["sensitive"] else "")
            label += "" if item["required"] else " (optional)"
            label += note.get(item["origin"], "")
            answer = st.text_area(label, item["answer"], key=f"a_{app_id}_{index}_{item['question']}")
            remove = st.checkbox("Remove this question", key=f"d_{app_id}_{index}_{item['question']}")
            if not remove:
                updated.append({**item, "answer": answer})
        new_question = st.text_input("Add a question from the application form", key=f"new_{app_id}")
        if st.form_submit_button("Save answers"):
            if new_question.strip():
                updated.append({"question": new_question.strip(), "answer": ""})
            if run(lambda: client().put(f"/applications/{app_id}/answers", updated)):
                flash("Answers saved. Approval is needed again.")
                st.rerun()


def review_documents(application: dict) -> None:
    resume_tab, letter_tab = st.tabs(["Resume to send", "Cover letter to send"])
    for tab, key in ((resume_tab, "resume"), (letter_tab, "cover_letter")):
        document = application[key]
        with tab:
            if not document:
                st.warning("Not selected.")
                continue
            st.caption(f"Version {document['version']}. Edit it on the Application Materials page.")
            for warning in document["warnings"]:
                st.warning(warning)
            st.text(document["content"])


def approval_boxes(application_id: int) -> dict:
    return {name: st.checkbox(text, key=f"ok_{application_id}_{name}") for name, text in CONFIRMATIONS.items()}
