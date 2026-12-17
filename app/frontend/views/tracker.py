"""Application Tracker page."""
from datetime import date

import pandas as pd
import streamlit as st

from app.frontend.components.widgets import client, fetch, flash, run, show_flash
from app.utils.helpers import csv_safe

st.title("Application Tracker")
show_flash()
statuses = fetch("/statuses")
left, middle, right = st.columns(3)
status = left.selectbox("Status", ["", *statuses], format_func=lambda v: v or "All")
search = middle.text_input("Search company, title or notes")
sort = right.selectbox("Sort by", ["updated", "applied", "score", "company", "follow_up"])

rows = fetch("/applications", status=status, search=search, sort=sort)
if not rows:
    st.info("No applications match.")
    st.stop()

table = pd.DataFrame(rows)[["company", "job_title", "status", "match_score", "applied_date", "follow_up_date",
                            "resume_version", "cover_letter_version", "job_url"]]
st.dataframe(table, hide_index=True, column_config={"job_url": st.column_config.LinkColumn("Job URL")})
# Company and title can come from outside job boards: never let them run as formulas in Excel.
st.download_button("Export CSV", table.map(csv_safe).to_csv(index=False), "applications.csv")

by_id = {r["id"]: r for r in rows}
chosen = st.selectbox("Application", list(by_id),
                      format_func=lambda i: f"{by_id[i]['job_title']} - {by_id[i]['company']}")
application = fetch(f"/applications/{chosen}")

with st.form(f"update_{chosen}"):
    new_status = st.selectbox("Status ", statuses, index=statuses.index(application["status"]))
    notes = st.text_area("Notes", application["notes"])
    due = application["follow_up_date"]
    follow_up = st.date_input("Follow-up date", date.fromisoformat(due) if due else None)
    if st.form_submit_button("Save", type="primary"):
        change = {"status": new_status, "notes": notes, "clear_follow_up": follow_up is None}
        status_changed = new_status != application["status"]
        date_changed = (follow_up.isoformat() if follow_up else None) != due
        # Let a status change set (or clear) its own follow-up date unless you picked a new one.
        if follow_up is not None and (date_changed or not status_changed):
            change["follow_up_date"] = follow_up.isoformat()
        elif status_changed:
            change["clear_follow_up"] = False
        if run(lambda: client().patch(f"/applications/{chosen}", change)):
            flash("Saved.")
            st.rerun()

if application["cover_letter"]:
    with st.expander("Cover letter"):
        st.text(application["cover_letter"]["content"])
if application["resume"]:
    with st.expander(f"Resume version {application['resume']['version']}"):
        st.text(application["resume"]["content"])
st.subheader("History")
st.dataframe(application["history"], hide_index=True)
with st.popover("Delete this record"):
    if st.button("Delete permanently"):
        if run(lambda: client().delete(f"/applications/{chosen}")):
            flash("Deleted.")
            st.rerun()
