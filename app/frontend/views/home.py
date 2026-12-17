"""Dashboard page."""
import pandas as pd
import streamlit as st

from app.frontend.components.widgets import fetch

st.title("Dashboard")
stats = fetch("/reports/dashboard")

first = st.columns(4)
first[0].metric("Jobs discovered", stats["jobs_discovered"])
first[1].metric("Matching your profile", stats["jobs_matching"])
first[2].metric("Shortlisted", stats["jobs_shortlisted"])
average = stats["average_match_score"]
first[3].metric("Average match score", "-" if average is None else f"{average}%")
second = st.columns(4)
second[0].metric("Applications submitted", stats["applications_submitted"])
second[1].metric("Interviews", stats["interviews"])
second[2].metric("Offers", stats["offers"])
second[3].metric("Follow-ups due", len(stats["follow_ups_due"]))
if stats["mock_jobs"]:
    st.caption(f"{stats['mock_jobs']} MOCK jobs are excluded from these numbers.")

left, right = st.columns(2)
with left:
    st.subheader("Applications by status")
    if stats["by_status"]:
        st.bar_chart(pd.DataFrame(stats["by_status"].items(), columns=["Status", "Applications"]),
                     x="Status", y="Applications")
    else:
        st.info("Nothing tracked yet.")
with right:
    st.subheader("Match score distribution")
    if stats["scores"]:
        bands = ["0-20", "21-40", "41-60", "61-80", "81-100"]
        counts = [0] * len(bands)
        for score in stats["scores"]:
            counts[min(max(score - 1, 0) // 20, 4)] += 1
        st.bar_chart(pd.DataFrame({"Score": bands, "Jobs": counts}), x="Score", y="Jobs")
    else:
        st.info("Upload a resume and search for jobs to see scores.")

for item in stats["follow_ups_due"]:
    st.warning(f"Follow up: {item['job_title']} at {item['company']} (due {item['follow_up_date']})")

st.subheader("Recent activity")
if stats["recent_activity"]:
    st.dataframe(stats["recent_activity"], hide_index=True)
else:
    st.info("Start on the My Resume page, then search for jobs.")

with st.expander("Daily summary"):
    st.text(fetch("/reports/daily")["text"])
