"""Apply Assistant page: prepare, review, approve, then apply."""
import streamlit as st

from app.frontend.components.application_review import approval_boxes, review_answers, review_documents
from app.frontend.components.widgets import client, fetch, flash, need_resume, run, show_flash

st.title("Apply Assistant")
show_flash()
if not need_resume():
    st.stop()

jobs = [j for j in fetch("/jobs", limit=500) if j["status"] == "shortlisted"]
if not jobs:
    st.info("Shortlist a job on the Job Search page first.")
    st.stop()

st.dataframe([{"Job": j["title"], "Company": j["company"], "Score": j["score"], "MOCK": j["is_mock"]} for j in jobs],
             hide_index=True)
by_id = {j["id"]: j for j in jobs}
job_id = st.selectbox("Application", list(by_id), format_func=lambda i: f"{by_id[i]['title']} - {by_id[i]['company']}")
job = by_id[job_id]

existing = next((a for a in fetch("/applications") if a["job_id"] == job_id), None)
if existing and existing["status"] in ("Applied", "Assessment", "Interview", "Rejected", "Offer"):
    st.success(f"Already submitted (status: {existing['status']}). Manage it in the Application Tracker.")
    st.stop()

if st.button("Prepare application (select latest documents)", type="primary"):
    with st.spinner("Preparing..."):
        if run(lambda: client().post("/applications/prepare", {"job_id": job_id})):
            st.rerun()
if not existing or not existing["resume_version"]:
    st.stop()

application = fetch(f"/applications/{existing['id']}")
app_id = application["id"]
st.divider()
if job["apply_url"]:
    st.link_button("Open official application page", job["apply_url"])
review_documents(application)
review_answers(application)

st.markdown("#### Approval")
if application["approved"]:
    st.success("Approved. Any change to documents, answers or profile cancels this approval.")
else:
    # Exactly what the approval covers: taken from the resume these documents were made from.
    shared = application["applicant"]
    st.write("Details that will be shared: " + (", ".join(
        f"**{v}**" if k == "full_name" else v for k, v in shared.items() if k not in ("first_name", "last_name"))
        or "none"))
    confirmations = approval_boxes(app_id)
    if st.button("Approve application", disabled=not all(confirmations.values())):
        if run(lambda: client().post(f"/applications/{app_id}/approve", confirmations)):
            flash("Approved.")
            st.rerun()
    st.stop()

st.markdown("#### Apply")
prefs = fetch("/settings")["preferences"]
mode = st.radio("How", ["manual", "browser"], horizontal=True, format_func={
    "manual": "Manual: I fill the form", "browser": "Browser assist: fill the form for me"}.get)
submit = False
if mode == "browser":
    st.caption("A browser window opens on the computer running the API. Close it when you finish.")
    if prefs["allow_auto_submit"]:
        submit = st.checkbox("Also press Submit (only on websites in your auto-submit list)")
if st.button("Start", type="primary"):
    with st.spinner("Working..."):
        if result := run(lambda: client().post(f"/applications/{app_id}/assist", {"mode": mode, "submit": submit})):
            st.session_state["assist"] = (app_id, result)
            if result["submitted"]:
                flash("Submitted and recorded.")
                st.rerun()

stored = st.session_state.get("assist")
if stored and stored[0] == app_id:
    result = stored[1]
    st.info(result["message"])
    for blocker in result.get("blockers", []):
        st.warning(blocker)
    if result.get("filled"):
        st.write("Filled: " + ", ".join(result["filled"]))
    if result.get("skipped"):
        st.write("Left for you: " + ", ".join(result["skipped"]))
    st.markdown("**Your details**")
    for key, value in result["applicant"].items():
        st.text(f"{key.replace('_', ' ')}: {value}")
    for item in result["answers"]:
        st.markdown(f"**{item['question']}**")
        st.code(item["answer"], language=None, wrap_lines=True)

for kind in ("resume", "cover_letter"):
    document = application[kind]
    st.download_button(f"Download {kind.replace('_', ' ')} PDF",
                       client().download(f"/materials/{document['id']}/export/pdf"), f"{kind}_{job_id}.pdf")

st.divider()
if st.button("I submitted it - record as Applied", disabled=job["is_mock"]):
    if run(lambda: client().post(f"/applications/{app_id}/confirm-submitted")):
        flash("Recorded as Applied with a follow-up in 7 days.")
        st.rerun()
